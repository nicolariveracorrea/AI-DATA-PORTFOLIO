"""Seeded synthetic transaction generator.

The fraud label is produced by a latent risk model over features that are
available *at authorization time*. Velocity is computed causally from earlier
transactions only, so no future information leaks into the features.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .schema import CHANNELS, COUNTRIES, DATASET_COLUMNS, MERCHANT_CATEGORIES

_AMOUNT_MEDIAN = {
    "crypto": 520.0,
    "electronics": 280.0,
    "fashion": 85.0,
    "fuel": 55.0,
    "gift_cards": 120.0,
    "grocery": 42.0,
    "healthcare": 110.0,
    "restaurant": 32.0,
    "subscriptions": 19.0,
    "travel": 380.0,
}
_AMOUNT_SIGMA = {
    "crypto": 1.15,
    "electronics": 1.00,
    "fashion": 0.75,
    "fuel": 0.55,
    "gift_cards": 0.90,
    "grocery": 0.65,
    "healthcare": 0.85,
    "restaurant": 0.60,
    "subscriptions": 0.45,
    "travel": 1.05,
}
_CATEGORY_PROB = {
    "crypto": 0.035,
    "electronics": 0.10,
    "fashion": 0.10,
    "fuel": 0.12,
    "gift_cards": 0.04,
    "grocery": 0.22,
    "healthcare": 0.08,
    "restaurant": 0.14,
    "subscriptions": 0.145,
    "travel": 0.06,
}
_CATEGORY_FRAUD_EFFECT = {
    "crypto": 2.00,
    "electronics": 0.90,
    "fashion": 0.15,
    "fuel": -0.90,
    "gift_cards": 1.80,
    "grocery": -1.20,
    "healthcare": -0.50,
    "restaurant": -0.75,
    "subscriptions": -0.25,
    "travel": 0.80,
}
_CHANNEL_PROB = {"api": 0.05, "atm": 0.04, "mobile": 0.24, "pos": 0.38, "web": 0.29}
_CHANNEL_FRAUD_EFFECT = {"api": 1.00, "atm": 0.40, "mobile": 0.90, "pos": -1.20, "web": 1.10}
_CHANNEL_AMOUNT_FACTOR = {"api": 1.15, "atm": 0.45, "mobile": 1.00, "pos": 0.85, "web": 1.05}
_DEVICE_BETA = {  # (alpha, beta): lower risk for card-present channels
    "api": (1.8, 3.5),
    "atm": (1.2, 8.0),
    "mobile": (1.7, 4.0),
    "pos": (1.2, 8.0),
    "web": (1.6, 3.8),
}
_HOUR_WEIGHTS = np.array(
    [0.20, 0.12, 0.08, 0.06, 0.06, 0.10, 0.30, 0.55, 0.75, 0.85, 0.90, 0.95,
     0.95, 0.90, 0.85, 0.85, 0.90, 1.00, 1.10, 1.15, 1.00, 0.80, 0.55, 0.35],
    dtype=np.float64,
)


def _sigmoid(values: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(values, -30.0, 30.0)))


def _calibrate_intercept(components: np.ndarray, target_rate: float) -> float:
    """Find the intercept whose mean predicted probability equals target_rate."""
    low, high = -25.0, 5.0
    for _ in range(80):
        mid = (low + high) / 2.0
        if _sigmoid(components + mid).mean() < target_rate:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0


def compute_causal_velocity(
    customer_ids: Sequence[str],
    event_times: Sequence[Any],
    window_hours: int = 24,
) -> np.ndarray:
    """Count *prior* transactions per customer in a trailing window.

    Rows must be sorted ascending by event time. A transaction exactly 24h old
    is outside the window. The current transaction is never counted.
    """
    customers = np.asarray(customer_ids, dtype=object)
    times = pd.Series(pd.to_datetime(list(event_times), utc=True))
    if len(customers) != len(times):
        raise ValueError("customer_ids and event_times must have the same length")
    if window_hours <= 0:
        raise ValueError("window_hours must be positive")

    if getattr(times.dt, "tz", None) is not None:
        times = times.dt.tz_convert("UTC").dt.tz_localize(None)
    timestamp_ns = times.to_numpy(dtype="datetime64[ns]").astype(np.int64)
    if len(timestamp_ns) > 1 and np.any(np.diff(timestamp_ns) < 0):
        raise ValueError("event_times must be sorted ascending")

    window_ns = int(window_hours * 3600 * 1_000_000_000)
    history: dict[str, deque[int]] = {}
    velocity = np.zeros(len(customers), dtype=np.int32)

    for index, (customer, timestamp) in enumerate(
        zip(customers, timestamp_ns, strict=True)
    ):
        queue = history.setdefault(str(customer), deque())
        cutoff = int(timestamp) - window_ns
        while queue and queue[0] <= cutoff:
            queue.popleft()
        velocity[index] = len(queue)
        queue.append(int(timestamp))

    return velocity


def generate_transactions(
    rows: int = 30_000,
    seed: int = 42,
    target_fraud_rate: float = 0.018,
    start_date: str = "2025-01-01",
    days: int = 365,
) -> pd.DataFrame:
    """Generate a reproducible, label-imbalanced transaction dataset."""
    if rows < 100:
        raise ValueError("rows must be >= 100")
    if not 0.0 < target_fraud_rate < 0.5:
        raise ValueError("target_fraud_rate must be in (0, 0.5)")
    if days < 1:
        raise ValueError("days must be >= 1")

    rng = np.random.default_rng(seed)
    n_customers = max(100, rows // 20)
    customer_ids = np.array([f"CUST-{i:05d}" for i in range(n_customers)])
    customer_weights = rng.pareto(1.7, n_customers) + 0.5
    customer_weights /= customer_weights.sum()
    customer_idx = rng.choice(n_customers, size=rows, p=customer_weights)

    # Realistic bursts: 30% of authorizations are follow-ups within 3h of
    # another transaction belonging to the same customer. This makes velocity
    # a meaningful feature instead of an almost-constant zero.
    burst_count = int(rows * 0.30)
    burst_positions = rng.choice(rows, size=burst_count, replace=False)
    seed_positions = rng.integers(0, rows, size=burst_count)
    customer_idx[burst_positions] = customer_idx[seed_positions]

    country_weights = np.array([1.4, 1.0, 1.2, 1.4, 1.0, 1.0, 1.3, 1.1, 0.9, 2.0])
    country_weights /= country_weights.sum()
    home_country = rng.choice(np.array(COUNTRIES), size=n_customers, p=country_weights)
    row_home = home_country[customer_idx]

    category_names = np.array(MERCHANT_CATEGORIES)
    category_p = np.array([_CATEGORY_PROB[c] for c in MERCHANT_CATEGORIES])
    category_p /= category_p.sum()
    category_idx = rng.choice(len(MERCHANT_CATEGORIES), size=rows, p=category_p)
    category = category_names[category_idx]

    channel_names = np.array(CHANNELS)
    channel_p = np.array([_CHANNEL_PROB[c] for c in CHANNELS])
    channel_p /= channel_p.sum()
    channel = channel_names[rng.choice(len(CHANNELS), size=rows, p=channel_p)]

    cross_border = rng.random(rows) < 0.07
    country = row_home.copy()
    home_idx = np.searchsorted(np.array(COUNTRIES), row_home)
    foreign_rows = np.flatnonzero(cross_border)
    offsets = rng.integers(1, len(COUNTRIES), size=len(foreign_rows))
    foreign_idx = (home_idx[foreign_rows] + offsets) % len(COUNTRIES)
    country[foreign_rows] = np.array(COUNTRIES)[foreign_idx]

    median = np.array([_AMOUNT_MEDIAN[c] for c in category])
    sigma = np.array([_AMOUNT_SIGMA[c] for c in category])
    channel_factor = np.array([_CHANNEL_AMOUNT_FACTOR[c] for c in channel])
    amount = np.exp(rng.normal(np.log(median), sigma)) * channel_factor
    amount = np.round(np.clip(amount, 1.0, 20_000.0), 2)

    device_risk = np.empty(rows, dtype=np.float64)
    for channel_name in CHANNELS:
        mask = channel == channel_name
        alpha, beta = _DEVICE_BETA[channel_name]
        device_risk[mask] = rng.beta(alpha, beta, size=int(mask.sum()))
    device_risk = np.round(np.clip(device_risk, 0.0, 0.99), 4)

    hour = rng.choice(24, size=rows, p=_HOUR_WEIGHTS / _HOUR_WEIGHTS.sum())
    day_offset = rng.integers(0, days, size=rows)
    minute = rng.integers(0, 60, size=rows)
    second = rng.integers(0, 60, size=rows)
    offsets_s = (
        day_offset.astype(np.int64) * 86_400
        + hour.astype(np.int64) * 3_600
        + minute.astype(np.int64) * 60
        + second.astype(np.int64)
    )
    offsets_s[burst_positions] = (
        offsets_s[seed_positions] + rng.integers(5, 181, size=burst_count) * 60
    )
    base = pd.Timestamp(start_date)
    if base.tzinfo is None:
        base = base.tz_localize("UTC")
    event_time = pd.Series(
        base + pd.to_timedelta(offsets_s, unit="s"), name="event_time"
    )

    order = np.argsort(event_time.to_numpy(), kind="stable")
    customer_idx = customer_idx[order]
    amount = amount[order]
    channel = channel[order]
    country = country[order]
    category = category[order]
    device_risk = device_risk[order]
    cross_border = cross_border[order]
    event_time = event_time[order].reset_index(drop=True)
    hour = event_time.dt.hour.to_numpy(dtype=np.int64)
    sorted_customers = customer_ids[customer_idx]

    velocity = compute_causal_velocity(sorted_customers, event_time)

    night = (hour < 6).astype(np.float64)
    log_amount = np.log1p(amount)
    amount_std = log_amount.std()
    if amount_std == 0:
        amount_std = 1.0
    log_amount_std = (log_amount - log_amount.mean()) / amount_std
    channel_effect = np.array([_CHANNEL_FRAUD_EFFECT[c] for c in channel])
    category_effect = np.array([_CATEGORY_FRAUD_EFFECT[c] for c in category])
    components = (
        1.60 * cross_border.astype(np.float64)
        + 0.70 * night
        + 2.60 * device_risk
        + 0.80 * log_amount_std
        + 0.70 * np.log1p(velocity)
        + channel_effect
        + category_effect
    )
    intercept = _calibrate_intercept(components, target_fraud_rate)
    probabilities = _sigmoid(components + intercept)
    is_fraud = (rng.random(rows) < probabilities).astype(np.int8)

    if int(is_fraud.sum()) == 0:
        raise ValueError("generated dataset contains no fraud; increase rows or rate")

    frame = pd.DataFrame(
        {
            "transaction_id": [f"TX-{i:08d}" for i in range(rows)],
            "customer_id": sorted_customers,
            "event_time": event_time,
            "amount": amount,
            "hour": hour.astype(np.int8),
            "day_of_week": event_time.dt.day_of_week.astype(np.int8),
            "channel": channel,
            "country": country,
            "merchant_category": category,
            "velocity_24h": velocity,
            "device_risk": device_risk,
            "is_cross_border": cross_border.astype(bool),
            "is_fraud": is_fraud,
        },
        columns=list(DATASET_COLUMNS),
    )
    return frame


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1_048_576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_dataset(frame: pd.DataFrame, output_dir: Path, seed: int) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "transactions.csv"
    parquet_path = output_dir / "transactions.parquet"

    csv_frame = frame.copy()
    csv_frame["event_time"] = csv_frame["event_time"].dt.strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    csv_frame.to_csv(csv_path, index=False)
    frame.to_parquet(parquet_path, index=False, compression="snappy")

    fraud_count = int(frame["is_fraud"].sum())
    manifest = {
        "seed": seed,
        "rows": int(len(frame)),
        "fraud_count": fraud_count,
        "fraud_rate": round(fraud_count / len(frame), 6),
        "start": frame["event_time"].min().isoformat(),
        "end": frame["event_time"].max().isoformat(),
        "columns": list(frame.columns),
        "sha256_csv": _sha256(csv_path),
        "sha256_parquet": _sha256(parquet_path),
    }
    manifest_path = output_dir / "dataset_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return {
        "csv": str(csv_path),
        "parquet": str(parquet_path),
        "manifest": str(manifest_path),
        **manifest,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate synthetic SENTINEL data")
    parser.add_argument("--rows", type=int, default=30_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--target-fraud-rate", type=float, default=0.018)
    parser.add_argument("--start-date", default="2025-01-01")
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--output-dir", type=Path, default=Path("data"))
    args = parser.parse_args(argv)

    frame = generate_transactions(
        rows=args.rows,
        seed=args.seed,
        target_fraud_rate=args.target_fraud_rate,
        start_date=args.start_date,
        days=args.days,
    )
    summary = write_dataset(frame, args.output_dir, seed=args.seed)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
