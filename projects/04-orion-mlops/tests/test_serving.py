"""Tests de carga/validación del bundle y fallback de serving."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from orion.features import feature_schema
from orion.serving import ModelBundle, ModelLoadError, load_model_bundle, load_model_with_fallback


class _BrokenShapeModel:
    def predict_proba(self, frame):
        return np.ones((len(frame), 3))


class _ReversedClassesModel:
    classes_ = np.array([1, 0])

    def predict_proba(self, frame):
        return np.ones((len(frame), 2)) * 0.5


def test_bundle_validates_threshold_and_prediction_shape():
    bundle = ModelBundle(
        model=_BrokenShapeModel(),
        metadata={"threshold": 0.5},
        source="broken",
    )
    with pytest.raises(ModelLoadError, match="forma"):
        bundle.predict_positive(pd.DataFrame({"x": [1]}))

    reversed_bundle = ModelBundle(
        model=_ReversedClassesModel(),
        metadata={"threshold": 0.5},
        source="reversed",
    )
    with pytest.raises(ModelLoadError, match="clases"):
        reversed_bundle.predict_positive(pd.DataFrame({"x": [1]}))


@pytest.mark.parametrize("threshold", [0, 1, 1.5, "abc"])
def test_bundle_rejects_invalid_thresholds(threshold):
    bundle = ModelBundle(model=object(), metadata={"threshold": threshold}, source="x")
    with pytest.raises(ModelLoadError):
        _ = bundle.threshold


def test_bundle_exposes_version():
    bundle = ModelBundle(
        model=object(),
        metadata={"threshold": 0.5, "model_version": 3},
        source="registry",
    )
    assert bundle.version == "3"


def test_local_missing_model_has_actionable_error(tmp_path):
    with pytest.raises(ModelLoadError, match="make train"):
        load_model_bundle(
            "models/model",
            tracking_uri=f"sqlite:///{tmp_path / 'mlflow.db'}",
            project_root=tmp_path,
        )


def test_local_path_that_is_a_file_is_rejected(tmp_path):
    path = tmp_path / "not-a-dir.joblib"
    path.write_text("nope")
    with pytest.raises(ModelLoadError, match="directorio"):
        load_model_bundle(
            str(path),
            tracking_uri=f"sqlite:///{tmp_path / 'mlflow.db'}",
            project_root=tmp_path,
        )


def test_fallback_reports_both_errors(base_settings, tmp_path):
    settings = replace(
        base_settings,
        project_root=tmp_path,
        model_uri="missing-primary",
        fallback_model_uri="missing-fallback",
    )
    with pytest.raises(ModelLoadError) as error:
        load_model_with_fallback(settings)
    message = str(error.value)
    assert "missing-primary" in message
    assert "missing-fallback" in message


def test_default_metadata_contract():
    assert set(feature_schema()) == {"numeric", "categorical", "boolean"}
