"""Contratos Pydantic de entrada/salida de la API de scoring."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CustomerFeatures(BaseModel):
    """Registro crudo de scoring. Los nulos numéricos se imputan en el pipeline."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    customer_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")
    tenure_months: int = Field(ge=0, le=120, description="Antigüedad en meses")
    monthly_spend: float = Field(ge=0, le=1000, description="Gasto mensual")
    support_tickets_90d: int = Field(ge=0, le=30)
    late_payments_12m: int = Field(ge=0, le=24)
    credit_score: float | None = Field(default=None, ge=300, le=850)
    utilization_ratio: float | None = Field(default=None, ge=0, le=1.5)
    age: int = Field(ge=18, le=100)
    contract_type: Literal["month_to_month", "one_year", "two_year"]
    payment_method: Literal["auto", "manual", "credit_card"]
    region: Literal["north", "south", "east", "west"] | None = None
    has_discount: bool
    app_logins_30d: float | None = Field(default=None, ge=0, le=200)


class PredictionResponse(BaseModel):
    customer_id: str | None = None
    churn_probability: float = Field(ge=0, le=1)
    churn_prediction: bool
    risk_band: Literal["low", "medium", "high"]
    threshold: float = Field(gt=0, lt=1)
    model_version: str | None = None


class BatchPredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[CustomerFeatures] = Field(min_length=1, max_length=500)


class BatchPredictionResponse(BaseModel):
    count: int = Field(ge=0)
    predictions: list[PredictionResponse]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    model_loaded: bool
    ready: bool
    model_version: str | None = None
    model_source: str | None = None
    uptime_seconds: float = Field(ge=0)


class ModelInfoResponse(BaseModel):
    name: str
    version: str | None = None
    run_id: str | None = None
    source: str
    threshold: float
    trained_at: str | None = None
    metrics: dict[str, Any]
    features: dict[str, list[str]]
    framework: dict[str, str]


class ErrorResponse(BaseModel):
    detail: str
