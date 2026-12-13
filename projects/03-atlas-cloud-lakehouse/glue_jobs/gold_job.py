"""AWS Glue job: silver -> agregados gold por día, categoría y moneda."""

from __future__ import annotations

import json
import logging
import sys

from awsglue.utils import getResolvedOptions
from pyspark.sql import SparkSession

from spark_pipeline import run_gold, s3_uri

logger = logging.getLogger("atlas.gold")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

REQUIRED_ARGS = [
    "JOB_NAME",
    "CURATED_BUCKET",
    "SILVER_PREFIX",
    "GOLD_PREFIX",
    "WRITE_MODE",
]


def main() -> None:
    args = getResolvedOptions(sys.argv, REQUIRED_ARGS)
    spark = SparkSession.builder.appName(args["JOB_NAME"]).getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.sparkContext.setLogLevel("WARN")

    metrics = run_gold(
        spark,
        s3_uri(args["CURATED_BUCKET"], args["SILVER_PREFIX"]),
        s3_uri(args["CURATED_BUCKET"], args["GOLD_PREFIX"]),
        write_mode=args["WRITE_MODE"],
    )
    logger.info("gold_metrics=%s", json.dumps(metrics, sort_keys=True))


if __name__ == "__main__":
    main()
