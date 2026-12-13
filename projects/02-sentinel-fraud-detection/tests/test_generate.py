from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sentinel.generate import (
    compute_causal_velocity,
    generate_transactions,
    write_dataset,
)
from sentinel.schema import (
    CHANNELS,
    COUNTRIES,
    DATASET_COLUMNS,
    MERCHANT_CATEGORIES,
)


def test_generator_is_reproducible_and_respects_contract(tmp_path: Path) -> None:
    kwargs = dict(
        rows=1_500,
        seed=7,
        target_fraud_rate=0.04,
        start_date="2025-01-01",
        days=120,
    )
    first = generate_transactions(**kwargs)
    second = generate_transactions(**kwargs)

    first_summary = write_dataset(first, tmp_path / "first", seed=7)
    second_summary = write_dataset(second, tmp_path / "second", seed=7)

    assert (tmp_path / "first" / "transactions.csv").read_bytes() == (
        tmp_path / "second" / "transactions.csv"
    ).read_bytes()
    assert first_summary["sha256_csv"] == second_summary["sha256_csv"]
    assert first_summary["sha256_parquet"] == second_summary["sha256_parquet"]

    assert list(first.columns) == list(DATASET_COLUMNS)
    assert len(first) == 1_500
    assert first["transaction_id"].is_unique
    assert first["event_time"].is_monotonic_increasing
    assert not first.isna().any().any()
    assert set(first["channel"]).issubset(CHANNELS)
    assert set(first["country"]).issubset(COUNTRIES)
    assert set(first["merchant_category"]).issubset(MERCHANT_CATEGORIES)
    assert (first["velocity_24h"] >= 0).all()
    assert first["amount"].between(1.0, 20_000.0).all()
    assert first["device_risk"].between(0.0, 1.0).all()
    assert first["is_fraud"].isin([0, 1]).all()

    fraud_rate = float(first["is_fraud"].mean())
    assert 0.01 <= fraud_rate < 0.12
    assert first["hour"].between(0, 23).all()
    assert first["day_of_week"].between(0, 6).all()
    assert (first["hour"] == first["event_time"].dt.hour).all()
    assert (first["day_of_week"] == first["event_time"].dt.day_of_week).all()

    manifest = json.loads((tmp_path / "first" / "dataset_manifest.json").read_text())
    assert manifest["rows"] == 1_500
    assert manifest["fraud_count"] == int(first["is_fraud"].sum())


def test_velocity_uses_only_the_prior_24_hours() -> None:
    times = pd.to_datetime(
        [
            "2025-01-01T10:00:00Z",
            "2025-01-01T11:00:00Z",
            "2025-01-02T09:59:00Z",
            "2025-01-02T11:00:00Z",
            "2025-01-02T11:00:30Z",
        ],
        utc=True,
    )
    customers = ["A", "A", "A", "A", "A"]
    velocity = compute_causal_velocity(customers, times)

    # At 11:00 on Jan 2, both Jan 1 events are exactly 24h old or older.
    assert velocity.tolist() == [0, 1, 2, 1, 2]


def test_velocity_rejects_unsorted_input() -> None:
    times = pd.to_datetime(
        ["2025-01-01T11:00:00Z", "2025-01-01T10:00:00Z"], utc=True
    )
    with pytest.raises(ValueError, match="sorted"):
        compute_causal_velocity(["A", "A"], times)


def test_velocity_counts_per_customer() -> None:
    times = pd.to_datetime(
        [
            "2025-01-01T10:00:00Z",
            "2025-01-01T10:01:00Z",
            "2025-01-01T10:02:00Z",
        ],
        utc=True,
    )
    velocity = compute_causal_velocity(["A", "B", "A"], times)
    assert velocity.tolist() == [0, 0, 1]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"rows": 99},
        {"target_fraud_rate": 0.0},
        {"target_fraud_rate": 0.5},
        {"days": 0},
    ],
)
def test_generator_rejects_invalid_parameters(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        generate_transactions(**kwargs)


def test_velocity_array_is_integer_and_non_negative(toy_frame: pd.DataFrame) -> None:
    assert np.issubdtype(toy_frame["velocity_24h"].dtype, np.integer)
    assert (toy_frame["velocity_24h"] >= 0).all()
