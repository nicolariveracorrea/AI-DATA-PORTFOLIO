"""Scaler estándar serializable en JSON (sin joblib ni sklearn)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

SCALER_VERSION = 1


@dataclass(frozen=True)
class StandardScaler:
    columns: tuple[str, ...]
    mean: dict[str, float]
    std: dict[str, float]

    @classmethod
    def fit(cls, df: pd.DataFrame, columns: list[str] | tuple[str, ...]) -> "StandardScaler":
        columns = tuple(columns)
        if not columns:
            raise ValueError("Debes indicar al menos una columna")
        missing = set(columns) - set(df.columns)
        if missing:
            raise ValueError(f"Faltan columnas para el scaler: {sorted(missing)}")
        means: dict[str, float] = {}
        stds: dict[str, float] = {}
        for column in columns:
            values = pd.to_numeric(df[column], errors="coerce").to_numpy(dtype=float)
            if np.isnan(values).any():
                raise ValueError(f"La columna {column!r} contiene NaN")
            mean = float(values.mean())
            std = float(values.std(ddof=0))
            means[column] = mean
            stds[column] = std if std > 1e-9 else 1.0
        return cls(columns=columns, mean=means, std=stds)

    def _arrays(self) -> tuple[np.ndarray, np.ndarray]:
        return (
            np.array([self.mean[column] for column in self.columns], dtype=float),
            np.array([self.std[column] for column in self.columns], dtype=float),
        )

    def transform(self, df: pd.DataFrame) -> np.ndarray:
        missing = set(self.columns) - set(df.columns)
        if missing:
            raise ValueError(f"Faltan columnas para transformar: {sorted(missing)}")
        values = df[list(self.columns)].to_numpy(dtype=float)
        if np.isnan(values).any():
            raise ValueError("No se puede transformar una matriz con NaN")
        means, stds = self._arrays()
        return ((values - means) / stds).astype(np.float32)

    def transform_array(self, values: np.ndarray | list[float]) -> np.ndarray:
        if len(self.columns) != 1:
            raise ValueError("transform_array solo aplica a scalers de una columna")
        array = np.asarray(values, dtype=float)
        column = self.columns[0]
        return ((array - self.mean[column]) / self.std[column]).astype(np.float32)

    def inverse_transform(self, values: np.ndarray | list[float]) -> np.ndarray:
        if len(self.columns) != 1:
            raise ValueError("inverse_transform solo aplica a scalers de una columna")
        array = np.asarray(values, dtype=float)
        column = self.columns[0]
        return (array * self.std[column] + self.mean[column]).astype(np.float64)

    def to_dict(self) -> dict[str, object]:
        return {
            "type": "standard_scaler",
            "version": SCALER_VERSION,
            "columns": list(self.columns),
            "mean": self.mean,
            "std": self.std,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> "StandardScaler":
        if payload.get("type") != "standard_scaler":
            raise ValueError("El JSON no contiene un StandardScaler de HELIOS")
        if int(payload.get("version", 0)) != SCALER_VERSION:
            raise ValueError(f"Versión de scaler no soportada: {payload.get('version')!r}")
        columns = tuple(str(column) for column in payload["columns"])  # type: ignore[arg-type]
        mean = {str(k): float(v) for k, v in dict(payload["mean"]).items()}  # type: ignore[arg-type]
        std = {str(k): float(v) for k, v in dict(payload["std"]).items()}  # type: ignore[arg-type]
        if set(columns) != set(mean) or set(columns) != set(std):
            raise ValueError("Columnas inconsistentes en el scaler")
        return cls(columns=columns, mean=mean, std=std)

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @classmethod
    def load(cls, path: str | Path) -> "StandardScaler":
        path = Path(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(payload)
