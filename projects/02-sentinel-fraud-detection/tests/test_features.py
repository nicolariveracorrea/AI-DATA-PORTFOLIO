from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from sentinel.features import FeatureBuilder
from sentinel.schema import NUMERIC_FEATURES


def test_fit_transform_shape_and_no_label_leakage(toy_frame: pd.DataFrame) -> None:
    builder = FeatureBuilder.fit(toy_frame)
    matrix = builder.transform(toy_frame)

    assert matrix.shape == (len(toy_frame), len(builder.feature_names))
    assert matrix.dtypes.eq(np.float32).all()
    assert not matrix.isna().any().any()
    assert set(NUMERIC_FEATURES).issubset(builder.feature_names)
    forbidden = {"is_fraud", "transaction_id", "customer_id", "event_time"}
    assert forbidden.isdisjoint(builder.feature_names)
    assert len(builder.feature_names) == 34


def test_derived_features_are_correct(toy_frame: pd.DataFrame) -> None:
    builder = FeatureBuilder.fit(toy_frame)
    matrix = builder.transform(toy_frame.head(3))
    for position, (_, row) in enumerate(toy_frame.head(3).iterrows()):
        expected_log = np.log1p(row["amount"])
        expected_per_velocity = row["amount"] / (row["velocity_24h"] + 1)
        assert matrix.iloc[position]["log_amount"] == pytest.approx(expected_log)
        assert matrix.iloc[position]["amount_per_velocity"] == pytest.approx(
            expected_per_velocity
        )
        assert matrix.iloc[position]["is_night"] == (1.0 if row["hour"] < 6 else 0.0)


def test_unseen_category_is_all_zero_without_crashing(toy_frame: pd.DataFrame) -> None:
    builder = FeatureBuilder.fit(toy_frame)
    record = toy_frame.iloc[[0]].copy()
    record["channel"] = "brand_new_channel"
    matrix = builder.transform(record)
    channel_columns = [name for name in builder.feature_names if name.startswith("channel__")]
    assert matrix[channel_columns].to_numpy().sum() == 0.0


def test_missing_or_invalid_columns_raise(toy_frame: pd.DataFrame) -> None:
    builder = FeatureBuilder.fit(toy_frame)
    with pytest.raises(ValueError, match="missing feature columns"):
        builder.transform(toy_frame.drop(columns=["device_risk"]))
    invalid = toy_frame.iloc[[0]].copy()
    invalid["amount"] = 0.0
    with pytest.raises(ValueError, match="amount"):
        builder.transform(invalid)
    invalid = toy_frame.iloc[[0]].copy()
    invalid["hour"] = 30
    with pytest.raises(ValueError, match="hour"):
        builder.transform(invalid)


def test_config_roundtrip_is_exact(toy_frame: pd.DataFrame) -> None:
    builder = FeatureBuilder.fit(toy_frame)
    restored = FeatureBuilder.from_config(builder.to_config())
    pd.testing.assert_frame_equal(
        builder.transform(toy_frame.head(20)), restored.transform(toy_frame.head(20))
    )
    assert restored.feature_names == builder.feature_names
    assert restored.categories == builder.categories


def test_config_rejects_tampered_feature_names(toy_frame: pd.DataFrame) -> None:
    config = FeatureBuilder.fit(toy_frame).to_config()
    config["feature_names"] = list(reversed(config["feature_names"]))
    with pytest.raises(ValueError, match="feature_names"):
        FeatureBuilder.from_config(config)


def test_transform_accepts_records_list(toy_frame: pd.DataFrame) -> None:
    builder = FeatureBuilder.fit(toy_frame)
    raw = toy_frame.head(2).to_dict(orient="records")
    matrix = builder.transform(raw)
    assert matrix.shape == (2, len(builder.feature_names))
