from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from helios.config import Settings
from helios.generator import (
    generate_dataset,
    load_dataset,
    save_dataset,
)


def test_generator_contract_and_reproducibility(settings: Settings) -> None:
    first = generate_dataset(settings, start="2024-01-01", end="2024-01-31 23:00")
    second = generate_dataset(settings, start="2024-01-01", end="2024-01-31 23:00")
    assert first.equals(second)
    assert len(first) == 31 * 24 * 4
    assert set(first["region"]) == {"norte", "centro"}
    assert set(first["meter"]) == {"residencial", "comercial"}
    assert first["consumption_kwh"].gt(0).all()
    assert first["temperature_c"].notna().all()
    assert first["is_holiday"].isin([0, 1]).all()
    assert not first.duplicated(["timestamp", "region", "meter"]).any()


def test_generator_seed_changes_values(settings: Settings) -> None:
    first = generate_dataset(settings, start="2024-01-01", end="2024-01-10 23:00")
    second = generate_dataset(
        settings, start="2024-01-01", end="2024-01-10 23:00", seed=settings.seed + 1
    )
    assert not np.allclose(first["consumption_kwh"], second["consumption_kwh"])


def test_generator_default_range_is_more_than_two_years(settings: Settings) -> None:
    frame = generate_dataset(
        settings,
        regions=["norte"],
        meters=["residencial"],
        start="2024-01-01",
        end="2026-06-30 23:00",
    )
    hours = len(frame)
    assert hours >= 2 * 365 * 24
    assert frame["timestamp"].min() == pd.Timestamp("2024-01-01")
    assert frame["timestamp"].max() == pd.Timestamp("2026-06-30 23:00")


def test_generator_has_daily_and_annual_pattern(settings: Settings) -> None:
    frame = generate_dataset(
        settings,
        regions=["centro"],
        meters=["residencial"],
        start="2024-01-01",
        end="2024-12-31 23:00",
    )
    by_hour = frame.groupby(frame["timestamp"].dt.hour)["consumption_kwh"].mean()
    assert by_hour.loc[20] > by_hour.loc[3]
    by_month = frame.groupby(frame["timestamp"].dt.month)["consumption_kwh"].mean()
    assert by_month.loc[6] > by_month.loc[1]


def test_commercial_holiday_is_lower(settings: Settings) -> None:
    frame = generate_dataset(
        settings,
        regions=["centro"],
        meters=["comercial"],
        start="2024-12-20",
        end="2024-12-27 23:00",
    )
    frame["hour"] = frame["timestamp"].dt.hour
    noon = frame[frame["hour"] == 12]
    holiday = noon[noon["is_holiday"] == 1]["consumption_kwh"].mean()
    regular = noon[noon["is_holiday"] == 0]["consumption_kwh"].mean()
    assert holiday < regular


def test_save_and_load_roundtrip(settings: Settings, tmp_path: Path) -> None:
    frame = generate_dataset(settings, start="2024-01-01", end="2024-01-07 23:00")
    csv_path = tmp_path / "data" / "raw" / "consumption.csv"
    metadata_path = tmp_path / "data" / "raw" / "metadata.json"
    manifest = save_dataset(
        frame, settings, csv_path=csv_path, metadata_path=metadata_path
    )
    assert csv_path.exists()
    assert manifest["rows"] == len(frame)
    assert len(manifest["csv_sha256"]) == 64
    stored = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert stored["synthetic"] is True
    loaded = load_dataset(csv_path)
    assert len(loaded) == len(frame)
    assert loaded["timestamp"].dtype.kind == "M"
    assert np.allclose(loaded["consumption_kwh"], frame["consumption_kwh"])


def test_load_missing_dataset_has_actionable_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="make data"):
        load_dataset(tmp_path / "no-existe.csv")
