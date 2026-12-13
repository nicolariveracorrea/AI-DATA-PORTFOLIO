"""Tests de la API con modelo stub (sin MLflow ni entrenamiento)."""

from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

from orion.api import create_app


def test_health_reports_loaded_model(api_client: TestClient):
    response = api_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["model_loaded"] is True
    assert body["ready"] is True
    assert body["model_version"] == "stub-1"
    assert "X-Process-Time-Ms" in response.headers
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_ready_returns_503_without_model(degraded_client: TestClient):
    health = degraded_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "degraded"
    ready = degraded_client.get("/ready")
    assert ready.status_code == 503
    assert ready.json()["ready"] is False
    predict = degraded_client.post(
        "/predict",
        json={
            "tenure_months": 12,
            "monthly_spend": 50,
            "support_tickets_90d": 1,
            "late_payments_12m": 0,
            "age": 30,
            "contract_type": "one_year",
            "payment_method": "auto",
            "has_discount": True,
        },
    )
    assert predict.status_code == 503
    assert degraded_client.get("/model").status_code == 503


def test_model_info(api_client: TestClient):
    response = api_client.get("/model")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "orion-churn-stub"
    assert body["version"] == "stub-1"
    assert body["threshold"] == 0.5
    assert "numeric" in body["features"]
    assert len(body["features"]["numeric"]) == 8


def test_predict_high_risk(api_client: TestClient, record_factory):
    payload = record_factory(credit_score=400, utilization_ratio=0.95)
    response = api_client.post("/predict", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["customer_id"] == payload["customer_id"]
    assert body["churn_probability"] > 0.5
    assert body["churn_prediction"] is True
    assert body["risk_band"] == "high"
    assert body["threshold"] == 0.5
    assert body["model_version"] == "stub-1"


def test_predict_low_risk(api_client: TestClient, record_factory):
    response = api_client.post(
        "/predict", json=record_factory(credit_score=820, utilization_ratio=0.1)
    )
    assert response.status_code == 200
    assert response.json()["risk_band"] == "low"
    assert response.json()["churn_prediction"] is False


def test_missing_optional_values_are_accepted(api_client: TestClient, record_factory):
    payload = record_factory(customer_id=None)
    payload.update(
        {"credit_score": None, "utilization_ratio": None, "region": None, "app_logins_30d": None}
    )
    response = api_client.post("/predict", json=payload)
    assert response.status_code == 200
    assert response.json()["customer_id"] is None


def test_validation_rejects_bad_payloads(api_client: TestClient, record_factory):
    assert api_client.post("/predict", json=record_factory(monthly_spend=-1)).status_code == 422
    assert (
        api_client.post("/predict", json=record_factory(contract_type="lifetime")).status_code
        == 422
    )
    extra = record_factory()
    extra["injected_field"] = "nope"
    assert api_client.post("/predict", json=extra).status_code == 422
    missing = record_factory()
    missing.pop("age")
    assert api_client.post("/predict", json=missing).status_code == 422


def test_batch_predict_and_limit(api_client: TestClient, record_factory):
    records = []
    for index in range(3):
        record = record_factory(customer_id=f"CUST-{index:03d}")
        record["credit_score"] = 400 + index * 200
        records.append(record)
    response = api_client.post("/predict/batch", json={"records": records})
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert [item["customer_id"] for item in body["predictions"]] == [
        "CUST-000",
        "CUST-001",
        "CUST-002",
    ]
    too_many = api_client.post(
        "/predict/batch", json={"records": [record_factory() for _ in range(101)]}
    )
    assert too_many.status_code == 413


def test_token_auth(token_client: TestClient, record_factory):
    payload = record_factory()
    assert token_client.get("/health").status_code == 200
    assert token_client.post("/predict", json=payload).status_code == 401
    assert (
        token_client.post(
            "/predict", json=payload, headers={"Authorization": "Bearer wrong"}
        ).status_code
        == 401
    )
    denied = token_client.get("/model")
    assert denied.status_code == 401
    assert denied.headers["WWW-Authenticate"] == "Bearer"
    allowed = token_client.post(
        "/predict",
        json=payload,
        headers={"Authorization": "Bearer test-secret-token"},
    )
    assert allowed.status_code == 200


def test_auth_is_configurable_via_settings(stub_bundle, base_settings, record_factory):
    settings = replace(base_settings, api_token="otro-token")
    with TestClient(create_app(bundle=stub_bundle, settings=settings)) as client:
        response = client.post(
            "/predict",
            json=record_factory(),
            headers={"Authorization": "Bearer otro-token"},
        )
        assert response.status_code == 200
