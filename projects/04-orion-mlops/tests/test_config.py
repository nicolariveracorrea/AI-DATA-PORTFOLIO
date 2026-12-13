"""Tests de configuración y utilidades."""

from __future__ import annotations

import pytest

from orion.config import Settings
from orion.utils import dump_json, json_safe, redact_uri

ENV_VARS = [
    "MLFLOW_TRACKING_URI",
    "MLFLOW_ARTIFACT_ROOT",
    "MLFLOW_EXPERIMENT",
    "MODEL_REGISTRY_NAME",
    "MODEL_REGISTRY_ALIAS",
    "MODEL_URI",
    "FALLBACK_MODEL_URI",
    "API_HOST",
    "API_PORT",
    "ORION_API_TOKEN",
    "LOG_LEVEL",
    "MAX_BATCH_SIZE",
    "ORION_DATA_DIR",
    "ORION_MODEL_DIR",
]


def test_defaults_are_local_and_safe(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    settings = Settings.from_env()
    assert settings.mlflow_tracking_uri.startswith("sqlite:")
    assert settings.model_uri == "models/model"
    assert settings.api_host == "127.0.0.1"
    assert settings.api_port == 8100
    assert settings.api_token is None
    assert settings.max_batch_size == 100


def test_environment_overrides(monkeypatch):
    monkeypatch.setenv("API_PORT", "9911")
    monkeypatch.setenv("MODEL_URI", "models:/orion-churn@champion")
    monkeypatch.setenv("ORION_API_TOKEN", "token-largo")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("MAX_BATCH_SIZE", "25")
    settings = Settings.from_env()
    assert settings.api_port == 9911
    assert settings.model_uri == "models:/orion-churn@champion"
    assert settings.api_token == "token-largo"
    assert settings.log_level == "DEBUG"
    assert settings.max_batch_size == 25


def test_invalid_port_has_clear_error(monkeypatch):
    monkeypatch.setenv("API_PORT", "no-es-puerto")
    with pytest.raises(ValueError, match="API_PORT"):
        Settings.from_env()


def test_resolve_local_path_is_project_relative(tmp_path):
    settings = Settings.from_env()
    resolved = settings.resolve_local_path("models/model")
    assert resolved == settings.project_root / "models" / "model"
    assert settings.resolve_local_path(str(tmp_path / "abs")).is_absolute()


def test_json_safe_handles_numpy_and_nested():
    import numpy as np

    payload = {"a": np.int64(2), "b": [np.float64(1.5)], "c": np.array([1])}
    encoded = dump_json(payload)
    assert '"a": 2' in encoded
    assert json_safe(payload)["b"] == [1.5]


def test_redact_uri_hides_password():
    assert (
        redact_uri("http://user:secret@mlflow.example:5500/path?x=1")
        == "http://user:***@mlflow.example:5500/path?x=1"
    )
    assert redact_uri("sqlite:////tmp/mlflow.db") == "sqlite:////tmp/mlflow.db"
    assert redact_uri("http://mlflow:5500") == "http://mlflow:5500"
