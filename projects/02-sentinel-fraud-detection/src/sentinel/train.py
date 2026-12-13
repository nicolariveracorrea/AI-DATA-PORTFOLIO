"""Train the SENTINEL XGBoost model with a temporal split and tuned threshold."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import sklearn
import xgboost as xgb

from . import __version__
from .config import ARTIFACT_SCHEMA_VERSION, METADATA_FILENAME, MODEL_FILENAME
from .features import FeatureBuilder
from .metrics import classification_metrics
from .schema import DATASET_COLUMNS, TARGET_COLUMN
from .threshold import tune_threshold


@dataclass(frozen=True)
class TrainingConfig:
    seed: int = 42
    num_boost_round: int = 350
    max_depth: int = 4
    learning_rate: float = 0.05
    subsample: float = 0.8
    colsample_bytree: float = 0.8
    min_child_weight: float = 2.0
    nthread: int = 4
    review_cost: float = 15.0
    amount_cap: float = 5_000.0


@dataclass
class TrainedModel:
    booster: xgb.Booster
    feature_builder: FeatureBuilder
    metadata: dict[str, Any] = field(default_factory=dict)


def load_dataset(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"dataset not found: {path}. Run 'make data' or the generator first."
        )
    if path.suffix == ".parquet":
        frame = pd.read_parquet(path)
    elif path.suffix == ".csv":
        frame = pd.read_csv(path)
    else:
        raise ValueError("dataset must be .csv or .parquet")

    missing = [column for column in DATASET_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"dataset is missing required columns: {missing}")

    frame = frame.copy()
    frame["event_time"] = pd.to_datetime(frame["event_time"], utc=True)
    for column in DATASET_COLUMNS:
        if frame[column].isna().any():
            raise ValueError(f"dataset contains nulls in column {column}")

    frame["is_fraud"] = frame["is_fraud"].astype(np.int8)
    if not set(frame["is_fraud"].unique()).issubset({0, 1}):
        raise ValueError("is_fraud must contain only 0 and 1")
    if (frame["amount"] <= 0).any():
        raise ValueError("amount must be positive in every row")

    frame.drop_duplicates(subset="transaction_id", keep="last", inplace=True)
    frame.sort_values("event_time", kind="stable", inplace=True)
    frame.reset_index(drop=True, inplace=True)
    return frame


def temporal_split(
    frame: pd.DataFrame,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
) -> dict[str, pd.DataFrame]:
    """Chronological split with timestamp ties kept in the earlier split."""
    if not 0 < train_fraction < 1:
        raise ValueError("train_fraction must be in (0, 1)")
    if not 0 < validation_fraction < 1 - train_fraction:
        raise ValueError("validation_fraction leaves no test rows")
    if len(frame) < 3:
        raise ValueError("dataset is too small for a temporal split")

    sorted_frame = frame.sort_values("event_time", kind="stable").reset_index(drop=True)
    times = sorted_frame["event_time"]
    train_end = max(1, int(len(sorted_frame) * train_fraction))
    while train_end < len(sorted_frame) and times.iloc[train_end] == times.iloc[train_end - 1]:
        train_end += 1
    validation_end = max(train_end + 1, int(len(sorted_frame) * (train_fraction + validation_fraction)))
    while (
        validation_end < len(sorted_frame)
        and times.iloc[validation_end] == times.iloc[validation_end - 1]
    ):
        validation_end += 1

    splits = {
        "train": sorted_frame.iloc[:train_end].copy(),
        "validation": sorted_frame.iloc[train_end:validation_end].copy(),
        "test": sorted_frame.iloc[validation_end:].copy(),
    }
    for name, split in splits.items():
        if split.empty:
            raise ValueError(f"temporal split produced an empty {name} set")
        if split[TARGET_COLUMN].nunique() < 2:
            raise ValueError(f"temporal {name} set does not contain both classes")
    return splits


def _split_summary(frame: pd.DataFrame) -> dict[str, Any]:
    positives = int(frame[TARGET_COLUMN].sum())
    return {
        "rows": int(len(frame)),
        "fraud_count": positives,
        "fraud_rate": round(positives / len(frame), 6),
        "start": frame["event_time"].min().isoformat(),
        "end": frame["event_time"].max().isoformat(),
    }


def _dataset_hash(path: Path | None, frame: pd.DataFrame) -> str:
    if path is not None and path.exists():
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1_048_576), b""):
                digest.update(chunk)
        return digest.hexdigest()
    payload = pd.util.hash_pandas_object(frame, index=False).to_numpy()
    return hashlib.sha256(payload.tobytes()).hexdigest()


def _importance(booster: xgb.Booster, limit: int = 10) -> list[dict[str, Any]]:
    gains = booster.get_score(importance_type="gain")
    ranked = sorted(gains.items(), key=lambda item: item[1], reverse=True)[:limit]
    return [{"feature": name, "gain": round(float(value), 4)} for name, value in ranked]


def train_model(
    frame: pd.DataFrame,
    config: TrainingConfig | None = None,
    dataset_path: Path | None = None,
) -> TrainedModel:
    config = config or TrainingConfig()
    splits = temporal_split(frame)
    train, validation, test = (
        splits["train"],
        splits["validation"],
        splits["test"],
    )

    builder = FeatureBuilder.fit(train)
    x_train = builder.transform(train)
    x_validation = builder.transform(validation)
    x_test = builder.transform(test)
    y_train = train[TARGET_COLUMN].to_numpy(dtype=np.int64)
    y_validation = validation[TARGET_COLUMN].to_numpy(dtype=np.int64)
    y_test = test[TARGET_COLUMN].to_numpy(dtype=np.int64)

    positives = int(y_train.sum())
    negatives = int(len(y_train) - positives)
    scale_pos_weight = negatives / positives

    params = {
        "objective": "binary:logistic",
        "eval_metric": "aucpr",
        "tree_method": "hist",
        "max_depth": config.max_depth,
        "eta": config.learning_rate,
        "subsample": config.subsample,
        "colsample_bytree": config.colsample_bytree,
        "min_child_weight": config.min_child_weight,
        "scale_pos_weight": scale_pos_weight,
        "seed": config.seed,
        "nthread": config.nthread,
    }
    feature_names = list(builder.feature_names)
    dtrain = xgb.DMatrix(x_train, label=y_train, feature_names=feature_names)
    dvalidation = xgb.DMatrix(
        x_validation, label=y_validation, feature_names=feature_names
    )
    dtest = xgb.DMatrix(x_test, label=y_test, feature_names=feature_names)

    booster = xgb.train(
        params,
        dtrain,
        num_boost_round=config.num_boost_round,
        evals=[(dvalidation, "validation")],
        verbose_eval=False,
    )
    validation_scores = np.asarray(
        booster.predict(dvalidation), dtype=np.float64
    ).ravel()
    test_scores = np.asarray(booster.predict(dtest), dtype=np.float64).ravel()

    tuning = tune_threshold(
        y_validation,
        validation_scores,
        validation["amount"].to_numpy(dtype=np.float64),
        review_cost=config.review_cost,
        amount_cap=config.amount_cap,
    )
    selected_threshold = tuning.cost_threshold

    validation_metrics = classification_metrics(
        y_validation,
        validation_scores,
        selected_threshold,
        validation["amount"].to_numpy(dtype=np.float64),
        review_cost=config.review_cost,
        amount_cap=config.amount_cap,
    )
    test_metrics = classification_metrics(
        y_test,
        test_scores,
        selected_threshold,
        test["amount"].to_numpy(dtype=np.float64),
        review_cost=config.review_cost,
        amount_cap=config.amount_cap,
    )
    test_default = classification_metrics(
        y_test,
        test_scores,
        0.5,
        test["amount"].to_numpy(dtype=np.float64),
        review_cost=config.review_cost,
        amount_cap=config.amount_cap,
    )

    cost_saved = test_default["expected_cost_usd"] - test_metrics["expected_cost_usd"]
    cost_saved_pct = (
        cost_saved / test_default["expected_cost_usd"]
        if test_default["expected_cost_usd"]
        else 0.0
    )

    metadata: dict[str, Any] = {
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
        "package_version": __version__,
        "model_version": "pending",
        "model_file": MODEL_FILENAME,
        "model_file_sha256": "pending",
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "seed": config.seed,
        "dataset": {
            "name": dataset_path.name if dataset_path else "<in-memory>",
            "sha256": _dataset_hash(dataset_path, frame),
            "rows": int(len(frame)),
            "fraud_count": int(frame[TARGET_COLUMN].sum()),
            "fraud_rate": round(float(frame[TARGET_COLUMN].mean()), 6),
            "start": frame["event_time"].min().isoformat(),
            "end": frame["event_time"].max().isoformat(),
        },
        "split": {
            "strategy": "chronological_70_15_15",
            **{name: _split_summary(part) for name, part in splits.items()},
        },
        "class_balance": {
            "train_negatives": negatives,
            "train_positives": positives,
            "scale_pos_weight": round(scale_pos_weight, 6),
        },
        "features": builder.to_config(),
        "thresholds": {
            "selected": selected_threshold,
            "strategy": "minimum_expected_cost_on_validation",
            "cost_optimal": tuning.cost_threshold,
            "f1_optimal": tuning.f1_threshold,
            "default": 0.5,
        },
        "threshold_tuning": tuning.to_dict(),
        "cost_model": {
            "false_positive_usd": config.review_cost,
            "false_negative": "capped_transaction_amount",
            "amount_cap_usd": config.amount_cap,
            "tuning_split": "validation",
        },
        "metrics": {
            "validation": validation_metrics,
            "test": test_metrics,
            "test_at_default_threshold": test_default,
        },
        "threshold_impact": {
            "test_cost_saved_usd_vs_0.5": round(float(cost_saved), 2),
            "test_cost_saved_pct_vs_0.5": round(float(cost_saved_pct), 6),
            "test_extra_alerts_vs_0.5": test_metrics["alert_count"]
            - test_default["alert_count"],
        },
        "feature_importance_gain": _importance(booster),
        "training": {
            "params": params,
            "num_boost_round": config.num_boost_round,
            "nthread": config.nthread,
            "xgboost_version": xgb.__version__,
            "scikit_learn_version": sklearn.__version__,
            "pandas_version": pd.__version__,
            "numpy_version": np.__version__,
            "python_version": platform.python_version(),
        },
        "probability_calibration": "none; scores are ranking inputs and the decision threshold is tuned separately",
    }
    return TrainedModel(booster=booster, feature_builder=builder, metadata=metadata)


def save_artifact(trained: TrainedModel, model_dir: Path) -> Path:
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / MODEL_FILENAME
    metadata_path = model_dir / METADATA_FILENAME
    temp_model = model_dir / f".{MODEL_FILENAME}.tmp.json"
    temp_metadata = model_dir / f".{METADATA_FILENAME}.tmp"

    trained.booster.save_model(str(temp_model))
    model_bytes = temp_model.read_bytes()
    model_hash = hashlib.sha256(model_bytes).hexdigest()
    trained.metadata["model_version"] = f"sentinel-xgb-{model_hash[:12]}"
    trained.metadata["model_file_sha256"] = model_hash
    temp_metadata.write_text(
        json.dumps(trained.metadata, indent=2, sort_keys=True) + "\n"
    )

    os.replace(temp_model, model_path)
    os.replace(temp_metadata, metadata_path)
    return model_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train the SENTINEL fraud model")
    parser.add_argument("--data", type=Path, default=Path("data/transactions.csv"))
    parser.add_argument("--model-dir", type=Path, default=Path("models"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rounds", type=int, default=350)
    parser.add_argument("--max-depth", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=0.05)
    parser.add_argument("--review-cost", type=float, default=15.0)
    parser.add_argument("--amount-cap", type=float, default=5_000.0)
    args = parser.parse_args(argv)

    frame = load_dataset(args.data)
    config = TrainingConfig(
        seed=args.seed,
        num_boost_round=args.rounds,
        max_depth=args.max_depth,
        learning_rate=args.learning_rate,
        review_cost=args.review_cost,
        amount_cap=args.amount_cap,
    )
    trained = train_model(frame, config=config, dataset_path=args.data)
    model_path = save_artifact(trained, args.model_dir)

    metadata = trained.metadata
    metrics = metadata["metrics"]["test"]
    default = metadata["metrics"]["test_at_default_threshold"]
    print(f"Dataset    : {metadata['dataset']['rows']} rows, "
          f"{metadata['dataset']['fraud_count']} fraud "
          f"({metadata['dataset']['fraud_rate']:.2%})")
    print(f"Split      : train={metadata['split']['train']['rows']} "
          f"val={metadata['split']['validation']['rows']} "
          f"test={metadata['split']['test']['rows']}")
    print(f"Threshold  : cost={metadata['thresholds']['selected']:.6f} "
          f"f1={metadata['thresholds']['f1_optimal']:.6f} "
          f"default=0.5")
    print(f"Test @cost : ROC-AUC={metrics['roc_auc']:.4f} "
          f"PR-AUC={metrics['pr_auc']:.4f} "
          f"precision={metrics['precision']:.4f} recall={metrics['recall']:.4f} "
          f"F1={metrics['f1']:.4f}")
    print(f"Test @0.5  : precision={default['precision']:.4f} "
          f"recall={default['recall']:.4f} "
          f"alerts={default['alert_count']} cost=${default['expected_cost_usd']:,.2f}")
    print(f"Cost saved : ${metadata['threshold_impact']['test_cost_saved_usd_vs_0.5']:,.2f} "
          f"({metadata['threshold_impact']['test_cost_saved_pct_vs_0.5']:.2%}) "
          f"vs default threshold")
    print(f"Model      : {model_path} ({metadata['model_version']})")
    print(f"Metadata   : {args.model_dir / METADATA_FILENAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
