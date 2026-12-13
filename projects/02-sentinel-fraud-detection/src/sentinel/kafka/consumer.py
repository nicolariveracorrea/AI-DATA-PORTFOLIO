"""Consume transactions, score them, and publish flagged alerts.

At-least-once semantics: offsets are committed only after alert production
succeeds. A crash can duplicate an alert, so downstream consumers should
deduplicate on transaction_id/alert_id.
"""

from __future__ import annotations

import logging
import signal
import threading
from typing import Any

from kafka import KafkaConsumer, KafkaProducer

from ..config import load_settings
from ..model import ModelLoadError, SentinelModel
from .pipeline import json_bytes, process_payloads

logger = logging.getLogger("sentinel.consumer")


def main() -> int:
    settings = load_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    try:
        model = SentinelModel.load(settings.model_dir)
    except ModelLoadError as exc:
        logger.error("cannot start consumer: %s", exc)
        return 2

    producer = KafkaProducer(
        bootstrap_servers=settings.kafka_bootstrap_servers.split(","),
        acks="all",
        enable_idempotence=True,
        retries=5,
        linger_ms=10,
        key_serializer=lambda key: key.encode("utf-8"),
        value_serializer=json_bytes,
    )
    consumer = KafkaConsumer(
        settings.kafka_transaction_topic,
        bootstrap_servers=settings.kafka_bootstrap_servers.split(","),
        group_id=settings.kafka_consumer_group,
        auto_offset_reset="earliest",
        enable_auto_commit=False,
        max_poll_records=100,
        max_poll_interval_ms=300_000,
    )

    stop = threading.Event()

    def request_stop(signum: int, _frame: Any) -> None:
        logger.info("shutdown_requested signal=%s", signum)
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    logger.info(
        "consumer_started topic=%s group=%s threshold=%.6f model=%s",
        settings.kafka_transaction_topic,
        settings.kafka_consumer_group,
        model.threshold,
        model.model_version,
    )
    exit_code = 0
    try:
        while not stop.is_set():
            batches = consumer.poll(timeout_ms=1000, max_records=100)
            if not batches:
                continue
            payloads = [
                message.value for messages in batches.values() for message in messages
            ]
            result = process_payloads(payloads, model)
            for alert in result.alerts:
                producer.send(
                    settings.kafka_alert_topic,
                    key=alert["transaction"]["transaction_id"],
                    value=alert,
                )
            producer.flush(timeout=10)
            consumer.commit()
            logger.info(
                "batch_scored=%d flagged=%d invalid=%d",
                result.scored,
                len(result.alerts),
                result.invalid,
            )
    except Exception:
        logger.exception("consumer_failed; offsets not committed")
        exit_code = 1
    finally:
        consumer.close(autocommit=False)
        producer.close(timeout=10)
        logger.info("consumer_stopped")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
