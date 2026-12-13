from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.answering import ExtractiveAnswerer
from app.api import create_app
from app.chunking import chunk_text
from app.config import BASE_DIR, Settings
from app.embeddings import HashEmbedder
from app.ingest import Ingestor
from app.retriever import QueryService
from app.store import PgVectorStore

TEST_DSN = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.integration

if not TEST_DSN:
    pytest.skip(
        "Define TEST_DATABASE_URL para ejecutar el test pgvector real",
        allow_module_level=True,
    )

DOCS_DIR = BASE_DIR / "data" / "docs"


@pytest.fixture(scope="module")
def pgsettings() -> Iterator[tuple[Settings, PgVectorStore]]:
    assert TEST_DSN is not None
    settings = Settings(
        environment="integration",
        database_url=TEST_DSN,
        store_backend="pgvector",
        docs_dir=DOCS_DIR,
        embedding_backend="hash",
        chunk_size=700,
        chunk_overlap=100,
        min_similarity=0.12,
        rate_limit_per_minute=1000,
        ingest_rate_limit_per_minute=1000,
        answer_backend="extractive",
    )
    store = PgVectorStore(
        settings.database_url,
        dimension=384,
        schema_path=settings.schema_path,
    )
    store.ensure_schema()
    store.ensure_schema()
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute("TRUNCATE TABLE rag_chunks, rag_documents")
    yield settings, store
    with psycopg.connect(TEST_DSN) as connection:
        connection.execute("TRUNCATE TABLE rag_chunks, rag_documents")


@pytest.fixture(scope="module")
def pgcorpus(pgsettings) -> tuple[Settings, PgVectorStore]:
    settings, store = pgsettings
    result = Ingestor(store, HashEmbedder(), settings).run()
    assert result.documents_indexed == 8
    assert result.chunks_indexed > 0
    return settings, store


def test_schema_dimension_and_hnsw_index(pgsettings) -> None:
    _, store = pgsettings
    with psycopg.connect(store._dsn) as connection:  # noqa: SLF001 - test de esquema
        dimension = connection.execute(
            """
            SELECT format_type(atttypid, atttypmod)
            FROM pg_attribute
            WHERE attrelid = 'rag_chunks'::regclass AND attname = 'embedding'
            """
        ).fetchone()[0]
        index = connection.execute(
            """
            SELECT indexdef FROM pg_indexes
            WHERE tablename = 'rag_chunks'
              AND indexname = 'rag_chunks_embedding_hnsw_idx'
            """
        ).fetchone()
    assert dimension == "vector(384)"
    assert index is not None
    assert "hnsw" in index[0].lower()
    assert "vector_cosine_ops" in index[0]


def test_pg_ingest_search_and_query(pgcorpus) -> None:
    settings, store = pgcorpus
    documents = store.list_documents()
    assert len(documents) == 8
    assert store.count_chunks() > 0
    assert all(document.chunk_count > 0 for document in documents)

    embedder = HashEmbedder()
    hits = store.search(embedder.embed_query("vacaciones días antigüedad"), 4)
    assert hits
    assert hits[0].chunk.doc_id in {"01-vacaciones-y-permisos", "08-onboarding-capacitacion"}

    query_service = QueryService(store, embedder, ExtractiveAnswerer(), settings)
    response = query_service.query(
        "¿Cuántos días hábiles de vacaciones corresponden después de tres años?"
    )
    assert response.grounded is True
    assert response.citations
    assert response.citations[0].doc_id == "01-vacaciones-y-permisos"
    assert "20 días" in response.answer


def test_pg_incremental_is_idempotent(pgcorpus, pgsettings) -> None:
    settings, store = pgsettings
    before = store.count_chunks()
    result = Ingestor(store, HashEmbedder(), settings).run()
    assert result.documents_skipped == 8
    assert result.chunks_indexed == 0
    assert store.count_chunks() == before

    forced = Ingestor(store, HashEmbedder(), settings).run(force=True)
    assert forced.documents_indexed == 8
    assert store.count_chunks() == before


def test_pg_api_health_and_query(pgcorpus) -> None:
    settings, store = pgcorpus
    app = create_app(
        replace(settings, rate_limit_per_minute=1000),
        store=store,
        embedder=HashEmbedder(),
        answerer=ExtractiveAnswerer(),
    )
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["status"] == "ok"
        assert health["documents"] == 8
        query = client.post(
            "/query",
            json={"question": "¿En cuánto tiempo debo reportar un incidente de seguridad?"},
        )
        assert query.status_code == 200
        payload = query.json()
        assert payload["grounded"] is True
        assert payload["citations"][0]["doc_id"] == "04-seguridad-informacion"


def test_chunk_text_dimension_contract() -> None:
    chunks = chunk_text(
        text="# T\n\n" + "Contenido de prueba. " * 100,
        doc_id="t",
        title="T",
        source_path="t.md",
        chunk_size=700,
        chunk_overlap=100,
    )
    assert chunks
    assert all(len(chunk.content) <= 700 for chunk in chunks)
