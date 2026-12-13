#!/usr/bin/env python3
"""Exporta el star schema CSV para Power BI y muestra advertencias honestas."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from helios.bi import export_powerbi  # noqa: E402
from helios.config import load_settings  # noqa: E402
from helios.generator import load_dataset  # noqa: E402
from helios.registry import ModelRegistry  # noqa: E402


def parse_args() -> argparse.Namespace:
    settings = load_settings()
    parser = argparse.ArgumentParser(description="Exporta CSV star schema para Power BI")
    parser.add_argument("--data", type=Path, default=settings.raw_csv)
    parser.add_argument("--model-dir", type=Path, default=settings.model_dir)
    parser.add_argument("--hours", type=int, default=168)
    parser.add_argument(
        "--no-model",
        action="store_true",
        help="Fuerza fallback naive sin intentar cargar TensorFlow",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    settings = load_settings().replace(model_dir=args.model_dir)
    try:
        df = load_dataset(args.data)
    except (FileNotFoundError, ValueError) as exc:
        print(f"[HELIOS] ERROR: {exc}", file=sys.stderr)
        return 2

    registry = None
    if not args.no_model:
        registry = ModelRegistry(settings.model_dir)
        if registry.regions:
            print(f"[HELIOS] Modelos disponibles: {', '.join(registry.regions)}")
        else:
            print(
                "[HELIOS] Aviso: no hay modelos entrenados; el forecast usará "
                "baseline naive y quedará etiquetado como fallback."
            )

    manifest = export_powerbi(df, settings, registry=registry, hours=args.hours)
    print("[HELIOS] Export Power BI completado (sin .pbix)")
    for name, rows in manifest["rows"].items():
        print(f"  {name:<20} {rows:>9,} filas")
    print(f"  forecast sources: {manifest['forecast']['sources']}")
    print(f"  carpeta: {settings.powerbi_exports_dir}")
    print("  Sigue powerbi/README.md para relaciones, medidas y tema.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
