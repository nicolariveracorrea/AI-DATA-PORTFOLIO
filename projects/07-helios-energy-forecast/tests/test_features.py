from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from helios.features import (
    MODEL_FEATURES,
    add_lag_features,
    build_feature_frame,
    prepare_region_series,
)
from tests.conftest import make_series_frame


def test_lag_values_are_strictly_past() -> None:
    frame = make_series_frame(260)
    result = add_lag_features(frame)
    assert result.loc[24, "lag_24h"] == frame.loc[0, "consumption_kwh"]
    assert result.loc[25, "lag_24h"] == frame.loc[1, "consumption_kwh"]
    assert pd.isna(result.loc[23, "lag_24h"])
    # Rolling de 24 en t=24 promedia t-24..t-1, sin incluir t.
    expected = frame.loc[0:23, "consumption_kwh"].mean()
    assert result.loc[24, "rolling_mean_24h"] == pytest.approx(expected)


def test_lags_are_grouped_by_region_and_meter() -> None:
    base = make_series_frame(100, region="norte", meter="residencial", value_start=10)
    other = make_series_frame(100, region="centro", meter="comercial", value_start=900)
    frame = pd.concat([base, other], ignore_index=True)
    result = add_lag_features(frame)
    norte = result[(result["region"] == "norte")].reset_index(drop=True)
    centro = result[(result["region"] == "centro")].reset_index(drop=True)
    assert norte.loc[24, "lag_24h"] == 10.0
    assert centro.loc[24, "lag_24h"] == 900.0
    assert norte.loc[24, "lag_24h"] != centro.loc[24, "lag_24h"]


def test_duplicate_timestamps_are_rejected() -> None:
    frame = make_series_frame(50)
    duplicated = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="duplicados"):
        add_lag_features(duplicated)


def test_build_feature_frame_drops_warmup_nan() -> None:
    frame = make_series_frame(400)
    featured = build_feature_frame(frame)
    assert len(featured) == 400 - 168
    assert set(MODEL_FEATURES).issubset(featured.columns)
    assert not featured[MODEL_FEATURES].isna().any().any()
    assert not featured["consumption_kwh"].isna().any()
    for column in ("hour_sin", "dow_cos", "doy_sin", "is_holiday"):
        assert column in featured.columns


def test_prepare_region_series_aggregates_meters() -> None:
    frame = pd.DataFrame(
        {
            "timestamp": list(pd.date_range("2024-01-01", periods=4, freq="h")) * 2,
            "region": ["centro"] * 8,
            "meter": ["residencial"] * 4 + ["comercial"] * 4,
            "consumption_kwh": [10.0, 20.0, 30.0, 40.0, 1.0, 2.0, 3.0, 4.0],
            "temperature_c": [10.0, 12.0, 14.0, 16.0, 20.0, 22.0, 24.0, 26.0],
            "is_holiday": [0, 0, 1, 0, 0, 1, 0, 0],
        }
    )
    result = prepare_region_series(frame, "centro")
    assert result["consumption_kwh"].tolist() == [11.0, 22.0, 33.0, 44.0]
    assert result["temperature_c"].tolist() == [15.0, 17.0, 19.0, 21.0]
    assert result["is_holiday"].tolist() == [0, 1, 1, 0]
    assert (result["meter"] == "total").all()


def test_prepare_region_series_unknown_region() -> None:
    frame = make_series_frame(10)
    with pytest.raises(ValueError, match="No hay datos"):
        prepare_region_series(frame, "atlantida")


def test_build_feature_frame_does_not_mutate() -> None:
    frame = make_series_frame(300)
    original = frame.copy(deep=True)
    build_feature_frame(frame)
    pd.testing.assert_frame_equal(frame, original)
