"""Test opcional de paridad PySpark. Se salta sin pyspark o sin Java."""

from __future__ import annotations

import shutil

import pytest

pyspark = pytest.importorskip("pyspark")
if not shutil.which("java"):
    pytest.skip("Java no está instalado; el pipeline local puro sigue cubierto", allow_module_level=True)

from pyspark.sql import SparkSession  # noqa: E402

from spark_pipeline import run_bronze, run_gold, run_silver  # noqa: E402


@pytest.fixture(scope="module")
def spark(tmp_path_factory):
    warehouse = tmp_path_factory.mktemp("warehouse")
    session = (
        SparkSession.builder.master("local[2]")
        .appName("atlas-pytest")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "4")
        .config("spark.sql.warehouse.dir", str(warehouse))
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


def test_spark_matches_pure_contract(spark, tmp_path, project_root):
    bronze = run_bronze(
        spark,
        str(project_root / "data" / "raw"),
        str(tmp_path / "bronze"),
        str(tmp_path / "raw_quarantine"),
    )
    assert bronze["bronze_rows"] == 79
    assert bronze["malformed_json_rows"] == 1

    silver = run_silver(
        spark,
        str(tmp_path / "bronze"),
        str(tmp_path / "silver"),
        str(tmp_path / "quarantine"),
    )
    assert silver["valid_rows"] == 62
    assert silver["quarantine_rows"] == 9
    assert silver["duplicate_rows_removed"] == 9

    gold = run_gold(spark, str(tmp_path / "silver"), str(tmp_path / "gold"))
    assert gold["gold_rows"] == 18
    assert gold["billable_orders"] == 45
    assert gold["units_sold"] == 151
    assert gold["gross_revenue_cents"] == 3_565_241
