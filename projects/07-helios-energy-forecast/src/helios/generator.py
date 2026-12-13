"""Generador sintético, reproducible y documentado de consumo eléctrico."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .calendar import add_calendar_features, holidays_for_year
from .config import Settings
from .domain import METERS, REGIONS, MeterProfile, RegionProfile, get_meter, get_region

RAW_COLUMNS = ["timestamp", "region", "meter", "consumption_kwh", "temperature_c", "is_holiday"]


def _parse_timestamp(value: str | pd.Timestamp, *, end_of_day: bool = False) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is not None:
        raise ValueError("El generador espera timestamps naive")
    if end_of_day and ts == ts.normalize():
        ts = ts + pd.Timedelta(hours=23)
    return ts


def _temperature(
    timestamps: pd.DatetimeIndex,
    profile: RegionProfile,
    rng: np.random.Generator,
) -> np.ndarray:
    day_of_year = timestamps.day_of_year.to_numpy(dtype=float)
    hour = timestamps.hour.to_numpy(dtype=float)
    seasonal = profile.temperature_amplitude_c * np.cos(
        2.0 * np.pi * (day_of_year - 15.0) / 365.25
    )
    diurnal_amplitude = 2.0 + 0.25 * profile.temperature_amplitude_c
    diurnal = diurnal_amplitude * np.sin(2.0 * np.pi * (hour - 9.0) / 24.0)

    eps = rng.normal(0.0, 0.65, size=len(timestamps))
    noise = np.zeros_like(eps)
    previous = 0.0
    for index, value in enumerate(eps):
        previous = 0.92 * previous + value
        noise[index] = previous
    return profile.temperature_mean_c + seasonal + diurnal + noise


def _holiday_flags(timestamps: pd.DatetimeIndex) -> np.ndarray:
    holidays: dict[int, dict] = {}
    flags = np.zeros(len(timestamps), dtype=np.int8)
    for index, ts in enumerate(timestamps):
        year = ts.year
        if year not in holidays:
            holidays[year] = holidays_for_year(year)
        flags[index] = int(ts.date() in holidays[year])
    return flags


def _meter_consumption(
    timestamps: pd.DatetimeIndex,
    temperature: np.ndarray,
    holiday_flags: np.ndarray,
    region: RegionProfile,
    meter: MeterProfile,
    rng: np.random.Generator,
) -> np.ndarray:
    hour = timestamps.hour.to_numpy(dtype=float)
    day_of_week = timestamps.day_of_week.to_numpy(dtype=float)
    day_of_year = timestamps.day_of_year.to_numpy(dtype=float)
    is_weekend = day_of_week >= 5

    annual = 1.0 + region.annual_amplitude * np.cos(
        2.0 * np.pi * (day_of_year - region.annual_peak_doy) / 365.25
    )
    daily = (
        meter.daily_base
        + meter.peak1_amp
        * np.exp(-0.5 * ((hour - meter.peak1_hour) / meter.peak1_width) ** 2)
        + meter.peak2_amp
        * np.exp(-0.5 * ((hour - meter.peak2_hour) / meter.peak2_width) ** 2)
    )
    weekly = np.where(is_weekend, meter.weekend_factor, 1.0)
    holiday = np.where(holiday_flags.astype(bool), meter.holiday_factor, 1.0)

    heating = np.clip((13.0 - temperature) / 10.0, 0.0, 1.0)
    cooling = np.clip((temperature - 24.0) / 10.0, 0.0, 1.5)
    temperature_factor = (
        1.0 + meter.heating_sensitivity * heating + meter.cooling_sensitivity * cooling
    )

    ar_noise = np.zeros(len(timestamps), dtype=float)
    previous = 0.0
    innovations = rng.normal(0.0, meter.noise_sigma * 1.6, size=len(timestamps))
    for index, value in enumerate(innovations):
        previous = 0.55 * previous + value
        ar_noise[index] = previous
    noise = np.clip(1.0 + ar_noise, 0.80, 1.20)

    base = region.base_demand_kwh * meter.share
    consumption = base * annual * daily * weekly * holiday * temperature_factor * noise
    return np.maximum(consumption, 0.05)


def generate_dataset(
    settings: Settings | None = None,
    *,
    regions: list[str] | tuple[str, ...] | None = None,
    meters: list[str] | tuple[str, ...] | None = None,
    start: str | pd.Timestamp | None = None,
    end: str | pd.Timestamp | None = None,
    seed: int | None = None,
) -> pd.DataFrame:
    """Genera consumo horario para todas las combinaciones región × medidor."""

    settings = settings or Settings()
    region_keys = tuple(regions or settings.regions)
    meter_keys = tuple(meters or settings.meters)
    start_ts = _parse_timestamp(start or settings.start)
    end_ts = _parse_timestamp(end or settings.end, end_of_day=True)
    effective_seed = settings.seed if seed is None else int(seed)

    if end_ts <= start_ts:
        raise ValueError("end debe ser posterior a start")
    if effective_seed < 0:
        raise ValueError("seed debe ser >= 0")
    if not region_keys or not meter_keys:
        raise ValueError("Debes indicar al menos una región y un medidor")

    for key in region_keys:
        get_region(key)
    for key in meter_keys:
        get_meter(key)

    timestamps = pd.date_range(start=start_ts, end=end_ts, freq="h")
    if len(timestamps) < 2:
        raise ValueError("El rango debe cubrir al menos dos horas")

    frames: list[pd.DataFrame] = []
    for region_index, region_key in enumerate(region_keys):
        region = REGIONS[region_key]
        region_rng = np.random.default_rng(effective_seed + 1000 * region_index)
        temperature = _temperature(timestamps, region, region_rng)
        holiday_flags = _holiday_flags(timestamps)

        for meter_index, meter_key in enumerate(meter_keys):
            meter = METERS[meter_key]
            series_rng = np.random.default_rng(
                effective_seed + 1000 * region_index + 17 * meter_index + 1
            )
            consumption = _meter_consumption(
                timestamps, temperature, holiday_flags, region, meter, series_rng
            )
            frames.append(
                pd.DataFrame(
                    {
                        "timestamp": timestamps,
                        "region": region_key,
                        "meter": meter_key,
                        "consumption_kwh": np.round(consumption, 3),
                        "temperature_c": np.round(temperature, 2),
                        "is_holiday": holiday_flags,
                    }
                )
            )

    result = pd.concat(frames, ignore_index=True)
    result = result[RAW_COLUMNS]
    result = result.sort_values(["timestamp", "region", "meter"]).reset_index(drop=True)
    if result.duplicated(["timestamp", "region", "meter"]).any():
        raise RuntimeError("El generador produjo duplicados región/medidor/timestamp")
    if (result["consumption_kwh"] <= 0).any():
        raise RuntimeError("El generador produjo consumos no positivos")
    return result


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_dataset(
    df: pd.DataFrame,
    settings: Settings,
    *,
    seed: int | None = None,
    csv_path: Path | None = None,
    metadata_path: Path | None = None,
) -> dict[str, object]:
    """Escribe CSV + metadata de reproducibilidad y devuelve el manifiesto."""

    csv_path = Path(csv_path or settings.raw_csv)
    metadata_path = Path(metadata_path or settings.generator_metadata_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.parent.mkdir(parents=True, exist_ok=True)

    df.to_csv(csv_path, index=False)
    series = (
        df[["region", "meter"]]
        .drop_duplicates()
        .sort_values(["region", "meter"])
        .apply(lambda row: f"{row['region']}__{row['meter']}", axis=1)
        .tolist()
    )
    metadata: dict[str, object] = {
        "synthetic": True,
        "seed": settings.seed if seed is None else int(seed),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rows": int(len(df)),
        "series": series,
        "regions": sorted(df["region"].unique().tolist()),
        "meters": sorted(df["meter"].unique().tolist()),
        "start": pd.Timestamp(df["timestamp"].min()).isoformat(),
        "end": pd.Timestamp(df["timestamp"].max()).isoformat(),
        "csv_sha256": _sha256(csv_path),
        "columns": {
            "timestamp": "hora local naive",
            "region": "región sintética",
            "meter": "tipo de medidor agregado",
            "consumption_kwh": "consumo horario en kWh",
            "temperature_c": "temperatura sintética en °C",
            "is_holiday": "1 si es feriado nacional simplificado",
        },
        "notes": [
            "Datos 100% sintéticos; no corresponden a ningún operador real.",
            "Feriados nacionales simplificados, sin traslados legales.",
            "La temperatura se genera con estacionalidad anual, ciclo diario y AR(1).",
        ],
    }
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return metadata


def load_dataset(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"No existe {path}. Genera los datos con `make data` o "
            "`python scripts/generate_data.py`."
        )
    df = pd.read_csv(path, parse_dates=["timestamp"])
    missing = set(RAW_COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"Faltan columnas en {path}: {sorted(missing)}")
    if df.duplicated(["timestamp", "region", "meter"]).any():
        raise ValueError("El CSV contiene duplicados región/medidor/timestamp")
    return df.sort_values(["timestamp", "region", "meter"]).reset_index(drop=True)


def dataset_summary(df: pd.DataFrame) -> dict[str, object]:
    return {
        "rows": int(len(df)),
        "series": int(df[["region", "meter"]].drop_duplicates().shape[0]),
        "regions": sorted(df["region"].unique().tolist()),
        "meters": sorted(df["meter"].unique().tolist()),
        "start": pd.Timestamp(df["timestamp"].min()).isoformat(),
        "end": pd.Timestamp(df["timestamp"].max()).isoformat(),
        "mean_consumption_kwh": float(df["consumption_kwh"].mean()),
        "mean_temperature_c": float(df["temperature_c"].mean()),
        "holiday_hours": int(
            df.groupby("timestamp", as_index=False)["is_holiday"].max()["is_holiday"].sum()
        ),
    }


def add_calendar_for_generator(df: pd.DataFrame) -> pd.DataFrame:
    """Utilidad de inspección; no altera el CSV crudo."""

    return add_calendar_features(df)
