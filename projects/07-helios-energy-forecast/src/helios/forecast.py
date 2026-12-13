"""Inferencia recursiva por bloques de 24 h para horizontes 24–168 h."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from .calendar import future_calendar, temperature_for_timestamp
from .features import (
    MODEL_FEATURES,
    TARGET_COLUMN,
    build_feature_frame,
)
from .scaling import StandardScaler
from .windows import last_window

ModelLoader = Callable[[Path], Any]


class ModelUnavailableError(RuntimeError):
    """El artefacto existe pero no se puede cargar/ejecutar."""


def _load_keras_model(path: Path) -> Any:
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
    try:
        import tensorflow as tf
    except Exception as exc:  # pragma: no cover - entorno sin TF
        raise ModelUnavailableError(
            "TensorFlow no está instalado; el modelo no se puede cargar. "
            "Instala requirements.txt o ejecuta la API en Docker."
        ) from exc
    try:
        return tf.keras.models.load_model(path, compile=False)
    except Exception as exc:  # pragma: no cover - artefacto corrupto
        raise ModelUnavailableError(f"No se pudo cargar {path}: {exc}") from exc


class RegionForecaster:
    """Carga un artefacto regional y produce pronósticos recursivos."""

    def __init__(
        self,
        model: Any,
        feature_scaler: StandardScaler,
        target_scaler: StandardScaler,
        metadata: dict[str, Any],
        history: pd.DataFrame,
        *,
        max_history_hours: int | None = None,
    ) -> None:
        self.model = model
        self.feature_scaler = feature_scaler
        self.target_scaler = target_scaler
        self.metadata = metadata
        self.history = history.copy().sort_values("timestamp").reset_index(drop=True)
        self.lookback = int(metadata["lookback"])
        self.horizon = int(metadata["horizon"])
        self.max_forecast_hours = int(metadata.get("max_forecast_hours", 168))
        self.max_history_hours = int(
            max_history_hours
            or max(720, self.lookback + self.max_forecast_hours + 48)
        )

        expected = tuple(metadata["feature_columns"])
        if set(expected) != set(MODEL_FEATURES):
            raise ModelUnavailableError(
                "El artefacto fue entrenado con otro contrato de features: "
                f"metadata={sorted(expected)}, código={sorted(MODEL_FEATURES)}"
            )
        if tuple(feature_scaler.columns) != expected:
            raise ModelUnavailableError("El scaler no coincide con feature_columns")

    @classmethod
    def load(
        cls,
        artifact_dir: str | Path,
        *,
        model_loader: ModelLoader | None = None,
    ) -> "RegionForecaster":
        artifact_dir = Path(artifact_dir)
        metadata_path = artifact_dir / "metadata.json"
        if not metadata_path.exists():
            raise ModelUnavailableError(f"No existe metadata del modelo en {artifact_dir}")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

        feature_scaler = StandardScaler.load(artifact_dir / metadata["feature_scaler_file"])
        target_scaler = StandardScaler.load(artifact_dir / metadata["target_scaler_file"])
        history_path = artifact_dir / metadata["history_file"]
        if not history_path.exists():
            raise ModelUnavailableError(f"No existe historia reciente en {history_path}")
        history = pd.read_csv(history_path, parse_dates=["timestamp"])
        required = {"timestamp", "region", "meter", TARGET_COLUMN, "temperature_c", "is_holiday"}
        missing = required - set(history.columns)
        if missing:
            raise ModelUnavailableError(f"history_tail.csv incompleto: {sorted(missing)}")

        model_path = artifact_dir / metadata.get("model_file", "model.keras")
        loader = model_loader or _load_keras_model
        model = loader(model_path)
        return cls(model, feature_scaler, target_scaler, metadata, history)

    @property
    def as_of(self) -> pd.Timestamp:
        return pd.Timestamp(self.history["timestamp"].max())

    def predict(self, hours: int) -> list[dict[str, object]]:
        if not isinstance(hours, (int, np.integer)):
            raise ValueError("hours debe ser un entero")
        hours = int(hours)
        if hours < 1 or hours > self.max_forecast_hours:
            raise ValueError(
                f"hours debe estar entre 1 y {self.max_forecast_hours}; recibido {hours}"
            )

        history = self.history.copy().sort_values("timestamp").reset_index(drop=True)
        last_timestamp = pd.Timestamp(history["timestamp"].max())
        climatology = self.metadata.get("temperature_climatology") or {}
        generated: list[dict[str, object]] = []
        remaining = hours

        while remaining > 0:
            block = min(self.horizon, remaining)
            featured = build_feature_frame(history, dropna=True)
            if len(featured) < self.lookback:
                raise ModelUnavailableError(
                    "La historia reciente no alcanza para construir la ventana de "
                    f"{self.lookback} horas del modelo"
                )
            if pd.Timestamp(featured["timestamp"].iloc[-1]) != last_timestamp:
                raise ModelUnavailableError(
                    "No se pudieron calcular features para la última hora disponible"
                )

            input_window = last_window(
                self.feature_scaler.transform(featured), self.lookback
            )
            predicted_scaled = np.asarray(
                self.model.predict(input_window, verbose=0), dtype=float
            ).reshape(-1)
            if predicted_scaled.size < block:
                raise ModelUnavailableError(
                    f"El modelo devolvió {predicted_scaled.size} pasos y se necesitan {block}"
                )
            predicted = np.maximum(
                self.target_scaler.inverse_transform(predicted_scaled[:block]), 0.0
            )

            future_timestamps = pd.date_range(
                start=last_timestamp + pd.Timedelta(hours=1),
                periods=block,
                freq="h",
            )
            future = future_calendar(future_timestamps[0], block)
            future["consumption_kwh"] = predicted
            future["temperature_c"] = [
                temperature_for_timestamp(climatology, timestamp)
                for timestamp in future_timestamps
            ]
            future["region"] = history["region"].iloc[-1]
            future["meter"] = history["meter"].iloc[-1]

            generated.extend(
                {
                    "timestamp": pd.Timestamp(timestamp).isoformat(),
                    "consumption_kwh": round(float(value), 3),
                }
                for timestamp, value in zip(
                    future_timestamps, predicted, strict=True
                )
            )
            history = pd.concat(
                [history, future[history.columns.intersection(future.columns)]],
                ignore_index=True,
            ).tail(self.max_history_hours)
            last_timestamp = future_timestamps[-1]
            remaining -= block

        return generated
