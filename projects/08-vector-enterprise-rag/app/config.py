"""Configuración central del servicio.

Todos los valores se pueden sobrescribir con variables de entorno. La carga de
`.env` es opcional y nunca es obligatoria: los tests construyen `Settings`
directamente para no depender de la máquina.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# El esquema SQL fija vector(384); cambiarlo exige una migración explícita.
VECTOR_DIMENSIONS = 384
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return default if value is None or not value.strip() else value.strip()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} debe ser un entero") from exc


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} debe ser un número") from exc


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Configuración inmutable del servicio."""

    app_name: str = "VECTOR Enterprise RAG"
    environment: str = "development"
    database_url: str = field(
        default="postgresql://vector:vector@localhost:5433/vector", repr=False
    )
    store_backend: str = "pgvector"
    docs_dir: Path = BASE_DIR / "data" / "docs"
    web_dir: Path = BASE_DIR / "web"
    schema_path: Path = BASE_DIR / "sql" / "001_schema.sql"
    embedding_backend: str = "sentence-transformers"
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_dimension: int = VECTOR_DIMENSIONS
    embedding_batch_size: int = 32
    chunk_size: int = 700
    chunk_overlap: int = 100
    default_top_k: int = 4
    max_top_k: int = 10
    min_similarity: float = 0.20
    max_context_chars: int = 4500
    answer_backend: str = "extractive"
    ollama_base_url: str = "http://localhost:11434"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    answer_model: str = "qwen2.5:3b"
    answer_timeout_seconds: float = 30.0
    llm_max_tokens: int = 500
    api_key: str | None = field(default=None, repr=False)
    openai_api_key: str | None = field(default=None, repr=False)
    rate_limit_per_minute: int = 60
    ingest_rate_limit_per_minute: int = 6
    auto_ingest: bool = False
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        if self.embedding_dimension != VECTOR_DIMENSIONS:
            raise ValueError(
                f"embedding_dimension debe ser {VECTOR_DIMENSIONS}: el esquema SQL "
                "usa vector(384). Cambiar la dimensión requiere migración."
            )
        if self.chunk_size < 100:
            raise ValueError("chunk_size debe ser >= 100")
        if not 0 <= self.chunk_overlap < self.chunk_size:
            raise ValueError("chunk_overlap debe estar entre 0 y chunk_size - 1")
        if not 0.0 <= self.min_similarity <= 1.0:
            raise ValueError("min_similarity debe estar entre 0 y 1")
        if not 1 <= self.default_top_k <= self.max_top_k:
            raise ValueError("default_top_k debe estar entre 1 y max_top_k")
        if self.rate_limit_per_minute < 0 or self.ingest_rate_limit_per_minute < 0:
            raise ValueError("Los límites de tasa no pueden ser negativos")

    @classmethod
    def from_env(cls) -> Settings:
        """Construye la configuración desde el entorno, cargando .env si existe."""
        load_dotenv(BASE_DIR / ".env", override=False)
        api_key = os.getenv("API_KEY", "").strip() or None
        openai_key = os.getenv("OPENAI_API_KEY", "").strip() or None
        return cls(
            environment=_env("APP_ENV", "development"),
            database_url=_env(
                "DATABASE_URL", "postgresql://vector:vector@localhost:5433/vector"
            ),
            store_backend=_env("STORE_BACKEND", "pgvector").lower(),
            docs_dir=Path(_env("DOCS_DIR", str(BASE_DIR / "data" / "docs"))).expanduser(),
            web_dir=Path(_env("WEB_DIR", str(BASE_DIR / "web"))).expanduser(),
            schema_path=Path(
                _env("SCHEMA_PATH", str(BASE_DIR / "sql" / "001_schema.sql"))
            ).expanduser(),
            embedding_backend=_env("EMBEDDING_BACKEND", "sentence-transformers").lower(),
            embedding_model=_env("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL),
            embedding_batch_size=_env_int("EMBEDDING_BATCH_SIZE", 32),
            chunk_size=_env_int("CHUNK_SIZE", 700),
            chunk_overlap=_env_int("CHUNK_OVERLAP", 100),
            default_top_k=_env_int("DEFAULT_TOP_K", 4),
            max_top_k=_env_int("MAX_TOP_K", 10),
            min_similarity=_env_float("MIN_SIMILARITY", 0.20),
            max_context_chars=_env_int("MAX_CONTEXT_CHARS", 4500),
            answer_backend=_env("ANSWER_BACKEND", "extractive").lower(),
            ollama_base_url=_env("OLLAMA_BASE_URL", "http://localhost:11434"),
            openai_base_url=_env("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            openai_model=_env("OPENAI_MODEL", "gpt-4o-mini"),
            answer_model=_env("ANSWER_MODEL", "qwen2.5:3b"),
            answer_timeout_seconds=_env_float("ANSWER_TIMEOUT_SECONDS", 30.0),
            llm_max_tokens=_env_int("LLM_MAX_TOKENS", 500),
            api_key=api_key,
            openai_api_key=openai_key,
            rate_limit_per_minute=_env_int("RATE_LIMIT_PER_MINUTE", 60),
            ingest_rate_limit_per_minute=_env_int("INGEST_RATE_LIMIT_PER_MINUTE", 6),
            auto_ingest=_env_bool("AUTO_INGEST", False),
            log_level=_env("LOG_LEVEL", "INFO").upper(),
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Configuración global perezosa (útil para uvicorn y CLI)."""
    return Settings.from_env()
