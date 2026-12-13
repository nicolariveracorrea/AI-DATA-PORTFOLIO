from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.answering import ExtractiveAnswerer
from app.api import create_app
from app.chunking import DocumentChunk
from app.config import BASE_DIR, Settings
from app.embeddings import HashEmbedder
from app.ingest import Ingestor
from app.store import InMemoryVectorStore

DOCS_DIR = BASE_DIR / "data" / "docs"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        environment="test",
        store_backend="memory",
        database_url="postgresql://vector:vector@localhost:5433/vector",
        docs_dir=DOCS_DIR,
        embedding_backend="hash",
        chunk_size=700,
        chunk_overlap=100,
        default_top_k=4,
        max_top_k=10,
        # Calibrado para el embedder léxico hash; con sentence-transformers se
        # usa 0.20 (ver README).
        min_similarity=0.12,
        rate_limit_per_minute=1000,
        ingest_rate_limit_per_minute=1000,
        answer_backend="extractive",
    )


@pytest.fixture
def embedder() -> HashEmbedder:
    return HashEmbedder(dimension=384)


@pytest.fixture
def store() -> InMemoryVectorStore:
    return InMemoryVectorStore(dimension=384)


@pytest.fixture
def ingestor(
    settings: Settings, store: InMemoryVectorStore, embedder: HashEmbedder
) -> Ingestor:
    return Ingestor(store, embedder, settings)


@pytest.fixture
def populated_store(ingestor: Ingestor, store: InMemoryVectorStore) -> InMemoryVectorStore:
    ingestor.run()
    return store


@pytest.fixture
def client(
    settings: Settings,
    populated_store: InMemoryVectorStore,
    embedder: HashEmbedder,
) -> TestClient:
    app = create_app(
        settings,
        store=populated_store,
        embedder=embedder,
        answerer=ExtractiveAnswerer(),
    )
    with TestClient(app) as test_client:
        yield test_client


def make_chunk(
    *,
    doc_id: str = "doc-1",
    document: str = "Documento",
    chunk_index: int = 0,
    section: str = "Sección",
    content: str = "Contenido de prueba",
    source_path: str = "doc.md",
) -> DocumentChunk:
    return DocumentChunk(
        chunk_id=f"{doc_id}:{chunk_index:03d}",
        doc_id=doc_id,
        document=document,
        source_path=source_path,
        chunk_index=chunk_index,
        section=section,
        content=content,
        content_sha256=f"hash-{doc_id}-{chunk_index}",
    )


@pytest.fixture
def chunk_factory():
    return make_chunk


@pytest.fixture
def tmp_docs(tmp_path: Path) -> Path:
    docs = tmp_path / "docs"
    docs.mkdir()
    return docs
