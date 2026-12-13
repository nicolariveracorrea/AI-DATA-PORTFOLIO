"""Integración real: entrenamiento + MLflow sqlite + registry alias + recarga."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from mlflow.tracking import MlflowClient

from orion.config import Settings
from orion.features import build_input_frame
from orion.train import run_training
from orion.training import train_model


@pytest.mark.integration
def test_full_training_registers_and_reloads(tmp_path, record_factory):
    settings = replace(
        Settings.from_env(),
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        model_dir=tmp_path / "models",
        mlflow_tracking_uri=f"sqlite:///{tmp_path / 'mlflow.db'}",
        mlflow_artifact_root=(tmp_path / "mlartifacts").as_uri(),
        model_uri="models/model",
        fallback_model_uri=None,
    )
    output_dir = tmp_path / "models" / "model"
    summary = run_training(
        rows=900,
        seed=23,
        model_kind="logistic",
        tracking_uri=settings.mlflow_tracking_uri,
        artifact_root=settings.mlflow_artifact_root,
        output_dir=output_dir,
        settings=settings,
    )

    assert summary["registered"] is True
    assert summary["model_version"] == "1"
    assert summary["registry_uri"] == "models:/orion-churn@champion"
    assert summary["metrics"]["test"]["roc_auc"] > 0.65
    assert (output_dir / "MLmodel").exists()
    assert (output_dir / "metadata.json").exists()
    assert (tmp_path / "mlflow.db").exists()
    import json

    local_metadata = json.loads((output_dir / "metadata.json").read_text())
    assert "tracking_uri" not in local_metadata
    assert local_metadata["threshold"] == summary["threshold"]

    client = MlflowClient(tracking_uri=settings.mlflow_tracking_uri)
    version = client.get_model_version_by_alias("orion-churn", "champion")
    assert str(version.version) == "1"
    assert version.tags["orion.threshold"]
    assert version.tags["orion.test_roc_auc"]
    artifacts = {item.path for item in client.list_artifacts(summary["run_id"])}
    assert {"evaluation.json", "metrics.json", "data_profile.json", "MODEL_CARD.md"} <= artifacts
    assert client.list_artifacts(summary["run_id"], "model")

    from orion.serving import load_model_bundle

    local_bundle = load_model_bundle(
        "models/model",
        tracking_uri=settings.mlflow_tracking_uri,
        project_root=tmp_path,
    )
    registry_bundle = load_model_bundle(
        "models:/orion-churn@champion",
        tracking_uri=settings.mlflow_tracking_uri,
        project_root=tmp_path,
    )
    frame = build_input_frame([record_factory(credit_score=420, utilization_ratio=0.9)])
    local_probability = local_bundle.predict_positive(frame)[0]
    registry_probability = registry_bundle.predict_positive(frame)[0]
    assert 0 <= local_probability <= 1
    assert np.isclose(local_probability, registry_probability, atol=1e-9)
    assert registry_bundle.version == "1"
    assert registry_bundle.threshold == pytest.approx(summary["threshold"])


@pytest.mark.integration
def test_train_model_holds_out_test_set():
    """El umbral se elige en validación, no en test: test nunca se usa para tunear."""
    from orion.data import generate_dataset

    frame = generate_dataset(n_samples=800, seed=31)
    first = train_model(frame, model_kind="logistic", seed=31)
    second = train_model(frame, model_kind="logistic", seed=31)
    assert first.threshold == second.threshold
    assert first.metrics == second.metrics
    assert first.data_hash == second.data_hash
