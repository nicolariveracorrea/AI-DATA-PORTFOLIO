from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from helios.calendar import temperature_climatology
from helios.features import MODEL_FEATURES, TARGET_COLUMN, build_feature_frame, prepare_region_series
from helios.forecast import ModelUnavailableError, RegionForecaster
from helios.scaling import StandardScaler


class FakeModel:
    def __init__(self, horizon: int = 24, value: float = 0.5) -> None:
        self.horizon = horizon
        self.value = value
        self.calls: list[tuple[int, ...]] = []

    def predict(self, X: np.ndarray, verbose: int = 0) -> np.ndarray:
        self.calls.append(tuple(X.shape))
        return np.full((X.shape[0], self.horizon), self.value, dtype=float)


def _write_artifact(settings, history: pd.DataFrame) -> tuple[Path, FakeModel]:
    featured = build_feature_frame(history, dropna=True)
    feature_scaler = StandardScaler.fit(featured, MODEL_FEATURES)
    target_scaler = StandardScaler.fit(featured, [TARGET_COLUMN])
    artifact_dir = settings.model_dir / "regions" / "norte"
    artifact_dir.mkdir(parents=True)
    feature_scaler.save(artifact_dir / "feature_scaler.json")
    target_scaler.save(artifact_dir / "target_scaler.json")
    history_tail = history.tail(300).copy()
    history_tail.to_csv(artifact_dir / "history_tail.csv", index=False)
    metadata = {
        "schema_version": 1,
        "region": "norte",
        "model_version": "fake-1",
        "feature_columns": list(MODEL_FEATURES),
        "target_column": TARGET_COLUMN,
        "lookback": 24,
        "horizon": 24,
        "max_forecast_hours": 168,
        "feature_scaler_file": "feature_scaler.json",
        "target_scaler_file": "target_scaler.json",
        "history_file": "history_tail.csv",
        "model_file": "model.keras",
        "last_timestamp": history_tail["timestamp"].max().isoformat(),
        "temperature_climatology": temperature_climatology(history_tail),
    }
    (artifact_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False), encoding="utf-8"
    )
    return artifact_dir, FakeModel()


def test_recursive_forecast_without_tensorflow(settings, sample_df: pd.DataFrame) -> None:
    history = prepare_region_series(sample_df, "norte")
    artifact_dir, fake_model = _write_artifact(settings, history)
    forecaster = RegionForecaster.load(artifact_dir, model_loader=lambda path: fake_model)
    points = forecaster.predict(48)
    assert len(points) == 48
    assert len(fake_model.calls) == 2
    timestamps = pd.to_datetime([point["timestamp"] for point in points])
    assert timestamps.is_monotonic_increasing
    assert timestamps[0] == forecaster.as_of + pd.Timedelta(hours=1)
    values = np.array([point["consumption_kwh"] for point in points])
    assert (values >= 0).all()
    assert np.allclose(values, values[0], rtol=1e-6)


def test_recursive_forecast_rejects_out_of_range(settings, sample_df: pd.DataFrame) -> None:
    history = prepare_region_series(sample_df, "norte")
    artifact_dir, fake_model = _write_artifact(settings, history)
    forecaster = RegionForecaster.load(artifact_dir, model_loader=lambda path: fake_model)
    with pytest.raises(ValueError, match="entre 1 y 168"):
        forecaster.predict(169)
    with pytest.raises(ValueError, match="entero"):
        forecaster.predict(24.5)  # type: ignore[arg-type]


def test_feature_contract_mismatch_is_clear(settings, sample_df: pd.DataFrame) -> None:
    history = prepare_region_series(sample_df, "norte")
    artifact_dir, fake_model = _write_artifact(settings, history)
    metadata_path = artifact_dir / "metadata.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["feature_columns"] = metadata["feature_columns"][:-1]
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(ModelUnavailableError, match="contrato"):
        RegionForecaster.load(artifact_dir, model_loader=lambda path: fake_model)
