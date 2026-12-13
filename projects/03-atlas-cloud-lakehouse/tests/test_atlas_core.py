from __future__ import annotations

from datetime import datetime, timezone

import pytest

from atlas_core import (
    aggregate_daily_sales,
    cents_to_decimal_string,
    dataset_sha256,
    dedupe_records,
    money_to_cents,
    normalize_record,
    parse_quantity,
    parse_timestamp,
    quality_report,
    split_valid_quarantine,
    to_silver_record,
    transform_records,
    validate_record,
)


def test_normalize_record_trims_and_does_not_mutate(raw_order):
    source = {
        **raw_order,
        "order_id": "  ORD-100001 ",
        "status": " PAID ",
        "category": " ELECTRONICS ",
        "currency": " usd ",
        "channel": " WEB ",
        "_source_file": "orders.jsonl",
    }
    original = dict(source)
    normalized = normalize_record(source)

    assert normalized["order_id"] == "ORD-100001"
    assert normalized["status"] == "paid"
    assert normalized["category"] == "electronics"
    assert normalized["currency"] == "USD"
    assert normalized["channel"] == "web"
    assert normalized["_source_file"] == "orders.jsonl"
    assert source == original


def test_parse_timestamp_accepts_utc_offset_and_space():
    assert parse_timestamp("2026-12-01T10:15:00Z") == datetime(
        2026, 12, 1, 10, 15, tzinfo=timezone.utc
    )
    assert parse_timestamp("2026-12-01T12:15:00+02:00") == datetime(
        2026, 12, 1, 10, 15, tzinfo=timezone.utc
    )
    assert parse_timestamp("2026-12-01 10:15:00") == datetime(
        2026, 12, 1, 10, 15, tzinfo=timezone.utc
    )


@pytest.mark.parametrize("bad", ["2026-12-01", "", "not-a-date", "2026-13-40T99:99:99Z"])
def test_parse_timestamp_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_timestamp(bad)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("129.99", 12999), ("0.01", 1), ("45.50", 4550), (45.5, 4550), ("-1.00", -100)],
)
def test_money_to_cents(value, expected):
    assert money_to_cents(value) == expected


@pytest.mark.parametrize("bad", ["19.999", "1,000.00", "1e3", "", None, True, float("nan")])
def test_money_to_cents_rejects_invalid(bad):
    with pytest.raises((ValueError, TypeError)):
        money_to_cents(bad)


def test_cents_round_trip():
    assert cents_to_decimal_string(12999) == "129.99"
    assert cents_to_decimal_string(1) == "0.01"
    assert cents_to_decimal_string(-100) == "-1.00"


@pytest.mark.parametrize(("value", "expected"), [("3", 3), (3, 3), ("-2", -2)])
def test_parse_quantity(value, expected):
    assert parse_quantity(value) == expected


@pytest.mark.parametrize("bad", ["3.0", "", "abc", None, True])
def test_parse_quantity_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_quantity(bad)


def test_validate_valid_record(raw_order, fixed_now):
    assert validate_record(normalize_record(raw_order), now=fixed_now) == []


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("order_id", "100001", "order_id_invalid"),
        ("customer_id", "", "customer_id_invalid"),
        ("order_ts", "bad", "order_ts_invalid"),
        ("order_ts", "2099-01-01T00:00:00Z", "order_ts_future"),
        ("status", "refunded", "status_invalid"),
        ("product_id", "SKU-1", "product_id_invalid"),
        ("category", "unknown", "category_invalid"),
        ("quantity", "0", "quantity_out_of_range"),
        ("quantity", "1001", "quantity_out_of_range"),
        ("quantity", "abc", "quantity_invalid"),
        ("unit_price", "19.999", "unit_price_invalid"),
        ("unit_price", "0", "unit_price_out_of_range"),
        ("unit_price", "100000.01", "unit_price_out_of_range"),
        ("currency", "XYZ", "currency_invalid"),
        ("channel", "fax", "channel_invalid"),
        ("updated_at", "bad", "updated_at_invalid"),
        ("updated_at", "2026-12-01T09:00:00Z", "updated_at_before_order_ts"),
        ("updated_at", "2099-01-01T00:00:00Z", "updated_at_future"),
    ],
)
def test_validate_record_rejects_each_rule(raw_order, fixed_now, field, value, code):
    record = {**raw_order, field: value}
    errors = validate_record(normalize_record(record), now=fixed_now)
    assert code in errors


def test_dedupe_keeps_latest_updated_at(raw_order):
    older = {**raw_order, "status": "paid", "updated_at": "2026-12-01T10:16:00Z"}
    newer = {**raw_order, "status": "shipped", "updated_at": "2026-12-01T11:00:00Z"}
    other = {**raw_order, "order_id": "ORD-100002"}

    deduped = dedupe_records([older, other, newer])

    assert [row["order_id"] for row in deduped] == ["ORD-100001", "ORD-100002"]
    assert deduped[0]["status"] == "shipped"


def test_dedupe_tie_and_missing_keys_are_deterministic(raw_order):
    first = {**raw_order, "status": "paid"}
    second = {**raw_order, "status": "delivered"}
    missing_a = {**raw_order, "order_id": "", "status": "paid"}
    missing_b = {**raw_order, "order_id": "", "status": "shipped"}

    deduped = dedupe_records([first, missing_a, second, missing_b])
    kept = [row for row in deduped if not row["order_id"]]
    with_order = [row for row in deduped if row["order_id"]]

    assert len(kept) == 2
    assert len(deduped) == 3
    assert with_order[0]["status"] == "delivered"


def test_dedupe_invalid_timestamp_loses_to_valid(raw_order):
    broken = {**raw_order, "status": "cancelled", "updated_at": "not-a-timestamp"}
    valid = {**raw_order, "status": "paid", "updated_at": "2026-12-01T10:16:00Z"}
    assert dedupe_records([valid, broken])[0]["status"] == "paid"


def test_split_valid_quarantine(raw_order, fixed_now):
    valid, quarantine = split_valid_quarantine(
        [normalize_record(raw_order), normalize_record({**raw_order, "quantity": "-1"})],
        now=fixed_now,
    )
    assert len(valid) == 1
    assert len(quarantine) == 1
    assert quarantine[0]["_errors"] == ["quantity_out_of_range"]


def test_silver_typing(raw_order):
    silver = to_silver_record(normalize_record(raw_order))
    assert silver["quantity"] == 2
    assert silver["unit_price"] == "129.99"
    assert silver["order_ts"] == "2026-12-01T10:15:00Z"


def _silver(order_id, status, category, qty, price, currency="USD", day="2026-12-01"):
    return {
        "order_id": order_id,
        "customer_id": "CUST-0001",
        "order_ts": f"{day}T10:00:00Z",
        "status": status,
        "product_id": "PROD-1001",
        "category": category,
        "quantity": qty,
        "unit_price": price,
        "currency": currency,
        "channel": "web",
        "updated_at": f"{day}T10:01:00Z",
    }


def test_aggregate_daily_sales_filters_and_rounds():
    rows = [
        _silver("ORD-1", "paid", "home", 2, "10.00"),
        _silver("ORD-2", "shipped", "home", 1, "20.00"),
        _silver("ORD-3", "cancelled", "home", 5, "100.00"),
        _silver("ORD-4", "pending", "home", 1, "50.00"),
        _silver("ORD-5", "delivered", "beauty", 1, "3.33", currency="EUR"),
    ]
    gold = aggregate_daily_sales(rows)
    home_usd = next(
        row for row in gold if row["category"] == "home" and row["currency"] == "USD"
    )
    assert home_usd["order_count"] == 2
    assert home_usd["units_sold"] == 3
    assert home_usd["gross_revenue_cents"] == 4000
    assert home_usd["avg_order_value_cents"] == 2000
    assert all(row["category"] != "home" or row["currency"] == "USD" for row in gold)
    assert any(row["currency"] == "EUR" for row in gold)


def test_aggregate_rounds_half_up_once():
    # 2 pedidos de 1,00 y 2,33 => 333 céntimos / 2 = 166,5 => 167.
    rows = [
        _silver("ORD-1", "paid", "home", 1, "1.00"),
        _silver("ORD-2", "paid", "home", 1, "2.33"),
    ]
    gold = aggregate_daily_sales(rows)
    assert gold[0]["avg_order_value_cents"] == 167


def test_quality_report_passes_consistent_data(raw_order, fixed_now):
    silver = [to_silver_record(normalize_record(raw_order))]
    gold = aggregate_daily_sales(silver)
    checks = quality_report(silver, [], gold, parsed_count=1, now=fixed_now)
    assert all(check["status"] == "PASS" for check in checks)


def test_quality_report_detects_duplicate_silver(raw_order, fixed_now):
    silver = [to_silver_record(normalize_record(raw_order))] * 2
    checks = quality_report(silver, [], aggregate_daily_sales(silver), parsed_count=2, now=fixed_now)
    statuses = {check["name"]: check["status"] for check in checks}
    assert statuses["silver_unique_order_ids"] == "FAIL"


def test_transform_records_end_to_end(raw_order, fixed_now):
    records = [
        raw_order,
        {**raw_order, "status": "delivered", "updated_at": "2026-12-01T11:00:00Z"},
        {**raw_order, "order_id": "ORD-100002", "quantity": "-1"},
        {**raw_order, "order_id": "ORD-100003", "status": "paid"},
    ]
    malformed = [{"order_id": "", "_errors": ["invalid_json"]}]
    result = transform_records(records, malformed=malformed, now=fixed_now)

    assert result["stats"]["input_rows"] == 5
    assert result["stats"]["duplicate_rows_removed"] == 1
    assert result["stats"]["valid_orders"] == 2
    assert result["stats"]["quarantined_rows"] == 2
    assert len(result["bronze"]) == 4
    assert result["gold"][0]["gross_revenue_cents"] == 2 * 12999 + 2 * 12999
    assert dataset_sha256(result) == dataset_sha256(result)
    assert dataset_sha256(result) != dataset_sha256({**result, "gold": []})
