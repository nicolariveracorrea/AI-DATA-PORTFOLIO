"""Reglas de transformación puras del pipeline ATLAS.

Este módulo no importa PySpark ni boto3. Es la fuente de verdad de las reglas
de normalización, tipado, validación, deduplicación y agregación que también
implementa `spark_pipeline.py` con expresiones nativas de Spark.

Contrato de datos de entrada: JSON Lines con los campos de `ORDER_FIELDS`.
Los importes se representan como cadenas decimales y se convierten a céntimos
enteros para evitar errores de coma flotante.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable, Mapping, Sequence

ORDER_FIELDS: tuple[str, ...] = (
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
)

METADATA_FIELDS: tuple[str, ...] = ("_source_file", "_record_number")

ORDER_ID_RE = re.compile(r"^ORD-[0-9]{4,12}$")
CUSTOMER_ID_RE = re.compile(r"^CUST-[0-9]{4,8}$")
PRODUCT_ID_RE = re.compile(r"^PROD-[0-9]{4,8}$")
QUANTITY_RE = re.compile(r"^-?[0-9]{1,6}$")
MONEY_RE = re.compile(r"^-?[0-9]{1,9}(?:\.[0-9]{1,2})?$")

VALID_STATUSES = frozenset({"paid", "shipped", "delivered", "cancelled", "pending"})
BILLABLE_STATUSES = frozenset({"paid", "shipped", "delivered"})
VALID_CATEGORIES = frozenset(
    {"apparel", "beauty", "electronics", "grocery", "home", "sports"}
)
VALID_CHANNELS = frozenset({"marketplace", "mobile", "store", "web"})
VALID_CURRENCIES = frozenset({"EUR", "USD"})

MAX_QUANTITY = 1_000
MAX_UNIT_PRICE_CENTS = 10_000_000  # 100.000,00 USD por unidad
FUTURE_TOLERANCE = timedelta(minutes=5)

ISO_Z_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_now() -> datetime:
    """Devuelve el instante actual en UTC (inyectable en tests)."""
    return datetime.now(timezone.utc)


def parse_timestamp(value: Any, *, field_name: str = "timestamp") -> datetime:
    """Parsea ISO-8601 y devuelve un datetime consciente en UTC.

    Acepta `Z`, offsets (`+02:00`) y fechas con espacio en lugar de `T`.
    Una fecha sin hora se rechaza para no inventar una hora del día.
    """
    if not isinstance(value, str):
        raise ValueError(f"{field_name}: se esperaba una cadena ISO-8601")
    text = value.strip()
    if not text:
        raise ValueError(f"{field_name}: valor vacío")
    if "T" not in text and " " not in text:
        raise ValueError(f"{field_name}: falta la hora")
    candidate = text.replace(" ", "T", 1)
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(f"{field_name}: ISO-8601 inválido") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def format_timestamp(value: datetime) -> str:
    """Serializa en el formato canónico UTC usado por el lakehouse."""
    return value.astimezone(timezone.utc).strftime(ISO_Z_FORMAT)


def money_to_cents(value: Any) -> int:
    """Convierte un importe decimal a céntimos enteros.

    Rechaza booleanos, notación científica, NaN/Inf y más de dos decimales.
    """
    if isinstance(value, bool) or value is None:
        raise ValueError("importe no válido")
    if isinstance(value, float):
        # Los floats JSON pueden perder precisión; se aceptan solo si su
        # representación decimal es exacta a dos decimales.
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("importe no finito")
        text = repr(value)
    else:
        text = str(value).strip()
    if not MONEY_RE.fullmatch(text):
        raise ValueError("formato monetario inválido")
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("importe inválido") from exc
    if not amount.is_finite():
        raise ValueError("importe no finito")
    return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))


def cents_to_decimal_string(cents: int) -> str:
    """Formatea céntimos como cadena con dos decimales."""
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise TypeError("cents debe ser int")
    sign = "-" if cents < 0 else ""
    absolute = abs(cents)
    return f"{sign}{absolute // 100}.{absolute % 100:02d}"


def parse_quantity(value: Any) -> int:
    """Convierte una cantidad entera positiva o negativa sin decimales."""
    if isinstance(value, bool) or value is None:
        raise ValueError("cantidad no válida")
    text = str(value).strip()
    if not QUANTITY_RE.fullmatch(text):
        raise ValueError("cantidad inválida")
    return int(text)


def normalize_record(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Normaliza un registro crudo sin mutarlo.

    No valida reglas de negocio: solo recorta espacios y normaliza mayúsculas
    de campos categóricos. La metadata de origen se conserva aparte.
    """
    if not isinstance(raw, Mapping):
        raise TypeError("el registro debe ser un mapping")

    def text(field: str) -> str:
        value = raw.get(field, "")
        if value is None:
            return ""
        return str(value).strip()

    record = {
        "order_id": text("order_id"),
        "customer_id": text("customer_id"),
        "order_ts": text("order_ts"),
        "status": text("status").lower(),
        "product_id": text("product_id"),
        "category": text("category").lower(),
        "quantity": text("quantity"),
        "unit_price": text("unit_price"),
        "currency": text("currency").upper(),
        "channel": text("channel").lower(),
        "updated_at": text("updated_at"),
    }
    for meta in METADATA_FIELDS:
        if meta in raw:
            record[meta] = raw[meta]
    return record


def validate_record(record: Mapping[str, Any], *, now: datetime | None = None) -> list[str]:
    """Devuelve una lista estable de códigos de error; vacía si es válido.

    Se usa el mismo orden de comprobaciones en la implementación Spark para
    que las cuarentenas sean comparables.
    """
    reference = now or utc_now()
    errors: list[str] = []

    if not ORDER_ID_RE.fullmatch(str(record.get("order_id", ""))):
        errors.append("order_id_invalid")
    if not CUSTOMER_ID_RE.fullmatch(str(record.get("customer_id", ""))):
        errors.append("customer_id_invalid")

    order_ts: datetime | None = None
    try:
        order_ts = parse_timestamp(record.get("order_ts", ""), field_name="order_ts")
        if order_ts > reference + FUTURE_TOLERANCE:
            errors.append("order_ts_future")
    except ValueError:
        errors.append("order_ts_invalid")

    if str(record.get("status", "")) not in VALID_STATUSES:
        errors.append("status_invalid")
    if not PRODUCT_ID_RE.fullmatch(str(record.get("product_id", ""))):
        errors.append("product_id_invalid")
    if str(record.get("category", "")) not in VALID_CATEGORIES:
        errors.append("category_invalid")

    try:
        quantity = parse_quantity(record.get("quantity", ""))
        if quantity <= 0 or quantity > MAX_QUANTITY:
            errors.append("quantity_out_of_range")
    except ValueError:
        errors.append("quantity_invalid")

    try:
        unit_price_cents = money_to_cents(record.get("unit_price", ""))
        if unit_price_cents <= 0 or unit_price_cents > MAX_UNIT_PRICE_CENTS:
            errors.append("unit_price_out_of_range")
    except ValueError:
        errors.append("unit_price_invalid")

    if str(record.get("currency", "")) not in VALID_CURRENCIES:
        errors.append("currency_invalid")
    if str(record.get("channel", "")) not in VALID_CHANNELS:
        errors.append("channel_invalid")

    updated_at: datetime | None = None
    try:
        updated_at = parse_timestamp(record.get("updated_at", ""), field_name="updated_at")
        if updated_at > reference + FUTURE_TOLERANCE:
            errors.append("updated_at_future")
    except ValueError:
        errors.append("updated_at_invalid")

    if order_ts is not None and updated_at is not None and updated_at < order_ts:
        errors.append("updated_at_before_order_ts")

    return errors


def dedupe_records(
    records: Sequence[Mapping[str, Any]], *, key: str = "order_id"
) -> list[dict[str, Any]]:
    """Deduplica por `order_id` conservando la versión más reciente.

    Criterio: `updated_at` descendente, después el orden de llegada. Un
    `updated_at` inválido pierde frente a uno válido. Los registros sin clave
    no se descartan entre sí: se mantienen como identidades sintéticas.
    La salida se ordena por clave para ser determinista.
    """
    winners: dict[str, tuple[tuple[datetime, int], dict[str, Any]]] = {}
    for index, source in enumerate(records):
        record = dict(source)
        identity = str(record.get(key, "")).strip()
        if not identity:
            identity = f"__missing_key__{index:06d}"
        try:
            updated_at = parse_timestamp(record.get("updated_at", ""))
        except ValueError:
            updated_at = datetime.min.replace(tzinfo=timezone.utc)
        rank = (updated_at, index)
        current = winners.get(identity)
        if current is None or rank > current[0]:
            winners[identity] = (rank, record)
    return [entry[1] for _, entry in sorted(winners.items(), key=lambda item: item[0])]


def to_silver_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Materializa un registro válido con tipos del contrato silver.

    Las fechas se serializan en UTC canónico y el precio como cadena decimal
    de dos posiciones. La cuarentena conserva los valores normalizados.
    """
    return {
        "order_id": str(record["order_id"]),
        "customer_id": str(record["customer_id"]),
        "order_ts": format_timestamp(parse_timestamp(record["order_ts"], field_name="order_ts")),
        "status": str(record["status"]),
        "product_id": str(record["product_id"]),
        "category": str(record["category"]),
        "quantity": parse_quantity(record["quantity"]),
        "unit_price": cents_to_decimal_string(money_to_cents(record["unit_price"])),
        "currency": str(record["currency"]),
        "channel": str(record["channel"]),
        "updated_at": format_timestamp(
            parse_timestamp(record["updated_at"], field_name="updated_at")
        ),
        **{meta: record[meta] for meta in METADATA_FIELDS if meta in record},
    }


def split_valid_quarantine(
    records: Sequence[Mapping[str, Any]], *, now: datetime | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Separa registros válidos de cuarentena con `_errors` explícito."""
    valid: list[dict[str, Any]] = []
    quarantine: list[dict[str, Any]] = []
    for source in records:
        record = dict(source)
        errors = validate_record(record, now=now)
        if errors:
            record["_errors"] = errors
            quarantine.append(record)
        else:
            valid.append(record)
    return valid, quarantine


def aggregate_daily_sales(silver_records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Agrega ventas facturables por fecha UTC, categoría y moneda.

    Solo se incluyen estados facturables (paid/shipped/delivered). El número
    de pedidos es distinto por `order_id` y los importes se acumulan en
    céntimos enteros; el ticket medio se redondea una sola vez al final.
    """
    buckets: dict[tuple[str, str, str], dict[str, Any]] = defaultdict(
        lambda: {"orders": set(), "units_sold": 0, "gross_revenue_cents": 0}
    )
    for record in silver_records:
        if str(record.get("status")) not in BILLABLE_STATUSES:
            continue
        order_ts = parse_timestamp(record["order_ts"], field_name="order_ts")
        quantity = parse_quantity(record["quantity"])
        unit_price_cents = money_to_cents(record["unit_price"])
        key = (
            order_ts.date().isoformat(),
            str(record["category"]),
            str(record["currency"]),
        )
        bucket = buckets[key]
        bucket["orders"].add(str(record["order_id"]))
        bucket["units_sold"] += quantity
        bucket["gross_revenue_cents"] += quantity * unit_price_cents

    rows: list[dict[str, Any]] = []
    for (order_date, category, currency), bucket in sorted(buckets.items()):
        order_count = len(bucket["orders"])
        gross = bucket["gross_revenue_cents"]
        rows.append(
            {
                "order_date": order_date,
                "category": category,
                "currency": currency,
                "order_count": order_count,
                "units_sold": bucket["units_sold"],
                "gross_revenue_cents": gross,
                "avg_order_value_cents": int(
                    (Decimal(gross) / Decimal(order_count)).to_integral_value(
                        rounding=ROUND_HALF_UP
                    )
                ),
            }
        )
    return rows


def _check(
    name: str,
    condition: bool,
    observed: Any,
    expected: Any,
    details: str,
    *,
    warn: bool = False,
) -> dict[str, Any]:
    if not condition:
        status = "FAIL"
    elif warn:
        status = "WARN"
    else:
        status = "PASS"
    return {
        "name": name,
        "status": status,
        "observed": observed,
        "expected": expected,
        "details": details,
    }


def quality_report(
    valid_records: Sequence[Mapping[str, Any]],
    quarantine_records: Sequence[Mapping[str, Any]],
    gold_rows: Sequence[Mapping[str, Any]],
    *,
    parsed_count: int,
    malformed_count: int = 0,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Genera checks locales comparables con los de Redshift.

    Los checks de corrección son FAIL si se rompen. La ratio de cuarentena es
    un indicador operativo: WARN por encima del 10 % y FAIL por encima del
    25 %. Los datos sintéticos incluyen defectos a propósito para ejercitarla.
    """
    order_ids = [str(record["order_id"]) for record in valid_records]
    duplicate_ids = len(order_ids) - len(set(order_ids))
    invalid_in_silver = sum(1 for record in valid_records if validate_record(record, now=now))
    missing_errors = sum(1 for record in quarantine_records if not record.get("_errors"))

    silver_revenue = 0
    silver_units = 0
    for record in valid_records:
        if str(record.get("status")) not in BILLABLE_STATUSES:
            continue
        silver_revenue += parse_quantity(record["quantity"]) * money_to_cents(
            record["unit_price"]
        )
        silver_units += parse_quantity(record["quantity"])
    gold_revenue = sum(int(row["gross_revenue_cents"]) for row in gold_rows)
    gold_units = sum(int(row["units_sold"]) for row in gold_rows)
    total = parsed_count + malformed_count
    # `quarantine_records` ya incluye las filas malformadas; no sumarlas dos veces.
    quarantine_ratio = len(quarantine_records) / total if total else 0.0

    return [
        _check(
            "silver_unique_order_ids",
            duplicate_ids == 0,
            duplicate_ids,
            0,
            "Silver debe tener una fila por order_id después del dedupe.",
        ),
        _check(
            "silver_records_valid",
            invalid_in_silver == 0,
            invalid_in_silver,
            0,
            "Ningún registro inválido puede llegar a silver.",
        ),
        _check(
            "quarantine_has_reasons",
            missing_errors == 0,
            missing_errors,
            0,
            "Toda fila en cuarentena debe explicar al menos un error.",
        ),
        _check(
            "gold_revenue_matches_silver",
            gold_revenue == silver_revenue,
            gold_revenue,
            silver_revenue,
            "La suma de gold (céntimos) debe igualar la suma facturable de silver.",
        ),
        _check(
            "gold_units_match_silver",
            gold_units == silver_units,
            gold_units,
            silver_units,
            "Las unidades agregadas deben conservarse sin pérdida.",
        ),
        _check(
            "quarantine_ratio",
            quarantine_ratio <= 0.25,
            round(quarantine_ratio, 4),
            "<= 0.25 (WARN > 0.10)",
            "Ratio de filas descartadas o en cuarentena sobre filas leídas.",
            warn=quarantine_ratio > 0.10,
        ),
    ]


def transform_records(
    records: Sequence[Mapping[str, Any]],
    *,
    malformed: Sequence[Mapping[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Ejecuta el pipeline puro completo (bronze -> silver -> gold).

    Devuelve las cuatro capas y estadísticas. No escribe en disco.
    """
    malformed_records = list(malformed or [])
    normalized = [normalize_record(record) for record in records]
    deduped = dedupe_records(normalized)
    valid, quarantine = split_valid_quarantine(deduped, now=now)
    silver = [to_silver_record(record) for record in valid]
    gold = aggregate_daily_sales(silver)
    all_quarantine = [*quarantine, *malformed_records]
    checks = quality_report(
        silver,
        all_quarantine,
        gold,
        parsed_count=len(records),
        malformed_count=len(malformed_records),
        now=now,
    )

    stats = {
        "input_rows": len(records) + len(malformed_records),
        "parsed_rows": len(records),
        "malformed_json_rows": len(malformed_records),
        "normalized_rows": len(normalized),
        "duplicate_rows_removed": len(normalized) - len(deduped),
        "valid_orders": len(silver),
        "quarantined_rows": len(all_quarantine),
        "gold_rows": len(gold),
        "billable_orders": sum(int(row["order_count"]) for row in gold),
        "units_sold": sum(int(row["units_sold"]) for row in gold),
        "gross_revenue_cents": sum(int(row["gross_revenue_cents"]) for row in gold),
    }
    return {
        "bronze": normalized,
        "silver": silver,
        "quarantine": all_quarantine,
        "gold": gold,
        "stats": stats,
        "quality": checks,
    }


def stable_sha256(records: Iterable[Mapping[str, Any]]) -> str:
    """Hash canónico de una secuencia de registros JSON-serializables."""
    canonical = "\n".join(
        json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        for record in records
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def dataset_sha256(result: Mapping[str, Any]) -> str:
    """Hash de las capas bronze, silver, cuarentena y gold del resultado."""
    payload = {
        layer: result[layer]
        for layer in ("bronze", "silver", "quarantine", "gold")
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
