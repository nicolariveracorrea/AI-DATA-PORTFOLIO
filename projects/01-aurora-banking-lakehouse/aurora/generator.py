"""Deterministic synthetic banking data generator.

The generator intentionally injects late-arriving duplicate transactions and
malformed records. That gives the silver layer something real to deduplicate
and quarantine instead of demonstrating quality checks on clean data.
"""

from __future__ import annotations

import csv
import json
import random
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from aurora.config import DATASET_END, DATASET_START

TRANSACTION_COLUMNS = (
    "transaction_id",
    "account_id",
    "merchant_id",
    "amount",
    "currency",
    "direction",
    "event_timestamp",
    "channel",
    "country",
    "status",
    "device_id",
    "source_system",
    "ingested_at",
)
ACCOUNT_COLUMNS = (
    "account_id",
    "customer_id",
    "branch_id",
    "account_type",
    "currency",
    "opening_balance",
    "opened_on",
    "status",
)
BRANCH_COLUMNS = (
    "branch_id",
    "branch_name",
    "city",
    "region",
    "country",
    "currency",
    "opened_on",
)
MERCHANT_COLUMNS = ("merchant_id", "merchant_name", "merchant_category", "country")

TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S"
INVALID_REASONS = (
    "missing_transaction_id",
    "invalid_transaction_id",
    "missing_account_id",
    "unknown_account_id",
    "invalid_amount",
    "non_positive_amount",
    "amount_above_limit",
    "invalid_event_timestamp",
    "event_in_future",
    "invalid_channel",
    "invalid_status",
    "unknown_merchant_id",
)

BRANCH_TEMPLATES = (
    ("Aurora Downtown", "New York", "Northeast", "US", "USD"),
    ("Aurora Back Bay", "Boston", "Northeast", "US", "USD"),
    ("Aurora Peachtree", "Atlanta", "Southeast", "US", "USD"),
    ("Aurora Brickell", "Miami", "Southeast", "US", "USD"),
    ("Aurora Loop", "Chicago", "Midwest", "US", "USD"),
    ("Aurora Uptown", "Dallas", "South", "US", "USD"),
    ("Aurora Congress", "Austin", "South", "US", "USD"),
    ("Aurora LoDo", "Denver", "West", "US", "USD"),
    ("Aurora Pioneer", "Seattle", "West", "US", "USD"),
    ("Aurora Market", "San Francisco", "West", "US", "USD"),
    ("Aurora King West", "Toronto", "Ontario", "CA", "CAD"),
    ("Aurora Coal Harbour", "Vancouver", "British Columbia", "CA", "CAD"),
    ("Aurora Vieux-Montreal", "Montreal", "Quebec", "CA", "CAD"),
    ("Aurora Stephen Avenue", "Calgary", "Alberta", "CA", "CAD"),
    ("Aurora ByWard", "Ottawa", "Ontario", "CA", "CAD"),
    ("Aurora Reforma", "Ciudad de Mexico", "CDMX", "MX", "MXN"),
    ("Aurora Chapultepec", "Guadalajara", "Jalisco", "MX", "MXN"),
    ("Aurora Valle", "Monterrey", "Nuevo Leon", "MX", "MXN"),
    ("Aurora Zocalo", "Puebla", "Puebla", "MX", "MXN"),
    ("Aurora Caribe", "Cancun", "Quintana Roo", "MX", "MXN"),
    ("Aurora Chapinero", "Bogota", "Cundinamarca", "CO", "COP"),
    ("Aurora El Poblado", "Medellin", "Antioquia", "CO", "COP"),
    ("Aurora Granada", "Cali", "Valle del Cauca", "CO", "COP"),
    ("Aurora Gran Via", "Madrid", "Comunidad de Madrid", "ES", "EUR"),
    ("Aurora Eixample", "Barcelona", "Cataluna", "ES", "EUR"),
)

MERCHANT_CATEGORIES = (
    "GROCERY",
    "RESTAURANT",
    "TRAVEL",
    "ECOMMERCE",
    "FUEL",
    "PHARMACY",
    "ENTERTAINMENT",
    "UTILITIES",
    "ELECTRONICS",
    "FASHION",
    "EDUCATION",
    "HEALTHCARE",
)

COUNTRY_WEIGHTS = {"US": 0.40, "CA": 0.15, "MX": 0.20, "CO": 0.15, "ES": 0.10}


@dataclass(frozen=True)
class GenerationSummary:
    rows_requested: int
    base_rows: int
    duplicate_rows: int
    invalid_rows: int
    total_rows: int
    unique_transaction_ids: int
    valid_transaction_ids: int
    output_dir: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _weighted_key(rng: random.Random, weights: dict[str, float]) -> str:
    keys = list(weights)
    return rng.choices(keys, weights=[weights[key] for key in keys], k=1)[0]


def _money(value: float) -> str:
    return f"{max(0.0, value):.2f}"


def generate_branches(rng: random.Random) -> list[dict[str, str]]:
    branches: list[dict[str, str]] = []
    for index, (name, city, region, country, currency) in enumerate(BRANCH_TEMPLATES, start=1):
        branches.append(
            {
                "branch_id": f"BR{index:03d}",
                "branch_name": name,
                "city": city,
                "region": region,
                "country": country,
                "currency": currency,
                "opened_on": f"{rng.randint(2012, 2023)}-{rng.randint(1, 12):02d}-01",
            }
        )
    return branches


def generate_merchants(rng: random.Random, count: int = 120) -> list[dict[str, str]]:
    merchants: list[dict[str, str]] = []
    for index in range(1, count + 1):
        category = MERCHANT_CATEGORIES[(index - 1) % len(MERCHANT_CATEGORIES)]
        country = _weighted_key(rng, COUNTRY_WEIGHTS)
        merchants.append(
            {
                "merchant_id": f"MER{index:04d}",
                "merchant_name": f"{category.title()} Merchant {index:03d}",
                "merchant_category": category,
                "country": country,
            }
        )
    return merchants


def generate_accounts(
    rng: random.Random,
    branches: list[dict[str, str]],
    customers: int = 1_000,
    extra_accounts: int = 200,
) -> list[dict[str, str]]:
    account_types = ("CHECKING", "SAVINGS", "CREDIT")
    type_weights = (0.70, 0.20, 0.10)
    accounts: list[dict[str, str]] = []
    primary_accounts: dict[str, dict[str, str]] = {}

    for customer_number in range(1, customers + 1):
        branch = rng.choice(branches)
        account_type = rng.choices(account_types, weights=type_weights, k=1)[0]
        opening = rng.uniform(500, 25_000)
        if account_type == "SAVINGS":
            opening = rng.uniform(1_000, 60_000)
        elif account_type == "CREDIT":
            opening = rng.uniform(0, 5_000)
        account = {
            "account_id": f"ACC{customer_number:06d}",
            "customer_id": f"CUST{customer_number:06d}",
            "branch_id": branch["branch_id"],
            "account_type": account_type,
            "currency": branch["currency"],
            "opening_balance": _money(opening),
            "opened_on": f"{rng.randint(2018, 2026)}-{rng.randint(1, 12):02d}-01",
            "status": "ACTIVE" if rng.random() > 0.03 else "DORMANT",
        }
        accounts.append(account)
        primary_accounts[account["customer_id"]] = account

    customer_ids = list(primary_accounts)
    for offset in range(1, extra_accounts + 1):
        customer_id = rng.choice(customer_ids)
        primary = primary_accounts[customer_id]
        accounts.append(
            {
                "account_id": f"ACC{customers + offset:06d}",
                "customer_id": customer_id,
                "branch_id": primary["branch_id"],
                "account_type": "SAVINGS",
                "currency": primary["currency"],
                "opening_balance": _money(rng.uniform(0, 30_000)),
                "opened_on": f"{rng.randint(2019, 2026)}-{rng.randint(1, 12):02d}-01",
                "status": "ACTIVE" if rng.random() > 0.05 else "DORMANT",
            }
        )

    accounts.sort(key=lambda account: account["account_id"])
    return accounts


def _base_transactions(
    rng: random.Random,
    accounts: list[dict[str, str]],
    merchants: list[dict[str, str]],
    rows: int,
) -> list[dict[str, str]]:
    active_accounts = [account for account in accounts if account["status"] == "ACTIVE"]
    channels = ("POS", "ONLINE", "MOBILE", "ATM", "BRANCH")
    channel_weights = (0.32, 0.24, 0.17, 0.14, 0.13)
    statuses = ("SETTLED", "PENDING", "DECLINED", "CHARGEBACK", "REFUND")
    status_weights = (0.82, 0.07, 0.05, 0.02, 0.04)
    sources = {"ATM": "ATM", "BRANCH": "CORE", "MOBILE": "APP", "ONLINE": "WEB", "POS": "CARD"}
    branch_countries = {
        f"BR{index:03d}": template[3] for index, template in enumerate(BRANCH_TEMPLATES, start=1)
    }
    start = datetime.combine(DATASET_START, datetime.min.time())
    end = datetime.combine(DATASET_END, datetime.max.time())
    window_seconds = int((end - start).total_seconds())

    transactions: list[dict[str, str]] = []
    for number in range(1, rows + 1):
        account = rng.choice(active_accounts)
        channel = rng.choices(channels, weights=channel_weights, k=1)[0]
        direction = "CREDIT" if rng.random() < 0.28 else "DEBIT"
        status = rng.choices(statuses, weights=status_weights, k=1)[0]
        country = _weighted_key(rng, COUNTRY_WEIGHTS)
        if rng.random() < 0.97:
            # Match the account's branch country most of the time, while keeping
            # cross-border card activity in the data.
            country = branch_countries[account["branch_id"]]

        event_ts = start + timedelta(seconds=rng.randrange(window_seconds))
        ingested_ts = event_ts + timedelta(minutes=rng.randint(1, 240))
        amount = rng.lognormvariate(4.5 if direction == "CREDIT" else 3.6, 0.8)
        if rng.random() < 0.02:
            amount *= rng.uniform(3.0, 8.0)
        amount = min(max(amount, 1.0), 40_000.0)

        merchant_id = ""
        if channel in {"POS", "ONLINE", "MOBILE"}:
            merchant_id = rng.choice(merchants)["merchant_id"]

        device_id = ""
        if channel in {"MOBILE", "ONLINE"}:
            device_id = f"DEV-{rng.getrandbits(40):010X}"

        transactions.append(
            {
                "transaction_id": f"TXN{number:010d}",
                "account_id": account["account_id"],
                "merchant_id": merchant_id,
                "amount": _money(amount),
                "currency": account["currency"],
                "direction": direction,
                "event_timestamp": event_ts.strftime(TIMESTAMP_FORMAT),
                "channel": channel,
                "country": country,
                "status": status,
                "device_id": device_id,
                "source_system": sources[channel],
                "ingested_at": ingested_ts.strftime(TIMESTAMP_FORMAT),
            }
        )
    return transactions


def _add_duplicates(
    rng: random.Random, base: list[dict[str, str]], duplicate_count: int
) -> list[dict[str, str]]:
    if not base:
        return []
    duplicate_count = min(duplicate_count, len(base))
    duplicates: list[dict[str, str]] = []
    for index in rng.sample(range(len(base)), k=duplicate_count):
        record = dict(base[index])
        ingested = datetime.strptime(record["ingested_at"], TIMESTAMP_FORMAT)
        record["ingested_at"] = (ingested + timedelta(minutes=rng.randint(5, 360))).strftime(
            TIMESTAMP_FORMAT
        )
        if rng.random() < 0.35:
            # Simulate a late correction. Deduplication must keep this version.
            if record["status"] != "SETTLED":
                record["status"] = "SETTLED"
            else:
                corrected = Decimal(record["amount"]) * Decimal("1.01")
                record["amount"] = f"{corrected:.2f}"
        duplicates.append(record)
    return duplicates


def _add_invalid(
    rng: random.Random, base: list[dict[str, str]], invalid_count: int
) -> list[dict[str, str]]:
    if not base:
        return []
    invalid: list[dict[str, str]] = []
    for index in range(invalid_count):
        reason = INVALID_REASONS[index % len(INVALID_REASONS)]
        record = dict(base[index % len(base)])
        record["transaction_id"] = f"TXN{9_000_000_000 + index:010d}"
        ingested = datetime.strptime(record["ingested_at"], TIMESTAMP_FORMAT)
        record["ingested_at"] = (ingested + timedelta(minutes=rng.randint(1, 90))).strftime(
            TIMESTAMP_FORMAT
        )

        if reason == "missing_transaction_id":
            record["transaction_id"] = ""
        elif reason == "invalid_transaction_id":
            record["transaction_id"] = f"BAD-{index:06d}"
        elif reason == "missing_account_id":
            record["account_id"] = ""
        elif reason == "unknown_account_id":
            record["account_id"] = "ACC999999"
        elif reason == "invalid_amount":
            record["amount"] = "not-a-number"
        elif reason == "non_positive_amount":
            record["amount"] = "0.00"
        elif reason == "amount_above_limit":
            record["amount"] = "75000.00"
        elif reason == "invalid_event_timestamp":
            record["event_timestamp"] = "2026-13-40T99:99:99"
        elif reason == "event_in_future":
            record["event_timestamp"] = "2027-02-01T10:00:00"
        elif reason == "invalid_channel":
            record["channel"] = "FAX"
        elif reason == "invalid_status":
            record["status"] = "UNKNOWN"
        elif reason == "unknown_merchant_id":
            record["merchant_id"] = "MER9999"

        invalid.append(record)
    return invalid


def generate_all(
    output_dir: str | Path,
    rows: int = 24_000,
    seed: int = 42,
) -> GenerationSummary:
    """Generate dimensions and a transaction file under ``output_dir``.

    Output is byte-for-byte reproducible for the same ``rows`` and ``seed``
    because every random draw uses the same ``random.Random`` instance.
    """

    if rows < 1:
        raise ValueError("rows must be positive")
    if seed < 0:
        raise ValueError("seed must be non-negative")

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    branches = generate_branches(rng)
    merchants = generate_merchants(rng)
    accounts = generate_accounts(rng, branches)

    base = _base_transactions(rng, accounts, merchants, rows)
    duplicate_count = max(1, round(rows * 0.02))
    invalid_count = max(1, round(rows * 0.02))
    duplicates = _add_duplicates(rng, base, duplicate_count)
    invalid = _add_invalid(rng, base, invalid_count)
    transactions = base + duplicates + invalid

    _write_csv(output / "branches.csv", BRANCH_COLUMNS, branches)
    _write_csv(output / "merchants.csv", MERCHANT_COLUMNS, merchants)
    _write_csv(output / "accounts.csv", ACCOUNT_COLUMNS, accounts)
    _write_csv(output / "transactions.csv", TRANSACTION_COLUMNS, transactions)

    ids = {record["transaction_id"] for record in transactions if record["transaction_id"]}
    summary = GenerationSummary(
        rows_requested=rows,
        base_rows=len(base),
        duplicate_rows=len(duplicates),
        invalid_rows=len(invalid),
        total_rows=len(transactions),
        unique_transaction_ids=len(ids),
        valid_transaction_ids=len(base),
        output_dir=str(output),
    )
    (output / "_generation_summary.json").write_text(
        json.dumps(summary.as_dict(), indent=2) + "\n", encoding="utf-8"
    )
    return summary
