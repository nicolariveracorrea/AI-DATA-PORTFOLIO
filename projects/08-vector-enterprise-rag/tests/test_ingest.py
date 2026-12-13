from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from app.embeddings import HashEmbedder
from app.ingest import Ingestor, IngestPathError, result_as_dict
from app.store import InMemoryVectorStore


def make_ingestor(
    docs: Path,
    settings,
    *,
    chunk_size: int = 300,
    chunk_overlap: int = 40,
) -> tuple[Ingestor, InMemoryVectorStore, HashEmbedder]:
    configured = replace(
        settings,
        docs_dir=docs,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    store = InMemoryVectorStore()
    embedder = HashEmbedder()
    return Ingestor(store, embedder, configured), store, embedder


def write_doc(path: Path, title: str, body: str) -> None:
    path.write_text(f"# {title}\n\n{body}\n", encoding="utf-8")


def test_ingest_is_incremental_and_force_reindexes(tmp_docs: Path, settings) -> None:
    write_doc(tmp_docs / "uno.md", "Uno", "Contenido sobre vacaciones y días libres. " * 10)
    write_doc(tmp_docs / "dos.txt", "Dos", "Contenido sobre viajes y hoteles. " * 10)
    ingestor, store, _ = make_ingestor(tmp_docs, settings)

    first = ingestor.run()
    assert first.documents_seen == 2
    assert first.documents_indexed == 2
    assert first.documents_skipped == 0
    assert first.chunks_indexed > 0
    assert len(store.list_documents()) == 2
    assert result_as_dict(first)["chunks_indexed"] == first.chunks_indexed

    second = ingestor.run()
    assert second.documents_indexed == 0
    assert second.documents_skipped == 2
    assert second.chunks_indexed == 0

    (tmp_docs / "uno.md").write_text("# Uno\n\nNuevo contenido de viajes.\n", encoding="utf-8")
    third = ingestor.run()
    assert third.documents_indexed == 1
    assert third.documents_skipped == 1

    forced = ingestor.run(force=True)
    assert forced.documents_indexed == 2
    assert forced.documents_skipped == 0


def test_ingest_subdir_and_prune(tmp_docs: Path, settings) -> None:
    (tmp_docs / "sub").mkdir()
    write_doc(tmp_docs / "raiz.md", "Raíz", "Contenido de seguridad. " * 10)
    write_doc(tmp_docs / "sub" / "hijo.md", "Hijo", "Contenido de viajes. " * 10)
    ingestor, store, _ = make_ingestor(tmp_docs, settings)

    sub = ingestor.run(subdir="sub")
    assert sub.documents_seen == 1
    assert [document.doc_id for document in store.list_documents()] == ["hijo"]

    with pytest.raises(IngestPathError):
        ingestor.run(subdir="sub", prune=True)

    complete = ingestor.run(prune=True)
    assert complete.documents_skipped == 1
    assert complete.documents_pruned == 0
    assert {document.doc_id for document in store.list_documents()} == {"hijo", "raiz"}

    (tmp_docs / "raiz.md").unlink()
    pruned = ingestor.run(prune=True)
    assert pruned.documents_pruned == 1
    assert [document.doc_id for document in store.list_documents()] == ["hijo"]


def test_ingest_path_security(tmp_docs: Path, settings, tmp_path: Path) -> None:
    ingestor, _, _ = make_ingestor(tmp_docs, settings)
    with pytest.raises(IngestPathError):
        ingestor.run(subdir="../fuera")
    with pytest.raises(IngestPathError):
        ingestor.run(subdir="no-existe")

    outside = tmp_path / "secreto.md"
    write_doc(outside, "Secreto", "No debe indexarse.")
    link = tmp_docs / "enlace.md"
    link.symlink_to(outside)
    result = ingestor.run()
    assert result.documents_seen == 0


def test_duplicate_doc_ids_are_rejected(tmp_docs: Path, settings) -> None:
    (tmp_docs / "a").mkdir()
    (tmp_docs / "b").mkdir()
    write_doc(tmp_docs / "a" / "misma.md", "A", "Contenido A")
    write_doc(tmp_docs / "b" / "misma.md", "B", "Contenido B")
    ingestor, _, _ = make_ingestor(tmp_docs, settings)
    with pytest.raises(IngestPathError):
        ingestor.run()


def test_subdir_ingest_cannot_overwrite_collision_outside(tmp_docs: Path, settings) -> None:
    (tmp_docs / "a").mkdir()
    (tmp_docs / "b").mkdir()
    write_doc(tmp_docs / "a" / "misma.md", "A", "Contenido A.")
    write_doc(tmp_docs / "b" / "misma.md", "B", "Contenido B.")
    ingestor, store, _ = make_ingestor(tmp_docs, settings)
    ingestor.run(subdir="a")
    before = store.get_document_checksum("misma")
    with pytest.raises(IngestPathError):
        ingestor.run(subdir="b")
    assert store.get_document_checksum("misma") == before
    assert store.list_documents()[0].source_path == "a/misma.md"


def test_empty_documents_are_counted_and_removed(tmp_docs: Path, settings) -> None:
    path = tmp_docs / "vacio.md"
    path.write_text("---\ntitle: Vacío\n---\n\n", encoding="utf-8")
    ingestor, store, _ = make_ingestor(tmp_docs, settings)
    result = ingestor.run()
    assert result.documents_seen == 1
    assert result.documents_empty == 1
    assert result.documents_indexed == 0
    assert store.list_documents() == []


def test_missing_docs_dir_raises(tmp_path: Path, settings) -> None:
    ingestor, _, _ = make_ingestor(tmp_path / "no-existe", settings)
    with pytest.raises(IngestPathError):
        ingestor.run()
