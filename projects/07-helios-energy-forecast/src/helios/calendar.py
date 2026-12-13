"""Calendario, feriados y features cíclicas.

El calendario de feriados es una simplificación nacional de Chile: no modela
traslados legales, feriados regionales ni elecciones. Se documenta como límite
del dataset sintético.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd

HOLIDAY_NAME_COLUMN = "holiday_name"
HOLIDAY_FLAG_COLUMN = "is_holiday"

_MONTH_NAMES_ES = {
    1: "enero",
    2: "febrero",
    3: "marzo",
    4: "abril",
    5: "mayo",
    6: "junio",
    7: "julio",
    8: "agosto",
    9: "septiembre",
    10: "octubre",
    11: "noviembre",
    12: "diciembre",
}

_DAY_NAMES_ES = {
    0: "lunes",
    1: "martes",
    2: "miércoles",
    3: "jueves",
    4: "viernes",
    5: "sábado",
    6: "domingo",
}


def month_name_es(month: int) -> str:
    return _MONTH_NAMES_ES[int(month)]


def day_name_es(day_of_week: int) -> str:
    """day_of_week: 0 = lunes, 6 = domingo."""

    return _DAY_NAMES_ES[int(day_of_week)]


def easter_sunday(year: int) -> date:
    """Domingo de Pascua (algoritmo gregoriano anónimo)."""

    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@lru_cache(maxsize=32)
def holidays_for_year(year: int) -> dict[date, str]:
    """Feriados nacionales simplificados para un año."""

    easter = easter_sunday(year)
    holidays: dict[date, str] = {
        date(year, 1, 1): "Año Nuevo",
        date(year, 5, 1): "Día del Trabajo",
        date(year, 5, 21): "Día de las Glorias Navales",
        date(year, 6, 20): "Día Nacional de los Pueblos Indígenas",
        date(year, 6, 29): "San Pedro y San Pablo",
        date(year, 7, 16): "Virgen del Carmen",
        date(year, 8, 15): "Asunción de la Virgen",
        date(year, 9, 18): "Independencia Nacional",
        date(year, 9, 19): "Glorias del Ejército",
        date(year, 10, 12): "Encuentro de Dos Mundos",
        date(year, 10, 31): "Día de las Iglesias Evangélicas",
        date(year, 11, 1): "Todos los Santos",
        date(year, 12, 8): "Inmaculada Concepción",
        date(year, 12, 25): "Navidad",
    }
    holidays[easter - timedelta(days=2)] = "Viernes Santo"
    holidays[easter - timedelta(days=1)] = "Sábado Santo"
    return holidays


def holiday_name_for_date(value: date | pd.Timestamp) -> str | None:
    if isinstance(value, pd.Timestamp):
        value = value.date()
    return holidays_for_year(value.year).get(value)


def _holiday_names_for_series(timestamps: pd.Series) -> pd.Series:
    unique_dates = pd.Series(timestamps.dt.date.unique())
    names = unique_dates.map(holiday_name_for_date)
    mapping = dict(zip(unique_dates, names, strict=True))
    return timestamps.dt.date.map(mapping)


def add_calendar_features(
    df: pd.DataFrame,
    timestamp_col: str = "timestamp",
    *,
    recompute_holidays: bool = True,
) -> pd.DataFrame:
    """Agrega features de calendario y cíclicas.

    Recalcula feriados por defecto; `recompute_holidays=False` conserva una
    columna `is_holiday` existente (útil para tests de contratos externos).
    """

    if timestamp_col not in df.columns:
        raise ValueError(f"Falta la columna de timestamp: {timestamp_col!r}")

    result = df.copy()
    ts = pd.to_datetime(result[timestamp_col])
    if ts.dt.tz is not None:
        raise ValueError("HELIOS trabaja con timestamps naive (sin zona horaria)")
    result[timestamp_col] = ts

    result["hour"] = ts.dt.hour.astype("int16")
    result["day_of_week"] = ts.dt.day_of_week.astype("int8")
    result["day_of_month"] = ts.dt.day.astype("int8")
    result["month"] = ts.dt.month.astype("int8")
    result["day_of_year"] = ts.dt.day_of_year.astype("int16")
    result["week_of_year"] = ts.dt.isocalendar().week.astype("int8")
    result["is_weekend"] = (result["day_of_week"] >= 5).astype("int8")

    if recompute_holidays or HOLIDAY_FLAG_COLUMN not in result.columns:
        names = _holiday_names_for_series(ts)
        result[HOLIDAY_NAME_COLUMN] = names
        result[HOLIDAY_FLAG_COLUMN] = names.notna().astype("int8")
    elif HOLIDAY_NAME_COLUMN not in result.columns:
        result[HOLIDAY_NAME_COLUMN] = ""

    hour_angle = 2.0 * np.pi * result["hour"].to_numpy(dtype=float) / 24.0
    dow_angle = 2.0 * np.pi * result["day_of_week"].to_numpy(dtype=float) / 7.0
    doy_angle = 2.0 * np.pi * result["day_of_year"].to_numpy(dtype=float) / 365.25
    result["hour_sin"] = np.sin(hour_angle)
    result["hour_cos"] = np.cos(hour_angle)
    result["dow_sin"] = np.sin(dow_angle)
    result["dow_cos"] = np.cos(dow_angle)
    result["doy_sin"] = np.sin(doy_angle)
    result["doy_cos"] = np.cos(doy_angle)
    return result


def future_calendar(start: pd.Timestamp | str, periods: int) -> pd.DataFrame:
    """Calendario para horas futuras, comenzando en `start`."""

    if periods < 1:
        raise ValueError("periods debe ser >= 1")
    timestamps = pd.date_range(start=pd.Timestamp(start), periods=periods, freq="h")
    frame = pd.DataFrame({"timestamp": timestamps})
    return add_calendar_features(frame)


def temperature_climatology(df: pd.DataFrame) -> dict[str, list[float]]:
    """Temperatura media por mes y hora, suficiente para pronóstico a 7 días."""

    if df.empty:
        raise ValueError("No se puede calcular climatología de un DataFrame vacío")
    ts = pd.to_datetime(df["timestamp"])
    frame = pd.DataFrame(
        {
            "month": ts.dt.month,
            "hour": ts.dt.hour,
            "temperature_c": pd.to_numeric(df["temperature_c"], errors="coerce"),
        }
    ).dropna(subset=["temperature_c"])
    if frame.empty:
        raise ValueError("No hay temperaturas válidas para la climatología")

    table = frame.groupby(["month", "hour"])["temperature_c"].mean()
    overall = float(frame["temperature_c"].mean())
    climatology: dict[str, list[float]] = {}
    for month in range(1, 13):
        values: list[float] = []
        for hour in range(24):
            value = table.get((month, hour), np.nan)
            values.append(float(value) if pd.notna(value) else overall)
        climatology[str(month)] = values
    return climatology


def temperature_for_timestamp(
    climatology: dict[str, list[float]],
    timestamp: pd.Timestamp | str,
) -> float:
    ts = pd.Timestamp(timestamp)
    month_values = climatology.get(str(ts.month)) or climatology.get(ts.month)  # type: ignore[arg-type]
    if not month_values:
        return 15.0
    return float(month_values[int(ts.hour) % 24])
