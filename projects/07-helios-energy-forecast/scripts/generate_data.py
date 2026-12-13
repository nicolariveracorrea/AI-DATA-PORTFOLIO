#!/usr/bin/env python3
"""CLI para generar el dataset sintético horario."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from helios.config import load_settings  # noqa: E402
from helios.generator import dataset_summary, generate_dataset, save_dataset  # noqa: E402


def parse_args() -> argparse.Namespace:
    settings = load_settings()
    parser = argparse.ArgumentParser(description="Genera consumo eléctrico sintético horario")
    parser.add_argument("--start", default=settings.start, help="inicio ISO (naive)")
    parser.add_argument("--end", default=settings.end, help="fin ISO (naive)")
    parser.add_argument("--seed", type=int, default=settings.seed)
    parser.add_argument("--regions", nargs="+", default=list(settings.regions))
    parser.add_argument("--meters", nargs="+", default=list(settings.meters))
    parser.add_argument("--output", type=Path, default=settings.raw_csv)
    parser.add_argument("--metadata", type=Path, default=settings.generator_metadata_path)
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    settings = load_settings().replace(seed=args.seed)
    df = generate_dataset(
        settings,
        regions=args.regions,
        meters=args.meters,
        start=args.start,
        end=args.end,
        seed=args.seed,
    )
    metadata = save_dataset(
        df,
        settings,
        seed=args.seed,
        csv_path=args.output,
        metadata_path=args.metadata,
    )
    summary = dataset_summary(df)
    if not args.quiet:
        print("[HELIOS] Dataset sintético generado")
        print(f"  filas:   {summary['rows']:,}")
        print(f"  series:  {summary['series']}")
        print(f"  rango:   {summary['start']} -> {summary['end']}")
        print(f"  regiones:{', '.join(summary['regions'])}")
        print(f"  medidores:{', '.join(summary['meters'])}")
        print(f"  media:   {summary['mean_consumption_kwh']:.1f} kWh/h")
        print(f"  CSV:     {args.output}")
        print(f"  sha256:  {metadata['csv_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
