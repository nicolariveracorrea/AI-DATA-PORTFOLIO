"""Tests for deterministic generation and injected quality defects."""

from __future__ import annotations

import csv
from dataclasses import replace
from datetime import date
from pathlib import Path

from aurora.config import DEFAULT_ROWS
from aurora.generator import TRANSACTION_COLUMNS, generate_all
from aurora.quality import validate_transaction


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_generator_is_byte_reproducible(tmp_path: Path) -> None:
    first = generate_all(tmp_path / "first", rows=300, seed=99)
    second = generate_all(tmp_path / "second", rows=300, seed=99)

    assert first == replace(second, output_dir=first.output_dir)
    for filename in ("transactions.csv", "accounts.csv", "branches.csv", "merchants.csv"):
        assert (tmp_path / "first" / filename).read_bytes() == (
            tmp_path / "second" / filename
        ).read_bytes()


def test_generator_contains_duplicates_and_invalid_rows(tmp_path: Path) -> None:
    summary = generate_all(tmp_path, rows=400, seed=42)
    rows = _read_csv(tmp_path / "transactions.csv")

    assert summary.rows_requested == 400
    assert summary.duplicate_rows > 0
    assert summary.invalid_rows > 0
    assert summary.total_rows == summary.base_rows + summary.duplicate_rows + summary.invalid_rows
    assert len(rows) == summary.total_rows
    assert set(rows[0]) == set(TRANSACTION_COLUMNS)
    assert len({row["transaction_id"] for row in rows}) < len(rows)


def test_every_invalid_record_is_caught_and_base_records_are_clean(tmp_path: Path) -> None:
    summary = generate_all(tmp_path, rows=400, seed=7)
    transactions = _read_csv(tmp_path / "transactions.csv")
    accounts = {row["account_id"] for row in _read_csv(tmp_path / "accounts.csv")}
    merchants = {row["merchant_id"] for row in _read_csv(tmp_path / "merchants.csv")}

    for row in transactions[: summary.base_rows]:
        assert validate_transaction(row, accounts, merchants, as_of=date(2026, 12, 1)) == ()

    invalid_rows = transactions[summary.base_rows + summary.duplicate_rows :]
    assert len(invalid_rows) == summary.invalid_rows
    for row in invalid_rows:
        assert validate_transaction(row, accounts, merchants, as_of=date(2026, 12, 1))


def test_reference_dimensions_are_consistent(tmp_path: Path) -> None:
    generate_all(tmp_path, rows=200, seed=5)
    accounts = _read_csv(tmp_path / "accounts.csv")
    branches = {row["branch_id"]: row for row in _read_csv(tmp_path / "branches.csv")}
    merchants = _read_csv(tmp_path / "merchants.csv")

    assert len(branches) == 25
    assert len(merchants) == 120
    assert len(accounts) == 1_200
    assert len({row["customer_id"] for row in accounts}) == 1_000
    for account in accounts:
        branch = branches[account["branch_id"]]
        assert account["currency"] == branch["currency"]


def test_default_volume_is_at_least_twenty_thousand() -> None:
    assert DEFAULT_ROWS >= 20_000
