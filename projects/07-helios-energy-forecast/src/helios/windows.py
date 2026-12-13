"""Ventanas deslizantes y split temporal sin fuga entre segmentos."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class WindowedData:
    X: np.ndarray
    y: np.ndarray
    starts: np.ndarray

    @property
    def n_windows(self) -> int:
        return int(self.X.shape[0])

    @property
    def input_shape(self) -> tuple[int, int]:
        if self.X.ndim == 3:
            return int(self.X.shape[1]), int(self.X.shape[2])
        return 0, 0


def _empty_windows(n_features: int, lookback: int, horizon: int) -> WindowedData:
    return WindowedData(
        X=np.empty((0, lookback, n_features), dtype=np.float32),
        y=np.empty((0, horizon), dtype=np.float32),
        starts=np.empty((0,), dtype=np.int64),
    )


def make_windows(
    features: np.ndarray,
    target: np.ndarray,
    lookback: int,
    horizon: int,
    *,
    stride: int = 1,
) -> WindowedData:
    """Crea ventanas (n, lookback, features) -> (n, horizon).

    Para la ventana que empieza en `i`, la entrada son las features
    `i .. i+lookback-1` y el target son las horas `i+lookback .. i+lookback+horizon-1`.
    """

    features = np.asarray(features, dtype=np.float32)
    target = np.asarray(target, dtype=np.float32).reshape(-1)
    if features.ndim != 2:
        raise ValueError("features debe ser una matriz 2D")
    if len(features) != len(target):
        raise ValueError("features y target deben tener la misma cantidad de filas")
    if lookback < 1 or horizon < 1:
        raise ValueError("lookback y horizon deben ser >= 1")
    if stride < 1:
        raise ValueError("stride debe ser >= 1")

    n_rows = len(features)
    n_features = features.shape[1]
    last_start = n_rows - lookback - horizon
    if last_start < 0:
        return _empty_windows(n_features, lookback, horizon)

    starts = np.arange(0, last_start + 1, stride, dtype=np.int64)
    X = np.stack([features[start : start + lookback] for start in starts]).astype(np.float32)
    y = np.stack(
        [target[start + lookback : start + lookback + horizon] for start in starts]
    ).astype(np.float32)
    return WindowedData(X=X, y=y, starts=starts)


def last_window(features: np.ndarray, lookback: int) -> np.ndarray:
    """Última ventana disponible, con batch de tamaño 1."""

    features = np.asarray(features, dtype=np.float32)
    if features.ndim != 2:
        raise ValueError("features debe ser 2D")
    if lookback < 1:
        raise ValueError("lookback debe ser >= 1")
    if len(features) < lookback:
        raise ValueError(
            f"Se necesitan al menos {lookback} filas de features; hay {len(features)}"
        )
    return features[-lookback:][None, :, :]


def temporal_boundaries(
    timestamps: np.ndarray | pd.Series | pd.DatetimeIndex,
    train_fraction: float = 0.70,
    val_fraction: float = 0.15,
) -> tuple[int, int]:
    """Cortes por posición temporal: train | validación | test."""

    n_rows = len(timestamps)
    if n_rows < 3:
        raise ValueError("Se necesitan al menos 3 timestamps")
    if not (0 < train_fraction < 1) or not (0 < val_fraction < 1):
        raise ValueError("Las fracciones deben estar entre 0 y 1")
    if train_fraction + val_fraction >= 1:
        raise ValueError("train_fraction + val_fraction debe ser < 1")
    train_end = int(n_rows * train_fraction)
    val_end = int(n_rows * (train_fraction + val_fraction))
    if train_end <= 0 or val_end <= train_end or val_end >= n_rows:
        raise ValueError("Los cortes temporales producen segmentos vacíos")
    return train_end, val_end


def temporal_split_windows(
    features: np.ndarray,
    target: np.ndarray,
    timestamps: np.ndarray | pd.Series | pd.DatetimeIndex,
    lookback: int,
    horizon: int,
    *,
    train_fraction: float = 0.70,
    val_fraction: float = 0.15,
    stride: int = 1,
) -> dict[str, WindowedData]:
    """Construye ventanas por segmento; ninguna ventana cruza un corte."""

    features = np.asarray(features, dtype=np.float32)
    target = np.asarray(target, dtype=np.float32).reshape(-1)
    if len(features) != len(target) or len(features) != len(timestamps):
        raise ValueError("features, target y timestamps deben tener igual longitud")

    train_end, val_end = temporal_boundaries(timestamps, train_fraction, val_fraction)
    segments = {
        "train": slice(0, train_end),
        "val": slice(train_end, val_end),
        "test": slice(val_end, len(features)),
    }
    windows: dict[str, WindowedData] = {}
    for name, segment in segments.items():
        segment_features = features[segment]
        segment_target = target[segment]
        segment_windows = make_windows(
            segment_features, segment_target, lookback, horizon, stride=stride
        )
        # Los starts quedan en coordenadas de la serie completa para poder
        # construir baselines sin ambigüedad.
        windows[name] = WindowedData(
            X=segment_windows.X,
            y=segment_windows.y,
            starts=segment_windows.starts + segment.start,
        )
    return windows
