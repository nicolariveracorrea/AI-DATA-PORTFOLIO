"""Pipeline de ingesta: descubrir → chunking LangChain → embeddings → pgvector."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

from app.chunking import (
    SUPPORTED_SUFFIXES,
    DocumentChunk,
    DocumentError,
    SourceDocument,
    chunk_text,
    read_source,
)
from app.config import Settings, get_settings
from app.embeddings import Embedder, build_embedder
from app.store import DocumentMeta, VectorStore, build_store

logger = logging.getLogger(__name__)


class IngestPathError(ValueError):
    """Ruta de ingesta inválida o fuera del directorio permitido."""


@dataclass(frozen=True)
class IngestResult:
    documents_seen: int
    documents_indexed: int
    documents_skipped: int
    documents_empty: int
    documents_pruned: int
    chunks_indexed: int
    embedding_backend: str
    duration_ms: float


@dataclass(frozen=True)
class _PreparedDocument:
    source: SourceDocument
    chunks: list[DocumentChunk]


class Ingestor:
    """Orquesta ingesta idempotente y acotada al directorio de documentos."""

    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        settings: Settings,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.settings = settings
        self.docs_root = settings.docs_dir.resolve()

    def _target_dir(self, subdir: str) -> Path:
        root = self.docs_root
        if not root.is_dir():
            raise IngestPathError(f"El directorio de documentos no existe: {root}")
        target = (root / subdir).resolve()
        if target != root and root not in target.parents:
            raise IngestPathError("La ruta de ingesta queda fuera de DOCS_DIR")
        if not target.is_dir():
            raise IngestPathError(f"El subdirectorio no existe: {subdir}")
        return target

    def _discover(self, target: Path) -> list[Path]:
        paths: list[Path] = []
        for path in sorted(target.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
                continue
            resolved = path.resolve()
            if resolved != self.docs_root and self.docs_root not in resolved.parents:
                logger.warning("Ignorando archivo fuera de DOCS_DIR: %s", path)
                continue
            paths.append(path)
        return paths

    def _prepare(self, sources: list[SourceDocument]) -> list[_PreparedDocument]:
        prepared: list[_PreparedDocument] = []
        for source in sources:
            chunks = chunk_text(
                text=source.text,
                doc_id=source.doc_id,
                title=source.title,
                source_path=source.source_path,
                chunk_size=self.settings.chunk_size,
                chunk_overlap=self.settings.chunk_overlap,
            )
            prepared.append(_PreparedDocument(source=source, chunks=chunks))
        return prepared

    def run(
        self,
        *,
        subdir: str = "",
        force: bool = False,
        prune: bool = False,
    ) -> IngestResult:
        started = time.perf_counter()
        if prune and subdir:
            raise IngestPathError("prune solo está permitido en una ingesta completa")

        target = self._target_dir(subdir)
        paths = self._discover(target)
        loaded: list[SourceDocument] = []
        for path in paths:
            loaded.append(read_source(path, self.docs_root))

        seen_ids: set[str] = set()
        for source in loaded:
            if source.doc_id in seen_ids:
                raise IngestPathError(
                    f"doc_id duplicado ({source.doc_id}); renombra uno de los archivos"
                )
            seen_ids.add(source.doc_id)

        existing_by_id = {
            document.doc_id: document for document in self.store.list_documents()
        }
        for source in loaded:
            existing = existing_by_id.get(source.doc_id)
            if existing is not None and existing.source_path != source.source_path:
                raise IngestPathError(
                    f"doc_id {source.doc_id!r} ya existe como "
                    f"{existing.source_path!r}; usa nombres de archivo únicos"
                )

        unchanged = {
            source.doc_id
            for source in loaded
            if not force
            and self.store.get_document_checksum(source.doc_id) == source.checksum
        }
        skipped_sources = [source for source in loaded if source.doc_id in unchanged]
        candidates = [source for source in loaded if source.doc_id not in unchanged]
        prepared = self._prepare(candidates)

        chunks_indexed = 0
        indexed = 0
        empty = 0
        for item in prepared:
            if not item.chunks:
                empty += 1
                if self.store.get_document_checksum(item.source.doc_id) is not None:
                    self.store.delete_document(item.source.doc_id)
                continue

            embeddings = self.embedder.embed_documents(
                [chunk.content for chunk in item.chunks]
            )
            if len(embeddings) != len(item.chunks):
                raise RuntimeError(
                    "El embedder devolvió un número de vectores distinto al de chunks"
                )
            document = DocumentMeta(
                doc_id=item.source.doc_id,
                title=item.source.title,
                source_path=item.source.source_path,
                checksum=item.source.checksum,
            )
            count = self.store.replace_document(document, item.chunks, embeddings)
            chunks_indexed += count
            indexed += 1

        pruned = 0
        if prune:
            existing = self.store.list_documents()
            for document in existing:
                if document.doc_id not in seen_ids and self.store.delete_document(
                    document.doc_id
                ):
                    pruned += 1

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        result = IngestResult(
            documents_seen=len(loaded),
            documents_indexed=indexed,
            documents_skipped=len(skipped_sources),
            documents_empty=empty,
            documents_pruned=pruned,
            chunks_indexed=chunks_indexed,
            embedding_backend=self.embedder.backend,
            duration_ms=duration_ms,
        )
        logger.info(
            "Ingesta completada: %s documentos, %s chunks, %s omitidos en %.0f ms",
            result.documents_indexed,
            result.chunks_indexed,
            result.documents_skipped,
            result.duration_ms,
        )
        return result


def result_as_dict(result: IngestResult) -> dict[str, object]:
    return {
        "documents_seen": result.documents_seen,
        "documents_indexed": result.documents_indexed,
        "documents_skipped": result.documents_skipped,
        "documents_empty": result.documents_empty,
        "documents_pruned": result.documents_pruned,
        "chunks_indexed": result.chunks_indexed,
        "embedding_backend": result.embedding_backend,
        "duration_ms": result.duration_ms,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ingesta documentos markdown/txt en el almacén vectorial VECTOR"
    )
    parser.add_argument("--docs-dir", type=Path, help="Sobrescribe DOCS_DIR")
    parser.add_argument("--subdir", default="", help="Subdirectorio relativo a DOCS_DIR")
    parser.add_argument("--force", action="store_true", help="Reindexar aunque no cambie")
    parser.add_argument("--prune", action="store_true", help="Eliminar documentos ausentes")
    parser.add_argument(
        "--embedding-backend",
        choices=["sentence-transformers", "hash"],
        help="Sobrescribe EMBEDDING_BACKEND",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    settings = get_settings()
    if args.docs_dir:
        settings = replace(settings, docs_dir=args.docs_dir)
    if args.embedding_backend:
        settings = replace(settings, embedding_backend=args.embedding_backend)

    try:
        store = build_store(settings)
        store.ensure_schema()
        ingestor = Ingestor(store, build_embedder(settings), settings)
        result = ingestor.run(subdir=args.subdir, force=args.force, prune=args.prune)
    except (IngestPathError, DocumentError, ValueError, RuntimeError) as exc:
        logger.error("Ingesta fallida: %s", exc)
        return 1

    print(json.dumps(result_as_dict(result), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
