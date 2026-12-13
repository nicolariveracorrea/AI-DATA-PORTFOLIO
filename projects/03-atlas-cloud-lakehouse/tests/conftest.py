from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GLUE_JOBS = PROJECT_ROOT / "glue_jobs"
if str(GLUE_JOBS) not in sys.path:
    sys.path.insert(0, str(GLUE_JOBS))


@pytest.fixture()
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture()
def raw_order() -> dict[str, object]:
    return {
        "order_id": "ORD-100001",
        "customer_id": "CUST-0001",
        "order_ts": "2026-12-01T10:15:00Z",
        "status": "paid",
        "product_id": "PROD-1001",
        "category": "electronics",
        "quantity": "2",
        "unit_price": "129.99",
        "currency": "USD",
        "channel": "web",
        "updated_at": "2026-12-01T10:16:00Z",
    }


@pytest.fixture()
def fixed_now():
    from datetime import datetime, timezone

    return datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
