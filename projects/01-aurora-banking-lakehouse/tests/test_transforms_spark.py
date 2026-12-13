"""Spark tests for deduplication, validation, enrichment and gold metrics."""

from __future__ import annotations

from datetime import date

import pytest
from pyspark.sql import SparkSession

from aurora.transforms import (
    build_customer_balance_daily,
    build_daily_branch_kpis,
    build_merchant_risk,
    prepare_silver,
)


@pytest.fixture()
def dimensions(spark: SparkSession):
    accounts = spark.createDataFrame(
        [
            {
                "account_id": "ACC000001",
                "customer_id": "CUST000001",
                "branch_id": "BR001",
                "account_type": "CHECKING",
                "currency": "USD",
                "opening_balance": "1000.00",
                "opened_on": "2024-01-01",
                "status": "ACTIVE",
            }
        ]
    )
    branches = spark.createDataFrame(
        [
            {
                "branch_id": "BR001",
                "branch_name": "Aurora Downtown",
                "city": "New York",
                "region": "Northeast",
                "country": "US",
                "currency": "USD",
                "opened_on": "2015-01-01",
            }
        ]
    )
    merchants = spark.createDataFrame(
        [
            {
                "merchant_id": "MER0001",
                "merchant_name": "Grocery Merchant 001",
                "merchant_category": "GROCERY",
                "country": "US",
            }
        ]
    )
    return accounts, branches, merchants


def _transactions(spark: SparkSession):
    base = {
        "account_id": "ACC000001",
        "merchant_id": "MER0001",
        "amount": "100.00",
        "currency": "USD",
        "direction": "DEBIT",
        "event_timestamp": "2026-09-01T10:00:00",
        "channel": "POS",
        "country": "US",
        "status": "SETTLED",
        "device_id": "DEV-0000000001",
        "source_system": "CARD",
        "ingested_at": "2026-09-01T10:05:00",
        "_source_file": "transactions.csv",
        "_ingest_date": "2026-12-02",
        "_ingested_at": "2026-12-02T00:00:00",
    }
    rows = [
        {**base, "transaction_id": "TXN0000000001"},
        {
            **base,
            "transaction_id": "TXN0000000001",
            "amount": "110.00",
            "ingested_at": "2026-09-01T12:00:00",
        },
        {
            **base,
            "transaction_id": "TXN0000000002",
            "amount": "not-a-number",
            "ingested_at": "2026-09-01T10:10:00",
        },
        {
            **base,
            "transaction_id": "TXN0000000003",
            "account_id": "",
            "ingested_at": "2026-09-01T10:15:00",
        },
    ]
    return spark.createDataFrame(rows)


def test_silver_deduplicates_keeps_latest_and_quarantines(spark: SparkSession, dimensions) -> None:
    accounts, branches, merchants = dimensions
    frames = prepare_silver(
        transactions=_transactions(spark),
        accounts=accounts,
        branches=branches,
        merchants=merchants,
        as_of=date(2026, 12, 1),
    )

    valid = frames.valid.collect()
    quarantine = {row["transaction_id"]: row for row in frames.quarantine.collect()}

    assert len(valid) == 1
    assert valid[0]["transaction_id"] == "TXN0000000001"
    assert float(valid[0]["amount"]) == 110.0
    assert valid[0]["branch_name"] == "Aurora Downtown"
    assert valid[0]["customer_id"] == "CUST000001"
    assert set(quarantine) == {"TXN0000000002", "TXN0000000003"}
    assert "invalid_amount" in quarantine["TXN0000000002"]["reasons"]
    assert "missing_account_id" in quarantine["TXN0000000003"]["reasons"]


def test_gold_metrics_are_consistent(spark: SparkSession, dimensions) -> None:
    accounts, branches, merchants = dimensions
    frames = prepare_silver(
        transactions=_transactions(spark),
        accounts=accounts,
        branches=branches,
        merchants=merchants,
        as_of=date(2026, 12, 1),
    )
    valid = frames.valid

    branch_kpis = build_daily_branch_kpis(valid).collect()
    assert len(branch_kpis) == 1
    assert branch_kpis[0]["txn_count"] == 1
    assert float(branch_kpis[0]["settled_amount"]) == 110.0

    balances = build_customer_balance_daily(valid, accounts).collect()
    assert len(balances) == 1
    assert float(balances[0]["opening_balance"]) == 1000.0
    assert float(balances[0]["net_change"]) == -110.0
    assert float(balances[0]["ending_balance"]) == 890.0

    risk = build_merchant_risk(valid).collect()
    assert len(risk) == 1
    assert risk[0]["merchant_id"] == "MER0001"
    assert risk[0]["txn_count"] == 1
    assert float(risk[0]["risk_score"]) == 5.0
    assert risk[0]["risk_band"] == "LOW"
