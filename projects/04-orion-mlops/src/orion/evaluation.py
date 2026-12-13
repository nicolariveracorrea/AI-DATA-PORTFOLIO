"""Métricas de clasificación, umbral de decisión y payload de evaluación."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)


def choose_threshold(y_true: np.ndarray, probabilities: np.ndarray) -> float:
    """Umbral que maximiza F1 en validación; empate -> el más cercano a 0.5."""
    precision, recall, thresholds = precision_recall_curve(y_true, probabilities)
    if thresholds.size == 0:
        return 0.5
    denominator = precision + recall
    f1 = np.divide(
        2 * precision * recall,
        denominator,
        out=np.zeros_like(denominator, dtype=float),
        where=denominator > 0,
    )[:-1]
    best = float(np.max(f1))
    candidates = np.flatnonzero(np.isclose(f1, best, atol=1e-12))
    best_index = min(candidates, key=lambda index: abs(float(thresholds[index]) - 0.5))
    return round(float(thresholds[best_index]), 4)


def metrics_at_threshold(
    y_true: np.ndarray, probabilities: np.ndarray, threshold: float
) -> dict[str, float | int]:
    predictions = (probabilities >= threshold).astype(int)
    return {
        "n": int(len(y_true)),
        "roc_auc": round(float(roc_auc_score(y_true, probabilities)), 6),
        "average_precision": round(float(average_precision_score(y_true, probabilities)), 6),
        "accuracy": round(float(accuracy_score(y_true, predictions)), 6),
        "precision": round(float(precision_score(y_true, predictions, zero_division=0)), 6),
        "recall": round(float(recall_score(y_true, predictions, zero_division=0)), 6),
        "f1": round(float(f1_score(y_true, predictions, zero_division=0)), 6),
        "log_loss": round(float(log_loss(y_true, probabilities, labels=[0, 1])), 6),
        "brier_score": round(float(brier_score_loss(y_true, probabilities)), 6),
        "threshold": threshold,
        "predicted_positive_rate": round(float(predictions.mean()), 6),
        "actual_positive_rate": round(float(np.asarray(y_true).mean()), 6),
    }


def _downsample_indices(length: int, points: int = 51) -> np.ndarray:
    if length <= points:
        return np.arange(length)
    return np.unique(np.linspace(0, length - 1, points).astype(int))


def _curve(fpr: np.ndarray, tpr: np.ndarray) -> dict[str, list[float]]:
    indices = _downsample_indices(len(fpr))
    return {
        "fpr": [round(float(value), 6) for value in fpr[indices]],
        "tpr": [round(float(value), 6) for value in tpr[indices]],
    }


def build_evaluation_payload(
    y_true: np.ndarray, probabilities: np.ndarray, threshold: float
) -> dict[str, Any]:
    predictions = (probabilities >= threshold).astype(int)
    fpr, tpr, _ = roc_curve(y_true, probabilities)
    precision_curve, recall_curve, _ = precision_recall_curve(y_true, probabilities)
    matrix = confusion_matrix(y_true, predictions, labels=[0, 1])
    report = classification_report(
        y_true,
        predictions,
        output_dict=True,
        zero_division=0,
        target_names=["no_churn", "churn"],
    )
    pr_indices = _downsample_indices(len(precision_curve))
    return {
        "threshold": threshold,
        "metrics": metrics_at_threshold(y_true, probabilities, threshold),
        "classification_report": report,
        "confusion_matrix": {
            "labels": ["no_churn", "churn"],
            "matrix": matrix.astype(int).tolist(),
        },
        "roc_curve": _curve(fpr, tpr),
        "precision_recall_curve": {
            "precision": [round(float(value), 6) for value in precision_curve[pr_indices]],
            "recall": [round(float(value), 6) for value in recall_curve[pr_indices]],
        },
    }
