"""Contratos estáticos del SQL. No se ejecutó contra Redshift."""

from __future__ import annotations

from pathlib import Path


def _sql(project_root: Path, relative: str) -> str:
    return (project_root / "redshift" / relative).read_text(encoding="utf-8")


def _table_columns(ddl: str, table: str) -> list[str]:
    block = ddl.split(f"CREATE TABLE IF NOT EXISTS {table} (", 1)[1].split("\n)", 1)[0]
    columns = []
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        columns.append(stripped.split()[0])
    return columns


def test_required_sql_assets_exist(project_root):
    for relative in (
        "ddl/01_schemas.sql",
        "ddl/02_roles.sql",
        "ddl/03_tables.sql",
        "ddl/04_grants.sql",
        "load/01_copy_silver.sql",
        "load/02_build_analytics.sql",
        "spectrum/01_external_schema.sql",
        "quality/01_quality_checks.sql",
        "reconciliation/01_reconcile_lake_vs_warehouse.sql",
        "queries/01_analytics_examples.sql",
    ):
        assert (project_root / "redshift" / relative).is_file(), relative


def test_ddl_has_staging_analytics_and_quality(project_root):
    ddl = _sql(project_root, "ddl/03_tables.sql")

    assert "atlas_staging.orders" in ddl
    assert "atlas_staging.quarantine_orders" in ddl
    assert "atlas_analytics.fact_orders" in ddl
    assert "atlas_analytics.daily_sales" in ddl
    assert "atlas_quality.check_results" in ddl
    assert "atlas_quality.reconciliation_results" in ddl
    assert "DISTSTYLE KEY" in ddl and "DISTKEY (customer_id)" in ddl
    assert "SORTKEY (order_date, order_ts)" in ddl
    assert "DISTSTYLE ALL" in ddl
    # Redshift no documenta CHECK en CREATE TABLE; los valores se controlan
    # por los checks SQL y la carga del pipeline.
    assert "CHECK (" not in ddl


def test_staging_column_order_matches_spark_contract(project_root):
    ddl = _sql(project_root, "ddl/03_tables.sql")
    silver = [
        "order_id",
        "customer_id",
        "order_ts",
        "status",
        "product_id",
        "category",
        "quantity",
        "unit_price",
        "currency",
        "channel",
        "updated_at",
        "_source_file",
        "_ingest_ts",
        "_silver_ts",
    ]
    quarantine = [*silver, "_errors"]

    assert _table_columns(ddl, "atlas_staging.orders") == silver
    assert _table_columns(ddl, "atlas_staging.quarantine_orders") == quarantine

    spark = (project_root / "glue_jobs" / "spark_pipeline.py").read_text(encoding="utf-8")
    assert "El orden de este select debe coincidir con atlas_staging.orders" in spark
    assert "Mismo contrato posicional con atlas_staging.quarantine_orders" in spark


def test_copy_uses_iam_role_variable_and_parquet(project_root):
    copy = _sql(project_root, "load/01_copy_silver.sql")

    assert copy.count("COPY atlas_staging.") == 2
    assert "FORMAT AS PARQUET" in copy
    assert "IAM_ROLE :'iam_role'" in copy
    assert "FROM :'silver_s3_uri'" in copy
    assert "FROM :'quarantine_s3_uri'" in copy
    assert "TRUNCATE" in copy


def test_spectrum_external_schema_and_grants(project_root):
    spectrum = _sql(project_root, "spectrum/01_external_schema.sql")

    assert "CREATE EXTERNAL SCHEMA IF NOT EXISTS atlas_spectrum" in spectrum
    assert "FROM DATA CATALOG" in spectrum
    assert "DATABASE :'glue_database'" in spectrum
    assert "IAM_ROLE :'iam_role'" in spectrum
    assert "GRANT USAGE ON SCHEMA atlas_spectrum" in spectrum
    assert "atlas_spectrum.daily_sales" in spectrum


def test_quality_checks_cover_core_invariants(project_root):
    quality = _sql(project_root, "quality/01_quality_checks.sql")

    for check in (
        "staging_has_rows",
        "staging_duplicate_order_ids",
        "staging_row_count_matches_fact",
        "staging_invalid_quantity",
        "staging_invalid_unit_price",
        "fact_revenue_matches_staging",
        "daily_sales_revenue_matches_fact",
        "daily_sales_units_match_fact",
        "quarantine_has_reasons",
        "quarantine_ratio",
    ):
        assert check in quality
    assert "q.ratio > 0.25" in quality
    assert "q.ratio > 0.10" in quality
    assert "FILTER (WHERE" not in quality


def test_reconciliation_is_full_outer_and_tolerance_based(project_root):
    recon = _sql(project_root, "reconciliation/01_reconcile_lake_vs_warehouse.sql")

    assert "FULL OUTER JOIN" in recon
    assert "atlas_analytics.daily_sales" in recon
    assert "atlas_spectrum.daily_sales" in recon
    assert "gross_revenue_cents" in recon
    assert "<= 0.01" in recon
    assert "atlas_quality.reconciliation_results" in recon
    assert "WHERE run_id = :'run_id'" in recon
