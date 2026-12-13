"""Dataset sintético de churn/credit scoring, determinista y sin PII real.

El objetivo es binario (`churn`). Las features imitan un contexto de crédito
minorista: antigüedad, gasto, morosidad, uso de cupo, tickets de soporte y
canales. Hay valores faltantes controlados para ejercitar imputación.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from orion.features import (
    BOOLEAN_FEATURES,
    CATEGORICAL_FEATURES,
    ID_COLUMN,
    NUMERIC_FEATURES,
    RAW_FEATURES,
    TARGET_COLUMN,
)

DATASET_VERSION = "orion-churn-v1"
DEFAULT_ROWS = 6000
DEFAULT_SEED = 42


def _sigmoid(values: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-values))


def generate_dataset(n_samples: int = DEFAULT_ROWS, seed: int = DEFAULT_SEED) -> pd.DataFrame:
    """Genera un dataset reproducible. Mismo seed y tamaño => mismo contenido."""
    if n_samples < 500:
        raise ValueError("n_samples debe ser >= 500 para un split estratificado estable")
    if n_samples > 200_000:
        raise ValueError("n_samples demasiado grande para este generador sintético")

    rng = np.random.default_rng(seed)
    n = n_samples

    tenure = rng.integers(1, 73, n)
    monthly_spend = np.round(rng.gamma(shape=2.5, scale=35.0, size=n).clip(20, 300), 2)
    support_tickets = rng.poisson(1.3, n).clip(0, 12)
    late_payments = rng.poisson(0.7, n).clip(0, 8)
    credit_score = np.round(rng.normal(670, 70, n).clip(300, 850), 1)
    utilization = np.round(rng.beta(2.2, 2.8, n), 3)
    age = rng.integers(19, 80, n)
    app_logins = rng.poisson(12, n).clip(0, 80).astype(float)

    contract_type = rng.choice(
        ["month_to_month", "one_year", "two_year"], size=n, p=[0.55, 0.30, 0.15]
    )
    payment_method = rng.choice(["auto", "manual", "credit_card"], size=n, p=[0.45, 0.25, 0.30])
    region = rng.choice(["north", "south", "east", "west"], size=n, p=[0.30, 0.24, 0.26, 0.20])
    has_discount = rng.random(n) < 0.28

    signal = (
        0.85 * (contract_type == "month_to_month")
        + 0.35 * (contract_type == "one_year")
        + 0.42 * late_payments
        + 0.30 * support_tickets
        - 0.018 * (tenure - 24)
        - 0.007 * (credit_score - 670)
        + 0.90 * (utilization - 0.45)
        - 0.035 * (app_logins - 12)
        - 0.25 * has_discount
        + 0.15 * (payment_method == "manual")
    )
    logit = -3.10 + 1.50 * signal + rng.normal(0, 0.6, n)
    churn = (rng.random(n) < _sigmoid(logit)).astype(int)

    frame = pd.DataFrame(
        {
            ID_COLUMN: [f"CUST-{index:06d}" for index in range(1, n + 1)],
            "tenure_months": tenure,
            "monthly_spend": monthly_spend,
            "support_tickets_90d": support_tickets,
            "late_payments_12m": late_payments,
            "credit_score": credit_score,
            "utilization_ratio": utilization,
            "age": age,
            "contract_type": contract_type,
            "payment_method": payment_method,
            "region": region,
            "has_discount": has_discount,
            "app_logins_30d": app_logins,
            TARGET_COLUMN: churn,
        }
    )

    # Faltantes realistas: el pipeline debe imputar, no recibir datos perfectos.
    _inject_missing(frame, "credit_score", 0.03, rng)
    _inject_missing(frame, "utilization_ratio", 0.02, rng)
    _inject_missing(frame, "app_logins_30d", 0.015, rng)
    _inject_missing(frame, "region", 0.004, rng)
    return frame.loc[:, [ID_COLUMN, *RAW_FEATURES, TARGET_COLUMN]]


def _inject_missing(
    frame: pd.DataFrame, column: str, rate: float, rng: np.random.Generator
) -> None:
    mask = rng.random(len(frame)) < rate
    frame.loc[mask, column] = np.nan


def validate_dataset(frame: pd.DataFrame) -> None:
    missing_columns = [
        column for column in [ID_COLUMN, *RAW_FEATURES, TARGET_COLUMN] if column not in frame
    ]
    if missing_columns:
        raise ValueError(f"dataset sin columnas requeridas: {missing_columns}")
    target = frame[TARGET_COLUMN]
    if target.isna().any():
        raise ValueError("la columna objetivo contiene nulos")
    if not set(target.unique()).issubset({0, 1}):
        raise ValueError("el objetivo debe ser binario (0/1)")
    if frame[ID_COLUMN].duplicated().any():
        raise ValueError("customer_id duplicado")


def load_dataset(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"no existe el dataset {path}. Genera uno con: python -m orion.data --output {path}"
        )
    frame = pd.read_csv(path)
    validate_dataset(frame)
    return frame


def dataset_signature(frame: pd.DataFrame) -> str:
    """SHA-256 del CSV canónico en memoria; identifica los datos de un run."""
    payload = frame.to_csv(index=False, lineterminator="\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def write_dataset(
    path: Path, n_samples: int = DEFAULT_ROWS, seed: int = DEFAULT_SEED
) -> dict[str, object]:
    frame = generate_dataset(n_samples=n_samples, seed=seed)
    payload = frame.to_csv(index=False, lineterminator="\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return {
        "path": str(path),
        "rows": int(len(frame)),
        "columns": list(frame.columns),
        "target_rate": round(float(frame[TARGET_COLUMN].mean()), 4),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "seed": seed,
        "dataset_version": DATASET_VERSION,
    }


def profile_dataset(frame: pd.DataFrame) -> dict[str, object]:
    """Perfil agregado y no sensible para el run de MLflow."""
    numeric_ranges: dict[str, dict[str, float]] = {}
    for column in NUMERIC_FEATURES:
        series = pd.to_numeric(frame[column], errors="coerce")
        numeric_ranges[column] = {
            "min": round(float(series.min()), 4),
            "max": round(float(series.max()), 4),
            "mean": round(float(series.mean()), 4),
            "missing_rate": round(float(series.isna().mean()), 4),
        }
    categorical_counts: dict[str, dict[str, int]] = {}
    for column in CATEGORICAL_FEATURES:
        counts = frame[column].fillna("__missing__").value_counts().sort_index()
        categorical_counts[column] = {str(key): int(value) for key, value in counts.items()}
    return {
        "dataset_version": DATASET_VERSION,
        "rows": int(len(frame)),
        "target_rate": round(float(frame[TARGET_COLUMN].mean()), 4),
        "numeric": numeric_ranges,
        "categorical": categorical_counts,
        "boolean": {
            column: round(float(frame[column].astype(float).mean()), 4)
            for column in BOOLEAN_FEATURES
        },
        "sha256": dataset_signature(frame),
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Genera el dataset sintético de churn de ORION")
    parser.add_argument("--rows", type=int, default=DEFAULT_ROWS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output", type=Path, default=Path("data/churn.csv"))
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    summary = write_dataset(args.output, n_samples=args.rows, seed=args.seed)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
