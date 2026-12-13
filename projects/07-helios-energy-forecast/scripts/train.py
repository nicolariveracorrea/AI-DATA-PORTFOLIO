#!/usr/bin/env python3
"""CLI de reentrenamiento de HELIOS.

Ejemplos:
    python scripts/train.py
    python scripts/train.py --quick
    python scripts/train.py --regions centro --epochs 5
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from helios.config import load_settings  # noqa: E402
from helios.generator import dataset_summary, load_dataset  # noqa: E402
from helios.training import train_all  # noqa: E402


def parse_args() -> argparse.Namespace:
    settings = load_settings()
    parser = argparse.ArgumentParser(description="Entrena el modelo GRU por región")
    parser.add_argument("--data", type=Path, default=settings.raw_csv)
    parser.add_argument("--model-dir", type=Path, default=settings.model_dir)
    parser.add_argument("--regions", nargs="+", default=None)
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--quick", action="store_true", help="1 región, últimos 240 días, 2 epochs")
    parser.add_argument("--verbose", type=int, choices=[0, 1, 2], default=2)
    return parser.parse_args()


def _print_table(payload: dict) -> None:
    print("\nRegión     MAE     RMSE    MAPE %   MAE naive   Mejora MAE")
    print("-" * 72)
    for region, result in payload["results"].items():
        metrics = result["metrics"]
        baseline = result["baseline"]
        comparison = result["comparison"]
        print(
            f"{region:<10} {metrics['mae']:7.2f} {metrics['rmse']:8.2f} "
            f"{metrics['mape']:7.2f} {baseline['mae']:11.2f} "
            f"{comparison['mae_improvement_pct']:9.1f}%"
        )
    summary = payload["registry"]["summary"]
    print("-" * 72)
    print(
        f"Promedio   {summary['mean_mae']:7.2f} {summary['mean_rmse']:8.2f} "
        f"{summary['mean_mape']:7.2f} {summary['baseline_mean_mae']:11.2f} "
        f"{summary['mae_improvement_pct']:9.1f}%"
    )


def main() -> int:
    args = parse_args()
    settings = load_settings().replace(model_dir=args.model_dir)
    try:
        df = load_dataset(args.data)
    except (FileNotFoundError, ValueError) as exc:
        print(f"[HELIOS] ERROR: {exc}", file=sys.stderr)
        return 2
    if df.empty:
        print("[HELIOS] ERROR: el dataset está vacío", file=sys.stderr)
        return 2

    regions = list(args.regions or settings.regions)
    epochs = args.epochs
    batch_size = args.batch_size
    if args.quick:
        if args.regions is None:
            regions = regions[:1]
        cutoff = pd.Timestamp(df["timestamp"].max()) - pd.Timedelta(days=240)
        df = df[pd.to_datetime(df["timestamp"]) >= cutoff].copy()
        if epochs is None:
            epochs = 2
        if batch_size is None:
            batch_size = 64
        print(
            f"[HELIOS] Modo quick: regiones={regions}, desde {cutoff.isoformat()}, "
            f"epochs={epochs}"
        )

    summary = dataset_summary(df)
    print(
        f"[HELIOS] Datos: {summary['rows']:,} filas, {summary['series']} series, "
        f"{summary['start']} -> {summary['end']}"
    )
    try:
        payload = train_all(
            df,
            settings,
            regions=regions,
            epochs=epochs,
            batch_size=batch_size,
            seed=args.seed,
            verbose=args.verbose,
        )
    except RuntimeError as exc:
        print(f"[HELIOS] ERROR de entorno: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:
        print(f"[HELIOS] ERROR de entrenamiento: {exc}", file=sys.stderr)
        return 1

    _print_table(payload)
    print(f"\n[HELIOS] Registry: {settings.registry_path}")
    print(f"[HELIOS] Métricas: {settings.metrics_path}")
    print(f"[HELIOS] Artefactos por región en {settings.model_dir / 'regions'}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
