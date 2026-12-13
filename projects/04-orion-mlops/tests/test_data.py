"""Tests del generador sintético y su reproducibilidad."""

from __future__ import annotations

import pandas as pd
import pytest

from orion.data import (
    dataset_signature,
    generate_dataset,
    load_dataset,
    main,
    profile_dataset,
    validate_dataset,
    write_dataset,
)
from orion.features import ID_COLUMN, RAW_FEATURES, TARGET_COLUMN


def test_dataset_is_deterministic_with_same_seed():
    first = generate_dataset(n_samples=900, seed=7)
    second = generate_dataset(n_samples=900, seed=7)
    pd.testing.assert_frame_equal(first, second)
    assert dataset_signature(first) == dataset_signature(second)


def test_different_seed_changes_data_and_hash():
    first = generate_dataset(n_samples=900, seed=7)
    second = generate_dataset(n_samples=900, seed=8)
    assert dataset_signature(first) != dataset_signature(second)


def test_schema_ranges_and_target():
    frame = generate_dataset(n_samples=2000, seed=42)
    assert len(frame) == 2000
    assert list(frame.columns) == [ID_COLUMN, *RAW_FEATURES, TARGET_COLUMN]
    assert frame[ID_COLUMN].is_unique
    assert set(frame[TARGET_COLUMN].unique()) == {0, 1}
    assert 0.15 < frame[TARGET_COLUMN].mean() < 0.40
    assert frame["credit_score"].dropna().between(300, 850).all()
    assert frame["utilization_ratio"].dropna().between(0, 1).all()
    assert frame["tenure_months"].between(0, 120).all()


def test_missing_values_are_injected_for_imputation():
    frame = generate_dataset(n_samples=3000, seed=42)
    assert frame["credit_score"].isna().mean() > 0.01
    assert frame["utilization_ratio"].isna().mean() > 0.005
    assert frame["app_logins_30d"].isna().mean() > 0.005
    assert frame["region"].isna().mean() > 0


def test_write_and_load_roundtrip(tmp_path):
    path = tmp_path / "churn.csv"
    summary = write_dataset(path, n_samples=700, seed=11)
    assert path.exists()
    assert summary["rows"] == 700
    assert len(summary["sha256"]) == 64
    loaded = load_dataset(path)
    assert len(loaded) == 700
    assert loaded[ID_COLUMN].is_unique
    assert loaded[TARGET_COLUMN].mean() == pytest.approx(summary["target_rate"], abs=0.01)


def test_profile_has_no_pii_and_expected_keys():
    frame = generate_dataset(n_samples=800, seed=3)
    profile = profile_dataset(frame)
    assert profile["rows"] == 800
    assert profile["dataset_version"]
    assert set(profile["numeric"]) == set(
        {
            "tenure_months",
            "monthly_spend",
            "support_tickets_90d",
            "late_payments_12m",
            "credit_score",
            "utilization_ratio",
            "age",
            "app_logins_30d",
        }
    )
    assert "customer_id" not in str(profile)
    assert 0 < profile["target_rate"] < 1


def test_validate_rejects_invalid_frames():
    frame = generate_dataset(n_samples=600, seed=1)
    broken = frame.drop(columns=["credit_score"])
    with pytest.raises(ValueError, match="columnas"):
        validate_dataset(broken)
    duplicated = pd.concat([frame, frame.head(1)], ignore_index=True)
    with pytest.raises(ValueError, match="duplicado"):
        validate_dataset(duplicated)
    non_binary = frame.copy()
    non_binary.loc[0, TARGET_COLUMN] = 2
    with pytest.raises(ValueError, match="binario"):
        validate_dataset(non_binary)


def test_cli_creates_file(tmp_path):
    output = tmp_path / "cli.csv"
    assert main(["--rows", "600", "--seed", "5", "--output", str(output)]) == 0
    assert output.exists()
