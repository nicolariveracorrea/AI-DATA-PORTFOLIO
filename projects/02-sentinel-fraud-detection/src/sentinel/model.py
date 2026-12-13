"""Artifact loading and low-latency batch scoring."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import xgboost as xgb

from .config import (
    ARTIFACT_SCHEMA_VERSION,
    METADATA_FILENAME,
    MODEL_FILENAME,
)
from .features import FeatureBuilder


class ModelLoadError(RuntimeError):
    """Raised when the model artifact is missing, corrupt or inconsistent."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1_048_576), b""):
            digest.update(chunk)
    return digest.hexdigest()


class SentinelModel:
    """Loaded XGBoost booster plus the exact preprocessing contract."""

    def __init__(
        self,
        booster: xgb.Booster,
        feature_builder: FeatureBuilder,
        metadata: dict[str, Any],
    ) -> None:
        self._booster = booster
        self._feature_builder = feature_builder
        self._metadata = metadata

    @classmethod
    def load(cls, model_dir: Path | str) -> SentinelModel:
        directory = Path(model_dir)
        metadata_path = directory / METADATA_FILENAME
        if not metadata_path.exists():
            raise ModelLoadError(
                f"model metadata not found at {metadata_path}; run 'make train' first"
            )
        try:
            metadata = json.loads(metadata_path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelLoadError(f"cannot read model metadata: {exc}") from exc
        if not isinstance(metadata, dict):
            raise ModelLoadError("model metadata must be a JSON object")
        if metadata.get("artifact_schema_version") != ARTIFACT_SCHEMA_VERSION:
            raise ModelLoadError(
                "unsupported artifact_schema_version: "
                f"{metadata.get('artifact_schema_version')!r}"
            )

        model_name = str(metadata.get("model_file", MODEL_FILENAME))
        if Path(model_name).name != model_name:
            raise ModelLoadError("model_file must be a plain filename")
        model_path = directory / model_name
        if not model_path.exists():
            raise ModelLoadError(f"model file not found at {model_path}")

        expected_hash = metadata.get("model_file_sha256")
        if expected_hash and _sha256(model_path) != expected_hash:
            raise ModelLoadError(
                "model file checksum does not match metadata; artifact is inconsistent"
            )

        feature_config = metadata.get("features")
        try:
            builder = FeatureBuilder.from_config(feature_config)
        except (TypeError, ValueError) as exc:
            raise ModelLoadError(f"invalid feature config: {exc}") from exc

        booster = xgb.Booster()
        try:
            booster.load_model(str(model_path))
        except (xgb.XGBoostError, OSError, ValueError) as exc:
            raise ModelLoadError(f"cannot load XGBoost model: {exc}") from exc
        if booster.feature_names and tuple(booster.feature_names) != builder.feature_names:
            raise ModelLoadError(
                "model feature names do not match the preprocessing config"
            )

        threshold = metadata.get("thresholds", {}).get("selected")
        if not isinstance(threshold, (int, float)) or not 0.0 <= float(threshold) <= 1.0:
            raise ModelLoadError("metadata does not contain a valid selected threshold")

        return cls(booster=booster, feature_builder=builder, metadata=metadata)

    @property
    def model_version(self) -> str:
        return str(self._metadata.get("model_version", "unknown"))

    @property
    def threshold(self) -> float:
        return float(self._metadata["thresholds"]["selected"])

    @property
    def metadata(self) -> dict[str, Any]:
        return copy.deepcopy(self._metadata)

    @property
    def feature_names(self) -> tuple[str, ...]:
        return self._feature_builder.feature_names

    def predict_proba(
        self, records: Sequence[Mapping[str, Any]]
    ) -> list[float]:
        if not records:
            return []
        matrix = self._feature_builder.transform(records)
        dmatrix = xgb.DMatrix(
            matrix, feature_names=list(self._feature_builder.feature_names)
        )
        scores = np.asarray(self._booster.predict(dmatrix), dtype=np.float64).ravel()
        if len(scores) != len(records):
            raise RuntimeError("model returned an unexpected number of scores")
        if not np.all(np.isfinite(scores)):
            raise RuntimeError("model returned non-finite scores")
        return [float(value) for value in np.clip(scores, 0.0, 1.0)]

    def info(self) -> dict[str, Any]:
        metadata = self._metadata
        return {
            "model_version": self.model_version,
            "trained_at": metadata.get("trained_at"),
            "threshold": self.threshold,
            "feature_count": len(self._feature_builder.feature_names),
            "features": metadata.get("features"),
            "metrics": metadata.get("metrics"),
            "dataset": metadata.get("dataset"),
            "cost_model": metadata.get("cost_model"),
            "threshold_tuning": metadata.get("threshold_tuning"),
            "feature_importance_gain": metadata.get("feature_importance_gain"),
            "training": metadata.get("training"),
            "probability_calibration": metadata.get("probability_calibration"),
        }
