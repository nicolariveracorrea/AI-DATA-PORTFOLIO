"""Contratos públicos de la API (validación estricta con Pydantic)."""

from __future__ import annotations

from datetime import datetime
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class QueryRequest(BaseModel):
    """Pregunta del usuario. Se prohíben campos extra para no aceptar overrides internos."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=3, max_length=1000)
    top_k: int | None = Field(default=None, ge=1, le=10)

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("La pregunta debe tener al menos 3 caracteres")
        return cleaned


class Citation(BaseModel):
    """Referencia trazable a un fragmento concreto de un documento."""

    document: str
    doc_id: str
    chunk_id: str
    chunk_index: int = Field(ge=0)
    section: str
    source_path: str
    score: float = Field(ge=-1.0, le=1.0)
    excerpt: str


class QueryResponse(BaseModel):
    answer: str
    citations: list[Citation]
    grounded: bool
    enough_context: bool
    refusal_reason: str | None = None
    embedding_backend: str
    answer_backend: str
    top_k: int
    latency_ms: float


class IngestRequest(BaseModel):
    """Ingesta de documentos ya presentes en el directorio configurado."""

    model_config = ConfigDict(extra="forbid")

    subdir: str = Field(default="", max_length=200)
    force: bool = False
    prune: bool = False

    @field_validator("subdir")
    @classmethod
    def safe_relative_subdir(cls, value: str) -> str:
        cleaned = value.strip().replace("\\", "/")
        if "\x00" in cleaned:
            raise ValueError("subdir contiene caracteres inválidos")
        if cleaned.startswith("/"):
            raise ValueError("subdir debe ser una ruta relativa")
        if any(part == ".." for part in PurePosixPath(cleaned).parts):
            raise ValueError("subdir no puede contener '..'")
        return "" if cleaned in {"", "."} else cleaned


class IngestResponse(BaseModel):
    documents_seen: int
    documents_indexed: int
    documents_skipped: int
    documents_empty: int
    documents_pruned: int
    chunks_indexed: int
    embedding_backend: str
    duration_ms: float


class DocumentInfo(BaseModel):
    doc_id: str
    title: str
    source_path: str
    checksum: str
    chunk_count: int = Field(ge=0)
    ingested_at: datetime


class DocumentsResponse(BaseModel):
    documents: list[DocumentInfo]
    total_documents: int = Field(ge=0)
    total_chunks: int = Field(ge=0)


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    environment: str
    database: bool
    documents: int
    chunks: int
    embedding_backend: str
    embedding_model: str
    answer_backend: str
    detail: str | None = None


class ErrorResponse(BaseModel):
    detail: str
