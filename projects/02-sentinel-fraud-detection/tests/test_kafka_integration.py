"""Optional broker integration test.

Run only when explicitly enabled and a Kafka broker is reachable:

    SENTINEL_KAFKA_INTEGRATION=1 \
    KAFKA_BOOTSTRAP_SERVERS=localhost:19092 \
    pytest -m kafka tests/test_kafka_integration.py

The default suite never requires Kafka.
"""

from __future__ import annotations

import json
import os
import time
import uuid

import pytest
from kafka import KafkaConsumer, KafkaProducer
from kafka.admin import KafkaAdminClient, NewTopic

from sentinel.kafka.pipeline import json_bytes, process_payloads

pytestmark = pytest.mark.kafka

if os.getenv("SENTINEL_KAFKA_INTEGRATION") != "1":
    pytest.skip(
        "set SENTINEL_KAFKA_INTEGRATION=1 with a running broker to enable",
        allow_module_level=True,
    )


def test_produce_score_and_publish_alert(transaction_payload: dict, stub_scorer) -> None:
    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:19092")
    suffix = uuid.uuid4().hex[:12]
    raw_topic = f"sentinel-test-raw-{suffix}"
    alert_topic = f"sentinel-test-alerts-{suffix}"
    admin = KafkaAdminClient(bootstrap_servers=bootstrap.split(","))
    admin.create_topics(
        new_topics=[
            NewTopic(raw_topic, num_partitions=1, replication_factor=1),
            NewTopic(alert_topic, num_partitions=1, replication_factor=1),
        ],
        validate_only=False,
    )
    time.sleep(1.0)
    producer = KafkaProducer(
        bootstrap_servers=bootstrap.split(","),
        acks="all",
        key_serializer=lambda key: key.encode("utf-8"),
        value_serializer=json_bytes,
    )
    try:
        high = {**transaction_payload, "transaction_id": "TX-90000001", "amount": 900.0}
        low = {**transaction_payload, "transaction_id": "TX-90000002", "amount": 5.0}
        producer.send(raw_topic, key=high["transaction_id"], value=high)
        producer.send(raw_topic, key=low["transaction_id"], value=low)
        producer.flush(timeout=20)

        consumer = KafkaConsumer(
            raw_topic,
            bootstrap_servers=bootstrap.split(","),
            group_id=f"sentinel-test-{suffix}",
            auto_offset_reset="earliest",
            consumer_timeout_ms=20_000,
        )
        raw_messages = [message.value for message in consumer]
        consumer.close()
        assert len(raw_messages) == 2

        result = process_payloads(raw_messages, stub_scorer)
        assert result.scored == 2
        assert result.invalid == 0
        assert len(result.alerts) == 1
        producer.send(
            alert_topic,
            key=result.alerts[0]["transaction"]["transaction_id"],
            value=result.alerts[0],
        )
        producer.flush(timeout=20)

        alert_consumer = KafkaConsumer(
            alert_topic,
            bootstrap_servers=bootstrap.split(","),
            group_id=f"sentinel-test-alerts-{suffix}",
            auto_offset_reset="earliest",
            consumer_timeout_ms=20_000,
        )
        alerts = [json.loads(message.value) for message in alert_consumer]
        alert_consumer.close()
        assert len(alerts) == 1
        assert alerts[0]["transaction"]["transaction_id"] == "TX-90000001"
        assert alerts[0]["risk_level"] == "high"
    finally:
        producer.close(timeout=10)
        admin.delete_topics([raw_topic, alert_topic])
        admin.close()
