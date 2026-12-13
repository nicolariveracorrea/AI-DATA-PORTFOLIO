"""Exportación del star schema para Power BI (CSV + manifiesto).

Power BI Desktop es una aplicación Windows; este repositorio no genera .pbix.
Se entregan los CSV, las medidas DAX, el tema y las instrucciones de armado.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .baseline import persistence, seasonal_naive
from .calendar import day_name_es, holiday_name_for_date, month_name_es
from .config import Settings
from .domain import REGIONS

FORECAST_HOURS = 168


def build_dim_region(df: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for region_key in sorted(df["region"].unique()):
        profile = REGIONS.get(region_key)
        rows.append(
            {
                "region_key": region_key,
                "region_name": profile.label if profile else region_key.title(),
                "climate": profile.climate if profile else "sintético",
                "latitude": profile.latitude if profile else None,
                "longitude": profile.longitude if profile else None,
                "base_demand_kwh": profile.base_demand_kwh if profile else None,
                "country": "Chile (sintético)",
            }
        )
    return pd.DataFrame(rows)


def build_dim_date(
    df: pd.DataFrame,
    extra_timestamps: pd.Series | pd.Index | None = None,
) -> pd.DataFrame:
    actual = pd.to_datetime(df["timestamp"]).dt.normalize()
    dates = pd.Series(actual.drop_duplicates())
    if extra_timestamps is not None and len(extra_timestamps) > 0:
        extra = pd.to_datetime(extra_timestamps).dt.normalize()
        dates = pd.concat([dates, pd.Series(extra)], ignore_index=True)
    dates = dates.drop_duplicates().sort_values().reset_index(drop=True)
    date_frame = pd.DataFrame({"date": dates})
    ts = pd.to_datetime(date_frame["date"])
    date_frame["date_key"] = ts.dt.strftime("%Y%m%d").astype(int)
    date_frame["date"] = ts.dt.strftime("%Y-%m-%d")
    date_frame["year"] = ts.dt.year.astype("int16")
    date_frame["quarter"] = ts.dt.quarter.astype("int8")
    date_frame["month"] = ts.dt.month.astype("int8")
    date_frame["month_name"] = date_frame["month"].map(month_name_es)
    date_frame["year_month"] = ts.dt.strftime("%Y-%m")
    date_frame["day"] = ts.dt.day.astype("int8")
    date_frame["day_of_week"] = (ts.dt.day_of_week + 1).astype("int8")
    date_frame["day_name"] = ts.dt.day_of_week.map(day_name_es)
    date_frame["day_of_year"] = ts.dt.day_of_year.astype("int16")
    date_frame["is_weekend"] = (ts.dt.day_of_week >= 5).astype("int8")
    holiday_names = [holiday_name_for_date(value.date()) for value in ts]
    date_frame["holiday_name"] = [name or "" for name in holiday_names]
    date_frame["is_holiday"] = [int(name is not None) for name in holiday_names]

    # Refuerza feriados observados en el raw (por si el calendario cambia).
    actual_holidays = (
        df.assign(date_key=pd.to_datetime(df["timestamp"]).dt.strftime("%Y%m%d").astype(int))
        .groupby("date_key")["is_holiday"]
        .max()
    )
    date_frame["is_holiday"] = date_frame.apply(
        lambda row: max(
            int(row["is_holiday"]), int(actual_holidays.get(row["date_key"], 0))
        ),
        axis=1,
    ).astype("int8")
    return date_frame


def build_fact_consumption(df: pd.DataFrame) -> pd.DataFrame:
    work = df.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"])
    fact = pd.DataFrame(
        {
            "timestamp": work["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "date_key": work["timestamp"].dt.strftime("%Y%m%d").astype(int),
            "hour": work["timestamp"].dt.hour.astype("int8"),
            "region_key": work["region"].astype(str),
            "meter_key": work["meter"].astype(str),
            "consumption_kwh": work["consumption_kwh"].astype(float).round(3),
            "temperature_c": work["temperature_c"].astype(float).round(2),
            "is_holiday": work["is_holiday"].astype("int8"),
        }
    )
    return fact.sort_values(["timestamp", "region_key", "meter_key"]).reset_index(drop=True)


def _fallback_forecast_rows(
    df: pd.DataFrame,
    region: str,
    *,
    hours: int,
    reason: str,
) -> pd.DataFrame:
    series = (
        df[df["region"] == region]
        .groupby("timestamp", as_index=False)["consumption_kwh"]
        .sum()
        .sort_values("timestamp")
    )
    if series.empty:
        raise ValueError(f"No hay historia para la región {region!r}")
    values = series["consumption_kwh"].to_numpy(dtype=float)
    if len(values) >= 24:
        predicted = seasonal_naive(values, hours, season=24)
    else:
        predicted = persistence(values, hours)
    start = pd.Timestamp(series["timestamp"].max()) + pd.Timedelta(hours=1)
    timestamps = pd.date_range(start=start, periods=hours, freq="h")
    return pd.DataFrame(
        {
            "forecast_created_at": datetime.now(timezone.utc).isoformat(),
            "timestamp": timestamps.strftime("%Y-%m-%d %H:%M:%S"),
            "date_key": timestamps.strftime("%Y%m%d").astype(int),
            "hour": timestamps.hour.astype("int8"),
            "region_key": region,
            "horizon_hour": np.arange(1, hours + 1, dtype=int),
            "forecast_kwh": np.round(predicted, 3),
            "forecast_source": "seasonal_naive_fallback",
            "model_version": "naive-24h",
            "fallback_reason": reason,
        }
    )


def build_forecast_table(
    df: pd.DataFrame,
    registry: Any | None = None,
    *,
    hours: int = FORECAST_HOURS,
) -> pd.DataFrame:
    """Pronóstico por región; si no hay modelo, baseline naive etiquetado."""

    if hours < 24 or hours > 168:
        raise ValueError("hours debe estar entre 24 y 168 para el export BI")
    available = set(getattr(registry, "regions", []) or []) if registry is not None else set()
    frames: list[pd.DataFrame] = []
    for region in sorted(df["region"].unique()):
        if registry is not None and region in available:
            try:
                result = registry.forecast(region, hours)
                points = result.points
                timestamps = pd.to_datetime([point["timestamp"] for point in points])
                frame = pd.DataFrame(
                    {
                        "forecast_created_at": datetime.now(timezone.utc).isoformat(),
                        "timestamp": timestamps.strftime("%Y-%m-%d %H:%M:%S"),
                        "date_key": timestamps.strftime("%Y%m%d").astype(int),
                        "hour": timestamps.hour.astype("int8"),
                        "region_key": region,
                        "horizon_hour": np.arange(1, len(points) + 1, dtype=int),
                        "forecast_kwh": [float(point["consumption_kwh"]) for point in points],
                        "forecast_source": "gru_model",
                        "model_version": result.model_version,
                        "fallback_reason": "",
                    }
                )
                if len(frame) == hours:
                    frames.append(frame)
                    continue
                reason = f"modelo devolvió {len(frame)} horas; fallback naive"
            except Exception as exc:  # el export no debe romperse por TF/artefacto
                reason = f"modelo no disponible: {exc}"
        else:
            reason = "sin modelo entrenado en models/registry.json"
        frames.append(_fallback_forecast_rows(df, region, hours=hours, reason=reason))

    forecast = pd.concat(frames, ignore_index=True)
    forecast = forecast.sort_values(["region_key", "horizon_hour"]).reset_index(drop=True)
    return forecast


def build_star_schema(
    df: pd.DataFrame,
    *,
    extra_timestamps: pd.Series | pd.Index | None = None,
) -> dict[str, pd.DataFrame]:
    fact = build_fact_consumption(df)
    dim_date = build_dim_date(df, extra_timestamps=extra_timestamps)
    dim_region = build_dim_region(df)
    return {
        "fact_consumption": fact,
        "dim_date": dim_date,
        "dim_region": dim_region,
    }


def export_powerbi(
    df: pd.DataFrame,
    settings: Settings,
    *,
    registry: Any | None = None,
    hours: int = FORECAST_HOURS,
) -> dict[str, Any]:
    """Exporta CSV + manifest. No genera un archivo .pbix."""

    settings.ensure_directories()
    output_dir = settings.powerbi_exports_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    forecast = build_forecast_table(df, registry=registry, hours=hours)
    frames = build_star_schema(df, extra_timestamps=forecast["timestamp"])
    frames["forecast"] = forecast

    for name, frame in frames.items():
        frame.to_csv(output_dir / f"{name}.csv", index=False, encoding="utf-8")

    sources = (
        forecast.groupby("forecast_source")["region_key"].nunique().to_dict()
        if len(forecast)
        else {}
    )
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "powerbi_file": None,
        "pbix_note": (
            "No se genera .pbix: Power BI Desktop no está disponible en este entorno. "
            "Importa los CSV y sigue powerbi/README.md."
        ),
        "files": {
            name: {
                "path": f"powerbi/exports/{name}.csv",
                "rows": int(len(frame)),
                "columns": list(frame.columns),
            }
            for name, frame in frames.items()
        },
        "rows": {name: int(len(frame)) for name, frame in frames.items()},
        "forecast": {
            "hours": int(hours),
            "sources": {str(key): int(value) for key, value in sources.items()},
        },
        "relationships": [
            "fact_consumption[date_key] -> dim_date[date_key]",
            "fact_consumption[region_key] -> dim_region[region_key]",
            "forecast[date_key] -> dim_date[date_key]",
            "forecast[region_key] -> dim_region[region_key]",
        ],
    }
    (output_dir / "export_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest
