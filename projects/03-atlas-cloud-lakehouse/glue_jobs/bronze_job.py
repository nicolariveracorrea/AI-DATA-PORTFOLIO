"""AWS Glue job: raw JSONL -> bronze Parquet + cuarentena de JSON inválido."""

from __future__ import annotations

import json
import logging
import sys

from awsglue.utils import getResolvedOptions
from pyspark.sql import SparkSession

from spark_pipeline import run_bronze, s3_uri

logger = logging.getLogger("atlas.bronze")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

REQUIRED_ARGS = [
    "JOB_NAME",
    "RAW_BUCKET",
    "CURATED_BUCKET",
    "RAW_PREFIX",
    "BRONZE_PREFIX",
    "QUARANTINE_PREFIX",
    "WRITE_MODE",
]


def main() -> None:
    args = getResolvedOptions(sys.argv, REQUIRED_ARGS)
    spark = SparkSession.builder.appName(args["JOB_NAME"]).getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.sparkContext.setLogLevel("WARN")

    metrics = run_bronze(
        spark,
        s3_uri(args["RAW_BUCKET"], args["RAW_PREFIX"]),
        s3_uri(args["CURATED_BUCKET"], args["BRONZE_PREFIX"]),
        s3_uri(args["CURATED_BUCKET"], args["QUARANTINE_PREFIX"]),
        write_mode=args["WRITE_MODE"],
    )
    logger.info("bronze_metrics=%s", json.dumps(metrics, sort_keys=True))


if __name__ == "__main__":
    main()
