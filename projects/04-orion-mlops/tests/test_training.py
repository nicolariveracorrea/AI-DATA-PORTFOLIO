"""Tests del entrenamiento sin MLflow (splits, métricas, importancia)."""

from __future__ import annotations

import pytest

from orion.data import dataset_signature, generate_dataset
from orion.training import split_dataset, train_model


@pytest.fixture(scope="module")
def dataset():
    return generate_dataset(n_samples=1200, seed=17)


def test_split_is_stratified_disjoint_and_complete(dataset):
    train, validation, test = split_dataset(dataset, seed=17)
    total = len(train) + len(validation) + len(test)
    assert total == len(dataset)
    assert set(train["customer_id"]).isdisjoint(validation["customer_id"])
    assert set(train["customer_id"]).isdisjoint(test["customer_id"])
    assert set(validation["customer_id"]).isdisjoint(test["customer_id"])
    assert abs(len(test) / len(dataset) - 0.15) < 0.02


def test_train_logistic_produces_metrics_and_importance(dataset):
    result = train_model(dataset, model_kind="logistic", seed=17)
    assert result.threshold > 0
    assert result.threshold < 1
    assert set(result.metrics) == {"train", "validation", "test"}
    assert result.test_metrics["roc_auc"] > 0.65
    assert result.test_metrics["f1"] > 0.4
    assert result.evaluation["test"]["confusion_matrix"]["matrix"][1][1] >= 0
    assert len(result.feature_names) > len(result.pipeline.named_steps["preprocessor"].transformers)
    assert result.feature_importance
    top = result.feature_importance[0]
    assert set(top) == {"feature", "importance_mean", "importance_std"}
    assert result.params["model_kind"] == "logistic"
    assert result.params["model__C"] == 1.0
    assert result.data_hash == dataset_signature(dataset)


def test_train_default_hist_gradient(dataset):
    result = train_model(dataset, model_kind="hist-gradient", seed=17)
    assert result.test_metrics["roc_auc"] > 0.70
    assert result.params["model_kind"] == "hist-gradient"


def test_invalid_sizes_are_rejected(dataset):
    with pytest.raises(ValueError, match="test_size"):
        split_dataset(dataset, seed=1, test_size=0.6, validation_size=0.5)
