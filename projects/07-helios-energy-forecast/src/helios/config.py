"""Configuración central del proyecto y rutas de artefactos."""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_MODEL_DIR = PROJECT_ROOT / "models"
DEFAULT_POWERBI_DIR = PROJECT_ROOT / "powerbi"


@dataclass(frozen=True)
class Settings:
    """Parámetros reproducibles del pipeline.

    Los timestamps son naive (sin zona horaria) y representan hora local.
    """

    data_dir: Path = DEFAULT_DATA_DIR
    model_dir: Path = DEFAULT_MODEL_DIR
    powerbi_dir: Path = DEFAULT_POWERBI_DIR
    seed: int = 42
    start: str = "2024-01-01 00:00"
    end: str = "2026-06-30 23:00"
    regions: tuple[str, ...] = ("norte", "centro", "sur", "austral")
    meters: tuple[str, ...] = ("residencial", "comercial")
    lookback: int = 48
    horizon: int = 24
    max_forecast_hours: int = 168
    train_fraction: float = 0.70
    val_fraction: float = 0.15
    epochs: int = 12
    batch_size: int = 128
    history_tail_hours: int = 720

    def __post_init__(self) -> None:
        if self.lookback < 1 or self.horizon < 1:
            raise ValueError("lookback y horizon deben ser >= 1")
        if self.max_forecast_hours < self.horizon:
            raise ValueError("max_forecast_hours debe ser >= horizon")
        if not (0 < self.train_fraction < 1):
            raise ValueError("train_fraction debe estar entre 0 y 1")
        if not (0 < self.val_fraction < 1):
            raise ValueError("val_fraction debe estar entre 0 y 1")
        if self.train_fraction + self.val_fraction >= 1:
            raise ValueError("train_fraction + val_fraction debe ser < 1")
        if not self.regions or not self.meters:
            raise ValueError("regions y meters no pueden estar vacíos")
        if len(set(self.regions)) != len(self.regions):
            raise ValueError("regions contiene duplicados")
        if len(set(self.meters)) != len(self.meters):
            raise ValueError("meters contiene duplicados")
        if self.seed < 0:
            raise ValueError("seed debe ser >= 0")

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def raw_csv(self) -> Path:
        return self.raw_dir / "consumption_hourly.csv"

    @property
    def generator_metadata_path(self) -> Path:
        return self.raw_dir / "generator_metadata.json"

    @property
    def registry_path(self) -> Path:
        return self.model_dir / "registry.json"

    @property
    def metrics_path(self) -> Path:
        return self.model_dir / "metrics.json"

    @property
    def powerbi_exports_dir(self) -> Path:
        return self.powerbi_dir / "exports"

    def ensure_directories(self) -> None:
        for path in (self.raw_dir, self.model_dir, self.powerbi_exports_dir):
            path.mkdir(parents=True, exist_ok=True)

    def replace(self, **changes: object) -> "Settings":
        """Copia inmutable con cambios validados."""

        return replace(self, **changes)


def load_settings() -> Settings:
    """Carga Settings con overrides por variables de entorno."""

    base = Settings()
    data_dir = Path(os.environ.get("HELIOS_DATA_DIR", str(base.data_dir))).expanduser()
    model_dir = Path(os.environ.get("HELIOS_MODEL_DIR", str(base.model_dir))).expanduser()
    powerbi_dir = Path(os.environ.get("HELIOS_POWERBI_DIR", str(base.powerbi_dir))).expanduser()
    seed = int(os.environ.get("HELIOS_SEED", str(base.seed)))
    return base.replace(data_dir=data_dir, model_dir=model_dir, powerbi_dir=powerbi_dir, seed=seed)
