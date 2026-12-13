"""Pure transforms around Kafka messages, testable without a broker."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import ValidationError

from ..api.schemas import TransactionRequest
from ..scoring import risk_level


class MessageError(ValueError):
    """A Kafka payload is not a valid transaction request."""


class Scorer(Protocol):
    model_version: str
    threshold: float

    def predict_proba(
        self, records: Sequence[Mapping[str, Any]]
    ) -> list[float]: ...


@dataclass(frozen=True)
class ProcessResult:
    alerts: tuple[dict[str, Any], ...]
    scored: int
    invalid: int


def json_bytes(value: Any) -> bytes:
    """Compact UTF-8 JSON serializer shared by Kafka producer and consumer."""
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


def decode_transaction(raw: bytes | str) -> TransactionRequest:
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise MessageError("payload is not valid UTF-8") from exc
    elif isinstance(raw, str):
        text = raw
    else:
        raise MessageError("payload must be bytes or str")
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MessageError(f"payload is not valid JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise MessageError("payload must be a JSON object")
    try:
        return TransactionRequest.model_validate(value)
    except ValidationError as exc:
        raise MessageError(f"payload failed transaction validation: {exc.errors()[0]['msg']}") from exc


def build_alert(
    transaction: TransactionRequest,
    probability: float,
    threshold: float,
    model_version: str,
) -> dict[str, Any]:
    bounded = min(max(float(probability), 0.0), 1.0)
    return {
        "schema_version": 1,
        "alert_id": str(uuid.uuid4()),
        "detected_at": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "source": "sentinel-consumer",
        "model_version": model_version,
        "threshold": threshold,
        "fraud_probability": round(bounded, 6),
        "risk_level": risk_level(bounded, threshold),
        "transaction": {
            "transaction_id": transaction.transaction_id,
            "customer_id": transaction.customer_id,
            "event_time": transaction.event_time.isoformat().replace("+00:00", "Z"),
            "amount": transaction.amount,
            "channel": transaction.channel,
            "country": transaction.country,
            "merchant_category": transaction.merchant_category,
            "velocity_24h": transaction.velocity_24h,
            "device_risk": transaction.device_risk,
            "is_cross_border": transaction.is_cross_border,
        },
    }


def process_payloads(
    payloads: Sequence[bytes | str], scorer: Scorer
) -> ProcessResult:
    """Validate and score a micro-batch; only flagged rows produce alerts."""
    transactions: list[TransactionRequest] = []
    invalid = 0
    for payload in payloads:
        try:
            transactions.append(decode_transaction(payload))
        except MessageError:
            invalid += 1

    if not transactions:
        return ProcessResult(alerts=(), scored=0, invalid=invalid)

    scores = scorer.predict_proba([transaction.to_features() for transaction in transactions])
    if len(scores) != len(transactions):
        raise RuntimeError("scorer returned an unexpected number of scores")

    alerts = tuple(
        build_alert(transaction, score, scorer.threshold, scorer.model_version)
        for transaction, score in zip(transactions, scores, strict=True)
        if score >= scorer.threshold
    )
    return ProcessResult(alerts=alerts, scored=len(transactions), invalid=invalid)
