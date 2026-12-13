"""Fixtures compartidos: datos sintéticos pequeños y settings temporales."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from helios.config import Settings
from helios.generator import generate_dataset


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        model_dir=tmp_path / "models",
        powerbi_dir=tmp_path / "powerbi",
        seed=7,
        start="2024-01-01 00:00",
        end="2024-03-31 23:00",
        regions=("norte", "centro"),
        meters=("residencial", "comercial"),
        lookback=24,
        horizon=12,
        epochs=1,
        batch_size=32,
        history_tail_hours=240,
    )


@pytest.fixture()
def sample_df(settings: Settings) -> pd.DataFrame:
    return generate_dataset(settings, start="2024-01-01", end="2024-03-31 23:00")


@pytest.fixture()
def long_df(settings: Settings) -> pd.DataFrame:
    return generate_dataset(settings, start="2024-01-01", end="2024-05-31 23:00")


def make_series_frame(
    periods: int = 300,
    *,
    start: str = "2024-01-01",
    value_start: float = 100.0,
    region: str = "norte",
    meter: str = "total",
) -> pd.DataFrame:
    timestamps = pd.date_range(start=start, periods=periods, freq="h")
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "region": region,
            "meter": meter,
            "consumption_kwh": value_start + np.arange(periods, dtype=float),
            "temperature_c": 15.0 + 3.0 * np.sin(np.arange(periods) / 24.0),
            "is_holiday": 0,
        }
    )
