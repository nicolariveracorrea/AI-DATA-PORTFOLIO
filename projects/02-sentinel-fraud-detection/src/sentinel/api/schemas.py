"""Pydantic contracts for the scoring API."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..schema import Channel, Country, MerchantCategory


class TransactionRequest(BaseModel):
    """A single authorization event. Unknown fields are rejected."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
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
        },
    )

    transaction_id: str = Field(
        min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )
    customer_id: str = Field(
        min_length=5, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )
    event_time: datetime
    amount: float = Field(gt=0.0, le=1_000_000.0)
    channel: Channel
    country: Country
    merchant_category: MerchantCategory
    velocity_24h: int = Field(ge=0, le=10_000)
    device_risk: float = Field(ge=0.0, le=1.0)
    is_cross_border: bool

    @field_validator("amount", "device_risk", mode="before")
    @classmethod
    def reject_non_numeric_inputs(cls, value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("value must be a JSON number")
        return float(value)

    @field_validator("velocity_24h", mode="before")
    @classmethod
    def reject_non_integer_velocity(cls, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("velocity_24h must be a JSON integer")
        return value

    @field_validator("is_cross_border", mode="before")
    @classmethod
    def reject_non_boolean_cross_border(cls, value: Any) -> bool:
        if not isinstance(value, bool):
            raise ValueError("is_cross_border must be a JSON boolean")
        return value

    @field_validator("event_time")
    @classmethod
    def event_time_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("event_time must include a timezone offset")
        return value.astimezone(UTC)

    @field_validator("amount", "device_risk")
    @classmethod
    def values_must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("value must be finite")
        return value

    def to_features(self) -> dict[str, Any]:
        """Map the request to the exact training feature contract."""
        return {
            "amount": self.amount,
            "hour": self.event_time.hour,
            "day_of_week": self.event_time.weekday(),
            "channel": self.channel,
            "country": self.country,
            "merchant_category": self.merchant_category,
            "velocity_24h": self.velocity_24h,
            "device_risk": self.device_risk,
            "is_cross_border": self.is_cross_border,
        }


class ScoreResult(BaseModel):
    transaction_id: str
    fraud_probability: float = Field(ge=0.0, le=1.0)
    is_fraud: bool
    threshold: float = Field(ge=0.0, le=1.0)
    risk_level: Literal["low", "medium", "high"]
    model_version: str


class ScoreResponse(ScoreResult):
    latency_ms: float = Field(ge=0.0)


class BatchScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transactions: list[TransactionRequest] = Field(min_length=1, max_length=500)


class BatchSummary(BaseModel):
    count: int
    flagged: int
    flagged_rate: float
    mean_score: float
    latency_ms: float


class BatchScoreResponse(BaseModel):
    results: list[ScoreResult]
    summary: BatchSummary


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    model_loaded: bool
    model_version: str | None = None
    threshold: float | None = None
    detail: str | None = None


class ModelInfoResponse(BaseModel):
    model_version: str
    trained_at: str | None = None
    threshold: float
    feature_count: int
    features: dict[str, Any] | None = None
    metrics: dict[str, Any] | None = None
    dataset: dict[str, Any] | None = None
    cost_model: dict[str, Any] | None = None
    threshold_tuning: dict[str, Any] | None = None
    feature_importance_gain: list[dict[str, Any]] | None = None
    training: dict[str, Any] | None = None
    probability_calibration: str | None = None
