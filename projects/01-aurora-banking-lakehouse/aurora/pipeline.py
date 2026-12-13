"""CLI orchestration for the AURORA lakehouse."""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

from pyspark.sql import SparkSession

from aurora import analytics
from aurora.config import (
    DEFAULT_AS_OF,
    DEFAULT_INPUT_DIR,
    DEFAULT_MASTER,
    DEFAULT_ROWS,
    DEFAULT_SEED,
    DEFAULT_WAREHOUSE,
    RunConfig,
)
from aurora.generator import generate_all
from aurora.jobs import bronze, gold, silver
from aurora.spark_session import build_spark

STAGES = ("all", "generate", "bronze", "silver", "gold", "sql")
INPUT_FILES = ("transactions.csv", "accounts.csv", "branches.csv", "merchants.csv")


def _inputs_present(input_dir: Path) -> bool:
    return all((input_dir / name).exists() for name in INPUT_FILES)


def _run_summary_path(warehouse: Path) -> Path:
    return Path(warehouse) / "_metadata" / "run_summary.json"


def _write_summary(warehouse: Path, summary: dict[str, object]) -> None:
    path = _run_summary_path(warehouse)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run_pipeline(
    config: RunConfig,
    stage: str = "all",
    regenerate: bool = False,
    clean: bool = False,
    spark: SparkSession | None = None,
) -> dict[str, object]:
    """Execute one stage or the full local pipeline.

    ``spark`` is injectable for tests. When it is supplied the session is left
    running; otherwise the function owns and stops the session it creates.
    """

    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}; expected one of {STAGES}")
    if clean:
        shutil.rmtree(config.warehouse, ignore_errors=True)

    started = datetime.now(timezone.utc)
    summary: dict[str, object] = {
        "run_id": started.strftime("%Y%m%dT%H%M%SZ"),
        "started_at": started.isoformat(),
        "stage": stage,
        "input_dir": str(config.input_dir),
        "warehouse": str(config.warehouse),
        "rows_requested": config.rows,
        "seed": config.seed,
        "as_of": config.as_of.isoformat(),
        "ingest_date": config.ingest_date.isoformat(),
        "master": config.master,
        "generation": None,
        "stages": {},
    }

    needs_input = stage in {"all", "bronze", "silver", "gold"}
    must_generate = regenerate or not _inputs_present(config.input_dir)
    if stage == "generate" or (needs_input and must_generate):
        generation = generate_all(config.input_dir, rows=config.rows, seed=config.seed)
        summary["generation"] = generation.as_dict()
        print(
            "Generated "
            f"{generation.total_rows} raw rows "
            f"({generation.base_rows} base + {generation.duplicate_rows} duplicates "
            f"+ {generation.invalid_rows} invalid) in {config.input_dir}"
        )

    if stage == "generate":
        finished = datetime.now(timezone.utc)
        summary["finished_at"] = finished.isoformat()
        summary["duration_seconds"] = round((finished - started).total_seconds(), 2)
        _write_summary(config.warehouse, summary)
        return summary

    owned_spark = spark is None
    active_spark = spark or build_spark("aurora-lakehouse", config.master)
    stages = summary["stages"]
    assert isinstance(stages, dict)
    try:
        if stage in {"all", "bronze"}:
            print("\n[bronze] landing raw CSV files and preserving originals")
            stages["bronze"] = bronze.run(active_spark, config)
            print(f"[bronze] {stages['bronze']['total_rows']} raw rows landed")

        if stage in {"all", "silver"}:
            print("\n[silver] deduplicating, validating and quarantining")
            stages["silver"] = silver.run(active_spark, config)
            silver_metrics = stages["silver"]
            print(
                "[silver] "
                f"{silver_metrics['valid_count']} valid, "
                f"{silver_metrics['quarantine_count']} quarantined, "
                f"{silver_metrics['duplicate_rows_removed']} duplicates removed"
            )

        if stage in {"all", "gold"}:
            print("\n[gold] building analytical tables")
            stages["gold"] = gold.run(active_spark, config)
            print(f"[gold] tables: {stages['gold']['tables']}")

        if stage in {"all", "sql"}:
            print("\n[sql] running analytical queries")
            stages["sql"] = analytics.run(active_spark, config.warehouse)
    finally:
        if owned_spark:
            active_spark.stop()

    finished = datetime.now(timezone.utc)
    summary["finished_at"] = finished.isoformat()
    summary["duration_seconds"] = round((finished - started).total_seconds(), 2)
    _write_summary(config.warehouse, summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m aurora.pipeline",
        description="AURORA synthetic banking lakehouse",
    )
    parser.add_argument("--stage", choices=STAGES, default="all", help="stage to execute")
    parser.add_argument(
        "--input", type=Path, default=DEFAULT_INPUT_DIR, help="directory with raw CSV inputs"
    )
    parser.add_argument(
        "--warehouse", type=Path, default=DEFAULT_WAREHOUSE, help="lakehouse output directory"
    )
    parser.add_argument("--rows", type=int, default=DEFAULT_ROWS, help="base transaction rows")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="generator seed")
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=DEFAULT_AS_OF,
        help="upper bound for valid event dates (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--ingest-date",
        type=date.fromisoformat,
        default=date.today(),
        help="bronze partition date (YYYY-MM-DD, defaults to today)",
    )
    parser.add_argument("--master", default=DEFAULT_MASTER, help="Spark master")
    parser.add_argument(
        "--regenerate", action="store_true", help="regenerate raw data even if it exists"
    )
    parser.add_argument("--clean", action="store_true", help="delete the warehouse before running")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = RunConfig(
        input_dir=args.input,
        warehouse=args.warehouse,
        rows=args.rows,
        seed=args.seed,
        as_of=args.as_of,
        master=args.master,
        ingest_date=args.ingest_date,
    )
    summary = run_pipeline(
        config,
        stage=args.stage,
        regenerate=args.regenerate,
        clean=args.clean,
    )
    print("\nAURORA run summary")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
