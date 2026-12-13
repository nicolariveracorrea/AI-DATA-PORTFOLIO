"""Almacenes vectoriales: pgvector para producción y memoria para tests/demo.

La interfaz `VectorStore` permite sustituir PostgreSQL por un fake determinista
en tests sin tocar la lógica de recuperación ni la API.
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import numpy as np
import psycopg
from psycopg.rows import dict_row

from app.chunking import DocumentChunk
from app.config import Settings

logger = logging.getLogger(__name__)


class StoreError(RuntimeError):
    """Error de persistencia o búsqueda vectorial."""


@dataclass(frozen=True)
class DocumentMeta:
    doc_id: str
    title: str
    source_path: str
    checksum: str


@dataclass(frozen=True)
class StoredDocument:
    doc_id: str
    title: str
    source_path: str
    checksum: str
    chunk_count: int
    ingested_at: datetime


@dataclass(frozen=True)
class SearchHit:
    chunk: DocumentChunk
    score: float


class VectorStore(Protocol):
    def ensure_schema(self) -> None: ...

    def ping(self) -> bool: ...

    def get_document_checksum(self, doc_id: str) -> str | None: ...

    def replace_document(
        self,
        document: DocumentMeta,
        chunks: Sequence[DocumentChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> int: ...

    def delete_document(self, doc_id: str) -> bool: ...

    def list_documents(self) -> list[StoredDocument]: ...

    def search(self, query_embedding: Sequence[float], top_k: int) -> list[SearchHit]: ...

    def count_chunks(self) -> int: ...


def _validate_embeddings(
    embeddings: Sequence[Sequence[float]], dimension: int
) -> list[np.ndarray]:
    vectors: list[np.ndarray] = []
    for embedding in embeddings:
        if len(embedding) != dimension:
            raise ValueError(
                f"Embedding de {len(embedding)} dimensiones; se esperaban {dimension}"
            )
        vector = np.asarray(embedding, dtype=np.float64)
        if not np.all(np.isfinite(vector)):
            raise ValueError("El embedding contiene valores no finitos")
        vectors.append(vector)
    return vectors


class InMemoryVectorStore:
    """Implementación determinista para tests y para `STORE_BACKEND=memory`.

    No es persistente ni apta para múltiples procesos. Reproduce la semántica de
    reemplazo por documento del almacén pgvector.
    """

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension
        self._lock = threading.RLock()
        self._documents: dict[str, StoredDocument] = {}
        self._chunks: dict[str, DocumentChunk] = {}
        self._vectors: dict[str, np.ndarray] = {}

    def ensure_schema(self) -> None:
        return None

    def ping(self) -> bool:
        return True

    def get_document_checksum(self, doc_id: str) -> str | None:
        with self._lock:
            document = self._documents.get(doc_id)
            return document.checksum if document else None

    def replace_document(
        self,
        document: DocumentMeta,
        chunks: Sequence[DocumentChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> int:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks y embeddings deben tener la misma longitud")
        vectors = _validate_embeddings(embeddings, self.dimension)
        for chunk in chunks:
            if chunk.doc_id != document.doc_id:
                raise ValueError("Todos los chunks deben pertenecer al documento")

        with self._lock:
            stale_ids = [
                chunk_id
                for chunk_id, existing in self._chunks.items()
                if existing.doc_id == document.doc_id
            ]
            for chunk_id in stale_ids:
                self._chunks.pop(chunk_id, None)
                self._vectors.pop(chunk_id, None)

            for chunk, vector in zip(chunks, vectors, strict=True):
                self._chunks[chunk.chunk_id] = chunk
                self._vectors[chunk.chunk_id] = vector
            self._documents[document.doc_id] = StoredDocument(
                doc_id=document.doc_id,
                title=document.title,
                source_path=document.source_path,
                checksum=document.checksum,
                chunk_count=len(chunks),
                ingested_at=datetime.now(UTC),
            )
        return len(chunks)

    def delete_document(self, doc_id: str) -> bool:
        with self._lock:
            if doc_id not in self._documents:
                return False
            self._documents.pop(doc_id)
            stale_ids = [
                chunk_id
                for chunk_id, chunk in self._chunks.items()
                if chunk.doc_id == doc_id
            ]
            for chunk_id in stale_ids:
                self._chunks.pop(chunk_id, None)
                self._vectors.pop(chunk_id, None)
            return True

    def list_documents(self) -> list[StoredDocument]:
        with self._lock:
            return sorted(self._documents.values(), key=lambda item: item.doc_id)

    def search(self, query_embedding: Sequence[float], top_k: int) -> list[SearchHit]:
        if top_k <= 0:
            raise ValueError("top_k debe ser positivo")
        query = _validate_embeddings([query_embedding], self.dimension)[0]
        query_norm = float(np.linalg.norm(query))
        if query_norm == 0.0:
            return []

        with self._lock:
            items = list(self._vectors.items())
            chunks = dict(self._chunks)

        scored: list[SearchHit] = []
        for chunk_id, vector in items:
            norm = float(np.linalg.norm(vector))
            score = 0.0 if norm == 0.0 else float(np.dot(query, vector) / (query_norm * norm))
            score = max(-1.0, min(1.0, score))
            scored.append(SearchHit(chunk=chunks[chunk_id], score=score))

        scored.sort(key=lambda hit: (-hit.score, hit.chunk.chunk_id))
        return scored[:top_k]

    def count_chunks(self) -> int:
        with self._lock:
            return len(self._chunks)


def _vector_literal(vector: Sequence[float]) -> str:
    """Serializa un vector para el cast `%s::vector` (siempre parametrizado)."""
    return "[" + ",".join(f"{float(value):.9g}" for value in vector) + "]"


class PgVectorStore:
    """Almacén real sobre PostgreSQL + extensión pgvector."""

    def __init__(
        self,
        database_url: str,
        *,
        dimension: int = 384,
        schema_path: Path,
    ) -> None:
        self._dsn = database_url
        self.dimension = dimension
        self.schema_path = schema_path

    def _connect(self) -> psycopg.Connection:
        try:
            return psycopg.connect(
                self._dsn, connect_timeout=5, row_factory=dict_row
            )
        except psycopg.Error as exc:
            raise StoreError("No se pudo conectar a PostgreSQL") from exc

    def ensure_schema(self) -> None:
        try:
            ddl = self.schema_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise StoreError(f"No se pudo leer el esquema SQL: {exc}") from exc
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(ddl)
        except psycopg.Error as exc:
            raise StoreError(f"Fallo al aplicar el esquema pgvector: {exc}") from exc

    def ping(self) -> bool:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SELECT 1 AS ok")
                return cursor.fetchone()["ok"] == 1
        except (StoreError, psycopg.Error):
            return False

    def get_document_checksum(self, doc_id: str) -> str | None:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(
                    "SELECT checksum FROM rag_documents WHERE doc_id = %s", (doc_id,)
                )
                row = cursor.fetchone()
                return None if row is None else str(row["checksum"])
        except psycopg.Error as exc:
            raise StoreError("No se pudo consultar el checksum del documento") from exc

    def replace_document(
        self,
        document: DocumentMeta,
        chunks: Sequence[DocumentChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> int:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks y embeddings deben tener la misma longitud")
        _validate_embeddings(embeddings, self.dimension)
        for chunk in chunks:
            if chunk.doc_id != document.doc_id:
                raise ValueError("Todos los chunks deben pertenecer al documento")

        rows = [
            (
                chunk.chunk_id,
                chunk.doc_id,
                chunk.chunk_index,
                chunk.section,
                chunk.content,
                chunk.content_sha256,
                _vector_literal(vector),
            )
            for chunk, vector in zip(chunks, embeddings, strict=True)
        ]
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO rag_documents (doc_id, title, source_path, checksum)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (doc_id) DO UPDATE SET
                        title = EXCLUDED.title,
                        source_path = EXCLUDED.source_path,
                        checksum = EXCLUDED.checksum,
                        ingested_at = now()
                    """,
                    (
                        document.doc_id,
                        document.title,
                        document.source_path,
                        document.checksum,
                    ),
                )
                cursor.execute(
                    "DELETE FROM rag_chunks WHERE doc_id = %s", (document.doc_id,)
                )
                if rows:
                    cursor.executemany(
                        """
                        INSERT INTO rag_chunks (
                            chunk_id, doc_id, chunk_index, section, content,
                            content_sha256, embedding
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s::vector)
                        """,
                        rows,
                    )
        except psycopg.Error as exc:
            raise StoreError(f"No se pudo indexar el documento: {exc}") from exc
        return len(chunks)

    def delete_document(self, doc_id: str) -> bool:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("DELETE FROM rag_documents WHERE doc_id = %s", (doc_id,))
                return cursor.rowcount > 0
        except psycopg.Error as exc:
            raise StoreError("No se pudo eliminar el documento") from exc

    def list_documents(self) -> list[StoredDocument]:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT d.doc_id, d.title, d.source_path, d.checksum,
                           d.ingested_at, count(c.chunk_id)::int AS chunk_count
                    FROM rag_documents AS d
                    LEFT JOIN rag_chunks AS c ON c.doc_id = d.doc_id
                    GROUP BY d.doc_id
                    ORDER BY d.doc_id
                    """
                )
                return [
                    StoredDocument(
                        doc_id=row["doc_id"],
                        title=row["title"],
                        source_path=row["source_path"],
                        checksum=row["checksum"],
                        chunk_count=row["chunk_count"],
                        ingested_at=row["ingested_at"],
                    )
                    for row in cursor.fetchall()
                ]
        except psycopg.Error as exc:
            raise StoreError("No se pudieron listar los documentos") from exc

    def search(self, query_embedding: Sequence[float], top_k: int) -> list[SearchHit]:
        if top_k <= 0:
            raise ValueError("top_k debe ser positivo")
        _validate_embeddings([query_embedding], self.dimension)
        literal = _vector_literal(query_embedding)
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT c.chunk_id, c.doc_id, c.chunk_index, c.section,
                           c.content, c.content_sha256, d.title, d.source_path,
                           1 - (c.embedding <=> %s::vector) AS score
                    FROM rag_chunks AS c
                    JOIN rag_documents AS d ON d.doc_id = c.doc_id
                    ORDER BY c.embedding <=> %s::vector
                    LIMIT %s
                    """,
                    (literal, literal, top_k),
                )
                hits: list[SearchHit] = []
                for row in cursor.fetchall():
                    chunk = DocumentChunk(
                        chunk_id=row["chunk_id"],
                        doc_id=row["doc_id"],
                        document=row["title"],
                        source_path=row["source_path"],
                        chunk_index=row["chunk_index"],
                        section=row["section"],
                        content=row["content"],
                        content_sha256=row["content_sha256"],
                    )
                    hits.append(SearchHit(chunk=chunk, score=float(row["score"])))
                return hits
        except psycopg.Error as exc:
            raise StoreError(f"No se pudo ejecutar la búsqueda vectorial: {exc}") from exc

    def count_chunks(self) -> int:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute("SELECT count(*)::int AS total FROM rag_chunks")
                return int(cursor.fetchone()["total"])
        except psycopg.Error as exc:
            raise StoreError("No se pudo contar los chunks") from exc


def build_store(settings: Settings) -> VectorStore:
    """Fábrica del backend de almacenamiento."""
    backend = settings.store_backend.lower()
    if backend == "memory":
        logger.warning(
            "STORE_BACKEND=memory: almacenamiento volátil, solo para demo/tests"
        )
        return InMemoryVectorStore(dimension=settings.embedding_dimension)
    if backend == "pgvector":
        return PgVectorStore(
            settings.database_url,
            dimension=settings.embedding_dimension,
            schema_path=settings.schema_path,
        )
    raise ValueError(
        f"STORE_BACKEND desconocido: {settings.store_backend!r}. Opciones: pgvector, memory."
    )


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Utilidad local para no importar numpy en tests simples."""
    if len(left) != len(right):
        raise ValueError("Los vectores deben tener la misma dimensión")
    norm_left = math.sqrt(sum(value * value for value in left))
    norm_right = math.sqrt(sum(value * value for value in right))
    if norm_left == 0.0 or norm_right == 0.0:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (norm_left * norm_right)
