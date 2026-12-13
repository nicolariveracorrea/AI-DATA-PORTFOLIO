from __future__ import annotations

import json

import pytest

from sentinel.kafka.pipeline import (
    MessageError,
    build_alert,
    decode_transaction,
    process_payloads,
)
from sentinel.kafka.producer import transaction_payload


def test_decode_valid_transaction(transaction_payload: dict) -> None:
    request = decode_transaction(json.dumps(transaction_payload).encode())
    assert request.transaction_id == transaction_payload["transaction_id"]
    assert request.event_time.tzinfo is not None


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[]",
        b'{"transaction_id": "TX-00012345"}',
        b"\xff\xfe",
    ],
)
def test_decode_rejects_invalid_payloads(raw: bytes) -> None:
    with pytest.raises(MessageError):
        decode_transaction(raw)


def test_decode_rejects_ground_truth_field(
    transaction_payload: dict, stub_scorer
) -> None:
    payload = {**transaction_payload, "is_fraud": 1}
    result = process_payloads([json.dumps(payload)], stub_scorer)
    assert result.scored == 0
    assert result.invalid == 1
    assert result.alerts == ()


def test_build_alert_contract(transaction_payload: dict) -> None:
    request = decode_transaction(json.dumps(transaction_payload))
    alert = build_alert(request, 0.73, 0.2, "sentinel-xgb-test")
    assert alert["schema_version"] == 1
    assert alert["source"] == "sentinel-consumer"
    assert alert["risk_level"] == "high"
    assert alert["fraud_probability"] == 0.73
    assert alert["model_version"] == "sentinel-xgb-test"
    assert alert["transaction"]["transaction_id"] == transaction_payload["transaction_id"]
    assert alert["transaction"]["event_time"].endswith("Z")
    assert "is_fraud" not in alert["transaction"]
    assert alert["alert_id"]


def test_process_payloads_scores_batch_and_only_alerts_frauds(
    transaction_payload: dict, stub_scorer
) -> None:
    high = {**transaction_payload, "transaction_id": "TX-00012345", "amount": 900.0}
    low = {**transaction_payload, "transaction_id": "TX-00012346", "amount": 5.0}
    invalid = {**transaction_payload, "transaction_id": "bad id!"}
    result = process_payloads(
        [json.dumps(high), json.dumps(low), json.dumps(invalid)], stub_scorer
    )
    assert result.scored == 2
    assert result.invalid == 1
    assert len(result.alerts) == 1
    assert result.alerts[0]["transaction"]["transaction_id"] == "TX-00012345"
    assert result.alerts[0]["risk_level"] == "high"


def test_producer_payload_omits_ground_truth(toy_frame) -> None:
    row = toy_frame.iloc[0]
    payload = transaction_payload(row)
    assert "is_fraud" not in payload
    assert payload["transaction_id"] == row["transaction_id"]
    assert payload["event_time"].endswith("Z")
    assert isinstance(payload["velocity_24h"], int)
    assert isinstance(payload["is_cross_border"], bool)
