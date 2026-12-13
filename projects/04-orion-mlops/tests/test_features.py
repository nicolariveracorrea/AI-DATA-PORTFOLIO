"""Tests del contrato de features y del pipeline de preprocesamiento."""

from __future__ import annotations

import numpy as np
import pytest

from orion.data import generate_dataset
from orion.features import (
    RAW_FEATURES,
    build_estimator,
    build_input_frame,
    build_pipeline,
    feature_schema,
    prepare_feature_frame,
)


def test_pipeline_handles_unknown_categories_and_nulls():
    frame = generate_dataset(n_samples=500, seed=4)
    pipeline = build_pipeline("logistic", seed=4)
    pipeline.fit(prepare_feature_frame(frame), frame["churn"])
    sample = prepare_feature_frame(frame).head(20).copy()
    sample.loc[0, "region"] = "unknown_region"
    sample.loc[1, "credit_score"] = np.nan
    probabilities = pipeline.predict_proba(sample)
    assert probabilities.shape == (20, 2)
    assert np.isfinite(probabilities).all()
    assert ((probabilities >= 0) & (probabilities <= 1)).all()


def test_build_input_frame_orders_and_coerces():
    frame = build_input_frame(
        [
            {
                "customer_id": "CUST-1",
                "tenure_months": "12",
                "credit_score": None,
                "has_discount": True,
                "unknown_extra": "ignored",
            }
        ]
    )
    assert list(frame.columns) == list(RAW_FEATURES)
    assert frame.loc[0, "tenure_months"] == 12
    assert np.isnan(frame.loc[0, "credit_score"])
    assert bool(frame.loc[0, "has_discount"]) is True


def test_build_input_frame_requires_records():
    with pytest.raises(ValueError, match="al menos un registro"):
        build_input_frame([])


def test_feature_schema_matches_contract():
    schema = feature_schema()
    assert set(schema) == {"numeric", "categorical", "boolean"}
    assert sum(len(values) for values in schema.values()) == len(RAW_FEATURES) == 12


def test_unknown_model_kind_is_rejected():
    with pytest.raises(ValueError, match="model_kind"):
        build_estimator("svm-magico")


def test_default_estimator_fits_and_predicts():
    frame = generate_dataset(n_samples=600, seed=21)
    pipeline = build_pipeline("hist-gradient", seed=21)
    pipeline.fit(prepare_feature_frame(frame), frame["churn"])
    probabilities = pipeline.predict_proba(prepare_feature_frame(frame).head(10))
    assert probabilities.shape == (10, 2)
    assert probabilities[:, 1].std() > 0
