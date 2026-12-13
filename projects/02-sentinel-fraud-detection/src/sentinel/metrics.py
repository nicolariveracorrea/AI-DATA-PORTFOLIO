"""Classification metrics used by training and documented in the model card."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from .threshold import confusion_counts, expected_cost


def classification_metrics(
    y_true: np.ndarray | list[int],
    probabilities: np.ndarray | list[float],
    threshold: float,
    amounts: np.ndarray | list[float],
    review_cost: float = 5.0,
    amount_cap: float = 5_000.0,
) -> dict[str, Any]:
    y = np.asarray(y_true, dtype=np.int64).ravel()
    p = np.asarray(probabilities, dtype=np.float64).ravel()
    a = np.asarray(amounts, dtype=np.float64).ravel()
    if not (len(y) == len(p) == len(a)):
        raise ValueError("y_true, probabilities and amounts must have equal length")
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be within [0, 1]")
    if len(np.unique(y)) < 2:
        raise ValueError("AUC/PR metrics require both fraud and non-fraud rows")

    predicted = p >= threshold
    counts = confusion_counts(y, predicted)
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    prevalence = float(y.mean())
    total_cost = float(
        expected_cost(
            y,
            predicted,
            a,
            review_cost=review_cost,
            amount_cap=amount_cap,
        )
    )

    return {
        "threshold": round(float(threshold), 6),
        "roc_auc": round(float(roc_auc_score(y, p)), 6),
        "pr_auc": round(float(average_precision_score(y, p)), 6),
        "brier": round(float(np.mean((p - y) ** 2)), 6),
        "precision": round(float(precision), 6),
        "recall": round(float(recall), 6),
        "f1": round(float(f1), 6),
        "precision_lift": round(float(precision / prevalence), 4)
        if prevalence
        else 0.0,
        "alert_count": int(predicted.sum()),
        "alert_rate": round(float(predicted.mean()), 6),
        "fraud_count": int(y.sum()),
        "transaction_count": int(len(y)),
        "prevalence": round(prevalence, 6),
        "confusion": counts,
        "expected_cost_usd": round(total_cost, 2),
        "cost_per_transaction_usd": round(total_cost / len(y), 6),
    }
