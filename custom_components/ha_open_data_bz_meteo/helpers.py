"""Shared helpers for the OPENdata BZ Meteo integration."""

from __future__ import annotations

from open_data_bz_meteo import Sensor, Station


def localized_station_name(station: Station, language: str) -> str | None:
    """Return the station name in the given language.

    The API may omit any name: falls back to English, then German. Returns None
    if the station has none of them.
    """
    name = {
        "de": station.name_deu,
        "it": station.name_ita,
        "lld": station.name_lld,
    }.get(language)
    return name or station.name_eng or station.name_deu or None


def localized_sensor_name(sensor: Sensor, language: str) -> str:
    """Return the sensor description in the given language.

    Falls back to German (the API has no English descriptions), then to the
    sensor code.
    """
    name = {
        "de": sensor.description_deu,
        "it": sensor.description_ita,
        "lld": sensor.description_lld,
    }.get(language)
    return name or sensor.description_deu or sensor.type


def station_title(station: Station, language: str) -> str:
    """Return "name (code)", or only the code for a station without a name."""
    name = localized_station_name(station, language)
    return f"{name} ({station.station_code})" if name else station.station_code
