"""Entrenamiento, selección de umbral y evaluación; sin dependencia de MLflow."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

from orion.data import dataset_signature, validate_dataset
from orion.evaluation import build_evaluation_payload, choose_threshold, metrics_at_threshold
from orion.features import (
    DEFAULT_MODEL_KIND,
    RAW_FEATURES,
    TARGET_COLUMN,
    build_pipeline,
    prepare_feature_frame,
)
from orion.utils import json_safe, utc_now_iso


@dataclass(frozen=True)
class TrainingResult:
    pipeline: Pipeline
    threshold: float
    metrics: dict[str, dict[str, float | int]]
    evaluation: dict[str, dict[str, Any]]
    params: dict[str, Any]
    split_sizes: dict[str, int]
    feature_names: tuple[str, ...]
    feature_importance: tuple[dict[str, Any], ...]
    data_hash: str
    dataset_rows: int
    seed: int
    model_kind: str
    test_size: float
    validation_size: float
    trained_at: str

    @property
    def test_metrics(self) -> dict[str, float | int]:
        return self.metrics["test"]

    @property
    def validation_metrics(self) -> dict[str, float | int]:
        return self.metrics["validation"]


def split_dataset(
    frame: pd.DataFrame,
    *,
    seed: int,
    test_size: float = 0.15,
    validation_size: float = 0.15,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if test_size <= 0 or validation_size <= 0 or test_size + validation_size >= 1:
        raise ValueError("test_size y validation_size deben ser positivos y sumar menos que 1")
    validate_dataset(frame)
    train_validation, test = train_test_split(
        frame,
        test_size=test_size,
        stratify=frame[TARGET_COLUMN],
        random_state=seed,
    )
    relative_validation = validation_size / (1.0 - test_size)
    train, validation = train_test_split(
        train_validation,
        test_size=relative_validation,
        stratify=train_validation[TARGET_COLUMN],
        random_state=seed,
    )
    for name, split in (("train", train), ("validation", validation), ("test", test)):
        if split[TARGET_COLUMN].nunique() < 2:
            raise ValueError(f"el split {name} quedó con una sola clase; usa más filas")
    return train, validation, test


def _xy(frame: pd.DataFrame) -> tuple[pd.DataFrame, np.ndarray]:
    return prepare_feature_frame(frame), frame[TARGET_COLUMN].to_numpy(dtype=int)


def _flatten_params(prefix: str, value: Any, output: dict[str, Any]) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            _flatten_params(f"{prefix}__{key}", item, output)
        return
    safe = json_safe(value)
    if isinstance(safe, (str, bool, int, float)) or safe is None:
        output[prefix] = safe


def compute_feature_importance(
    pipeline: Pipeline,
    validation_frame: pd.DataFrame,
    *,
    seed: int,
    max_rows: int = 2000,
    repeats: int = 5,
) -> tuple[dict[str, Any], ...]:
    x_validation, y_validation = _xy(validation_frame)
    if y_validation.size < 50 or np.unique(y_validation).size < 2:
        return ()
    if len(x_validation) > max_rows:
        target_by_index = pd.Series(y_validation, index=x_validation.index)
        sampled = x_validation.sample(n=max_rows, random_state=seed)
        y_validation = target_by_index.loc[sampled.index].to_numpy()
        x_validation = sampled.reset_index(drop=True)
    result = permutation_importance(
        pipeline,
        x_validation,
        y_validation,
        scoring="roc_auc",
        n_repeats=repeats,
        random_state=seed,
        n_jobs=1,
    )
    ranking = [
        {
            "feature": feature,
            "importance_mean": round(float(result.importances_mean[index]), 6),
            "importance_std": round(float(result.importances_std[index]), 6),
        }
        for index, feature in enumerate(RAW_FEATURES)
    ]
    return tuple(sorted(ranking, key=lambda row: row["importance_mean"], reverse=True))


def train_model(
    frame: pd.DataFrame,
    *,
    model_kind: str = DEFAULT_MODEL_KIND,
    seed: int = 42,
    test_size: float = 0.15,
    validation_size: float = 0.15,
) -> TrainingResult:
    train_frame, validation_frame, test_frame = split_dataset(
        frame,
        seed=seed,
        test_size=test_size,
        validation_size=validation_size,
    )
    x_train, y_train = _xy(train_frame)
    x_validation, y_validation = _xy(validation_frame)
    x_test, y_test = _xy(test_frame)

    pipeline = build_pipeline(model_kind=model_kind, seed=seed)
    pipeline.fit(x_train, y_train)

    train_probabilities = pipeline.predict_proba(x_train)[:, 1]
    validation_probabilities = pipeline.predict_proba(x_validation)[:, 1]
    test_probabilities = pipeline.predict_proba(x_test)[:, 1]
    threshold = choose_threshold(y_validation, validation_probabilities)

    split_probabilities = {
        "train": (y_train, train_probabilities),
        "validation": (y_validation, validation_probabilities),
        "test": (y_test, test_probabilities),
    }
    metrics = {
        split: metrics_at_threshold(target, probabilities, threshold)
        for split, (target, probabilities) in split_probabilities.items()
    }
    evaluation = {
        split: build_evaluation_payload(target, probabilities, threshold)
        for split, (target, probabilities) in split_probabilities.items()
    }
    estimator = pipeline.named_steps["model"]
    params: dict[str, Any] = {
        "model_kind": model_kind,
        "seed": seed,
        "test_size": test_size,
        "validation_size": validation_size,
        "n_features": len(RAW_FEATURES),
    }
    for key, value in estimator.get_params(deep=True).items():
        _flatten_params(f"model__{key}", value, params)

    return TrainingResult(
        pipeline=pipeline,
        threshold=threshold,
        metrics=metrics,
        evaluation=evaluation,
        params=params,
        split_sizes={
            "train": int(len(train_frame)),
            "validation": int(len(validation_frame)),
            "test": int(len(test_frame)),
        },
        feature_names=tuple(
            str(name) for name in pipeline.named_steps["preprocessor"].get_feature_names_out()
        ),
        feature_importance=compute_feature_importance(pipeline, validation_frame, seed=seed),
        data_hash=dataset_signature(frame),
        dataset_rows=int(len(frame)),
        seed=seed,
        model_kind=model_kind,
        test_size=test_size,
        validation_size=validation_size,
        trained_at=utc_now_iso(),
    )
