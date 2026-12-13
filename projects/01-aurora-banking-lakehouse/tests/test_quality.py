"""Unit tests for the pure quality rules."""

from __future__ import annotations

from datetime import date

import pytest

from aurora.quality import QUARANTINE_REASONS, parse_amount, validate_transaction

BASE = {
    "transaction_id": "TXN0000000001",
    "account_id": "ACC000001",
    "merchant_id": "MER0001",
    "amount": "125.50",
    "currency": "USD",
    "direction": "DEBIT",
    "event_timestamp": "2026-10-01T12:30:00",
    "channel": "POS",
    "country": "US",
    "status": "SETTLED",
}
ACCOUNTS = {"ACC000001"}
MERCHANTS = {"MER0001"}
AS_OF = date(2026, 12, 1)


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("transaction_id", "", "missing_transaction_id"),
        ("transaction_id", "BAD-1", "invalid_transaction_id"),
        ("account_id", "", "missing_account_id"),
        ("account_id", "ACC999999", "unknown_account_id"),
        ("amount", "", "missing_amount"),
        ("amount", "not-a-number", "invalid_amount"),
        ("amount", "0.00", "non_positive_amount"),
        ("amount", "-20.00", "non_positive_amount"),
        ("amount", "75000.00", "amount_above_limit"),
        ("event_timestamp", "", "missing_event_timestamp"),
        ("event_timestamp", "2026-13-40T99:99:99", "invalid_event_timestamp"),
        ("event_timestamp", "2026-07-31T10:00:00", "event_before_window"),
        ("event_timestamp", "2027-01-15T10:00:00", "event_in_future"),
        ("channel", "FAX", "invalid_channel"),
        ("status", "VOID", "invalid_status"),
        ("country", "BR", "invalid_country"),
        ("currency", "GBP", "invalid_currency"),
        ("direction", "SIDEWAYS", "invalid_direction"),
        ("merchant_id", "MER9999", "unknown_merchant_id"),
    ],
)
def test_each_rule_emits_expected_reason(field: str, value: str, reason: str) -> None:
    record = {**BASE, field: value}
    assert reason in validate_transaction(record, ACCOUNTS, MERCHANTS, as_of=AS_OF)


def test_clean_record_has_no_reasons() -> None:
    assert validate_transaction(BASE, ACCOUNTS, MERCHANTS, as_of=AS_OF) == ()


def test_blank_merchant_is_allowed_for_cash_channels() -> None:
    record = {**BASE, "merchant_id": "", "channel": "ATM"}
    assert validate_transaction(record, ACCOUNTS, MERCHANTS, as_of=AS_OF) == ()


def test_multiple_reasons_are_accumulated() -> None:
    record = {**BASE, "transaction_id": "", "amount": "0", "channel": "FAX"}
    reasons = validate_transaction(record, ACCOUNTS, MERCHANTS, as_of=AS_OF)
    assert {"missing_transaction_id", "non_positive_amount", "invalid_channel"} <= set(reasons)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.25", "1.25"),
        (" 42 ", "42"),
        ("", None),
        ("abc", None),
        ("NaN", None),
        ("Infinity", None),
    ],
)
def test_parse_amount(raw: str, expected: str | None) -> None:
    parsed = parse_amount(raw)
    assert (None if parsed is None else str(parsed)) == expected


def test_reason_vocabulary_is_complete() -> None:
    expected = {
        "missing_transaction_id",
        "invalid_transaction_id",
        "missing_account_id",
        "unknown_account_id",
        "missing_amount",
        "invalid_amount",
        "non_positive_amount",
        "amount_above_limit",
        "missing_event_timestamp",
        "invalid_event_timestamp",
        "event_before_window",
        "event_in_future",
        "invalid_channel",
        "invalid_status",
        "invalid_country",
        "invalid_currency",
        "invalid_direction",
        "unknown_merchant_id",
    }
    assert set(QUARANTINE_REASONS) == expected
