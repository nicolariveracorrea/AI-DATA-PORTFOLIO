"""Run the analytical SQL files against the generated Parquet tables."""

from __future__ import annotations

import shutil
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession

from aurora.config import SQL_DIR


def _register_views(spark: SparkSession, warehouse: Path) -> dict[str, DataFrame]:
    paths = {
        "silver_transactions": warehouse / "silver" / "transactions",
        "silver_quarantine": warehouse / "silver" / "quarantine",
        "gold_daily_branch_kpis": warehouse / "gold" / "daily_branch_kpis",
        "gold_customer_balance_daily": warehouse / "gold" / "customer_balance_daily",
        "gold_merchant_risk": warehouse / "gold" / "merchant_risk",
    }
    frames: dict[str, DataFrame] = {}
    for view, path in paths.items():
        if not path.exists():
            raise FileNotFoundError(
                f"cannot create view {view}: {path} does not exist. Run the pipeline first."
            )
        frame = spark.read.parquet(str(path))
        frame.createOrReplaceTempView(view)
        frames[view] = frame
    return frames


def run(spark: SparkSession, warehouse: str | Path) -> dict[str, object]:
    warehouse = Path(warehouse)
    _register_views(spark, warehouse)
    output_dir = warehouse / "analytics"
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, object]] = []
    for sql_file in sorted(SQL_DIR.glob("*.sql")):
        query = sql_file.read_text(encoding="utf-8").strip()
        if not query:
            continue
        print(f"\n=== {sql_file.stem} ===")
        frame = spark.sql(query).limit(200)
        frame.show(10, truncate=False)
        row_count = frame.count()
        destination = output_dir / sql_file.stem
        frame.coalesce(1).write.mode("overwrite").option("header", True).csv(str(destination))
        results.append({"query": sql_file.stem, "rows": row_count, "output": str(destination)})

    print(f"\nAnalytics CSV written to {output_dir}")
    return {"queries": results, "output_dir": str(output_dir)}
