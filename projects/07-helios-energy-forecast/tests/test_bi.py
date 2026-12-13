from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from helios.bi import (
    build_dim_date,
    build_forecast_table,
    build_star_schema,
    export_powerbi,
)


def test_star_schema_keys_and_integrity(sample_df: pd.DataFrame) -> None:
    frames = build_star_schema(sample_df)
    fact = frames["fact_consumption"]
    dim_date = frames["dim_date"]
    dim_region = frames["dim_region"]
    assert len(fact) == len(sample_df)
    assert dim_date["date_key"].is_unique
    assert dim_region["region_key"].is_unique
    assert set(fact["date_key"]).issubset(set(dim_date["date_key"]))
    assert set(fact["region_key"]).issubset(set(dim_region["region_key"]))
    assert set(fact["meter_key"]) == {"residencial", "comercial"}
    assert (dim_date["date"] == pd.to_datetime(dim_date["date"]).dt.strftime("%Y-%m-%d")).all()


def test_forecast_fallback_is_labeled(sample_df: pd.DataFrame) -> None:
    forecast = build_forecast_table(sample_df, registry=None, hours=48)
    assert len(forecast) == 2 * 48
    assert set(forecast["forecast_source"]) == {"seasonal_naive_fallback"}
    assert (forecast["fallback_reason"] != "").all()
    assert forecast["forecast_kwh"].ge(0).all()
    last_actual = sample_df["timestamp"].max()
    first_forecast = pd.to_datetime(forecast["timestamp"]).min()
    assert first_forecast == last_actual + pd.Timedelta(hours=1)


def test_export_powerbi_files_and_manifest(settings, sample_df: pd.DataFrame) -> None:
    settings.ensure_directories()
    manifest = export_powerbi(sample_df, settings, registry=None, hours=48)
    output_dir = settings.powerbi_exports_dir
    for name in ("fact_consumption", "dim_date", "dim_region", "forecast"):
        assert (output_dir / f"{name}.csv").exists()
    assert manifest["rows"]["fact_consumption"] == len(sample_df)
    assert manifest["rows"]["forecast"] == 2 * 48
    assert manifest["powerbi_file"] is None
    assert "No se genera .pbix" in manifest["pbix_note"]
    stored = json.loads((output_dir / "export_manifest.json").read_text(encoding="utf-8"))
    assert stored["forecast"]["sources"] == {"seasonal_naive_fallback": 2}

    # dim_date se extiende con las fechas futuras del forecast para el eje temporal.
    dim_date = pd.read_csv(output_dir / "dim_date.csv")
    forecast = pd.read_csv(output_dir / "forecast.csv")
    assert set(forecast["date_key"]).issubset(set(dim_date["date_key"]))
    assert len(dim_date) > sample_df["timestamp"].dt.normalize().nunique()


def test_theme_and_measures_are_present() -> None:
    root = Path(__file__).resolve().parents[1] / "powerbi"
    theme = json.loads((root / "theme.json").read_text(encoding="utf-8"))
    assert theme["name"] == "HELIOS Energy"
    assert len(theme["dataColors"]) >= 4
    measures = (root / "measures.dax").read_text(encoding="utf-8")
    assert "fact_consumption[consumption_kwh]" in measures
    assert "forecast[forecast_kwh]" in measures
    assert "Consumo Total kWh" in measures


def test_dim_date_holiday_flag() -> None:
    frame = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(["2024-12-25 12:00", "2024-12-26 12:00"]),
            "is_holiday": [1, 0],
        }
    )
    dim_date = build_dim_date(frame)
    christmas = dim_date[dim_date["date"] == "2024-12-25"].iloc[0]
    assert christmas["is_holiday"] == 1
    assert christmas["holiday_name"] == "Navidad"
    assert dim_date[dim_date["date"] == "2024-12-26"].iloc[0]["is_holiday"] == 0
