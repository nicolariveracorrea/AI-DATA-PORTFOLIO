"""Local SparkSession factory with sensible small-data defaults."""

from __future__ import annotations

import os

from pyspark.sql import SparkSession


def build_spark(app_name: str = "aurora-lakehouse", master: str | None = None) -> SparkSession:
    """Create (or reuse) a local Spark session.

    ``master`` defaults to ``local[*]`` and can be overridden with
    ``AURORA_SPARK_MASTER`` or the ``--master`` CLI flag. The driver host is
    pinned to loopback so the session works inside a container without a
    resolvable hostname.
    """

    os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")
    selected_master = master or os.environ.get("AURORA_SPARK_MASTER", "local[*]")
    spark = (
        SparkSession.builder.appName(app_name)
        .master(selected_master)
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.enabled", "false")
        .config("spark.driver.host", "127.0.0.1")
        .config("spark.driver.bindAddress", "127.0.0.1")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel(os.environ.get("AURORA_LOG_LEVEL", "WARN"))
    return spark
