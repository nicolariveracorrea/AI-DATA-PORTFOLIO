#!/usr/bin/env python3
"""AWS Glue equivalent of the local bronze -> silver -> gold batch.

The script deliberately imports ``aurora.transforms`` so the local Spark jobs
and the Glue job share deduplication, quality rules and gold metric formulas.

Deployment requirements (wired by the Terraform module):
  * ``--extra-py-files s3://<bucket>/artifacts/aurora-glue.zip``
  * ``--warehouse s3://<bucket>/warehouse``
  * ``--as_of 2026-12-01``
  * source parquet under ``<warehouse>/bronze/{table}``

This script has NOT been executed against AWS. It is included as deployable
code and is checked locally with Python compilation and Ruff.
"""

from __future__ import annotations

import logging
import sys
from datetime import date

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import DataFrame, SparkSession

from aurora.transforms import (
    build_gold_tables,
    prepare_silver,
    select_latest_ingest,
)

LOGGER = logging.getLogger("aurora-glue")
LOGGER.setLevel(logging.INFO)


def _read_latest(spark: SparkSession, path: str) -> DataFrame:
    return select_latest_ingest(spark.read.parquet(path))


def main() -> None:
    args = getResolvedOptions(
        sys.argv,
        ["JOB_NAME", "warehouse", "as_of"],
    )
    warehouse = args["warehouse"].rstrip("/")
    as_of = date.fromisoformat(args["as_of"])

    spark_context = SparkContext()
    glue_context = GlueContext(spark_context)
    spark = glue_context.spark_session
    job = Job(glue_context)
    job.init(args["JOB_NAME"], args)

    transactions = _read_latest(spark, f"{warehouse}/bronze/transactions")
    accounts = _read_latest(spark, f"{warehouse}/bronze/accounts")
    branches = _read_latest(spark, f"{warehouse}/bronze/branches")
    merchants = _read_latest(spark, f"{warehouse}/bronze/merchants")

    frames = prepare_silver(
        transactions=transactions,
        accounts=accounts,
        branches=branches,
        merchants=merchants,
        as_of=as_of,
    )
    valid = frames.valid.cache()
    quarantine = frames.quarantine.cache()
    try:
        raw_count = transactions.count()
        valid_count = valid.count()
        quarantine_count = quarantine.count()
        valid.write.mode("overwrite").partitionBy("txn_date").parquet(
            f"{warehouse}/silver/transactions"
        )
        quarantine.write.mode("overwrite").partitionBy("quarantine_date").parquet(
            f"{warehouse}/silver/quarantine"
        )

        gold = build_gold_tables(valid, accounts)
        gold_counts = {
            "daily_branch_kpis": (gold.daily_branch_kpis, "txn_date"),
            "customer_balance_daily": (gold.customer_balance_daily, "balance_date"),
            "merchant_risk": (gold.merchant_risk, "snapshot_date"),
        }
        written: dict[str, int] = {}
        for name, (frame, partition_column) in gold_counts.items():
            written[name] = frame.count()
            frame.write.mode("overwrite").partitionBy(partition_column).parquet(
                f"{warehouse}/gold/{name}"
            )
    finally:
        valid.unpersist()
        quarantine.unpersist()

    LOGGER.info(
        "AURORA Glue metrics: %s",
        {
            "raw_count": raw_count,
            "valid_count": valid_count,
            "quarantine_count": quarantine_count,
            "duplicate_rows_removed": raw_count - valid_count - quarantine_count,
            "gold_rows": written,
        },
    )
    job.commit()


if __name__ == "__main__":
    main()
