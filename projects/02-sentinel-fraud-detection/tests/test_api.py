from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sentinel.api.main import create_app


def test_health_reports_loaded_stub(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["model_loaded"] is True
    assert payload["model_version"] == "stub-2026.01"
    assert payload["threshold"] == 0.2


def test_model_endpoint_exposes_metadata(client: TestClient) -> None:
    response = client.get("/model")
    assert response.status_code == 200
    payload = response.json()
    assert payload["model_version"] == "stub-2026.01"
    assert payload["threshold"] == 0.2
    assert payload["metrics"]["test"]["pr_auc"] == 0.9


def test_score_high_and_low_risk(
    client: TestClient, transaction_payload: dict
) -> None:
    high = client.post("/score", json=transaction_payload)
    assert high.status_code == 200
    high_body = high.json()
    assert high_body["transaction_id"] == transaction_payload["transaction_id"]
    assert high_body["fraud_probability"] == 0.9
    assert high_body["is_fraud"] is True
    assert high_body["risk_level"] == "high"
    assert high_body["threshold"] == 0.2
    assert high_body["latency_ms"] >= 0
    assert high_body["model_version"] == "stub-2026.01"

    low_payload = {**transaction_payload, "amount": 10.0}
    low = client.post("/score", json=low_payload)
    assert low.status_code == 200
    assert low.json()["fraud_probability"] == 0.02
    assert low.json()["is_fraud"] is False
    assert low.json()["risk_level"] == "low"


def test_score_batch_returns_summary(
    client: TestClient, transaction_payload: dict
) -> None:
    payload = {
        "transactions": [
            transaction_payload,
            {**transaction_payload, "transaction_id": "TX-00012346", "amount": 10.0},
            {**transaction_payload, "transaction_id": "TX-00012347", "amount": 700.0},
        ]
    }
    response = client.post("/score/batch", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert len(body["results"]) == 3
    assert body["summary"]["count"] == 3
    assert body["summary"]["flagged"] == 2
    assert body["summary"]["flagged_rate"] == pytest.approx(0.666667)
    assert body["summary"]["latency_ms"] >= 0


@pytest.mark.parametrize(
    "mutator",
    [
        lambda payload: payload.pop("amount"),
        lambda payload: payload.update({"extra": "nope"}),
        lambda payload: payload.update({"amount": 0}),
        lambda payload: payload.update({"amount": -5}),
        lambda payload: payload.update({"amount": "899.99"}),
        lambda payload: payload.update({"amount": True}),
        lambda payload: payload.update({"device_risk": 1.5}),
        lambda payload: payload.update({"device_risk": "0.5"}),
        lambda payload: payload.update({"velocity_24h": -1}),
        lambda payload: payload.update({"velocity_24h": 4.5}),
        lambda payload: payload.update({"is_cross_border": "true"}),
        lambda payload: payload.update({"channel": "carrier_pigeon"}),
        lambda payload: payload.update({"country": "ZZ"}),
        lambda payload: payload.update({"merchant_category": "weapons"}),
        lambda payload: payload.update({"event_time": "2025-12-01T02:15:00"}),
        lambda payload: payload.update({"transaction_id": "bad id!"}),
        lambda payload: payload.update({"customer_id": "x"}),
    ],
)
def test_score_rejects_invalid_payloads(
    client: TestClient, transaction_payload: dict, mutator
) -> None:
    payload = dict(transaction_payload)
    mutator(payload)
    response = client.post("/score", json=payload)
    assert response.status_code == 422


def test_batch_requires_non_empty_list(client: TestClient) -> None:
    assert client.post("/score/batch", json={"transactions": []}).status_code == 422


def test_batch_rejects_too_many_transactions(
    client: TestClient, transaction_payload: dict
) -> None:
    payload = {
        "transactions": [
            {**transaction_payload, "transaction_id": f"TX-{index:08d}"}
            for index in range(501)
        ]
    }
    assert client.post("/score/batch", json=payload).status_code == 422


def test_batch_respects_runtime_limit(
    client: TestClient, transaction_payload: dict
) -> None:
    client.app.state.max_batch_size = 2
    payload = {
        "transactions": [
            transaction_payload,
            {**transaction_payload, "transaction_id": "TX-00012346"},
            {**transaction_payload, "transaction_id": "TX-00012347"},
        ]
    }
    assert client.post("/score/batch", json=payload).status_code == 413


def test_api_starts_degraded_without_model(tmp_path: Path) -> None:
    app = create_app(model_dir=tmp_path / "missing")
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "degraded"
        assert health.json()["model_loaded"] is False
        assert "model" in health.json()["detail"].lower()

        model = client.get("/model")
        assert model.status_code == 503
        assert model.json()["detail"]["code"] == "model_not_loaded"

        score = client.post(
            "/score",
            json={
                "transaction_id": "TX-00012345",
                "customer_id": "CUST-00123",
                "event_time": "2025-12-01T02:15:00Z",
                "amount": 899.99,
                "channel": "web",
                "country": "US",
                "merchant_category": "electronics",
                "velocity_24h": 4,
                "device_risk": 0.82,
                "is_cross_border": True,
            },
        )
        assert score.status_code == 503
        assert score.json()["detail"]["code"] == "model_not_loaded"


def test_unknown_route_is_404(client: TestClient) -> None:
    assert client.get("/does-not-exist").status_code == 404
