"""Deterministic feature engineering shared by training and serving.

Only columns derived from the authorization request are used. The target,
identifiers and event timestamp are never model inputs. The vocabulary is fit
on the training split only; unseen categories become all-zero one-hot blocks.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from .schema import CATEGORICAL_FEATURES, NUMERIC_FEATURES

_BASE_NUMERIC = (
    "amount",
    "hour",
    "day_of_week",
    "velocity_24h",
    "device_risk",
    "is_cross_border",
)


class FeatureBuilder:
    """Build a fixed-width float32 matrix from raw transaction records."""

    def __init__(
        self,
        categories: Mapping[str, Sequence[str]],
        feature_names: Sequence[str],
    ) -> None:
        missing = [column for column in CATEGORICAL_FEATURES if column not in categories]
        if missing:
            raise ValueError(f"missing categorical vocabularies: {missing}")
        self._categories = {
            column: tuple(str(value) for value in categories[column])
            for column in CATEGORICAL_FEATURES
        }
        self._feature_names = tuple(str(name) for name in feature_names)
        expected = self._expected_feature_names()
        if self._feature_names != expected:
            raise ValueError(
                "feature_names do not match the configured vocabularies; "
                "refusing to construct an inconsistent matrix"
            )

    @classmethod
    def fit(cls, frame: pd.DataFrame) -> FeatureBuilder:
        missing = [
            column
            for column in (*_BASE_NUMERIC, *CATEGORICAL_FEATURES)
            if column not in frame.columns
        ]
        if missing:
            raise ValueError(f"training data is missing feature columns: {missing}")

        categories: dict[str, tuple[str, ...]] = {}
        for column in CATEGORICAL_FEATURES:
            values = frame[column].dropna().astype(str).unique().tolist()
            categories[column] = tuple(sorted(values))

        names: list[str] = list(NUMERIC_FEATURES)
        for column in CATEGORICAL_FEATURES:
            names.extend(f"{column}__{value}" for value in categories[column])
        return cls(categories=categories, feature_names=names)

    def _expected_feature_names(self) -> tuple[str, ...]:
        names: list[str] = list(NUMERIC_FEATURES)
        for column in CATEGORICAL_FEATURES:
            names.extend(f"{column}__{value}" for value in self._categories[column])
        return tuple(names)

    @property
    def feature_names(self) -> tuple[str, ...]:
        return self._feature_names

    @property
    def categories(self) -> dict[str, list[str]]:
        return {column: list(values) for column, values in self._categories.items()}

    def transform(
        self,
        records: pd.DataFrame | Sequence[Mapping[str, Any]],
    ) -> pd.DataFrame:
        frame = records if isinstance(records, pd.DataFrame) else pd.DataFrame(records)
        required = (*_BASE_NUMERIC, *CATEGORICAL_FEATURES)
        missing = [column for column in required if column not in frame.columns]
        if missing:
            raise ValueError(f"records are missing feature columns: {missing}")

        amount = pd.to_numeric(frame["amount"], errors="raise").to_numpy(
            dtype=np.float64
        )
        hour = pd.to_numeric(frame["hour"], errors="raise").to_numpy(dtype=np.float64)
        day_of_week = pd.to_numeric(frame["day_of_week"], errors="raise").to_numpy(
            dtype=np.float64
        )
        velocity = pd.to_numeric(
            frame["velocity_24h"], errors="raise"
        ).to_numpy(dtype=np.float64)
        device_risk = pd.to_numeric(
            frame["device_risk"], errors="raise"
        ).to_numpy(dtype=np.float64)
        is_cross_border = (
            frame["is_cross_border"].astype(bool).to_numpy(dtype=np.float64)
        )

        if np.any(~np.isfinite(amount)) or np.any(amount <= 0):
            raise ValueError("amount must be finite and positive")
        if np.any((hour < 0) | (hour > 23)):
            raise ValueError("hour must be between 0 and 23")
        if np.any((day_of_week < 0) | (day_of_week > 6)):
            raise ValueError("day_of_week must be between 0 and 6")
        if np.any(velocity < 0):
            raise ValueError("velocity_24h must be non-negative")
        if np.any((device_risk < 0) | (device_risk > 1)):
            raise ValueError("device_risk must be between 0 and 1")

        columns: list[np.ndarray] = [
            amount,
            hour,
            day_of_week,
            velocity,
            device_risk,
            is_cross_border,
            np.log1p(amount),
            amount / (velocity + 1.0),
            (hour < 6).astype(np.float64),
        ]
        for categorical in CATEGORICAL_FEATURES:
            raw_values = frame[categorical].astype(str).to_numpy()
            for category in self._categories[categorical]:
                columns.append((raw_values == category).astype(np.float64))

        matrix = np.column_stack(columns).astype(np.float32, copy=False)
        return pd.DataFrame(matrix, columns=list(self._feature_names))

    def to_config(self) -> dict[str, Any]:
        return {
            "numeric_features": list(NUMERIC_FEATURES),
            "categorical_features": list(CATEGORICAL_FEATURES),
            "categories": self.categories,
            "feature_names": list(self._feature_names),
        }

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> FeatureBuilder:
        if not isinstance(config, Mapping):
            raise ValueError("feature config must be an object")
        categories = config.get("categories")
        feature_names = config.get("feature_names")
        if not isinstance(categories, Mapping) or not isinstance(feature_names, Sequence):
            raise ValueError("feature config is missing categories or feature_names")
        if list(config.get("numeric_features", [])) != list(NUMERIC_FEATURES):
            raise ValueError("feature config numeric_features do not match code")
        if list(config.get("categorical_features", [])) != list(CATEGORICAL_FEATURES):
            raise ValueError("feature config categorical_features do not match code")
        return cls(categories=categories, feature_names=feature_names)
