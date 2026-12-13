from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import pytest

from helios.config import Settings
from helios.generator import generate_dataset
from helios.registry import ModelRegistry
from helios.training import train_all

pytestmark = pytest.mark.tensorflow


def test_training_smoke_and_artifact_loading(tmp_path: Path) -> None:
    pytest.importorskip("tensorflow")
    settings = Settings(
        data_dir=tmp_path / "data",
        model_dir=tmp_path / "models",
        powerbi_dir=tmp_path / "powerbi",
        seed=11,
        start="2024-01-01 00:00",
        end="2024-04-30 23:00",
        regions=("norte",),
        meters=("residencial", "comercial"),
        lookback=12,
        horizon=6,
        epochs=1,
        batch_size=32,
        history_tail_hours=240,
    )
    df = generate_dataset(settings)
    payload = train_all(df, settings, regions=["norte"], epochs=1, verbose=0)

    artifact_dir = settings.model_dir / "regions" / "norte"
    assert (artifact_dir / "model.keras").exists()
    assert (artifact_dir / "feature_scaler.json").exists()
    assert (artifact_dir / "target_scaler.json").exists()
    assert (artifact_dir / "history_tail.csv").exists()
    assert settings.registry_path.exists()
    assert settings.metrics_path.exists()

    metadata = json.loads((artifact_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["region"] == "norte"
    assert metadata["lookback"] == 12
    assert metadata["horizon"] == 6
    assert metadata["metrics"]["n_obs"] > 0
    for metric in ("mae", "rmse", "mape"):
        assert math.isfinite(metadata["metrics"][metric])
        assert math.isfinite(metadata["baseline"][metric])
    assert metadata["baseline"]["name"] == "seasonal_naive_24h"
    assert payload["registry"]["regions"]["norte"]["metrics"]["mae"] >= 0

    registry = ModelRegistry(settings.model_dir)
    assert registry.regions == ["norte"]
    result = registry.forecast("norte", 24)
    assert len(result.points) == 24
    timestamps = pd.to_datetime([point["timestamp"] for point in result.points])
    assert timestamps.is_monotonic_increasing
    assert all(point["consumption_kwh"] >= 0 for point in result.points)
    assert registry.status()["status"] in {"ok", "degraded"}
