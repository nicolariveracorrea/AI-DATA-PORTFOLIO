"""Pure data-quality rules for banking transactions.

These rules define the contract used by the Spark implementation in
``aurora.transforms``. They are intentionally small and side-effect free so
they can be unit tested without starting a JVM.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from aurora.config import DATASET_START, DEFAULT_AS_OF

TRANSACTION_ID_REGEX = r"^TXN\d{10}$"
MAX_AMOUNT = Decimal("50000.00")

ALLOWED_CHANNELS = frozenset({"ATM", "BRANCH", "MOBILE", "ONLINE", "POS"})
ALLOWED_STATUSES = frozenset({"SETTLED", "PENDING", "DECLINED", "CHARGEBACK", "REFUND"})
ALLOWED_DIRECTIONS = frozenset({"CREDIT", "DEBIT"})
ALLOWED_COUNTRIES = frozenset({"US", "CA", "MX", "CO", "ES"})
ALLOWED_CURRENCIES = frozenset({"USD", "CAD", "MXN", "COP", "EUR"})

QUARANTINE_REASONS = (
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
)


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def parse_amount(value: object) -> Decimal | None:
    """Return a finite Decimal or ``None`` when the raw value is not numeric."""

    text = _text(value)
    if not text:
        return None
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() else None


def parse_event_timestamp(value: object) -> datetime | None:
    """Parse the canonical ``YYYY-MM-DDTHH:MM:SS`` event timestamp."""

    text = _text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def validate_transaction(
    record: Mapping[str, object],
    known_account_ids: set[str],
    known_merchant_ids: set[str],
    as_of: date = DEFAULT_AS_OF,
) -> tuple[str, ...]:
    """Return every quarantine reason that applies to one raw record.

    The Spark path emits the same reason codes. Keeping this function pure
    makes the rules testable without a Spark session and gives reviewers a
    compact specification of the quality contract.
    """

    reasons: list[str] = []

    transaction_id = _text(record.get("transaction_id"))
    if not transaction_id:
        reasons.append("missing_transaction_id")
    elif not re.fullmatch(TRANSACTION_ID_REGEX, transaction_id):
        reasons.append("invalid_transaction_id")

    account_id = _text(record.get("account_id"))
    if not account_id:
        reasons.append("missing_account_id")
    elif account_id not in known_account_ids:
        reasons.append("unknown_account_id")

    amount_raw = _text(record.get("amount"))
    if not amount_raw:
        reasons.append("missing_amount")
    else:
        amount = parse_amount(amount_raw)
        if amount is None:
            reasons.append("invalid_amount")
        elif amount <= 0:
            reasons.append("non_positive_amount")
        elif amount > MAX_AMOUNT:
            reasons.append("amount_above_limit")

    event_raw = _text(record.get("event_timestamp"))
    if not event_raw:
        reasons.append("missing_event_timestamp")
    else:
        parsed = parse_event_timestamp(event_raw)
        if parsed is None:
            reasons.append("invalid_event_timestamp")
        elif parsed.date() < DATASET_START:
            reasons.append("event_before_window")
        elif parsed.date() > as_of:
            reasons.append("event_in_future")

    if _text(record.get("channel")) not in ALLOWED_CHANNELS:
        reasons.append("invalid_channel")
    if _text(record.get("status")) not in ALLOWED_STATUSES:
        reasons.append("invalid_status")
    if _text(record.get("country")) not in ALLOWED_COUNTRIES:
        reasons.append("invalid_country")
    if _text(record.get("currency")) not in ALLOWED_CURRENCIES:
        reasons.append("invalid_currency")
    if _text(record.get("direction")) not in ALLOWED_DIRECTIONS:
        reasons.append("invalid_direction")

    merchant_id = _text(record.get("merchant_id"))
    if merchant_id and merchant_id not in known_merchant_ids:
        reasons.append("unknown_merchant_id")

    return tuple(reasons)
