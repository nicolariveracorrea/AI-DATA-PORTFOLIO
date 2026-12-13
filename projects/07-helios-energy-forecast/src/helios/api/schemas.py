"""Esquemas Pydantic de la API de pronóstico."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ForecastPoint(BaseModel):
    timestamp: datetime
    consumption_kwh: float = Field(..., ge=0, description="Consumo horario regional en kWh")


class ForecastResponse(BaseModel):
    service: str = "helios-energy-forecast"
    region: str
    region_label: str
    unit: str = "kWh/h"
    model_version: str
    generated_at: datetime
    as_of: datetime
    horizon_hours: int
    forecast: list[ForecastPoint]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str = "helios-energy-forecast"
    version: str
    tensorflow: bool
    model_regions: list[str]
    detail: str | None = None


class ServiceInfo(BaseModel):
    service: str
    version: str
    docs: str
    endpoints: list[str]
