"""Fixtures compartidas: Settings aislados, modelo stub y cliente API."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from orion.api import create_app
from orion.config import Settings
from orion.features import feature_schema
from orion.serving import ModelBundle


class StubModel:
    """Modelo determinista para probar la API sin entrenar ni cargar MLflow."""

    classes_ = np.array([0, 1])

    def predict_proba(self, frame: pd.DataFrame) -> np.ndarray:
        credit = pd.to_numeric(frame["credit_score"], errors="coerce").fillna(650).to_numpy(float)
        utilization = (
            pd.to_numeric(frame["utilization_ratio"], errors="coerce").fillna(0.45).to_numpy(float)
        )
        logits = (650.0 - credit) / 80.0 + (utilization - 0.45) * 2.0 - 0.5
        positive = 1.0 / (1.0 + np.exp(-logits))
        return np.column_stack([1.0 - positive, positive])


def make_bundle() -> ModelBundle:
    return ModelBundle(
        model=StubModel(),
        metadata={
            "model_name": "orion-churn-stub",
            "model_version": "stub-1",
            "run_id": "run-stub",
            "trained_at": "2026-01-01T00:00:00+00:00",
            "threshold": 0.5,
            "features": feature_schema(),
            "metrics": {"test": {"roc_auc": 0.9, "f1": 0.8}},
            "library_versions": {"scikit-learn": "stub"},
        },
        source="stub",
    )


@pytest.fixture
def base_settings(tmp_path) -> Settings:
    original = Settings.from_env()
    return replace(
        original,
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        model_dir=tmp_path / "models",
        mlflow_tracking_uri=f"sqlite:///{tmp_path / 'mlflow.db'}",
        mlflow_artifact_root=(tmp_path / "mlartifacts").as_uri(),
        model_uri="missing-model",
        fallback_model_uri=None,
        api_token=None,
    )


@pytest.fixture
def stub_bundle() -> ModelBundle:
    return make_bundle()


@pytest.fixture
def api_client(stub_bundle: ModelBundle, base_settings: Settings) -> TestClient:
    with TestClient(create_app(bundle=stub_bundle, settings=base_settings)) as client:
        yield client


@pytest.fixture
def token_client(stub_bundle: ModelBundle, base_settings: Settings) -> TestClient:
    settings = replace(base_settings, api_token="test-secret-token")
    with TestClient(create_app(bundle=stub_bundle, settings=settings)) as client:
        yield client


@pytest.fixture
def degraded_client(base_settings: Settings) -> TestClient:
    with TestClient(create_app(bundle=None, settings=base_settings)) as client:
        yield client


@pytest.fixture
def record_factory():
    def _make(**overrides):
        record = {
            "customer_id": "CUST-000001",
            "tenure_months": 12,
            "monthly_spend": 89.5,
            "support_tickets_90d": 2,
            "late_payments_12m": 1,
            "credit_score": 650,
            "utilization_ratio": 0.45,
            "age": 35,
            "contract_type": "month_to_month",
            "payment_method": "auto",
            "region": "north",
            "has_discount": False,
            "app_logins_30d": 10,
        }
        record.update(overrides)
        return record

    return _make
