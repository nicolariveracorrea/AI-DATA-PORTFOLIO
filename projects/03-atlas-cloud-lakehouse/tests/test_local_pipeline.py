from __future__ import annotations

import csv
import json
from pathlib import Path

from local_pipeline import GOLD_FIELDS, load_jsonl_directory, run_local_pipeline


def test_committed_dataset_has_expected_shape(project_root):
    parsed, malformed, files = load_jsonl_directory(project_root / "data" / "raw")

    assert files == [
        "orders_2026-12-01.jsonl",
        "orders_2026-12-02.jsonl",
        "orders_2026-12-03.jsonl",
        "orders_2026-12-04_edge.jsonl",
    ]
    assert len(parsed) == 79
    assert len(malformed) == 1
    assert malformed[0]["_errors"] == ["invalid_json"]


def test_local_pipeline_writes_reproducible_bundle(tmp_path, project_root):
    output = tmp_path / "atlas"
    summary = run_local_pipeline(project_root / "data" / "raw", output, run_id="test")

    assert summary["stats"] == {
        "input_rows": 80,
        "parsed_rows": 79,
        "malformed_json_rows": 1,
        "normalized_rows": 79,
        "duplicate_rows_removed": 9,
        "valid_orders": 62,
        "quarantined_rows": 9,
        "gold_rows": 18,
        "billable_orders": 45,
        "units_sold": 151,
        "gross_revenue_cents": 3_565_241,
    }
    assert summary["output_counts"] == {
        "bronze_rows": 79,
        "silver_rows": 62,
        "quarantine_rows": 9,
        "gold_rows": 18,
    }
    assert summary["quality"]["failed"] == 0
    assert summary["quality"]["warned"] == 1
    assert summary["quality"]["status"] == "WARN"
    assert len(summary["dataset_sha256"]) == 64

    for relative in (
        "bronze/orders.jsonl",
        "silver/orders.jsonl",
        "quarantine/orders.jsonl",
        "gold/daily_sales.jsonl",
        "gold/daily_sales.csv",
        "quality/report.json",
        "summary.json",
    ):
        assert (output / relative).is_file(), relative

    with (output / "gold" / "daily_sales.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 18
    assert tuple(rows[0].keys()) == GOLD_FIELDS

    silver = [json.loads(line) for line in (output / "silver" / "orders.jsonl").read_text().splitlines()]
    assert all(isinstance(row["quantity"], int) for row in silver)
    assert len({row["order_id"] for row in silver}) == len(silver)

    quarantine = [
        json.loads(line)
        for line in (output / "quarantine" / "orders.jsonl").read_text().splitlines()
    ]
    assert all(row["_errors"] for row in quarantine)
    assert sum(1 for row in quarantine if "_raw_excerpt" in row) == 1

    second = tmp_path / "atlas-copy"
    second_summary = run_local_pipeline(
        project_root / "data" / "raw", second, run_id="test-copy"
    )
    assert second_summary["dataset_sha256"] == summary["dataset_sha256"]


def test_clean_removes_stale_files(tmp_path, project_root):
    output = tmp_path / "atlas"
    output.mkdir(parents=True)
    stale = output / "stale.txt"
    stale.write_text("old", encoding="utf-8")

    run_local_pipeline(project_root / "data" / "raw", output, clean=True)

    assert not stale.exists()
    assert (output / "summary.json").is_file()
