"""Shared fixtures and test doubles."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from sentinel.api.main import create_app
from sentinel.generate import generate_transactions


class StubScorer:
    """Deterministic scorer so API tests do not require a trained artifact."""

    model_version = "stub-2026.01"
    threshold = 0.20

    def predict_proba(
        self, records: Sequence[Mapping[str, Any]]
    ) -> list[float]:
        scores = []
        for record in records:
            score = 0.90 if float(record["amount"]) >= 500 else 0.02
            scores.append(score)
        return scores

    def info(self) -> dict[str, Any]:
        return {
            "model_version": self.model_version,
            "trained_at": "2026-01-01T00:00:00+00:00",
            "threshold": self.threshold,
            "feature_count": 34,
            "metrics": {"test": {"pr_auc": 0.9}},
            "dataset": {"rows": 30000},
        }


@pytest.fixture()
def stub_scorer() -> StubScorer:
    return StubScorer()


@pytest.fixture()
def client(stub_scorer: StubScorer):
    app = create_app(scorer=stub_scorer)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def transaction_payload() -> dict[str, Any]:
    return {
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
    }


@pytest.fixture(scope="session")
def toy_frame() -> pd.DataFrame:
    return generate_transactions(
        rows=2_000,
        seed=123,
        target_fraud_rate=0.04,
        start_date="2025-01-01",
        days=120,
    )
