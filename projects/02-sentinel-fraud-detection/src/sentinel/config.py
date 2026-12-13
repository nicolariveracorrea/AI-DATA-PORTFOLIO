"""Environment-backed settings. No secrets are required for the demo."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_MODEL_DIR = PROJECT_ROOT / "models"
DEFAULT_DATA_PATH = PROJECT_ROOT / "data" / "transactions.csv"
MODEL_FILENAME = "sentinel_fraud.json"
METADATA_FILENAME = "model_metadata.json"
ARTIFACT_SCHEMA_VERSION = 1

DEFAULT_TRANSACTION_TOPIC = "transactions.raw"
DEFAULT_ALERT_TOPIC = "fraud.alerts"


@dataclass(frozen=True)
class Settings:
    """Runtime configuration, loaded from the environment on every app start."""

    model_dir: Path
    data_path: Path
    kafka_bootstrap_servers: str
    kafka_transaction_topic: str
    kafka_alert_topic: str
    kafka_consumer_group: str
    max_batch_size: int
    log_level: str


def _env_path(name: str, default: Path) -> Path:
    raw = os.getenv(name)
    return Path(raw).expanduser() if raw else default


def load_settings() -> Settings:
    return Settings(
        model_dir=_env_path("SENTINEL_MODEL_DIR", DEFAULT_MODEL_DIR),
        data_path=_env_path("SENTINEL_DATA_PATH", DEFAULT_DATA_PATH),
        kafka_bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:19092"),
        kafka_transaction_topic=os.getenv(
            "KAFKA_TRANSACTION_TOPIC", DEFAULT_TRANSACTION_TOPIC
        ),
        kafka_alert_topic=os.getenv("KAFKA_ALERT_TOPIC", DEFAULT_ALERT_TOPIC),
        kafka_consumer_group=os.getenv("KAFKA_CONSUMER_GROUP", "sentinel-scorer"),
        max_batch_size=int(os.getenv("SENTINEL_MAX_BATCH_SIZE", "500")),
        log_level=os.getenv("SENTINEL_LOG_LEVEL", "INFO").upper(),
    )
