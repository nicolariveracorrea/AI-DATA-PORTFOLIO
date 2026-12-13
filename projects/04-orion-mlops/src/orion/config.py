"""Configuración central de ORION (entorno, rutas y defaults reproducibles)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)
DEFAULT_EXPERIMENT = "orion-churn"
DEFAULT_REGISTRY_NAME = "orion-churn"
DEFAULT_REGISTRY_ALIAS = "champion"
DEFAULT_API_PORT = 8100
DEFAULT_MAX_BATCH_SIZE = 100


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None:
        return default
    value = value.strip()
    return value or default


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} debe ser un entero, recibido: {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    """Configuración inmutable. `from_env()` es la única fuente en runtime."""

    project_root: Path
    data_dir: Path
    model_dir: Path
    mlflow_tracking_uri: str
    mlflow_artifact_root: str | None
    experiment_name: str
    registry_name: str
    registry_alias: str
    model_uri: str
    fallback_model_uri: str | None
    api_host: str
    api_port: int
    api_token: str | None
    log_level: str
    max_batch_size: int

    def __post_init__(self) -> None:
        if not 1 <= self.api_port <= 65535:
            raise ValueError(f"API_PORT fuera de rango: {self.api_port}")
        if self.max_batch_size < 1:
            raise ValueError(f"MAX_BATCH_SIZE debe ser >= 1: {self.max_batch_size}")

    @classmethod
    def from_env(cls) -> Settings:
        project_root = Path(__file__).resolve().parents[2]
        data_dir = Path(_env("ORION_DATA_DIR", str(project_root / "data")) or "")
        model_dir = Path(_env("ORION_MODEL_DIR", str(project_root / "models")) or "")
        tracking_uri = (
            _env("MLFLOW_TRACKING_URI", f"sqlite:///{project_root / 'mlflow.db'}")
            or f"sqlite:///{project_root / 'mlflow.db'}"
        )
        artifact_root = _env("MLFLOW_ARTIFACT_ROOT", (project_root / "mlartifacts").as_uri())
        return cls(
            project_root=project_root,
            data_dir=data_dir,
            model_dir=model_dir,
            mlflow_tracking_uri=tracking_uri,
            mlflow_artifact_root=artifact_root,
            experiment_name=_env("MLFLOW_EXPERIMENT", DEFAULT_EXPERIMENT) or DEFAULT_EXPERIMENT,
            registry_name=_env("MODEL_REGISTRY_NAME", DEFAULT_REGISTRY_NAME)
            or DEFAULT_REGISTRY_NAME,
            registry_alias=_env("MODEL_REGISTRY_ALIAS", DEFAULT_REGISTRY_ALIAS)
            or DEFAULT_REGISTRY_ALIAS,
            model_uri=_env("MODEL_URI", "models/model") or "models/model",
            fallback_model_uri=_env("FALLBACK_MODEL_URI"),
            api_host=_env("API_HOST", "127.0.0.1") or "127.0.0.1",
            api_port=_env_int("API_PORT", DEFAULT_API_PORT),
            api_token=_env("ORION_API_TOKEN"),
            log_level=(_env("LOG_LEVEL", "INFO") or "INFO").upper(),
            max_batch_size=_env_int("MAX_BATCH_SIZE", DEFAULT_MAX_BATCH_SIZE),
        )

    def resolve_local_path(self, uri: str) -> Path:
        """Resuelve una ruta local relativa al proyecto, no al cwd del proceso."""
        path = Path(uri).expanduser()
        return path if path.is_absolute() else self.project_root / path
