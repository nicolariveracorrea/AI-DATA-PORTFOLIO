#!/usr/bin/env python3
"""Genera el dataset sintético reproducible de pedidos ATLAS.

No usa PII real: customer_id es un identificador pseudónimo. El dataset
incluye duplicados y defectos intencionados para ejercitar deduplicación,
tipado y cuarentena.
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEED = 20261212

PRODUCTS = [
    ("PROD-1001", "electronics"),
    ("PROD-1002", "electronics"),
    ("PROD-1003", "home"),
    ("PROD-1004", "home"),
    ("PROD-1005", "sports"),
    ("PROD-1006", "sports"),
    ("PROD-1007", "apparel"),
    ("PROD-1008", "apparel"),
    ("PROD-1009", "grocery"),
    ("PROD-1010", "grocery"),
    ("PROD-1011", "beauty"),
    ("PROD-1012", "beauty"),
    ("PROD-1013", "electronics"),
    ("PROD-1014", "home"),
    ("PROD-1015", "sports"),
    ("PROD-1016", "apparel"),
]
CHANNELS = ["web", "mobile", "store", "marketplace"]
STATUSES = ["paid", "paid", "paid", "shipped", "shipped", "delivered", "delivered", "pending", "cancelled"]


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_order(
    rng: random.Random,
    order_number: int,
    order_dt: datetime,
    *,
    status: str | None = None,
    quantity: int | str | None = None,
    unit_price: str | None = None,
    currency: str = "USD",
) -> dict[str, object]:
    product_id, category = rng.choice(PRODUCTS)
    chosen_status = status or rng.choice(STATUSES)
    qty = quantity if quantity is not None else rng.randint(1, 5)
    price_cents = rng.randint(499, 49_999)
    chosen_price = unit_price if unit_price is not None else f"{price_cents // 100}.{price_cents % 100:02d}"
    order_ts = order_dt.replace(
        hour=rng.randint(8, 20), minute=rng.randint(0, 59), second=rng.randint(0, 59)
    )
    updated_at = order_ts + timedelta(seconds=rng.randint(5, 180))
    return {
        "order_id": f"ORD-{order_number:06d}",
        "customer_id": f"CUST-{rng.randint(1, 60):04d}",
        "order_ts": iso(order_ts),
        "status": chosen_status,
        "product_id": product_id,
        "category": category,
        "quantity": str(qty),
        "unit_price": chosen_price,
        "currency": currency,
        "channel": rng.choice(CHANNELS),
        "updated_at": iso(updated_at),
    }


def build_dataset() -> tuple[dict[str, list[dict[str, object]]], list[str]]:
    rng = random.Random(SEED)
    files: dict[str, list[dict[str, object]]] = {}
    malformed: list[str] = []
    next_order = 100_001

    for day in (1, 2, 3):
        date = datetime(2026, 12, day, tzinfo=timezone.utc)
        base: list[dict[str, object]] = []
        for _ in range(20):
            base.append(make_order(rng, next_order, date))
            next_order += 1

        rows = [dict(record) for record in base]

        # Dos correcciones: el mismo order_id con updated_at posterior.
        for index, new_status in ((0, "delivered"), (1, "cancelled")):
            corrected = dict(base[index])
            corrected["status"] = new_status
            corrected["updated_at"] = iso(
                datetime.fromisoformat(
                    str(base[index]["updated_at"]).replace("Z", "+00:00")
                )
                + timedelta(hours=2)
            )
            rows.append(corrected)

        # Un duplicado exacto que debe colapsar sin efecto material.
        rows.append(dict(base[5]))

        invalid = make_order(rng, next_order, date)
        next_order += 1
        if day == 1:
            invalid["quantity"] = "-2"
        elif day == 2:
            invalid["status"] = "refunded"
        else:
            invalid["customer_id"] = ""
        rows.append(invalid)
        files[f"orders_2026-12-{day:02d}.jsonl"] = rows

    edge_date = datetime(2026, 12, 4, tzinfo=timezone.utc)
    edge: list[dict[str, object]] = []
    for _ in range(2):
        edge.append(make_order(rng, next_order, edge_date))
        next_order += 1

    bad_ts = make_order(rng, next_order, edge_date)
    next_order += 1
    bad_ts["order_ts"] = "2026-13-40T99:99:99Z"
    edge.append(bad_ts)

    bad_price = make_order(rng, next_order, edge_date)
    next_order += 1
    bad_price["unit_price"] = "19.999"
    edge.append(bad_price)

    future = make_order(rng, next_order, edge_date)
    next_order += 1
    future["order_ts"] = "2099-01-01T00:00:00Z"
    future["updated_at"] = "2099-01-01T00:00:10Z"
    edge.append(future)

    bad_currency = make_order(rng, next_order, edge_date)
    next_order += 1
    bad_currency["currency"] = "XYZ"
    edge.append(bad_currency)

    bad_product = make_order(rng, next_order, edge_date)
    next_order += 1
    bad_product["product_id"] = "SKU-?"
    edge.append(bad_product)

    files["orders_2026-12-04_edge.jsonl"] = edge
    malformed.append('{"order_id": "ORD-999999", "customer_id": "CUST-0001", ')
    return files, malformed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(PROJECT_ROOT / "data" / "raw"))
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    files, malformed = build_dataset()
    for name, rows in files.items():
        lines = [json.dumps(row, ensure_ascii=False) for row in rows]
        if name.endswith("edge.jsonl"):
            lines.extend(malformed)
        (output / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{name}: {len(lines)} líneas")
    total = sum(len(rows) for rows in files.values()) + len(malformed)
    print(f"Total: {total} líneas en {len(files)} archivos (seed={SEED})")


if __name__ == "__main__":
    main()
