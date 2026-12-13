"""Aplicación FastAPI de HELIOS."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query

from .. import __version__
from ..config import Settings, load_settings
from ..domain import get_region
from ..forecast import ModelUnavailableError
from ..registry import ModelRegistry
from .schemas import ForecastPoint, ForecastResponse, HealthResponse, ServiceInfo

logger = logging.getLogger("helios.api")
SERVICE_NAME = "helios-energy-forecast"


def _registry_status(registry: Any) -> dict[str, Any]:
    if hasattr(registry, "status"):
        return registry.status()
    return {
        "status": "ok" if getattr(registry, "regions", []) else "degraded",
        "regions": list(getattr(registry, "regions", [])),
        "tensorflow": True,
        "detail": None,
    }


def create_app(
    registry: Any | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    """Factory testeable: permite inyectar un registry stub sin TensorFlow."""

    settings = settings or load_settings()
    registry = registry if registry is not None else ModelRegistry(settings.model_dir)

    app = FastAPI(
        title="HELIOS — Pronóstico de consumo energético",
        description=(
            "API de pronóstico horario regional entrenado con TensorFlow/Keras. "
            "Los datos son sintéticos; no representan un operador real."
        ),
        version=__version__,
    )
    app.state.settings = settings
    app.state.registry = registry

    @app.get("/", response_model=ServiceInfo)
    def root() -> ServiceInfo:
        return ServiceInfo(
            service=SERVICE_NAME,
            version=__version__,
            docs="/docs",
            endpoints=["/health", "/forecast?region=<region>&hours=<24-168>"],
        )

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        status = _registry_status(registry)
        return HealthResponse(
            status=status.get("status", "degraded"),
            version=__version__,
            tensorflow=bool(status.get("tensorflow", False)),
            model_regions=list(status.get("regions", [])),
            detail=status.get("detail"),
        )

    @app.get("/forecast", response_model=ForecastResponse)
    def forecast(
        region: str = Query(..., min_length=1, description="Región, p. ej. centro"),
        hours: int = Query(
            24,
            ge=24,
            le=168,
            description="Horizonte en horas (24 a 168)",
        ),
    ) -> ForecastResponse:
        region_key = region.strip().lower()
        if region_key not in settings.regions:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Región desconocida: {region!r}. "
                    f"Regiones válidas: {list(settings.regions)}"
                ),
            )
        try:
            result = registry.forecast(region_key, hours)
        except ModelUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Fallo inesperado generando forecast para %s", region_key)
            raise HTTPException(
                status_code=500,
                detail="Error interno generando el pronóstico. Revisa los logs.",
            ) from exc

        points = [
            ForecastPoint(timestamp=point["timestamp"], consumption_kwh=point["consumption_kwh"])
            for point in result.points
        ]
        if not points:
            raise HTTPException(
                status_code=503,
                detail="El modelo no devolvió puntos de pronóstico.",
            )
        if len(points) != hours:
            raise HTTPException(
                status_code=500,
                detail=(
                    f"El modelo devolvió {len(points)} horas y se solicitaron {hours}."
                ),
            )

        return ForecastResponse(
            region=result.region,
            region_label=get_region(result.region).label,
            model_version=result.model_version,
            generated_at=datetime.now(timezone.utc),
            as_of=datetime.fromisoformat(result.as_of),
            horizon_hours=len(points),
            forecast=points,
        )

    return app


app = create_app()
