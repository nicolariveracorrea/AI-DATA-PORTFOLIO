"""Cost-based and F1-based threshold tuning on a validation split.

False positives cost a fixed manual-review fee. False negatives cost the
transaction amount, capped to avoid one whale dominating the decision. The
selected threshold minimises expected cost; the F1 optimum is reported for
comparison, not used for serving.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class ThresholdTuning:
    cost_threshold: float
    cost: float
    f1_threshold: float
    f1: float
    review_cost: float
    amount_cap: float
    transaction_count: int
    fraud_count: int
    prevalence: float
    alerts_at_cost_threshold: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _prepare(
    y_true: np.ndarray | list[int],
    probabilities: np.ndarray | list[float],
    amounts: np.ndarray | list[float],
    amount_cap: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    y = np.asarray(y_true, dtype=np.int64).ravel()
    p = np.asarray(probabilities, dtype=np.float64).ravel()
    a = np.asarray(amounts, dtype=np.float64).ravel()
    if not (len(y) == len(p) == len(a)):
        raise ValueError("y_true, probabilities and amounts must have equal length")
    if len(y) == 0:
        raise ValueError("cannot tune a threshold on an empty dataset")
    if not np.all(np.isfinite(p)) or np.any((p < 0.0) | (p > 1.0)):
        raise ValueError("probabilities must be finite and within [0, 1]")
    if not np.all(np.isfinite(a)) or np.any(a <= 0.0):
        raise ValueError("amounts must be finite and positive")
    if not np.all((y == 0) | (y == 1)):
        raise ValueError("y_true must contain only 0 and 1")
    if amount_cap <= 0:
        raise ValueError("amount_cap must be positive")
    return y, p, np.minimum(a, amount_cap)


def expected_cost(
    y_true: np.ndarray | list[int],
    y_pred: np.ndarray | list[bool],
    amounts: np.ndarray | list[float],
    review_cost: float = 5.0,
    amount_cap: float = 5_000.0,
) -> float:
    """Total cost of a hard-label decision: review fees + missed fraud amount."""
    y, pred, capped = _prepare(y_true, np.asarray(y_pred, dtype=float), amounts, amount_cap)
    if len(pred) != len(y):
        raise ValueError("y_true and y_pred must have equal length")
    predicted = pred.astype(bool)
    false_positives = int(np.sum(predicted & (y == 0)))
    missed_amount = float(np.sum(capped[(~predicted) & (y == 1)]))
    return review_cost * false_positives + missed_amount


def confusion_counts(
    y_true: np.ndarray | list[int],
    y_pred: np.ndarray | list[bool],
) -> dict[str, int]:
    y = np.asarray(y_true, dtype=np.int64).ravel()
    pred = np.asarray(y_pred, dtype=bool).ravel()
    if len(y) != len(pred):
        raise ValueError("y_true and y_pred must have equal length")
    tp = int(np.sum(pred & (y == 1)))
    fp = int(np.sum(pred & (y == 0)))
    tn = int(np.sum(~pred & (y == 0)))
    fn = int(np.sum(~pred & (y == 1)))
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn}


def tune_threshold(
    y_true: np.ndarray | list[int],
    probabilities: np.ndarray | list[float],
    amounts: np.ndarray | list[float],
    review_cost: float = 5.0,
    amount_cap: float = 5_000.0,
) -> ThresholdTuning:
    """Choose thresholds from validation scores in O(n log n).

    Positive predictions are ``probability >= threshold``. For equal-cost
    candidates the higher threshold wins (fewer customer alerts).
    """
    if review_cost < 0:
        raise ValueError("review_cost must be non-negative")
    y, p, capped_amounts = _prepare(y_true, probabilities, amounts, amount_cap)
    positives = int(y.sum())
    negatives = len(y) - positives
    if positives == 0 or negatives == 0:
        raise ValueError("threshold tuning requires both fraud and non-fraud rows")

    total_fraud_amount = float(capped_amounts[y == 1].sum())
    order = np.argsort(-p, kind="stable")
    sorted_p = p[order]
    sorted_y = y[order]
    sorted_amount = capped_amounts[order]

    best_cost = float("inf")
    best_cost_threshold = 1.0
    best_f1 = -1.0
    best_f1_threshold = 1.0
    if sorted_p[0] < 1.0:
        best_cost = total_fraud_amount
        best_cost_threshold = 1.0
        best_f1 = 0.0

    tp = fp = 0
    remaining_fraud_amount = total_fraud_amount
    index = 0
    while index < len(sorted_p):
        score = sorted_p[index]
        stop = index
        while stop < len(sorted_p) and sorted_p[stop] == score:
            if sorted_y[stop] == 1:
                tp += 1
                remaining_fraud_amount -= float(sorted_amount[stop])
            else:
                fp += 1
            stop += 1
        index = stop

        alerts = tp + fp
        precision = tp / alerts if alerts else 0.0
        recall = tp / positives if positives else 0.0
        f1 = (
            2.0 * precision * recall / (precision + recall)
            if precision + recall > 0
            else 0.0
        )
        cost = review_cost * fp + remaining_fraud_amount

        # Every group boundary is a valid candidate threshold, including 1.0.
        if cost < best_cost - 1e-9 or (
            abs(cost - best_cost) <= 1e-9 and score > best_cost_threshold
        ):
            best_cost = cost
            best_cost_threshold = float(score)
        if f1 > best_f1 + 1e-12 or (
            abs(f1 - best_f1) <= 1e-12 and score > best_f1_threshold
        ):
            best_f1 = f1
            best_f1_threshold = float(score)
        index = stop

    alerts_at_best = int(np.sum(p >= best_cost_threshold))
    return ThresholdTuning(
        cost_threshold=best_cost_threshold,
        cost=round(best_cost, 2),
        f1_threshold=best_f1_threshold,
        f1=round(best_f1, 6),
        review_cost=review_cost,
        amount_cap=amount_cap,
        transaction_count=len(y),
        fraud_count=positives,
        prevalence=round(positives / len(y), 6),
        alerts_at_cost_threshold=alerts_at_best,
    )
