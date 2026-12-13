"""Tests de métricas, umbral y payload de evaluación."""

from __future__ import annotations

import numpy as np
import pytest

from orion.evaluation import build_evaluation_payload, choose_threshold, metrics_at_threshold


def test_threshold_separates_perfect_scores():
    y_true = np.array([0, 0, 1, 1])
    probabilities = np.array([0.05, 0.2, 0.8, 0.95])
    threshold = choose_threshold(y_true, probabilities)
    assert 0.2 < threshold <= 0.8
    metrics = metrics_at_threshold(y_true, probabilities, threshold)
    assert metrics["f1"] == 1.0
    assert metrics["roc_auc"] == 1.0
    assert metrics["predicted_positive_rate"] == 0.5


def test_threshold_returns_midpoint_for_single_finite_threshold():
    y_true = np.array([0, 1])
    probabilities = np.array([0.1, 0.9])
    assert choose_threshold(y_true, probabilities) == pytest.approx(0.9)


def test_metrics_reflect_errors():
    y_true = np.array([0, 0, 1, 1])
    probabilities = np.array([0.9, 0.8, 0.2, 0.1])
    metrics = metrics_at_threshold(y_true, probabilities, 0.5)
    assert metrics["accuracy"] == 0.0
    assert metrics["recall"] == 0.0
    assert metrics["roc_auc"] == 0.0


def test_evaluation_payload_has_curves_and_confusion_matrix():
    y_true = np.array([0, 0, 1, 1, 0, 1])
    probabilities = np.array([0.1, 0.2, 0.8, 0.9, 0.4, 0.7])
    payload = build_evaluation_payload(y_true, probabilities, 0.5)
    assert payload["threshold"] == 0.5
    assert payload["confusion_matrix"]["labels"] == ["no_churn", "churn"]
    matrix = np.array(payload["confusion_matrix"]["matrix"])
    assert matrix.shape == (2, 2)
    assert matrix.sum() == len(y_true)
    assert len(payload["roc_curve"]["fpr"]) == len(payload["roc_curve"]["tpr"])
    assert set(payload["classification_report"]) >= {"no_churn", "churn", "accuracy"}
