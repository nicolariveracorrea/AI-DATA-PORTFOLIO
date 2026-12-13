"""Shared Spark fixture. Only tests that request it pay the JVM startup cost."""

from __future__ import annotations

import pytest
from pyspark.sql import SparkSession

from aurora.spark_session import build_spark


@pytest.fixture(scope="session")
def spark() -> SparkSession:
    session = build_spark("aurora-tests", master="local[2]")
    yield session
    session.stop()
