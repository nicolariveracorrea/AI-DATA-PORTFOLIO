from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from helios.calendar import (
    add_calendar_features,
    easter_sunday,
    future_calendar,
    holiday_name_for_date,
    holidays_for_year,
    temperature_climatology,
    temperature_for_timestamp,
)


def test_easter_known_dates() -> None:
    assert easter_sunday(2024) == date(2024, 3, 31)
    assert easter_sunday(2025) == date(2025, 4, 20)
    assert easter_sunday(2026) == date(2026, 4, 5)


def test_holidays_include_fixed_and_easter() -> None:
    holidays = holidays_for_year(2025)
    assert holidays[date(2025, 12, 25)] == "Navidad"
    assert holidays[date(2025, 1, 1)] == "Año Nuevo"
    assert holidays[date(2025, 4, 18)] == "Viernes Santo"
    assert holiday_name_for_date(date(2025, 7, 4)) is None


def test_calendar_features_ranges_and_flags() -> None:
    frame = pd.DataFrame(
        {"timestamp": pd.date_range("2024-01-01", periods=24 * 10, freq="h")}
    )
    result = add_calendar_features(frame)
    assert result["is_holiday"].dtype == "int8"
    assert result.loc[result["timestamp"].dt.date == date(2024, 1, 1), "is_holiday"].all()
    assert (result["hour"].between(0, 23)).all()
    assert (result["day_of_week"].between(0, 6)).all()
    assert (result["month"].between(1, 12)).all()
    sunday = result[result["day_of_week"] == 6]
    assert (sunday["is_weekend"] == 1).all()
    # Identidad trigonométrica de las features cíclicas
    total = (
        result["hour_sin"] ** 2
        + result["hour_cos"] ** 2
        + result["dow_sin"] ** 2
        + result["dow_cos"] ** 2
        + result["doy_sin"] ** 2
        + result["doy_cos"] ** 2
    )
    assert total.round(10).eq(3).all()


def test_future_calendar_starts_at_given_hour() -> None:
    result = future_calendar("2026-07-01 00:00", 48)
    assert len(result) == 48
    assert result["timestamp"].iloc[0] == pd.Timestamp("2026-07-01 00:00")
    assert result["timestamp"].iloc[-1] == pd.Timestamp("2026-07-02 23:00")
    assert "is_holiday" in result.columns


def test_calendar_rejects_timezone_aware() -> None:
    frame = pd.DataFrame(
        {"timestamp": pd.date_range("2024-01-01", periods=3, freq="h", tz="UTC")}
    )
    with pytest.raises(ValueError, match="naive"):
        add_calendar_features(frame)


def test_temperature_climatology_shape_and_lookup() -> None:
    timestamps = pd.date_range("2024-01-01", periods=24 * 40, freq="h")
    frame = pd.DataFrame(
        {
            "timestamp": timestamps,
            "temperature_c": 10.0 + 5.0 * (timestamps.hour.to_numpy() / 24.0),
        }
    )
    climatology = temperature_climatology(frame)
    assert sorted(climatology, key=int) == [str(month) for month in range(1, 13)]
    assert all(len(values) == 24 for values in climatology.values())
    noon = temperature_for_timestamp(climatology, "2024-01-15 12:00")
    midnight = temperature_for_timestamp(climatology, "2024-01-15 00:00")
    assert noon > midnight
