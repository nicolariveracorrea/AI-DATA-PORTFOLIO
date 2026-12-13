from __future__ import annotations

import pytest

from app.chunking import DocumentChunk
from app.store import (
    DocumentMeta,
    InMemoryVectorStore,
    StoreError,
    build_store,
    cosine_similarity,
)


def meta(doc_id: str = "doc-1", checksum: str = "abc") -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        title="Documento de prueba",
        source_path=f"{doc_id}.md",
        checksum=checksum,
    )


def test_replace_search_and_list(embedder, chunk_factory) -> None:
    store = InMemoryVectorStore(dimension=384)
    chunks = [
        chunk_factory(
            doc_id="doc-1",
            chunk_index=0,
            content="Las vacaciones otorgan 20 días hábiles por año.",
        ),
        chunk_factory(
            doc_id="doc-1",
            chunk_index=1,
            content="Los viajes tienen un límite de hotel de 120 dólares.",
        ),
    ]
    embeddings = embedder.embed_documents([chunk.content for chunk in chunks])
    assert store.replace_document(meta(), chunks, embeddings) == 2
    assert store.count_chunks() == 2
    assert store.get_document_checksum("doc-1") == "abc"

    hits = store.search(embedder.embed_query("¿Cuántos días de vacaciones?"), 1)
    assert len(hits) == 1
    assert hits[0].chunk.chunk_id == "doc-1:000"
    assert hits[0].score > 0

    documents = store.list_documents()
    assert len(documents) == 1
    assert documents[0].chunk_count == 2
    assert documents[0].ingested_at.tzinfo is not None


def test_reindex_replaces_stale_chunks_and_delete(embedder, chunk_factory) -> None:
    store = InMemoryVectorStore(dimension=384)
    old_chunks = [
        chunk_factory(doc_id="doc", chunk_index=index, content=f"viejo {index}")
        for index in range(3)
    ]
    store.replace_document(
        meta("doc"), old_chunks, embedder.embed_documents([c.content for c in old_chunks])
    )
    assert store.count_chunks() == 3

    new_chunk = chunk_factory(doc_id="doc", chunk_index=0, content="nuevo contenido")
    store.replace_document(
        meta("doc", checksum="def"),
        [new_chunk],
        embedder.embed_documents([new_chunk.content]),
    )
    assert store.count_chunks() == 1
    assert store.list_documents()[0].checksum == "def"
    assert store.search(embedder.embed_query("viejo"), 10)[0].chunk.content == "nuevo contenido"

    assert store.delete_document("doc") is True
    assert store.delete_document("doc") is False
    assert store.count_chunks() == 0
    assert store.list_documents() == []


def test_validation_errors(embedder, chunk_factory) -> None:
    store = InMemoryVectorStore(dimension=4)
    chunk = chunk_factory()
    with pytest.raises(ValueError):
        store.replace_document(meta(), [chunk], [[]])
    with pytest.raises(ValueError):
        store.replace_document(meta(), [chunk], [[1.0, 2.0, 3.0, 4.0]] * 2)
    with pytest.raises(ValueError):
        store.replace_document(meta(), [chunk], [[float("nan")] * 4])
    store.replace_document(meta(), [chunk], [[1.0, 0.0, 0.0, 0.0]])
    with pytest.raises(ValueError):
        store.search([1.0, 0.0], 1)
    with pytest.raises(ValueError):
        store.search([1.0, 0.0, 0.0, 0.0], 0)


def test_search_empty_store_and_zero_vector(embedder) -> None:
    store = InMemoryVectorStore(dimension=384)
    assert store.search(embedder.embed_query("vacaciones"), 3) == []
    chunk = DocumentChunk(
        chunk_id="x:000",
        doc_id="x",
        document="X",
        source_path="x.md",
        chunk_index=0,
        section="X",
        content="contenido",
        content_sha256="x",
    )
    store.replace_document(meta("x"), [chunk], [embedder.embed_query("contenido")])
    assert store.search([0.0] * 384, 3) == []


def test_build_store_memory_and_unknown(settings) -> None:
    store = build_store(settings)
    assert isinstance(store, InMemoryVectorStore)
    assert store.dimension == 384
    with pytest.raises(ValueError):
        build_store(type(settings)(store_backend="otro"))


def test_store_helpers() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0
    assert issubclass(StoreError, RuntimeError)
