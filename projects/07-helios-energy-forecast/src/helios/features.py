"""Ingeniería de features para el modelo y para inferencia recursiva."""

from __future__ import annotations

import pandas as pd

from .calendar import add_calendar_features

TARGET_COLUMN = "consumption_kwh"
GROUP_COLUMNS = ("region", "meter")

CALENDAR_FEATURES = [
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "doy_sin",
    "doy_cos",
    "is_weekend",
    "is_holiday",
]
LAG_FEATURES = ["lag_24h", "lag_48h", "lag_168h"]
ROLLING_FEATURES = ["rolling_mean_24h", "rolling_mean_168h"]
MODEL_FEATURES = [
    "temperature_c",
    *CALENDAR_FEATURES,
    *LAG_FEATURES,
    *ROLLING_FEATURES,
]

DEFAULT_LAGS = (24, 48, 168)
DEFAULT_ROLLING_WINDOWS = (24, 168)


def prepare_region_series(df: pd.DataFrame, region: str) -> pd.DataFrame:
    """Agrega medidores a nivel región, manteniendo la serie horaria."""

    subset = df[df["region"] == region]
    if subset.empty:
        raise ValueError(f"No hay datos para la región {region!r}")
    aggregated = (
        subset.groupby("timestamp", as_index=False)
        .agg(
            consumption_kwh=("consumption_kwh", "sum"),
            temperature_c=("temperature_c", "mean"),
            is_holiday=("is_holiday", "max"),
        )
        .sort_values("timestamp")
        .reset_index(drop=True)
    )
    aggregated["region"] = region
    aggregated["meter"] = "total"
    return aggregated[
        ["timestamp", "region", "meter", "consumption_kwh", "temperature_c", "is_holiday"]
    ]


def add_lag_features(
    df: pd.DataFrame,
    *,
    lags: tuple[int, ...] = DEFAULT_LAGS,
    rolling_windows: tuple[int, ...] = DEFAULT_ROLLING_WINDOWS,
    group_columns: tuple[str, ...] = GROUP_COLUMNS,
    target_column: str = TARGET_COLUMN,
    timestamp_column: str = "timestamp",
) -> pd.DataFrame:
    """Agrega lags y medias móviles estrictamente pasadas.

    La media móvil usa `shift(1)`, por lo que la observación de la fila actual
    nunca entra en sus propias features (evita fuga de información).
    """

    required = {timestamp_column, target_column, *group_columns}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Faltan columnas para lags: {sorted(missing)}")
    if not lags:
        raise ValueError("Debes indicar al menos un lag")
    if any(lag < 1 for lag in lags):
        raise ValueError("Los lags deben ser >= 1")
    if any(window < 1 for window in rolling_windows):
        raise ValueError("Las ventanas rolling deben ser >= 1")

    result = df.copy()
    result = result.sort_values([*group_columns, timestamp_column]).reset_index(drop=True)
    if result.duplicated([*group_columns, timestamp_column]).any():
        raise ValueError("Hay timestamps duplicados por grupo; no se pueden calcular lags")

    grouped = result.groupby(list(group_columns), sort=False)[target_column]
    for lag in lags:
        result[f"lag_{lag}h"] = grouped.shift(lag).astype(float)
    shifted = grouped.shift(1)
    for window in rolling_windows:
        result[f"rolling_mean_{window}h"] = shifted.groupby(
            [result[column] for column in group_columns], sort=False
        ).transform(lambda series: series.rolling(window, min_periods=window).mean())
    return result


def build_feature_frame(
    df: pd.DataFrame,
    *,
    lags: tuple[int, ...] = DEFAULT_LAGS,
    rolling_windows: tuple[int, ...] = DEFAULT_ROLLING_WINDOWS,
    dropna: bool = True,
) -> pd.DataFrame:
    """Construye features de calendario + lags y, opcionalmente, elimina NaN."""

    featured = add_calendar_features(df)
    featured = add_lag_features(
        featured, lags=lags, rolling_windows=rolling_windows
    )
    missing = set(MODEL_FEATURES + [TARGET_COLUMN]) - set(featured.columns)
    if missing:
        raise ValueError(f"Features incompletas: {sorted(missing)}")
    if dropna:
        featured = featured.dropna(subset=MODEL_FEATURES + [TARGET_COLUMN]).reset_index(drop=True)
    return featured


def feature_matrix(df: pd.DataFrame) -> "pd.DataFrame":
    """Devuelve solo las columnas de entrada del modelo, en orden estable."""

    missing = set(MODEL_FEATURES) - set(df.columns)
    if missing:
        raise ValueError(f"Faltan features del modelo: {sorted(missing)}")
    return df[MODEL_FEATURES].astype(float)
