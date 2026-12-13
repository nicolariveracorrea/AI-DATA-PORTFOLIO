from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.answering import AnswererError, ExtractiveAnswerer
from app.api import create_app
from app.embeddings import HashEmbedder
from app.store import InMemoryVectorStore, SearchHit, StoreError


class FakeStore:
    def __init__(self, hits: list[SearchHit] | None = None, *, healthy: bool = True) -> None:
        self.hits = hits or []
        self.healthy = healthy
        self.last_top_k: int | None = None

    def ensure_schema(self) -> None:
        return None

    def ping(self) -> bool:
        return self.healthy

    def list_documents(self):
        return []

    def count_chunks(self) -> int:
        return 0

    def get_document_checksum(self, doc_id: str):
        return None

    def search(self, query_embedding, top_k: int) -> list[SearchHit]:
        self.last_top_k = top_k
        return self.hits[:top_k]


class FailingStore(FakeStore):
    def search(self, query_embedding, top_k: int) -> list[SearchHit]:
        raise StoreError("caída simulada")


class ExplodingAnswerer:
    name = "exploding"

    def answer(self, question, hits, *, max_context_chars=4500):
        raise AnswererError("fallo simulado")


def canned_hit(chunk_factory, *, score: float = 0.9) -> SearchHit:
    return SearchHit(
        chunk=chunk_factory(
            doc_id="01-vacaciones-y-permisos",
            document="Política de vacaciones y permisos",
            content=(
                "Vacaciones anuales\n\nA partir del tercer año corresponden 20 días "
                "hábiles de vacaciones por año."
            ),
            section="Vacaciones anuales",
            source_path="01-vacaciones-y-permisos.md",
        ),
        score=score,
    )


def test_health_and_documents(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    payload = health.json()
    assert payload["status"] == "ok"
    assert payload["database"] is True
    assert payload["documents"] == 8
    assert payload["chunks"] > 0
    assert payload["embedding_backend"] == "hash"
    assert payload["answer_backend"] == "extractive"

    documents = client.get("/documents")
    assert documents.status_code == 200
    body = documents.json()
    assert body["total_documents"] == 8
    assert body["total_chunks"] == payload["chunks"]
    assert all(item["chunk_count"] > 0 for item in body["documents"])


def test_query_endpoint_with_real_in_memory_pipeline(client: TestClient) -> None:
    response = client.post(
        "/query",
        json={
            "question": "¿Cuántos días hábiles de vacaciones corresponden después de tres años?",
            "top_k": 4,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["grounded"] is True
    assert payload["citations"]
    assert payload["citations"][0]["doc_id"] == "01-vacaciones-y-permisos"
    assert "[1]" in payload["answer"]
    assert payload["top_k"] == 4


def test_query_endpoint_refuses_without_context(client: TestClient) -> None:
    response = client.post(
        "/query",
        json={"question": "¿Cuál es la política de estacionamiento para bicicletas eléctricas?"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["grounded"] is False
    assert payload["citations"] == []
    assert payload["refusal_reason"] in {
        "sin_contexto_relevante",
        "sin_evidencia_textual",
    }
    assert "No encuentro" in payload["answer"]


@pytest.mark.parametrize(
    "payload",
    [
        {"question": "  "},
        {"question": "abc", "top_k": 0},
        {"question": "abc", "top_k": 11},
        {"question": "abc", "extra": "no permitido"},
        {"question": "x" * 1001},
        {},
    ],
)
def test_query_validation(client: TestClient, payload: dict) -> None:
    response = client.post("/query", json=payload)
    assert response.status_code == 422


def test_fake_retriever_is_used_by_api(settings, chunk_factory) -> None:
    store = FakeStore([canned_hit(chunk_factory)])
    app = create_app(
        settings,
        store=store,
        embedder=HashEmbedder(),
        answerer=ExtractiveAnswerer(),
    )
    with TestClient(app) as test_client:
        response = test_client.post(
            "/query",
            json={"question": "¿Cuántos días de vacaciones después de tres años?", "top_k": 2},
        )
    assert response.status_code == 200
    assert response.json()["grounded"] is True
    assert store.last_top_k == 2


def test_api_key_protects_data_endpoints(settings) -> None:
    secured = replace(settings, api_key="clave-secreta")
    app = create_app(
        secured,
        store=InMemoryVectorStore(),
        embedder=HashEmbedder(),
        answerer=ExtractiveAnswerer(),
    )
    with TestClient(app) as test_client:
        assert test_client.get("/health").status_code == 200
        assert test_client.get("/documents").status_code == 401
        assert test_client.get("/documents", headers={"X-API-Key": "incorrecta"}).status_code == 401
        assert test_client.get("/documents", headers={"X-API-Key": "clave-secreta"}).status_code == 200
        assert test_client.post("/query", json={"question": "¿Vacaciones?"}).status_code == 401
        assert (
            test_client.post(
                "/query",
                json={"question": "¿Vacaciones?"},
                headers={"X-API-Key": "clave-secreta"},
            ).status_code
            == 200
        )


def test_query_rate_limit(settings) -> None:
    limited = replace(settings, rate_limit_per_minute=1)
    app = create_app(
        limited,
        store=InMemoryVectorStore(),
        embedder=HashEmbedder(),
        answerer=ExtractiveAnswerer(),
    )
    with TestClient(app) as test_client:
        first = test_client.post("/query", json={"question": "¿Vacaciones?"})
        second = test_client.post("/query", json={"question": "¿Vacaciones?"})
    assert first.status_code == 200
    assert second.status_code == 429


def test_degraded_health(settings) -> None:
    app = create_app(
        settings,
        store=FakeStore(healthy=False),
        embedder=HashEmbedder(),
        answerer=ExtractiveAnswerer(),
    )
    with TestClient(app) as test_client:
        response = test_client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] is False
    assert response.json()["detail"]


def test_store_and_answerer_errors_are_mapped(settings, chunk_factory) -> None:
    failing = create_app(
        settings,
        store=FailingStore(),
        embedder=HashEmbedder(),
        answerer=ExtractiveAnswerer(),
    )
    with TestClient(failing) as test_client:
        response = test_client.post("/query", json={"question": "¿Vacaciones?"})
    assert response.status_code == 503

    exploding = create_app(
        settings,
        store=FakeStore([canned_hit(chunk_factory)]),
        embedder=HashEmbedder(),
        answerer=ExplodingAnswerer(),
    )
    with TestClient(exploding) as test_client:
        response = test_client.post("/query", json={"question": "¿Vacaciones?"})
    assert response.status_code == 502


def test_ingest_endpoint_and_documents(settings, tmp_docs: Path, chunk_factory) -> None:
    (tmp_docs / "sub").mkdir()
    (tmp_docs / "politica.md").write_text(
        "# Política de prueba\n\n## Vacaciones\n\nLas vacaciones otorgan 20 días hábiles.",
        encoding="utf-8",
    )
    (tmp_docs / "sub" / "otra.md").write_text(
        "# Otra\n\nContenido secundario sobre viajes.", encoding="utf-8"
    )
    configured = replace(settings, docs_dir=tmp_docs)
    store = InMemoryVectorStore()
    app = create_app(
        configured,
        store=store,
        embedder=HashEmbedder(),
        answerer=ExtractiveAnswerer(),
    )
    with TestClient(app) as test_client:
        response = test_client.post("/ingest", json={"force": False})
        assert response.status_code == 200
        body = response.json()
        assert body["documents_seen"] == 2
        assert body["documents_indexed"] == 2
        assert body["chunks_indexed"] == 2

        documents = test_client.get("/documents").json()
        assert documents["total_documents"] == 2

        traversal = test_client.post("/ingest", json={"subdir": "../fuera"})
        assert traversal.status_code == 422

        prune_with_subdir = test_client.post(
            "/ingest", json={"subdir": "sub", "prune": True}
        )
        assert prune_with_subdir.status_code == 400


def test_static_ui_and_security_headers(client: TestClient) -> None:
    root = client.get("/")
    assert root.status_code == 200
    assert "text/html" in root.headers["content-type"]
    assert "VECTOR" in root.text
    assert "default-src 'self'" in root.headers["content-security-policy"]
    assert root.headers["x-content-type-options"] == "nosniff"
    assert root.headers["x-frame-options"] == "DENY"

    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "text/javascript" in script.headers["content-type"]

    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "cdn.jsdelivr.net" in docs.headers["content-security-policy"]
