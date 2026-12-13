"""Baselines naive para comparar el modelo profundo."""

from __future__ import annotations

import numpy as np


def seasonal_naive(history: np.ndarray, horizon: int, season: int = 24) -> np.ndarray:
    """Repite el patrón de las últimas `season` horas.

    Es el baseline estándar para demanda horaria: el mismo bloque de 24 h del
    día anterior. No usa información futura.
    """

    history = np.asarray(history, dtype=float).reshape(-1)
    if horizon < 1:
        raise ValueError("horizon debe ser >= 1")
    if season < 1:
        raise ValueError("season debe ser >= 1")
    if len(history) < season:
        raise ValueError(
            f"El baseline necesita al menos {season} observaciones; hay {len(history)}"
        )
    pattern = history[-season:]
    return pattern[np.arange(horizon) % season]


def persistence(history: np.ndarray, horizon: int) -> np.ndarray:
    history = np.asarray(history, dtype=float).reshape(-1)
    if horizon < 1:
        raise ValueError("horizon debe ser >= 1")
    if len(history) == 0:
        raise ValueError("El baseline necesita al menos una observación")
    return np.repeat(history[-1], horizon)


def seasonal_naive_matrix(
    target: np.ndarray,
    target_starts: np.ndarray,
    horizon: int,
    season: int = 24,
) -> np.ndarray:
    """Baseline para cada ventana de test.

    `target_starts` contiene el índice de la primera hora objetivo de cada
    ventana; el baseline solo mira las `season` horas anteriores a ese índice.
    """

    target = np.asarray(target, dtype=float).reshape(-1)
    starts = np.asarray(target_starts, dtype=int).reshape(-1)
    if len(starts) == 0:
        return np.empty((0, horizon), dtype=float)
    rows: list[np.ndarray] = []
    for start in starts:
        if start < season:
            raise ValueError("No hay historia suficiente antes de una ventana de test")
        rows.append(seasonal_naive(target[:start], horizon, season=season))
    return np.vstack(rows)
