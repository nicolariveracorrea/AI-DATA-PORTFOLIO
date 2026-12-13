"""Perfiles sintéticos de regiones y medidores.

Las magnitudes no representan el sistema eléctrico real: son un ejercicio
didáctico con perfiles inspirados en el clima de Chile.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class RegionProfile:
    key: str
    label: str
    climate: str
    latitude: float
    longitude: float
    temperature_mean_c: float
    temperature_amplitude_c: float
    annual_peak_doy: int
    annual_amplitude: float
    base_demand_kwh: float

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class MeterProfile:
    key: str
    label: str
    share: float
    daily_base: float
    peak1_amp: float
    peak1_hour: float
    peak1_width: float
    peak2_amp: float
    peak2_hour: float
    peak2_width: float
    weekend_factor: float
    holiday_factor: float
    heating_sensitivity: float
    cooling_sensitivity: float
    noise_sigma: float

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


REGIONS: dict[str, RegionProfile] = {
    "norte": RegionProfile(
        key="norte",
        label="Norte",
        climate="desértico costero",
        latitude=-23.65,
        longitude=-70.40,
        temperature_mean_c=19.0,
        temperature_amplitude_c=5.0,
        annual_peak_doy=20,
        annual_amplitude=0.10,
        base_demand_kwh=1600.0,
    ),
    "centro": RegionProfile(
        key="centro",
        label="Centro",
        climate="mediterráneo",
        latitude=-33.45,
        longitude=-70.67,
        temperature_mean_c=14.0,
        temperature_amplitude_c=7.5,
        annual_peak_doy=195,
        annual_amplitude=0.14,
        base_demand_kwh=2600.0,
    ),
    "sur": RegionProfile(
        key="sur",
        label="Sur",
        climate="templado lluvioso",
        latitude=-36.83,
        longitude=-73.05,
        temperature_mean_c=12.0,
        temperature_amplitude_c=5.5,
        annual_peak_doy=195,
        annual_amplitude=0.12,
        base_demand_kwh=1300.0,
    ),
    "austral": RegionProfile(
        key="austral",
        label="Austral",
        climate="subpolar oceánico",
        latitude=-53.16,
        longitude=-70.91,
        temperature_mean_c=6.5,
        temperature_amplitude_c=4.5,
        annual_peak_doy=200,
        annual_amplitude=0.10,
        base_demand_kwh=650.0,
    ),
}

METERS: dict[str, MeterProfile] = {
    "residencial": MeterProfile(
        key="residencial",
        label="Residencial",
        share=0.58,
        daily_base=0.55,
        peak1_amp=0.25,
        peak1_hour=7.5,
        peak1_width=1.8,
        peak2_amp=0.50,
        peak2_hour=20.5,
        peak2_width=2.4,
        weekend_factor=1.07,
        holiday_factor=1.02,
        heating_sensitivity=0.16,
        cooling_sensitivity=0.20,
        noise_sigma=0.035,
    ),
    "comercial": MeterProfile(
        key="comercial",
        label="Comercial",
        share=0.42,
        daily_base=0.25,
        peak1_amp=0.95,
        peak1_hour=13.0,
        peak1_width=3.4,
        peak2_amp=0.10,
        peak2_hour=18.0,
        peak2_width=2.0,
        weekend_factor=0.62,
        holiday_factor=0.35,
        heating_sensitivity=0.10,
        cooling_sensitivity=0.30,
        noise_sigma=0.045,
    ),
}


def get_region(key: str) -> RegionProfile:
    try:
        return REGIONS[key]
    except KeyError as exc:
        raise ValueError(f"Región desconocida: {key!r}. Válidas: {sorted(REGIONS)}") from exc


def get_meter(key: str) -> MeterProfile:
    try:
        return METERS[key]
    except KeyError as exc:
        raise ValueError(f"Medidor desconocido: {key!r}. Válidos: {sorted(METERS)}") from exc
