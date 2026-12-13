"""Implementación PySpark de las transformaciones ATLAS.

Se usa desde los jobs de AWS Glue y desde `scripts/run_local.py --engine spark`.
Las reglas de negocio espejan `atlas_core.py`; los tests puros cubren el
contrato y el test de Spark se salta si PySpark no está instalado.

Compatibilidad objetivo: AWS Glue 4.0 (Spark 3.3, Python 3.10).
"""

from __future__ import annotations

from typing import Any

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import (
    DecimalType,
    IntegerType,
    LongType,
    StringType,
    StructField,
    StructType,
)

from atlas_core import (
    BILLABLE_STATUSES,
    MAX_QUANTITY,
    MAX_UNIT_PRICE_CENTS,
    VALID_CATEGORIES,
    VALID_CHANNELS,
    VALID_CURRENCIES,
    VALID_STATUSES,
)

RAW_SCHEMA = StructType(
    [
        StructField("order_id", StringType(), True),
        StructField("customer_id", StringType(), True),
        StructField("order_ts", StringType(), True),
        StructField("status", StringType(), True),
        StructField("product_id", StringType(), True),
        StructField("category", StringType(), True),
        StructField("quantity", StringType(), True),
        StructField("unit_price", StringType(), True),
        StructField("currency", StringType(), True),
        StructField("channel", StringType(), True),
        StructField("updated_at", StringType(), True),
        StructField("_corrupt_record", StringType(), True),
    ]
)

def s3_uri(bucket: str, prefix: str) -> str:
    """Construye un URI S3 sin duplicar barras."""
    clean = prefix.strip("/")
    return f"s3://{bucket}/{clean}/" if clean else f"s3://{bucket}/"


def _validate_write_mode(write_mode: str) -> None:
    if write_mode not in {"append", "overwrite"}:
        raise ValueError("WRITE_MODE debe ser 'append' u 'overwrite'")


def _parse_ts(column_name: str):
    """Parsea ISO-8601 UTC (`Z`) u offset y devuelve timestamp.

    Spark se configura en UTC. El formato sin offset se acepta como UTC para
    mantener el mismo contrato que la implementación pura.
    """
    with_offset = F.to_timestamp(
        F.regexp_replace(F.col(column_name), "[Zz]$", "+00:00"),
        "yyyy-MM-dd'T'HH:mm:ssXXX",
    )
    without_offset = F.to_timestamp(F.col(column_name), "yyyy-MM-dd'T'HH:mm:ss")
    return F.coalesce(with_offset, without_offset)


def _reason(condition, code: str):
    return F.when(condition, F.lit(code))


def _normalized(df: DataFrame) -> DataFrame:
    return df.select(
        F.trim(F.col("order_id")).alias("order_id"),
        F.trim(F.col("customer_id")).alias("customer_id"),
        F.trim(F.col("order_ts")).alias("order_ts"),
        F.lower(F.trim(F.col("status"))).alias("status"),
        F.trim(F.col("product_id")).alias("product_id"),
        F.lower(F.trim(F.col("category"))).alias("category"),
        F.trim(F.col("quantity")).alias("quantity"),
        F.trim(F.col("unit_price")).alias("unit_price"),
        F.upper(F.trim(F.col("currency"))).alias("currency"),
        F.lower(F.trim(F.col("channel"))).alias("channel"),
        F.trim(F.col("updated_at")).alias("updated_at"),
        F.col("_source_file"),
        F.col("_ingest_ts"),
    )


def _typed(df: DataFrame) -> DataFrame:
    quantity_valid = F.col("quantity").rlike(r"^-?[0-9]{1,6}$")
    price_valid = F.col("unit_price").rlike(r"^-?[0-9]{1,9}(\.[0-9]{1,2})?$")
    return df.select(
        "*",
        _parse_ts("order_ts").alias("_order_ts"),
        _parse_ts("updated_at").alias("_updated_at"),
        F.when(quantity_valid, F.col("quantity").cast(IntegerType())).alias("_quantity"),
        F.when(price_valid, F.col("unit_price").cast(DecimalType(14, 2))).alias("_unit_price"),
    )


def _errors(df: DataFrame) -> DataFrame:
    reference = F.current_timestamp() + F.expr("INTERVAL 5 MINUTES")
    reasons = [
        _reason(
            F.col("order_id").isNull() | ~F.col("order_id").rlike(r"^ORD-[0-9]{4,12}$"),
            "order_id_invalid",
        ),
        _reason(
            F.col("customer_id").isNull()
            | ~F.col("customer_id").rlike(r"^CUST-[0-9]{4,8}$"),
            "customer_id_invalid",
        ),
        _reason(F.col("_order_ts").isNull(), "order_ts_invalid"),
        _reason(F.col("_order_ts") > reference, "order_ts_future"),
        _reason(F.col("status").isNull() | ~F.col("status").isin(*VALID_STATUSES), "status_invalid"),
        _reason(
            F.col("product_id").isNull()
            | ~F.col("product_id").rlike(r"^PROD-[0-9]{4,8}$"),
            "product_id_invalid",
        ),
        _reason(
            F.col("category").isNull() | ~F.col("category").isin(*VALID_CATEGORIES),
            "category_invalid",
        ),
        _reason(
            F.col("quantity").isNull() | ~F.col("quantity").rlike(r"^-?[0-9]{1,6}$"),
            "quantity_invalid",
        ),
        _reason(
            F.col("quantity").rlike(r"^-?[0-9]{1,6}$")
            & ((F.col("_quantity") <= 0) | (F.col("_quantity") > MAX_QUANTITY)),
            "quantity_out_of_range",
        ),
        _reason(
            F.col("unit_price").isNull()
            | ~F.col("unit_price").rlike(r"^-?[0-9]{1,9}(\.[0-9]{1,2})?$"),
            "unit_price_invalid",
        ),
        _reason(
            F.col("unit_price").rlike(r"^-?[0-9]{1,9}(\.[0-9]{1,2})?$")
            & (
                (F.round(F.col("_unit_price") * 100) <= 0)
                | (F.round(F.col("_unit_price") * 100) > MAX_UNIT_PRICE_CENTS)
            ),
            "unit_price_out_of_range",
        ),
        _reason(
            F.col("currency").isNull() | ~F.col("currency").isin(*VALID_CURRENCIES),
            "currency_invalid",
        ),
        _reason(
            F.col("channel").isNull() | ~F.col("channel").isin(*VALID_CHANNELS),
            "channel_invalid",
        ),
        _reason(F.col("_updated_at").isNull(), "updated_at_invalid"),
        _reason(F.col("_updated_at") > reference, "updated_at_future"),
        _reason(
            F.col("_updated_at").isNotNull()
            & F.col("_order_ts").isNotNull()
            & (F.col("_updated_at") < F.col("_order_ts")),
            "updated_at_before_order_ts",
        ),
    ]
    # concat_ws devuelve "" o NULL cuando todos los motivos son nulos; se
    # normaliza a "" para que el filtro de válidos sea inequívoco.
    return df.withColumn("_errors", F.coalesce(F.concat_ws("|", *reasons), F.lit("")))


def _dedupe(df: DataFrame) -> DataFrame:
    # Los order_id ausentes no deben agruparse entre sí: cada uno es una
    # identidad sintética para conservar todas las filas en cuarentena.
    dedupe_key = F.when(
        F.col("order_id").isNull() | (F.trim(F.col("order_id")) == ""),
        F.concat(
            F.lit("__missing__|"),
            F.coalesce(F.col("_source_file"), F.lit("")),
            F.lit("|"),
            F.monotonically_increasing_id().cast("string"),
        ),
    ).otherwise(F.col("order_id"))
    window = Window.partitionBy("_dedupe_key").orderBy(
        F.col("_updated_at").desc_nulls_last(),
        F.col("_ingest_ts").desc_nulls_last(),
        F.col("_source_file").desc_nulls_last(),
    )
    return (
        df.withColumn("_dedupe_key", dedupe_key)
        .withColumn("_dedupe_rank", F.row_number().over(window))
        .filter(F.col("_dedupe_rank") == 1)
        .drop("_dedupe_rank", "_dedupe_key")
    )


def run_bronze(
    spark: SparkSession,
    input_path: str,
    bronze_path: str,
    quarantine_path: str,
    *,
    write_mode: str = "overwrite",
) -> dict[str, int]:
    """Lee JSON crudo, añade metadata y separa JSON malformado."""
    _validate_write_mode(write_mode)
    raw = (
        spark.read.schema(RAW_SCHEMA)
        .option("mode", "PERMISSIVE")
        .option("columnNameOfCorruptRecord", "_corrupt_record")
        .json(input_path)
    )
    raw = raw.withColumn("_source_file", F.input_file_name()).withColumn(
        "_ingest_ts", F.current_timestamp()
    )
    corrupt = raw.filter(F.col("_corrupt_record").isNotNull())
    good = (
        raw.filter(F.col("_corrupt_record").isNull())
        .drop("_corrupt_record")
        .withColumn("_ingest_date", F.to_date("_ingest_ts"))
    )

    good.write.mode(write_mode).partitionBy("_ingest_date").parquet(bronze_path)
    corrupt_rows = corrupt.withColumn("_errors", F.lit("invalid_json"))
    corrupt_rows.write.mode(write_mode).json(quarantine_path)

    return {
        "bronze_rows": good.count(),
        "malformed_json_rows": corrupt.count(),
    }


def run_silver(
    spark: SparkSession,
    bronze_path: str,
    silver_path: str,
    quarantine_path: str,
    *,
    write_mode: str = "overwrite",
) -> dict[str, int]:
    """Tipa, deduplica y valida; escribe válidos y cuarentena en Parquet."""
    _validate_write_mode(write_mode)
    bronze = spark.read.parquet(bronze_path)
    prepared = _errors(_typed(_normalized(bronze))).withColumn(
        "_silver_ts", F.current_timestamp()
    )
    deduped = _dedupe(prepared)
    # El orden de este select debe coincidir con atlas_staging.orders:
    # COPY desde Parquet inserta por posición y no admite lista de columnas.
    valid = deduped.filter(F.col("_errors") == "").select(
        "order_id",
        "customer_id",
        F.col("_order_ts").alias("order_ts"),
        "status",
        "product_id",
        "category",
        F.col("_quantity").alias("quantity"),
        F.col("_unit_price").alias("unit_price"),
        "currency",
        "channel",
        F.col("_updated_at").alias("updated_at"),
        "_source_file",
        "_ingest_ts",
        "_silver_ts",
    )
    # Mismo contrato posicional con atlas_staging.quarantine_orders.
    quarantine = deduped.filter(F.col("_errors") != "").select(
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
        "_errors",
    )

    valid.write.mode(write_mode).parquet(silver_path)
    quarantine.write.mode(write_mode).parquet(quarantine_path)

    return {
        "input_rows": bronze.count(),
        "valid_rows": valid.count(),
        "quarantine_rows": quarantine.count(),
        "duplicate_rows_removed": prepared.count() - deduped.count(),
    }


def run_gold(
    spark: SparkSession,
    silver_path: str,
    gold_path: str,
    *,
    write_mode: str = "overwrite",
) -> dict[str, int]:
    """Agrega ventas facturables por fecha, categoría y moneda."""
    _validate_write_mode(write_mode)
    silver = spark.read.parquet(silver_path)
    billable = silver.filter(F.col("status").isin(*BILLABLE_STATUSES)).withColumn(
        "order_date", F.to_date("order_ts")
    ).withColumn(
        "gross_revenue_cents",
        F.round(F.col("unit_price") * 100).cast(LongType()) * F.col("quantity"),
    )
    gold = (
        billable.groupBy("order_date", "category", "currency")
        .agg(
            F.countDistinct("order_id").cast(LongType()).alias("order_count"),
            F.sum("quantity").cast(LongType()).alias("units_sold"),
            F.sum("gross_revenue_cents").cast(LongType()).alias("gross_revenue_cents"),
        )
        .withColumn(
            "avg_order_value_cents",
            F.round(F.col("gross_revenue_cents") / F.col("order_count")).cast(LongType()),
        )
        .withColumn("_gold_built_at", F.current_timestamp())
    )
    gold.write.mode(write_mode).partitionBy("order_date").parquet(gold_path)
    row = gold.agg(
        F.count(F.lit(1)).alias("gold_rows"),
        F.coalesce(F.sum("order_count"), F.lit(0)).alias("billable_orders"),
        F.coalesce(F.sum("units_sold"), F.lit(0)).alias("units_sold"),
        F.coalesce(F.sum("gross_revenue_cents"), F.lit(0)).alias("gross_revenue_cents"),
    ).first()
    return {key: int(row[key] or 0) for key in row.asDict()}
