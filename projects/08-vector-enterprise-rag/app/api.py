"""API FastAPI de VECTOR."""

from __future__ import annotations

import hmac
import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.answering import Answerer, AnswererError, build_answerer
from app.chunking import DocumentError
from app.config import Settings, get_settings
from app.embeddings import Embedder, EmbeddingError, build_embedder
from app.ingest import Ingestor, IngestPathError, result_as_dict
from app.ratelimit import SlidingWindowRateLimiter
from app.retriever import QueryService
from app.schemas import (
    DocumentInfo,
    DocumentsResponse,
    HealthResponse,
    IngestRequest,
    IngestResponse,
    QueryRequest,
    QueryResponse,
)
from app.store import StoreError, VectorStore, build_store

logger = logging.getLogger(__name__)


@dataclass
class AppServices:
    settings: Settings
    store: VectorStore
    embedder: Embedder
    answerer: Answerer
    query_service: QueryService
    ingestor: Ingestor
    query_limiter: SlidingWindowRateLimiter
    ingest_limiter: SlidingWindowRateLimiter
    ingest_lock: threading.Lock


def create_app(
    settings: Settings | None = None,
    *,
    store: VectorStore | None = None,
    embedder: Embedder | None = None,
    answerer: Answerer | None = None,
) -> FastAPI:
    """Crea la app; permite inyectar fake store/embedder/answerer en tests."""
    settings = settings or get_settings()
    concrete_store = store or build_store(settings)
    concrete_embedder = embedder or build_embedder(settings)
    concrete_answerer = answerer or build_answerer(settings)

    services = AppServices(
        settings=settings,
        store=concrete_store,
        embedder=concrete_embedder,
        answerer=concrete_answerer,
        query_service=QueryService(
            concrete_store, concrete_embedder, concrete_answerer, settings
        ),
        ingestor=Ingestor(concrete_store, concrete_embedder, settings),
        query_limiter=SlidingWindowRateLimiter(settings.rate_limit_per_minute),
        ingest_limiter=SlidingWindowRateLimiter(settings.ingest_rate_limit_per_minute),
        ingest_lock=threading.Lock(),
    )

    docs_enabled = settings.environment != "production"
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "Asistente RAG sobre políticas internas con recuperación vectorial, "
            "citas y abstención cuando no hay evidencia suficiente."
        ),
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.services = services
    app.state.startup_error = None

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        try:
            await run_in_threadpool(concrete_store.ensure_schema)
        except Exception as exc:  # la app queda degradada, /health lo refleja
            app_instance.state.startup_error = "No se pudo inicializar el almacén"
            logger.exception("Fallo inicializando el almacén: %s", exc)
        if settings.auto_ingest:
            try:
                await run_in_threadpool(services.ingestor.run)
            except Exception as exc:
                app_instance.state.startup_error = "No se pudo ejecutar la ingesta inicial"
                logger.exception("Fallo en la ingesta inicial: %s", exc)
        yield

    app.router.lifespan_context = lifespan

    def require_api_key(
        x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    ) -> None:
        expected = settings.api_key
        if expected is None:
            return
        if x_api_key is None or not hmac.compare_digest(
            x_api_key.encode("utf-8"), expected.encode("utf-8")
        ):
            raise HTTPException(
                status_code=401,
                detail="API key inválida o ausente",
                headers={"WWW-Authenticate": "X-API-Key"},
            )

    def client_key(request: Request) -> str:
        return request.client.host if request.client else "desconocido"

    def query_rate_limit(request: Request) -> None:
        if not services.query_limiter.allow(client_key(request)):
            raise HTTPException(
                status_code=429, detail="Demasiadas consultas; intenta más tarde"
            )

    def ingest_rate_limit(request: Request) -> None:
        if not services.ingest_limiter.allow(client_key(request)):
            raise HTTPException(
                status_code=429, detail="Demasiadas ingestas; intenta más tarde"
            )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        if request.url.path.startswith(("/docs", "/openapi.json")):
            # Swagger UI se sirve desde jsDelivr; solo en entorno no productivo.
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net "
                "'unsafe-inline'; style-src 'self' https://cdn.jsdelivr.net "
                "'unsafe-inline'; img-src 'self' data: https://fastapi.tiangolo.com; "
                "connect-src 'self'; frame-ancestors 'none'"
            )
        else:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'self'"
            )
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response

    @app.get("/health", response_model=HealthResponse, tags=["operación"])
    def health() -> HealthResponse:
        database_ok = False
        documents = 0
        chunks = 0
        detail: str | None = None
        try:
            database_ok = bool(concrete_store.ping())
            if database_ok:
                documents = len(concrete_store.list_documents())
                chunks = int(concrete_store.count_chunks())
            else:
                detail = "Base de datos no disponible"
        except Exception:
            database_ok = False
            detail = "Almacén no inicializado o no disponible"
        if app.state.startup_error and detail is None:
            detail = app.state.startup_error
        return HealthResponse(
            status="ok" if database_ok else "degraded",
            version=__version__,
            environment=settings.environment,
            database=database_ok,
            documents=documents,
            chunks=chunks,
            embedding_backend=settings.embedding_backend,
            embedding_model=(
                settings.embedding_model
                if settings.embedding_backend != "hash"
                else "blake2b-lexical"
            ),
            answer_backend=concrete_answerer.name,
            detail=detail,
        )

    @app.get(
        "/documents",
        response_model=DocumentsResponse,
        tags=["documentos"],
        dependencies=[Depends(require_api_key)],
    )
    def documents() -> DocumentsResponse:
        try:
            stored = concrete_store.list_documents()
        except Exception as exc:
            logger.exception("Error listando documentos: %s", exc)
            raise HTTPException(
                status_code=503, detail="Almacén de documentos no disponible"
            ) from exc
        items = [
            DocumentInfo(
                doc_id=document.doc_id,
                title=document.title,
                source_path=document.source_path,
                checksum=document.checksum,
                chunk_count=document.chunk_count,
                ingested_at=document.ingested_at,
            )
            for document in stored
        ]
        return DocumentsResponse(
            documents=items,
            total_documents=len(items),
            total_chunks=sum(item.chunk_count for item in items),
        )

    @app.post(
        "/query",
        response_model=QueryResponse,
        tags=["consulta"],
        dependencies=[
            Depends(require_api_key),
            Depends(query_rate_limit),
        ],
    )
    def query(payload: QueryRequest) -> QueryResponse:
        try:
            return services.query_service.query(payload.question, payload.top_k)
        except AnswererError as exc:
            logger.warning("Backend de respuesta no disponible: %s", exc)
            raise HTTPException(
                status_code=502, detail="El generador de respuestas no está disponible"
            ) from exc
        except EmbeddingError as exc:
            logger.error("Fallo de embeddings: %s", exc)
            raise HTTPException(
                status_code=503, detail="El modelo de embeddings no está disponible"
            ) from exc
        except (StoreError, RuntimeError) as exc:
            logger.exception("Error en consulta: %s", exc)
            raise HTTPException(
                status_code=503, detail="El almacén vectorial no está disponible"
            ) from exc
        except Exception as exc:
            logger.exception("Error inesperado en consulta: %s", exc)
            raise HTTPException(status_code=500, detail="Error interno") from exc

    @app.post(
        "/ingest",
        response_model=IngestResponse,
        tags=["documentos"],
        dependencies=[
            Depends(require_api_key),
            Depends(ingest_rate_limit),
        ],
    )
    def ingest(payload: IngestRequest) -> IngestResponse:
        if not services.ingest_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="Ya hay una ingesta en curso")
        try:
            result = services.ingestor.run(
                subdir=payload.subdir, force=payload.force, prune=payload.prune
            )
            return IngestResponse(**result_as_dict(result))  # type: ignore[arg-type]
        except (IngestPathError, DocumentError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except EmbeddingError as exc:
            logger.error("Fallo de embeddings en ingesta: %s", exc)
            raise HTTPException(
                status_code=503, detail="El modelo de embeddings no está disponible"
            ) from exc
        except (StoreError, RuntimeError) as exc:
            logger.exception("Error en ingesta: %s", exc)
            raise HTTPException(
                status_code=503, detail="No se pudo completar la ingesta"
            ) from exc
        except Exception as exc:
            logger.exception("Error inesperado en ingesta: %s", exc)
            raise HTTPException(status_code=500, detail="Error interno") from exc
        finally:
            services.ingest_lock.release()

    if settings.web_dir.is_dir():
        app.mount(
            "/static",
            StaticFiles(directory=settings.web_dir),
            name="static",
        )

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        index_path = Path(settings.web_dir) / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=404, detail="UI no instalada")
        return FileResponse(index_path)

    return app


app = create_app()
