"""Métricas de error y comparación con baseline."""

from __future__ import annotations

import numpy as np

DEFAULT_EPSILON = 1e-8


def _flatten_pair(y_true: np.ndarray, y_pred: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    true = np.asarray(y_true, dtype=float).reshape(-1)
    pred = np.asarray(y_pred, dtype=float).reshape(-1)
    if true.shape != pred.shape:
        raise ValueError(f"Formas incompatibles: y_true={true.shape}, y_pred={pred.shape}")
    if true.size == 0:
        raise ValueError("No hay observaciones para evaluar")
    if not np.isfinite(true).all() or not np.isfinite(pred).all():
        raise ValueError("Las métricas requieren valores finitos")
    return true, pred


def mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    true, pred = _flatten_pair(y_true, y_pred)
    return float(np.mean(np.abs(true - pred)))


def rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    true, pred = _flatten_pair(y_true, y_pred)
    return float(np.sqrt(np.mean((true - pred) ** 2)))


def mape(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    *,
    epsilon: float = DEFAULT_EPSILON,
) -> float:
    """MAPE en porcentaje, robusto ante denominadores cercanos a cero."""

    true, pred = _flatten_pair(y_true, y_pred)
    denominator = np.maximum(np.abs(true), epsilon)
    return float(np.mean(np.abs((true - pred) / denominator)) * 100.0)


def evaluate_forecast(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    *,
    epsilon: float = DEFAULT_EPSILON,
) -> dict[str, float | int]:
    true, pred = _flatten_pair(y_true, y_pred)
    return {
        "mae": mae(true, pred),
        "rmse": rmse(true, pred),
        "mape": mape(true, pred, epsilon=epsilon),
        "n_obs": int(true.size),
    }


def mae_by_step(y_true: np.ndarray, y_pred: np.ndarray) -> list[float]:
    true = np.asarray(y_true, dtype=float)
    pred = np.asarray(y_pred, dtype=float)
    if true.shape != pred.shape:
        raise ValueError("y_true e y_pred deben tener la misma forma")
    if true.ndim != 2:
        raise ValueError("mae_by_step espera matrices (n_windows, horizon)")
    return [float(value) for value in np.mean(np.abs(true - pred), axis=0)]


def improvement_pct(baseline_value: float, model_value: float) -> float:
    """Mejora relativa; positivo significa que el modelo tiene menor error."""

    if baseline_value <= 0:
        return 0.0
    return float((baseline_value - model_value) / baseline_value * 100.0)
