from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from helios.api.main import create_app
from helios.forecast import ModelUnavailableError
from helios.registry import ForecastResult, ModelRegistry


class StubRegistry:
    def __init__(self, regions: tuple[str, ...] = ("norte", "centro")) -> None:
        self.regions = list(regions)
        self.calls: list[tuple[str, int]] = []

    def status(self) -> dict:
        return {
            "status": "ok",
            "regions": self.regions,
            "tensorflow": True,
            "detail": None,
        }

    def forecast(self, region: str, hours: int) -> ForecastResult:
        self.calls.append((region, hours))
        start = pd.Timestamp("2026-07-01 00:00")
        points = [
            {
                "timestamp": (start + pd.Timedelta(hours=index)).isoformat(),
                "consumption_kwh": 1000.0 + index,
            }
            for index in range(hours)
        ]
        return ForecastResult(
            region=region,
            model_version="stub-1",
            as_of="2026-06-30T23:00:00",
            points=points,
        )


class FailingRegistry(StubRegistry):
    def forecast(self, region: str, hours: int) -> ForecastResult:
        raise ModelUnavailableError("Modelo no disponible para test; ejecuta make train.")


@pytest.fixture()
def client(settings, sample_df) -> TestClient:
    app = create_app(registry=StubRegistry(), settings=settings)
    with TestClient(app) as test_client:
        yield test_client


def test_root_and_health(client: TestClient) -> None:
    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["service"] == "helios-energy-forecast"

    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["model_regions"] == ["norte", "centro"]
    assert payload["tensorflow"] is True


def test_forecast_24_and_168_hours(client: TestClient) -> None:
    response = client.get("/forecast", params={"region": "norte", "hours": 24})
    assert response.status_code == 200
    payload = response.json()
    assert payload["region"] == "norte"
    assert payload["region_label"] == "Norte"
    assert payload["horizon_hours"] == 24
    assert len(payload["forecast"]) == 24
    assert payload["forecast"][0]["consumption_kwh"] == 1000.0
    assert payload["as_of"].startswith("2026-06-30T23:00:00")

    response = client.get("/forecast", params={"region": "CENTRO", "hours": 168})
    assert response.status_code == 200
    assert len(response.json()["forecast"]) == 168


def test_forecast_validation(client: TestClient) -> None:
    assert client.get("/forecast", params={"region": "norte", "hours": 23}).status_code == 422
    assert client.get("/forecast", params={"region": "norte", "hours": 169}).status_code == 422
    assert client.get("/forecast", params={"hours": 24}).status_code == 422
    unknown = client.get("/forecast", params={"region": "atlantida", "hours": 24})
    assert unknown.status_code == 404
    assert "Región desconocida" in unknown.json()["detail"]


def test_missing_model_is_503(tmp_path: Path, settings) -> None:
    registry = ModelRegistry(tmp_path / "sin-modelos")
    app = create_app(registry=registry, settings=settings)
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "degraded"
        assert "make train" in health.json()["detail"]
        response = client.get("/forecast", params={"region": "norte", "hours": 24})
        assert response.status_code == 503
        assert "make train" in response.json()["detail"]


def test_model_error_is_503(settings) -> None:
    app = create_app(registry=FailingRegistry(), settings=settings)
    with TestClient(app) as client:
        response = client.get("/forecast", params={"region": "norte", "hours": 24})
        assert response.status_code == 503
        assert "make train" in response.json()["detail"]
