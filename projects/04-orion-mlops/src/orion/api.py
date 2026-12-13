"""API FastAPI de scoring: /health, /ready, /model, /predict y /predict/batch."""

from __future__ import annotations

import logging
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from orion import __version__
from orion.config import Settings
from orion.features import build_input_frame, feature_schema
from orion.logging_config import configure_logging
from orion.schemas import (
    BatchPredictionRequest,
    BatchPredictionResponse,
    CustomerFeatures,
    HealthResponse,
    ModelInfoResponse,
    PredictionResponse,
)
from orion.serving import ModelBundle, ModelLoadError, load_model_with_fallback

logger = logging.getLogger("orion.api")


def _risk_band(probability: float, threshold: float) -> str:
    if probability >= threshold:
        return "high"
    if probability >= threshold / 2:
        return "medium"
    return "low"


def _require_auth(request: Request) -> None:
    settings: Settings = request.app.state.settings
    if not settings.api_token:
        return
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(token, settings.api_token):
        raise HTTPException(
            status_code=401,
            detail="token Bearer ausente o inválido",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _require_bundle(request: Request) -> ModelBundle:
    bundle: ModelBundle | None = request.app.state.bundle
    if bundle is None:
        raise HTTPException(
            status_code=503,
            detail="modelo no cargado; revisa /health y los logs de arranque",
        )
    return bundle


def _health_payload(request: Request) -> HealthResponse:
    bundle: ModelBundle | None = request.app.state.bundle
    started_at: float = request.app.state.started_at
    return HealthResponse(
        status="ok" if bundle is not None else "degraded",
        model_loaded=bundle is not None,
        ready=bundle is not None,
        model_version=bundle.version if bundle else None,
        model_source=bundle.source if bundle else None,
        uptime_seconds=round(max(0.0, time.monotonic() - started_at), 3),
    )


def create_app(
    bundle: ModelBundle | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.bundle is None:
            try:
                app.state.bundle = load_model_with_fallback(settings)
                logger.info("Modelo cargado desde %s", app.state.bundle.source)
            except ModelLoadError as exc:
                app.state.model_error = str(exc)
                logger.error("API degradada: %s", exc)
        yield

    app = FastAPI(
        title="ORION Churn Scoring API",
        version=__version__,
        description=(
            "Scoring de churn con modelo scikit-learn versionado en MLflow. "
            "Endpoints de salud y predicción con validación Pydantic."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.bundle = bundle
    app.state.model_error = None
    app.state.started_at = time.monotonic()

    @app.middleware("http")
    async def observability_headers(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - start) * 1000:.1f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {"service": "orion-api", "version": __version__, "docs": "/docs"}

    @app.get("/health", response_model=HealthResponse)
    def health(request: Request) -> HealthResponse:
        """Liveness: responde 200 incluso sin modelo, para no reiniciar en bucle."""
        return _health_payload(request)

    @app.get(
        "/ready",
        response_model=HealthResponse,
        responses={503: {"model": HealthResponse}},
    )
    def ready(request: Request, response: Response) -> HealthResponse:
        payload = _health_payload(request)
        if not payload.ready:
            response.status_code = 503
        return payload

    @app.get("/model", response_model=ModelInfoResponse)
    def model_info(request: Request, _: None = Depends(_require_auth)) -> ModelInfoResponse:
        bundle = _require_bundle(request)
        metadata: dict[str, Any] = bundle.metadata
        try:
            threshold = bundle.threshold
        except ModelLoadError as exc:
            logger.error("Metadata de modelo inválida: %s", exc)
            raise HTTPException(status_code=503, detail="metadata de modelo inválida") from exc
        raw_features = metadata.get("features")
        features = feature_schema()
        if isinstance(raw_features, dict):
            normalized = {
                str(key): [str(item) for item in value]
                for key, value in raw_features.items()
                if isinstance(value, list)
            }
            features = normalized or features
        raw_framework = metadata.get("library_versions")
        framework = (
            {str(key): str(value) for key, value in raw_framework.items()}
            if isinstance(raw_framework, dict)
            else {}
        )
        raw_metrics = metadata.get("metrics")
        return ModelInfoResponse(
            name=str(metadata.get("model_name") or settings.registry_name),
            version=bundle.version,
            run_id=metadata.get("run_id"),
            source=bundle.source,
            threshold=threshold,
            trained_at=metadata.get("trained_at"),
            metrics=raw_metrics if isinstance(raw_metrics, dict) else {},
            features=features,
            framework=framework,
        )

    @app.post("/predict", response_model=PredictionResponse)
    def predict(
        payload: CustomerFeatures,
        request: Request,
        _: None = Depends(_require_auth),
    ) -> PredictionResponse:
        bundle = _require_bundle(request)
        frame = build_input_frame([payload.model_dump()])
        try:
            threshold = bundle.threshold
            probability = float(bundle.predict_positive(frame)[0])
        except ModelLoadError as exc:
            logger.error("Inferencia falló: %s", exc)
            raise HTTPException(status_code=500, detail="inferencia falló") from exc
        return PredictionResponse(
            customer_id=payload.customer_id,
            churn_probability=round(probability, 6),
            churn_prediction=probability >= threshold,
            risk_band=_risk_band(probability, threshold),
            threshold=threshold,
            model_version=bundle.version,
        )

    @app.post("/predict/batch", response_model=BatchPredictionResponse)
    def predict_batch(
        payload: BatchPredictionRequest,
        request: Request,
        _: None = Depends(_require_auth),
    ) -> BatchPredictionResponse:
        bundle = _require_bundle(request)
        if len(payload.records) > settings.max_batch_size:
            raise HTTPException(
                status_code=413,
                detail=f"lote excede MAX_BATCH_SIZE={settings.max_batch_size}",
            )
        frame = build_input_frame([record.model_dump() for record in payload.records])
        try:
            threshold = bundle.threshold
            probabilities = bundle.predict_positive(frame)
        except ModelLoadError as exc:
            logger.error("Inferencia batch falló: %s", exc)
            raise HTTPException(status_code=500, detail="inferencia falló") from exc
        predictions = [
            PredictionResponse(
                customer_id=record.customer_id,
                churn_probability=round(float(probability), 6),
                churn_prediction=float(probability) >= threshold,
                risk_band=_risk_band(float(probability), threshold),
                threshold=threshold,
                model_version=bundle.version,
            )
            for record, probability in zip(payload.records, probabilities, strict=True)
        ]
        return BatchPredictionResponse(count=len(predictions), predictions=predictions)

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        headers = dict(exc.headers or {})
        headers.setdefault("Cache-Control", "no-store")
        return JSONResponse(
            status_code=exc.status_code, content={"detail": exc.detail}, headers=headers
        )

    return app


app = create_app()


def main() -> None:
    settings = Settings.from_env()
    configure_logging(settings.log_level)
    logger.info("Iniciando ORION API en http://%s:%s", settings.api_host, settings.api_port)
    uvicorn.run(
        app, host=settings.api_host, port=settings.api_port, log_level=settings.log_level.lower()
    )


if __name__ == "__main__":
    main()
