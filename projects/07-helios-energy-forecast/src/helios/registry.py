"""Registro de modelos por región, carga diferida y contrato para la API."""

from __future__ import annotations

import importlib.util
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .forecast import ModelUnavailableError, RegionForecaster


@dataclass(frozen=True)
class ForecastResult:
    region: str
    model_version: str
    as_of: str
    points: list[dict[str, object]]


def tensorflow_available() -> bool:
    try:
        return importlib.util.find_spec("tensorflow") is not None
    except (ImportError, ValueError):
        return False


class ModelRegistry:
    """Lee metadata sin cargar TensorFlow hasta el primer forecast."""

    def __init__(self, model_dir: str | Path) -> None:
        self.model_dir = Path(model_dir)
        self._metadata: dict[str, dict[str, Any]] = {}
        self._artifact_dirs: dict[str, Path] = {}
        self._forecasters: dict[str, RegionForecaster] = {}
        self._load_errors: dict[str, str] = {}
        self._lock = threading.Lock()
        self.refresh()

    def refresh(self) -> None:
        with self._lock:
            self._metadata.clear()
            self._artifact_dirs.clear()
            self._forecasters.clear()
            self._load_errors.clear()

            registry_payload: dict[str, Any] = {}
            registry_path = self.model_dir / "registry.json"
            if registry_path.exists():
                try:
                    registry_payload = json.loads(registry_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    self._load_errors["registry"] = f"registry.json inválido: {exc}"

            entries = registry_payload.get("regions", {})
            candidates: dict[str, Path] = {}
            if isinstance(entries, dict) and entries:
                for region, entry in entries.items():
                    if not isinstance(entry, dict):
                        continue
                    relative = str(entry.get("artifact_dir", f"regions/{region}"))
                    artifact_dir = Path(relative)
                    if not artifact_dir.is_absolute():
                        artifact_dir = self.model_dir / artifact_dir
                    candidates[str(region)] = artifact_dir
            else:
                regions_dir = self.model_dir / "regions"
                if regions_dir.exists():
                    for artifact_dir in sorted(regions_dir.iterdir()):
                        if (artifact_dir / "metadata.json").exists():
                            candidates[artifact_dir.name] = artifact_dir

            for region, artifact_dir in candidates.items():
                metadata_path = artifact_dir / "metadata.json"
                model_path = artifact_dir / "model.keras"
                if not metadata_path.exists() or not model_path.exists():
                    self._load_errors[region] = (
                        f"Artefacto incompleto en {artifact_dir}"
                    )
                    continue
                try:
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    self._load_errors[region] = f"metadata inválida: {exc}"
                    continue
                self._metadata[region] = metadata
                self._artifact_dirs[region] = artifact_dir

    @property
    def regions(self) -> list[str]:
        return sorted(self._metadata)

    @property
    def errors(self) -> dict[str, str]:
        return dict(self._load_errors)

    def metadata(self, region: str) -> dict[str, Any] | None:
        return self._metadata.get(region)

    def status(self) -> dict[str, Any]:
        tf = tensorflow_available()
        if not self._metadata:
            detail = (
                "No hay modelos entrenados. Ejecuta `make train` y revisa "
                "`models/registry.json`."
            )
            if self._load_errors:
                detail += f" Errores: {self._load_errors}"
            return {
                "status": "degraded",
                "regions": [],
                "tensorflow": tf,
                "detail": detail,
            }
        if not tf:
            return {
                "status": "degraded",
                "regions": self.regions,
                "tensorflow": False,
                "detail": (
                    "Los artefactos existen, pero TensorFlow no está instalado; "
                    "la API no puede cargar el modelo. Usa la imagen Docker o "
                    "instala requirements.txt."
                ),
            }
        return {
            "status": "ok",
            "regions": self.regions,
            "tensorflow": True,
            "detail": None,
        }

    def _load_forecaster(self, region: str) -> RegionForecaster:
        if region in self._forecasters:
            return self._forecasters[region]
        with self._lock:
            if region in self._forecasters:
                return self._forecasters[region]
            try:
                forecaster = RegionForecaster.load(self._artifact_dirs[region])
            except ModelUnavailableError:
                raise
            except Exception as exc:
                raise ModelUnavailableError(
                    f"No se pudo cargar el modelo de {region!r}: {exc}"
                ) from exc
            self._forecasters[region] = forecaster
            return forecaster

    def forecast(self, region: str, hours: int) -> ForecastResult:
        region = region.strip().lower()
        if region not in self._metadata:
            raise ModelUnavailableError(
                f"No hay modelo entrenado para la región {region!r}. "
                "Ejecuta `make train` para generar `models/regions/`."
            )
        forecaster = self._load_forecaster(region)
        points = forecaster.predict(hours)
        metadata = self._metadata[region]
        return ForecastResult(
            region=region,
            model_version=str(metadata.get("model_version", "unknown")),
            as_of=forecaster.as_of.isoformat(),
            points=points,
        )
