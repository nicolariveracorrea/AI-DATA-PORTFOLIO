"""Carga del modelo desde disco o MLflow Model Registry, con degradación controlada."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mlflow
import numpy as np
import pandas as pd
from mlflow.tracking import MlflowClient

from orion.config import Settings
from orion.features import feature_schema

logger = logging.getLogger("orion.serving")


class ModelLoadError(RuntimeError):
    """El modelo no pudo cargarse; la API debe arrancar degradada, no morir."""


@dataclass(frozen=True)
class ModelBundle:
    model: Any
    metadata: dict[str, Any]
    source: str

    @property
    def threshold(self) -> float:
        raw = self.metadata.get("threshold", 0.5)
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise ModelLoadError(f"threshold inválido en metadata: {raw!r}") from exc
        if not 0.0 < value < 1.0:
            raise ModelLoadError(f"threshold fuera de (0,1): {value}")
        return value

    @property
    def version(self) -> str | None:
        value = self.metadata.get("model_version")
        return None if value is None else str(value)

    def predict_positive(self, frame: pd.DataFrame) -> np.ndarray:
        classes = getattr(self.model, "classes_", None)
        if classes is not None and list(classes) != [0, 1]:
            raise ModelLoadError(f"el modelo no expone clases [0, 1]: {classes!r}")
        try:
            probabilities = np.asarray(self.model.predict_proba(frame), dtype=float)
        except Exception as exc:
            raise ModelLoadError(f"predict_proba falló: {exc}") from exc
        if probabilities.ndim != 2 or probabilities.shape[1] != 2:
            raise ModelLoadError(
                f"predict_proba debe devolver (n, 2); forma recibida: {probabilities.shape}"
            )
        if not np.isfinite(probabilities).all():
            raise ModelLoadError("predict_proba devolvió valores no finitos")
        positive = probabilities[:, 1]
        if ((positive < 0.0) | (positive > 1.0)).any():
            raise ModelLoadError("predict_proba devolvió probabilidades fuera de [0,1]")
        return positive


def _parse_registry_uri(uri: str) -> tuple[str, str | None, str | None]:
    body = uri.removeprefix("models:/")
    if "@" in body:
        name, alias = body.rsplit("@", 1)
        return name, alias, None
    if "/" in body:
        name, version = body.rsplit("/", 1)
        return name, None, version
    return body, None, None


def _registry_model_version(
    client: MlflowClient, name: str, alias: str | None, version: str | None
):
    if alias:
        return client.get_model_version_by_alias(name, alias)
    if version:
        return client.get_model_version(name, version)
    escaped = name.replace("'", "\\'")
    versions = client.search_model_versions(f"name = '{escaped}'")
    if not versions:
        raise ModelLoadError(f"no hay versiones registradas para {name!r}")
    return max(versions, key=lambda item: int(item.version))


def _registry_metadata(uri: str, tracking_uri: str) -> dict[str, Any]:
    name, alias, version = _parse_registry_uri(uri)
    client = MlflowClient(tracking_uri=tracking_uri)
    model_version = _registry_model_version(client, name, alias, version)
    tags = dict(model_version.tags or {})
    threshold = tags.get("orion.threshold", "0.5")
    features = feature_schema()
    if tags.get("orion.features"):
        try:
            parsed = json.loads(tags["orion.features"])
            if isinstance(parsed, dict):
                features = parsed
        except json.JSONDecodeError:
            logger.warning("Tag orion.features ilegible en %s v%s", name, model_version.version)
    metrics: dict[str, Any] = {}
    if tags.get("orion.metrics"):
        try:
            parsed_metrics = json.loads(tags["orion.metrics"])
            if isinstance(parsed_metrics, dict):
                metrics = parsed_metrics
        except json.JSONDecodeError:
            logger.warning("Tag orion.metrics ilegible en %s v%s", name, model_version.version)
    if not metrics:
        run = client.get_run(model_version.run_id)
        metrics = {"run": dict(run.data.metrics)}
    versions = {"mlflow": mlflow.__version__}
    if tags.get("orion.library_versions"):
        try:
            parsed_versions = json.loads(tags["orion.library_versions"])
            if isinstance(parsed_versions, dict):
                versions = {str(key): str(value) for key, value in parsed_versions.items()}
        except json.JSONDecodeError:
            logger.warning(
                "Tag orion.library_versions ilegible en %s v%s", name, model_version.version
            )
    return {
        "model_name": name,
        "model_version": str(model_version.version),
        "run_id": model_version.run_id,
        "source_uri": uri,
        "registry_uri": uri,
        "threshold": threshold,
        "trained_at": tags.get("orion.trained_at"),
        "task": "binary_classification",
        "target": "churn",
        "features": features,
        "metrics": metrics,
        "training": {"model_kind": tags.get("orion.model_kind", "unknown")},
        "dataset": {"sha256": tags.get("orion.dataset_sha256")},
        "library_versions": versions,
    }


def _local_metadata(path: Path) -> dict[str, Any]:
    metadata_file = path / "metadata.json"
    if not metadata_file.exists():
        logger.warning(
            "Modelo local %s sin metadata.json; se usará threshold=0.5 y features por contrato",
            path,
        )
        return {
            "model_name": path.name,
            "model_version": "local",
            "source_uri": str(path),
            "threshold": 0.5,
            "features": feature_schema(),
            "metrics": {},
            "library_versions": {},
        }
    try:
        payload = json.loads(metadata_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ModelLoadError(f"metadata.json ilegible en {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ModelLoadError("metadata.json debe contener un objeto JSON")
    return payload


def load_model_bundle(
    uri: str,
    *,
    tracking_uri: str,
    project_root: Path,
) -> ModelBundle:
    """Carga un modelo local (directorio MLflow) o `models:/...` del registry."""
    mlflow.set_tracking_uri(tracking_uri)
    if uri.startswith(("models:/", "runs:/")):
        logger.info("Cargando modelo desde MLflow: %s", uri)
        metadata = _registry_metadata(uri, tracking_uri) if uri.startswith("models:/") else {}
        try:
            model = mlflow.sklearn.load_model(uri)
        except Exception as exc:
            raise ModelLoadError(f"no se pudo cargar {uri!r} desde MLflow: {exc}") from exc
        if not metadata:
            metadata = {"source_uri": uri, "threshold": 0.5, "features": feature_schema()}
        return ModelBundle(model=model, metadata=metadata, source=uri)

    path = Path(uri).expanduser()
    if not path.is_absolute():
        path = project_root / path
    if not path.exists():
        raise ModelLoadError(
            f"modelo local no encontrado: {path}. Ejecuta `make train` o define MODEL_URI"
        )
    if not path.is_dir():
        raise ModelLoadError(
            f"{path} no es un directorio de modelo MLflow; usa models/model generado por make train"
        )
    metadata = _local_metadata(path)
    try:
        model = mlflow.sklearn.load_model(str(path))
    except Exception as exc:
        raise ModelLoadError(f"no se pudo cargar el modelo local {path}: {exc}") from exc
    return ModelBundle(model=model, metadata=metadata, source=str(path))


def load_model_with_fallback(settings: Settings) -> ModelBundle:
    errors: list[str] = []
    candidates = [settings.model_uri]
    if settings.fallback_model_uri:
        candidates.append(settings.fallback_model_uri)
    for uri in candidates:
        try:
            return load_model_bundle(
                uri,
                tracking_uri=settings.mlflow_tracking_uri,
                project_root=settings.project_root,
            )
        except ModelLoadError as exc:
            errors.append(f"{uri}: {exc}")
            logger.warning("Falló carga de %s: %s", uri, exc)
    raise ModelLoadError("; ".join(errors))
