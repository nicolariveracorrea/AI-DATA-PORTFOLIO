from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from sentinel.api.schemas import TransactionRequest
from sentinel.generate import generate_transactions
from sentinel.model import ModelLoadError, SentinelModel
from sentinel.train import (
    TrainingConfig,
    load_dataset,
    save_artifact,
    temporal_split,
    train_model,
)


@pytest.fixture(scope="module")
def trained_artifact(tmp_path_factory: pytest.TempPathFactory):
    directory = tmp_path_factory.mktemp("model")
    frame = generate_transactions(
        rows=3_000,
        seed=99,
        target_fraud_rate=0.05,
        start_date="2025-01-01",
        days=90,
    )
    config = TrainingConfig(
        seed=42,
        num_boost_round=30,
        nthread=2,
        review_cost=5.0,
        amount_cap=5_000.0,
    )
    trained = train_model(frame, config=config)
    path = save_artifact(trained, directory)
    return directory, path, trained, frame


def test_temporal_split_is_chronological_and_disjoint(trained_artifact) -> None:
    _, _, _, frame = trained_artifact
    splits = temporal_split(frame)
    train = splits["train"]
    validation = splits["validation"]
    test = splits["test"]
    assert len(train) + len(validation) + len(test) == len(frame)
    assert train["event_time"].max() < validation["event_time"].min()
    assert validation["event_time"].max() < test["event_time"].min()
    assert train["is_fraud"].nunique() == 2
    assert validation["is_fraud"].nunique() == 2
    assert test["is_fraud"].nunique() == 2


def test_saved_artifact_loads_and_scores(trained_artifact, transaction_payload) -> None:
    directory, path, trained, _ = trained_artifact
    assert path.exists()
    assert path.name == "sentinel_fraud.json"
    metadata = json.loads((directory / "model_metadata.json").read_text())
    assert metadata["model_version"].startswith("sentinel-xgb-")
    assert metadata["thresholds"]["selected"] == pytest.approx(
        metadata["threshold_tuning"]["cost_threshold"]
    )
    assert metadata["metrics"]["test"]["roc_auc"] > 0.8
    assert metadata["metrics"]["test"]["pr_auc"] > 0.2

    model = SentinelModel.load(directory)
    assert model.model_version == metadata["model_version"]
    assert model.threshold == pytest.approx(metadata["thresholds"]["selected"])
    assert len(model.feature_names) == 34

    request = TransactionRequest.model_validate(transaction_payload)
    scores = model.predict_proba([request.to_features(), request.to_features()])
    assert len(scores) == 2
    assert all(0.0 <= score <= 1.0 for score in scores)
    assert scores[0] == pytest.approx(scores[1])

    info = model.info()
    assert info["model_version"] == model.model_version
    assert info["threshold"] == model.threshold
    assert info["feature_count"] == 34
    assert "test" in info["metrics"]


def test_checksum_mismatch_is_rejected(trained_artifact, tmp_path: Path) -> None:
    directory, _, _, _ = trained_artifact
    copied = tmp_path / "copied"
    shutil.copytree(directory, copied)
    model_file = copied / "sentinel_fraud.json"
    model_file.write_bytes(model_file.read_bytes() + b"\n")
    with pytest.raises(ModelLoadError, match="checksum"):
        SentinelModel.load(copied)


def test_missing_metadata_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ModelLoadError, match="metadata not found"):
        SentinelModel.load(tmp_path)


def test_missing_model_file_is_rejected(trained_artifact, tmp_path: Path) -> None:
    directory, _, _, _ = trained_artifact
    copied = tmp_path / "copied"
    shutil.copytree(directory, copied)
    (copied / "sentinel_fraud.json").unlink()
    with pytest.raises(ModelLoadError, match="model file not found"):
        SentinelModel.load(copied)


def test_load_dataset_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="dataset not found"):
        load_dataset(tmp_path / "nope.csv")
