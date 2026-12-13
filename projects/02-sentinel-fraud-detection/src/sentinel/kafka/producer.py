"""Publish historical transactions to Kafka for a live-scoring demo."""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd
from kafka import KafkaProducer

from ..config import load_settings
from .pipeline import json_bytes


def transaction_payload(row: pd.Series | dict[str, Any]) -> dict[str, Any]:
    """Build an API transaction from a dataset row; ground truth is omitted."""
    event_time = pd.Timestamp(row["event_time"])
    if event_time.tzinfo is None:
        event_time = event_time.tz_localize("UTC")
    else:
        event_time = event_time.tz_convert("UTC")
    return {
        "transaction_id": str(row["transaction_id"]),
        "customer_id": str(row["customer_id"]),
        "event_time": event_time.isoformat().replace("+00:00", "Z"),
        "amount": float(row["amount"]),
        "channel": str(row["channel"]),
        "country": str(row["country"]),
        "merchant_category": str(row["merchant_category"]),
        "velocity_24h": int(row["velocity_24h"]),
        "device_risk": float(row["device_risk"]),
        "is_cross_border": bool(row["is_cross_border"]),
    }


def main(argv: Sequence[str] | None = None) -> int:
    settings = load_settings()
    parser = argparse.ArgumentParser(description="Send synthetic transactions to Kafka")
    parser.add_argument("--bootstrap-servers", default=settings.kafka_bootstrap_servers)
    parser.add_argument("--topic", default=settings.kafka_transaction_topic)
    parser.add_argument("--data", type=Path, default=settings.data_path)
    parser.add_argument("--count", type=int, default=25)
    parser.add_argument("--rate", type=float, default=5.0, help="messages per second")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--only-fraud",
        action="store_true",
        help="sample known-fraud rows so the alert path is easy to see",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.count < 1:
        parser.error("--count must be >= 1")
    if args.rate < 0:
        parser.error("--rate must be >= 0")
    if not args.data.exists():
        print(f"dataset not found: {args.data}; run 'make data' first")
        return 2

    frame = pd.read_csv(args.data)
    required = {
        "transaction_id",
        "customer_id",
        "event_time",
        "amount",
        "channel",
        "country",
        "merchant_category",
        "velocity_24h",
        "device_risk",
        "is_cross_border",
        "is_fraud",
    }
    missing = required.difference(frame.columns)
    if missing:
        print(f"dataset is missing columns: {sorted(missing)}")
        return 2
    if args.only_fraud:
        frame = frame[frame["is_fraud"] == 1]
        if frame.empty:
            print("dataset has no fraud rows to sample")
            return 2

    sample_size = min(args.count, len(frame))
    sample = frame.sample(n=sample_size, random_state=args.seed)
    payloads = [transaction_payload(row) for _, row in sample.iterrows()]
    if sample_size < args.count:
        print(f"only {sample_size} candidate rows available; sending {sample_size}")

    if args.dry_run:
        print(json.dumps(payloads[0], indent=2, sort_keys=True))
        print(f"dry-run: would send {len(payloads)} messages to {args.topic}")
        return 0

    producer = KafkaProducer(
        bootstrap_servers=args.bootstrap_servers.split(","),
        acks="all",
        enable_idempotence=True,
        retries=5,
        linger_ms=10,
        key_serializer=lambda key: key.encode("utf-8"),
        value_serializer=json_bytes,
    )
    try:
        for index, payload in enumerate(payloads, start=1):
            producer.send(args.topic, key=payload["transaction_id"], value=payload)
            if args.rate > 0:
                time.sleep(1.0 / args.rate)
            if index % 10 == 0 or index == len(payloads):
                print(f"sent {index}/{len(payloads)}")
        producer.flush(timeout=30)
    finally:
        producer.close(timeout=10)
    print(
        f"done: {len(payloads)} transactions -> {args.topic} "
        f"at {args.bootstrap_servers}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
