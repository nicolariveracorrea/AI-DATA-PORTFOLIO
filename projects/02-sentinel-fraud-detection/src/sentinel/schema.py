"""Canonical vocabularies shared by the generator, trainer and API.

Keeping one source of truth prevents a category accepted by the API from
silently becoming an all-zero one-hot vector at inference time.
"""

from __future__ import annotations

from typing import Literal, get_args

Channel = Literal["api", "atm", "mobile", "pos", "web"]
Country = Literal["AU", "BR", "CA", "DE", "ES", "FR", "GB", "IN", "MX", "US"]
MerchantCategory = Literal[
    "crypto",
    "electronics",
    "fashion",
    "fuel",
    "gift_cards",
    "grocery",
    "healthcare",
    "restaurant",
    "subscriptions",
    "travel",
]

CHANNELS: tuple[str, ...] = get_args(Channel)
COUNTRIES: tuple[str, ...] = get_args(Country)
MERCHANT_CATEGORIES: tuple[str, ...] = get_args(MerchantCategory)

ID_COLUMNS: tuple[str, ...] = ("transaction_id", "customer_id")
TARGET_COLUMN = "is_fraud"

BASE_FEATURE_COLUMNS: tuple[str, ...] = (
    "amount",
    "hour",
    "day_of_week",
    "channel",
    "country",
    "merchant_category",
    "velocity_24h",
    "device_risk",
    "is_cross_border",
)

DATASET_COLUMNS: tuple[str, ...] = (
    "transaction_id",
    "customer_id",
    "event_time",
    *BASE_FEATURE_COLUMNS,
    TARGET_COLUMN,
)

CATEGORICAL_FEATURES: tuple[str, ...] = ("channel", "country", "merchant_category")

# Numeric columns produced by FeatureBuilder. The first six are raw inputs;
# the rest are deterministic transforms computed at authorization time.
NUMERIC_FEATURES: tuple[str, ...] = (
    "amount",
    "hour",
    "day_of_week",
    "velocity_24h",
    "device_risk",
    "is_cross_border",
    "log_amount",
    "amount_per_velocity",
    "is_night",
)
