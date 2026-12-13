"""FastAPI scoring service.

The API is independent of Kafka: it starts (degraded) when no model artifact
exists and returns 503 from scoring endpoints until `make train` has run.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from fastapi import FastAPI, HTTPException, Request

from .. import __version__
from ..config import load_settings
from ..model import ModelLoadError, SentinelModel
from ..scoring import risk_level
from .schemas import (
    BatchScoreRequest,
    BatchScoreResponse,
    BatchSummary,
    HealthResponse,
    ModelInfoResponse,
    ScoreResponse,
    ScoreResult,
    TransactionRequest,
)

logger = logging.getLogger("sentinel.api")


class Scorer(Protocol):
    model_version: str
    threshold: float

    def predict_proba(
        self, records: Sequence[Mapping[str, Any]]
    ) -> list[float]: ...

    def info(self) -> dict[str, Any]: ...


def _get_scorer(request: Request) -> Scorer:
    scorer = request.app.state.scorer
    if scorer is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "model_not_loaded",
                "message": "No model artifact loaded. Run 'make train' and restart the API.",
            },
        )
    return scorer


def _build_results(
    scorer: Scorer, transactions: Sequence[TransactionRequest]
) -> list[ScoreResult]:
    scores = scorer.predict_proba([transaction.to_features() for transaction in transactions])
    if len(scores) != len(transactions):
        raise RuntimeError("scorer returned an unexpected number of scores")
    results: list[ScoreResult] = []
    for transaction, score in zip(transactions, scores, strict=True):
        bounded = float(np.clip(score, 0.0, 1.0))
        results.append(
            ScoreResult(
                transaction_id=transaction.transaction_id,
                fraud_probability=bounded,
                is_fraud=bounded >= scorer.threshold,
                threshold=scorer.threshold,
                risk_level=risk_level(bounded, scorer.threshold),
                model_version=scorer.model_version,
            )
        )
    return results


def create_app(
    scorer: Scorer | None = None,
    model_dir: Path | str | None = None,
) -> FastAPI:
    settings = load_settings()
    if model_dir is not None:
        settings = replace(settings, model_dir=Path(model_dir))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.scorer is None:
            try:
                app.state.scorer = SentinelModel.load(settings.model_dir)
                app.state.model_error = None
                logger.info(
                    "model_loaded version=%s threshold=%.6f dir=%s",
                    app.state.scorer.model_version,
                    app.state.scorer.threshold,
                    settings.model_dir,
                )
            except ModelLoadError as exc:
                app.state.model_error = str(exc)
                logger.warning("model_unavailable detail=%s", exc)
            except Exception as exc:  # keep the API alive in degraded mode
                app.state.model_error = "unexpected error while loading the model"
                logger.exception("model_load_failed error=%s", type(exc).__name__)
        yield

    app = FastAPI(
        title="SENTINEL Fraud Scoring API",
        version=__version__,
        description=(
            "Synthetic fraud detection demo. Scores are ranking inputs with a "
            "cost-tuned decision threshold; they are not calibrated probabilities."
        ),
        lifespan=lifespan,
    )
    app.state.scorer = scorer
    app.state.model_error = None if scorer is not None else "model not loaded yet"
    app.state.max_batch_size = settings.max_batch_size

    @app.get("/health", response_model=HealthResponse, tags=["ops"])
    def health(request: Request) -> HealthResponse:
        current = request.app.state.scorer
        if current is None:
            return HealthResponse(
                status="degraded",
                model_loaded=False,
                detail=request.app.state.model_error or "model not loaded",
            )
        return HealthResponse(
            status="ok",
            model_loaded=True,
            model_version=current.model_version,
            threshold=current.threshold,
        )

    @app.get("/model", response_model=ModelInfoResponse, tags=["ops"])
    def model_info(request: Request) -> dict[str, Any]:
        current = _get_scorer(request)
        return current.info()

    @app.post("/score", response_model=ScoreResponse, tags=["scoring"])
    def score(
        transaction: TransactionRequest, request: Request
    ) -> ScoreResponse:
        current = _get_scorer(request)
        started = time.perf_counter()
        try:
            result = _build_results(current, [transaction])[0]
        except Exception as exc:
            logger.exception("scoring_failed")
            raise HTTPException(
                status_code=500, detail="Scoring failed due to an internal error."
            ) from exc
        latency_ms = (time.perf_counter() - started) * 1000.0
        return ScoreResponse(**result.model_dump(), latency_ms=round(latency_ms, 3))

    @app.post("/score/batch", response_model=BatchScoreResponse, tags=["scoring"])
    def score_batch(
        payload: BatchScoreRequest, request: Request
    ) -> BatchScoreResponse:
        current = _get_scorer(request)
        if len(payload.transactions) > request.app.state.max_batch_size:
            raise HTTPException(
                status_code=413,
                detail=(
                    "Batch size exceeds SENTINEL_MAX_BATCH_SIZE="
                    f"{request.app.state.max_batch_size}."
                ),
            )
        started = time.perf_counter()
        try:
            results = _build_results(current, payload.transactions)
        except Exception as exc:
            logger.exception("batch_scoring_failed")
            raise HTTPException(
                status_code=500, detail="Scoring failed due to an internal error."
            ) from exc
        latency_ms = (time.perf_counter() - started) * 1000.0
        flagged = sum(1 for result in results if result.is_fraud)
        summary = BatchSummary(
            count=len(results),
            flagged=flagged,
            flagged_rate=round(flagged / len(results), 6),
            mean_score=round(float(np.mean([r.fraud_probability for r in results])), 6),
            latency_ms=round(latency_ms, 3),
        )
        return BatchScoreResponse(results=results, summary=summary)

    return app


app = create_app()
