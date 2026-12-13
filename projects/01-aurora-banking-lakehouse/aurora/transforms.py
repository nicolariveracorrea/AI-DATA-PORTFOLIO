"""Spark transformations reused by local jobs and the AWS Glue script."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F
from pyspark.sql.types import DecimalType

from aurora.config import DATASET_START
from aurora.quality import (
    ALLOWED_CHANNELS,
    ALLOWED_COUNTRIES,
    ALLOWED_CURRENCIES,
    ALLOWED_DIRECTIONS,
    ALLOWED_STATUSES,
    MAX_AMOUNT,
    TRANSACTION_ID_REGEX,
)

AMOUNT_TYPE = DecimalType(18, 2)


def _blank(column: F.Column) -> F.Column:
    return column.isNull() | (column == F.lit(""))


def _not_blank(column: F.Column) -> F.Column:
    return ~_blank(column)


def _invalid_value(column: F.Column, allowed: frozenset[str]) -> F.Column:
    return column.isNull() | ~column.isin(*sorted(allowed))


def select_latest_ingest(df: DataFrame) -> DataFrame:
    """Keep only the newest local ingestion batch present in a bronze table."""

    if "_ingest_date" not in df.columns:
        return df
    latest = df.agg(F.max("_ingest_date")).first()[0]
    if latest is None:
        return df
    return df.filter(F.col("_ingest_date") == F.lit(latest))


def normalize_transactions(raw: DataFrame) -> DataFrame:
    """Trim and type raw bronze fields, then identify duplicates by ingestion time."""

    normalized = raw.select(
        F.trim(F.col("transaction_id").cast("string")).alias("transaction_id"),
        F.trim(F.col("account_id").cast("string")).alias("account_id"),
        F.trim(F.col("merchant_id").cast("string")).alias("merchant_id"),
        F.trim(F.col("amount").cast("string")).alias("amount_raw"),
        F.trim(F.col("currency").cast("string")).alias("currency"),
        F.trim(F.col("direction").cast("string")).alias("direction"),
        F.trim(F.col("event_timestamp").cast("string")).alias("event_timestamp_raw"),
        F.trim(F.col("channel").cast("string")).alias("channel"),
        F.trim(F.col("country").cast("string")).alias("country"),
        F.trim(F.col("status").cast("string")).alias("status"),
        F.trim(F.col("device_id").cast("string")).alias("device_id"),
        F.trim(F.col("source_system").cast("string")).alias("source_system"),
        F.trim(F.col("ingested_at").cast("string")).alias("ingested_at_raw"),
        F.trim(F.col("_source_file").cast("string")).alias("source_file"),
        F.col("_ingest_date").cast("date").alias("ingest_date"),
        F.col("_ingested_at").cast("timestamp").alias("bronze_ingested_at"),
    )
    normalized = (
        normalized.withColumn("amount_value", F.col("amount_raw").cast(AMOUNT_TYPE))
        .withColumn(
            "event_ts",
            F.to_timestamp(F.col("event_timestamp_raw"), "yyyy-MM-dd'T'HH:mm:ss"),
        )
        .withColumn(
            "ingested_ts",
            F.to_timestamp(F.col("ingested_at_raw"), "yyyy-MM-dd'T'HH:mm:ss"),
        )
        .withColumn("txn_date", F.to_date(F.col("event_ts")))
    )

    dedupe_window = Window.partitionBy("transaction_id").orderBy(
        F.col("ingested_ts").desc_nulls_last(),
        F.col("bronze_ingested_at").desc_nulls_last(),
        F.col("event_ts").desc_nulls_last(),
        F.col("amount_raw").desc_nulls_last(),
    )
    return (
        normalized.withColumn(
            "_row_number",
            F.when(
                _not_blank(F.col("transaction_id")),
                F.row_number().over(dedupe_window),
            ).otherwise(F.lit(1)),
        )
        .filter(F.col("_row_number") == 1)
        .drop("_row_number")
    )


def normalize_accounts(raw: DataFrame) -> DataFrame:
    return raw.select(
        F.trim(F.col("account_id").cast("string")).alias("account_id"),
        F.trim(F.col("customer_id").cast("string")).alias("customer_id"),
        F.trim(F.col("branch_id").cast("string")).alias("branch_id"),
        F.trim(F.col("account_type").cast("string")).alias("account_type"),
        F.trim(F.col("currency").cast("string")).alias("account_currency"),
        F.col("opening_balance").cast(AMOUNT_TYPE).alias("opening_balance"),
        F.to_date(F.col("opened_on").cast("string")).alias("opened_on"),
        F.trim(F.col("status").cast("string")).alias("account_status"),
    )


def normalize_branches(raw: DataFrame) -> DataFrame:
    return raw.select(
        F.trim(F.col("branch_id").cast("string")).alias("branch_id"),
        F.trim(F.col("branch_name").cast("string")).alias("branch_name"),
        F.trim(F.col("city").cast("string")).alias("city"),
        F.trim(F.col("region").cast("string")).alias("region"),
        F.trim(F.col("country").cast("string")).alias("branch_country"),
    )


def normalize_merchants(raw: DataFrame) -> DataFrame:
    return raw.select(
        F.trim(F.col("merchant_id").cast("string")).alias("merchant_id"),
        F.trim(F.col("merchant_name").cast("string")).alias("merchant_name"),
        F.trim(F.col("merchant_category").cast("string")).alias("merchant_category"),
        F.trim(F.col("country").cast("string")).alias("merchant_country"),
    )


@dataclass(frozen=True)
class SilverFrames:
    valid: DataFrame
    quarantine: DataFrame


def _quality_reasons(enriched: DataFrame, as_of: date) -> DataFrame:
    transaction_id = F.col("transaction_id")
    account_id = F.col("account_id")
    amount_raw = F.col("amount_raw")
    amount_value = F.col("amount_value")
    event_raw = F.col("event_timestamp_raw")
    event_ts = F.col("event_ts")
    merchant_id = F.col("merchant_id")
    event_date = F.to_date(event_ts)

    conditions: list[tuple[str, F.Column]] = [
        ("missing_transaction_id", _blank(transaction_id)),
        (
            "invalid_transaction_id",
            _not_blank(transaction_id) & ~transaction_id.rlike(TRANSACTION_ID_REGEX),
        ),
        ("missing_account_id", _blank(account_id)),
        ("unknown_account_id", _not_blank(account_id) & F.col("_account_known").isNull()),
        ("missing_amount", _blank(amount_raw)),
        ("invalid_amount", _not_blank(amount_raw) & amount_value.isNull()),
        (
            "non_positive_amount",
            amount_value.isNotNull() & (amount_value <= F.lit(0).cast(AMOUNT_TYPE)),
        ),
        (
            "amount_above_limit",
            amount_value.isNotNull() & (amount_value > F.lit(MAX_AMOUNT)),
        ),
        ("missing_event_timestamp", _blank(event_raw)),
        ("invalid_event_timestamp", _not_blank(event_raw) & event_ts.isNull()),
        ("event_before_window", event_ts.isNotNull() & (event_date < F.lit(DATASET_START))),
        ("event_in_future", event_ts.isNotNull() & (event_date > F.lit(as_of))),
        ("invalid_channel", _invalid_value(F.col("channel"), ALLOWED_CHANNELS)),
        ("invalid_status", _invalid_value(F.col("status"), ALLOWED_STATUSES)),
        ("invalid_country", _invalid_value(F.col("country"), ALLOWED_COUNTRIES)),
        ("invalid_currency", _invalid_value(F.col("currency"), ALLOWED_CURRENCIES)),
        ("invalid_direction", _invalid_value(F.col("direction"), ALLOWED_DIRECTIONS)),
        (
            "unknown_merchant_id",
            _not_blank(merchant_id) & F.col("_merchant_known").isNull(),
        ),
    ]
    reason_array = F.array(*[F.when(condition, F.lit(reason)) for reason, condition in conditions])
    return enriched.withColumn(
        "_quality_reasons",
        F.filter(reason_array, lambda reason: reason.isNotNull()),
    )


def prepare_silver(
    transactions: DataFrame,
    accounts: DataFrame,
    branches: DataFrame,
    merchants: DataFrame,
    as_of: date,
) -> SilverFrames:
    """Deduplicate, enrich, validate and split transactions into valid/quarantine."""

    deduplicated = normalize_transactions(transactions)
    accounts_norm = normalize_accounts(accounts).select("*", F.lit(True).alias("_account_known"))
    branches_norm = normalize_branches(branches)
    merchants_norm = normalize_merchants(merchants).select(
        "*", F.lit(True).alias("_merchant_known")
    )

    enriched = (
        deduplicated.join(F.broadcast(accounts_norm), "account_id", "left")
        .join(F.broadcast(branches_norm), "branch_id", "left")
        .join(F.broadcast(merchants_norm), "merchant_id", "left")
    )
    enriched = _quality_reasons(enriched, as_of)

    base_columns = [
        "transaction_id",
        "account_id",
        "customer_id",
        "branch_id",
        "branch_name",
        "region",
        "branch_country",
        "merchant_id",
        "merchant_name",
        "merchant_category",
        "merchant_country",
        "currency",
        "account_currency",
        "direction",
        "channel",
        "country",
        "status",
        "source_system",
        "device_id",
        "source_file",
        "ingest_date",
    ]

    valid = enriched.filter(F.size("_quality_reasons") == 0).select(
        *base_columns,
        F.col("amount_value").alias("amount"),
        F.col("event_ts").alias("event_timestamp"),
        F.col("event_timestamp_raw"),
        F.col("ingested_ts").alias("ingested_at"),
        F.col("txn_date"),
        F.col("bronze_ingested_at"),
    )

    quarantine = enriched.filter(F.size("_quality_reasons") > 0).select(
        *base_columns,
        F.col("amount_raw"),
        F.col("amount_value").alias("parsed_amount"),
        F.col("event_timestamp_raw"),
        F.col("event_ts").alias("parsed_event_timestamp"),
        F.col("ingested_at_raw"),
        F.col("_quality_reasons").alias("reasons"),
        F.coalesce(
            F.col("txn_date"),
            F.to_date(F.col("ingested_ts")),
            F.lit(as_of),
        ).alias("quarantine_date"),
    )
    return SilverFrames(valid=valid, quarantine=quarantine)


def build_daily_branch_kpis(valid: DataFrame) -> DataFrame:
    """One row per branch and transaction date."""

    status = F.col("status")
    amount = F.col("amount")
    zero = F.lit(0).cast(AMOUNT_TYPE)
    kpis = valid.groupBy("txn_date", "branch_id", "branch_name", "region", "branch_country").agg(
        F.count(F.lit(1)).alias("txn_count"),
        F.sum(F.when(status == "SETTLED", 1).otherwise(0)).alias("settled_count"),
        F.sum(F.when(status == "DECLINED", 1).otherwise(0)).alias("declined_count"),
        F.sum(F.when(status == "CHARGEBACK", 1).otherwise(0)).alias("chargeback_count"),
        F.sum(F.when(status == "REFUND", 1).otherwise(0)).alias("refund_count"),
        F.round(F.sum(F.when(status == "SETTLED", amount).otherwise(zero)), 2).alias(
            "settled_amount"
        ),
        F.round(F.sum(F.when(status == "CHARGEBACK", amount).otherwise(zero)), 2).alias(
            "chargeback_amount"
        ),
        F.round(F.sum(F.when(status == "REFUND", amount).otherwise(zero)), 2).alias(
            "refund_amount"
        ),
        F.round(F.sum(amount), 2).alias("gross_amount"),
        F.round(F.avg(F.when(status == "SETTLED", amount)), 2).alias("avg_ticket"),
        F.countDistinct("customer_id").alias("active_customers"),
    )
    return kpis.select(
        "txn_date",
        "branch_id",
        "branch_name",
        "region",
        "branch_country",
        "txn_count",
        "settled_count",
        "declined_count",
        "chargeback_count",
        "refund_count",
        "settled_amount",
        "chargeback_amount",
        "refund_amount",
        "gross_amount",
        "avg_ticket",
        "active_customers",
        F.round(
            F.col("chargeback_count").cast("double") / F.col("txn_count").cast("double"), 4
        ).alias("chargeback_rate"),
    )


def build_customer_balance_daily(valid: DataFrame, accounts: DataFrame) -> DataFrame:
    """Daily customer balance per account currency, including opening balance."""

    accounts_norm = normalize_accounts(accounts)
    opening = accounts_norm.groupBy("customer_id", "account_currency").agg(
        F.round(F.sum("opening_balance"), 2).alias("opening_balance")
    )

    status = F.col("status")
    direction = F.col("direction")
    amount = F.col("amount")
    zero = F.lit(0).cast(AMOUNT_TYPE)
    signed_amount = (
        F.when((status == "SETTLED") & (direction == "CREDIT"), amount)
        .when((status == "SETTLED") & (direction == "DEBIT"), -amount)
        .when(status == "REFUND", amount)
        .when(status == "CHARGEBACK", -amount)
        .otherwise(zero)
    )

    daily = (
        valid.withColumn("_signed_amount", signed_amount)
        .withColumn("balance_date", F.col("txn_date"))
        .groupBy("customer_id", "account_currency", "balance_date")
        .agg(
            F.count(F.lit(1)).alias("txn_count"),
            F.round(
                F.sum(F.when(F.col("_signed_amount") > 0, F.col("_signed_amount")).otherwise(zero)),
                2,
            ).alias("credit_amount"),
            F.round(
                F.sum(
                    F.when(F.col("_signed_amount") < 0, -F.col("_signed_amount")).otherwise(zero)
                ),
                2,
            ).alias("debit_amount"),
            F.round(F.sum("_signed_amount"), 2).alias("net_change"),
        )
        .join(F.broadcast(opening), ["customer_id", "account_currency"], "left")
        .withColumn("opening_balance", F.coalesce(F.col("opening_balance"), zero))
    )

    balance_window = (
        Window.partitionBy("customer_id", "account_currency")
        .orderBy("balance_date")
        .rowsBetween(Window.unboundedPreceding, Window.currentRow)
    )
    result = daily.withColumn(
        "ending_balance",
        F.round(
            F.col("opening_balance") + F.sum("net_change").over(balance_window),
            2,
        ),
    )
    return result.select(
        "customer_id",
        F.col("account_currency").alias("currency"),
        "balance_date",
        "txn_count",
        "credit_amount",
        "debit_amount",
        "net_change",
        "opening_balance",
        "ending_balance",
    )


def build_merchant_risk(valid: DataFrame) -> DataFrame:
    """Merchant activity with a transparent, deterministic risk score."""

    status = F.col("status")
    amount = F.col("amount")
    zero = F.lit(0).cast(AMOUNT_TYPE)
    activity = valid.filter(_not_blank(F.col("merchant_id")))
    aggregated = activity.groupBy(
        "merchant_id",
        "merchant_name",
        "merchant_category",
        "merchant_country",
    ).agg(
        F.count(F.lit(1)).alias("txn_count"),
        F.sum(F.when(status == "SETTLED", 1).otherwise(0)).alias("settled_count"),
        F.sum(F.when(status == "DECLINED", 1).otherwise(0)).alias("declined_count"),
        F.sum(F.when(status == "CHARGEBACK", 1).otherwise(0)).alias("chargeback_count"),
        F.sum(F.when(status == "REFUND", 1).otherwise(0)).alias("refund_count"),
        F.round(F.sum(F.when(status == "SETTLED", amount).otherwise(zero)), 2).alias(
            "settled_amount"
        ),
        F.round(F.sum(amount), 2).alias("gross_amount"),
        F.round(F.avg(F.when(status == "SETTLED", amount)), 2).alias("avg_ticket"),
    )

    scored = (
        aggregated.withColumn(
            "chargeback_rate",
            F.round(
                F.col("chargeback_count").cast("double") / F.col("txn_count").cast("double"), 4
            ),
        )
        .withColumn(
            "refund_rate",
            F.round(F.col("refund_count").cast("double") / F.col("txn_count").cast("double"), 4),
        )
        .withColumn(
            "decline_rate",
            F.round(F.col("declined_count").cast("double") / F.col("txn_count").cast("double"), 4),
        )
        .withColumn(
            "risk_score_raw",
            F.col("chargeback_rate") * F.lit(350.0)
            + F.col("refund_rate") * F.lit(120.0)
            + F.col("decline_rate") * F.lit(80.0)
            + F.when(F.col("merchant_country").isin("MX", "CO"), F.lit(8.0)).otherwise(F.lit(0.0))
            + F.when(F.col("txn_count") < 10, F.lit(5.0)).otherwise(F.lit(0.0)),
        )
        .withColumn(
            "risk_score",
            F.when(F.col("risk_score_raw") > 100.0, F.lit(100.0)).otherwise(
                F.round(F.col("risk_score_raw"), 2)
            ),
        )
        .withColumn(
            "risk_band",
            F.when(F.col("risk_score") >= 30.0, F.lit("HIGH"))
            .when(F.col("risk_score") >= 12.0, F.lit("MEDIUM"))
            .otherwise(F.lit("LOW")),
        )
    )

    snapshot_date = valid.agg(F.max("txn_date")).first()[0]
    if snapshot_date is None:
        raise ValueError("cannot build merchant risk without transactions")
    return scored.withColumn("snapshot_date", F.lit(snapshot_date)).select(
        "merchant_id",
        "merchant_name",
        "merchant_category",
        "merchant_country",
        "txn_count",
        "settled_count",
        "declined_count",
        "chargeback_count",
        "refund_count",
        "settled_amount",
        "gross_amount",
        "avg_ticket",
        "chargeback_rate",
        "refund_rate",
        "decline_rate",
        "risk_score",
        "risk_band",
        "snapshot_date",
    )


@dataclass(frozen=True)
class GoldFrames:
    daily_branch_kpis: DataFrame
    customer_balance_daily: DataFrame
    merchant_risk: DataFrame


def build_gold_tables(valid: DataFrame, accounts: DataFrame) -> GoldFrames:
    return GoldFrames(
        daily_branch_kpis=build_daily_branch_kpis(valid),
        customer_balance_daily=build_customer_balance_daily(valid, accounts),
        merchant_risk=build_merchant_risk(valid),
    )
