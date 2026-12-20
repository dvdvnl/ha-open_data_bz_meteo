import asyncio
import json
import logging
import tempfile
from datetime import timedelta
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pytest
from homeassistant import config_entries as ce
from homeassistant import loader
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigSubentry
from homeassistant.const import UnitOfPressure, UnitOfSpeed
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import category_registry as cr
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.entity_platform import EntityPlatform
from open_data_bz_meteo import Client

import custom_components.ha_open_data_bz_meteo as integration
from custom_components.ha_open_data_bz_meteo import config_flow
from custom_components.ha_open_data_bz_meteo import sensor as sensor_platform
from custom_components.ha_open_data_bz_meteo.config_flow import (
    LANGUAGE_OPTIONS,
    OpenDataBZMeteoConfigFlow,
    OpenDataBZMeteoOptionsFlow,
)
from custom_components.ha_open_data_bz_meteo.sensor import OpenDataBZMeteoSensor


def test_language_options_ui():
    assert LANGUAGE_OPTIONS == {"de": "Deutsch", "it": "Italiano", "lld": "Ladin"}


def test_wind_direction_state_class_and_cardinal():
    station_code = "83200ms"
    station = SimpleNamespace(
        station_code=station_code,
        name_deu="Station DE",
        name_ita="Station IT",
        name_lld="Station LLD",
    )
    sensor_data = SimpleNamespace(
        type="WR",
        unit="m/s",
        value="315",
        description_deu="Windrichtung",
        description_ita="Direzione del vento",
        description_lld="Direzion dl vent",
    )
    coordinator = SimpleNamespace(
        data={
            station_code: {
                "station": station,
                "sensors": [sensor_data],
            }
        },
        last_update_success=True,
    )
    config_entry = SimpleNamespace(data={"api_language": "de"})

    sensor = OpenDataBZMeteoSensor(coordinator, config_entry, station_code, sensor_data)

    assert sensor._attr_state_class == SensorStateClass.MEASUREMENT_ANGLE
    assert sensor._attr_native_unit_of_measurement == UnitOfSpeed.METERS_PER_SECOND
    assert sensor.extra_state_attributes["cardinal_direction"] == "NW"


def test_language_ldd_fallback_station_name():
    station_code = "83200ms"
    station = SimpleNamespace(
        station_code=station_code,
        name_deu="Station DE",
        name_ita="Station IT",
        name_lld="Station LLD",
    )
    sensor_data = SimpleNamespace(
        type="LT",
        unit="°C",
        value="20",
        description_deu="Temperatur",
        description_ita="Temperatura",
        description_lld="Temperatura",
    )
    coordinator = SimpleNamespace(
        data={
            station_code: {
                "station": station,
                "sensors": [sensor_data],
            }
        },
        last_update_success=True,
    )
    config_entry = SimpleNamespace(data={"api_language": "lld"})

    sensor = OpenDataBZMeteoSensor(coordinator, config_entry, station_code, sensor_data)

    assert sensor.name == "Temperatura"
    assert sensor.device_info["name"] == "Station LLD"


def test_device_and_state_class_mapping():
    assert (
        OpenDataBZMeteoSensor._get_state_class("WR")
        == SensorStateClass.MEASUREMENT_ANGLE
    )
    assert OpenDataBZMeteoSensor._get_state_class("LT") == SensorStateClass.MEASUREMENT

    assert (
        OpenDataBZMeteoSensor._get_device_class("LT") == SensorDeviceClass.TEMPERATURE
    )
    assert OpenDataBZMeteoSensor._get_device_class("LF") == SensorDeviceClass.HUMIDITY
    assert (
        OpenDataBZMeteoSensor._get_device_class("LD.RED")
        == SensorDeviceClass.ATMOSPHERIC_PRESSURE
    )
    assert OpenDataBZMeteoSensor._get_device_class("WG") == SensorDeviceClass.WIND_SPEED
    assert (
        OpenDataBZMeteoSensor._get_device_class("WG.BOE")
        == SensorDeviceClass.WIND_SPEED
    )
    assert OpenDataBZMeteoSensor._get_device_class("GS") == SensorDeviceClass.IRRADIANCE
    assert (
        OpenDataBZMeteoSensor._get_device_class("WR")
        == SensorDeviceClass.WIND_DIRECTION
    )
    assert (
        OpenDataBZMeteoSensor._get_device_class("N") == SensorDeviceClass.PRECIPITATION
    )
    assert (
        OpenDataBZMeteoSensor._get_device_class("Q")
        == SensorDeviceClass.VOLUME_FLOW_RATE
    )
    assert OpenDataBZMeteoSensor._get_device_class("HS") == SensorDeviceClass.DISTANCE
    assert OpenDataBZMeteoSensor._get_device_class("W") == SensorDeviceClass.DISTANCE
    assert OpenDataBZMeteoSensor._get_device_class("SD") == SensorDeviceClass.DURATION


def test_deg_to_cardinal_boundaries():
    assert OpenDataBZMeteoSensor._deg_to_cardinal(0.0) == "N"
    assert OpenDataBZMeteoSensor._deg_to_cardinal(11.25) == "NNE"
    assert OpenDataBZMeteoSensor._deg_to_cardinal(90.0) == "E"
    assert OpenDataBZMeteoSensor._deg_to_cardinal(180.0) == "S"
    assert OpenDataBZMeteoSensor._deg_to_cardinal(315.0) == "NW"


def test_native_value_and_availability_cases():
    station_code = "83200ms"
    station = SimpleNamespace(
        station_code=station_code,
        name_deu="Station DE",
        name_ita="Station IT",
        name_lld="Station LLD",
    )

    # Raw numeric value as string converts to float
    sensor_data_valid = SimpleNamespace(
        type="LT",
        unit="°C",
        value="21.5",
        description_deu="Temperatur",
        description_ita="Temperatura",
        description_lld="Temperatura",
    )

    coordinator_valid = SimpleNamespace(
        data={
            station_code: {
                "station": station,
                "sensors": [sensor_data_valid],
            }
        },
        last_update_success=True,
    )
    config_entry = SimpleNamespace(data={"api_language": "de"})

    sensor_valid = OpenDataBZMeteoSensor(
        coordinator_valid, config_entry, station_code, sensor_data_valid
    )
    assert sensor_valid.native_value == 21.5
    assert sensor_valid.available is True

    # Non-numeric value => unavailable
    sensor_data_invalid = SimpleNamespace(
        **{**sensor_data_valid.__dict__, "value": "n/a"}
    )
    coordinator_invalid = SimpleNamespace(
        data={
            station_code: {
                "station": station,
                "sensors": [sensor_data_invalid],
            }
        },
        last_update_success=True,
    )
    sensor_invalid = OpenDataBZMeteoSensor(
        coordinator_invalid, config_entry, station_code, sensor_data_invalid
    )
    assert sensor_invalid.native_value is None
    assert sensor_invalid.available is False

    # Coordinator update failure => unavailable
    coordinator_down = SimpleNamespace(
        data={},
        last_update_success=False,
    )
    sensor_down = OpenDataBZMeteoSensor(
        coordinator_down, config_entry, station_code, sensor_data_valid
    )
    assert sensor_down.available is False

    # Sensor with null value => unavailable
    sensor_data_none = SimpleNamespace(**{**sensor_data_valid.__dict__, "value": None})
    coordinator_none = SimpleNamespace(
        data={
            station_code: {
                "station": station,
                "sensors": [sensor_data_none],
            }
        },
        last_update_success=True,
    )
    sensor_none = OpenDataBZMeteoSensor(
        coordinator_none, config_entry, station_code, sensor_data_none
    )
    assert sensor_none.available is False


def test_extra_state_attributes_for_non_wind_and_invalid_wind():
    station_code = "83200ms"
    station = SimpleNamespace(
        station_code=station_code,
        name_deu="Station DE",
        name_ita="Station IT",
        name_lld="Station LLD",
    )

    # Non wind sensor should have empty extra attributes
    sensor_data_non_wind = SimpleNamespace(
        type="LT",
        unit="°C",
        value="10",
        description_deu="Temperatur",
        description_ita="Temperatura",
        description_lld="Temperatura",
    )
    coordinator = SimpleNamespace(
        data={station_code: {"station": station, "sensors": [sensor_data_non_wind]}},
        last_update_success=True,
    )
    config_entry = SimpleNamespace(data={"api_language": "de"})
    sensor = OpenDataBZMeteoSensor(
        coordinator, config_entry, station_code, sensor_data_non_wind
    )
    assert sensor.extra_state_attributes == {}

    # Wind sensor invalid direction no cardinal key
    sensor_data_wind_invalid = SimpleNamespace(
        type="WR",
        unit="m/s",
        value="oops",
        description_deu="Windrichtung",
        description_ita="Direzione del vento",
        description_lld="Direzion dl vent",
    )
    coordinator_wind_invalid = SimpleNamespace(
        data={
            station_code: {"station": station, "sensors": [sensor_data_wind_invalid]}
        },
        last_update_success=True,
    )
    sensor_wind_invalid = OpenDataBZMeteoSensor(
        coordinator_wind_invalid, config_entry, station_code, sensor_data_wind_invalid
    )
    assert sensor_wind_invalid.extra_state_attributes == {}


def test_get_sensor_data_and_unique_object_ids():
    station_code = "83200ms"
    station = SimpleNamespace(
        station_code=station_code,
        name_deu="Station DE",
        name_ita="Station IT",
        name_lld="Station LLD",
    )
    sensor_data = SimpleNamespace(
        type="LT",
        unit="°C",
        value="25",
        description_deu="Temperatur",
        description_ita="Temperatura",
        description_lld="Temperatura",
    )
    coordinator = SimpleNamespace(
        data={station_code: {"station": station, "sensors": [sensor_data]}},
        last_update_success=True,
    )
    config_entry = SimpleNamespace(data={"api_language": "de"})

    sensor = OpenDataBZMeteoSensor(coordinator, config_entry, station_code, sensor_data)
    assert sensor.unique_id == f"{station_code}_LT"
    assert sensor.suggested_object_id == f"{station_code}_LT"
    assert sensor._get_sensor_data() == sensor_data

    # missing station returns None
    missing_sensor = OpenDataBZMeteoSensor(
        coordinator, config_entry, "unknown", sensor_data
    )
    assert missing_sensor._get_sensor_data() is None
    assert missing_sensor.suggested_object_id == "unknown_LT"


def test_device_info_name_language_fallback():
    station_code = "83200ms"
    station = SimpleNamespace(
        station_code=station_code,
        name_deu="Station DE",
        name_ita="Station IT",
        name_lld="Station LLD",
    )
    sensor_data = SimpleNamespace(
        type="LT",
        unit="°C",
        value="20",
        description_deu="Temperatur",
        description_ita="Temperatura",
        description_lld="Temperatura",
    )
    coordinator = SimpleNamespace(
        data={station_code: {"station": station, "sensors": [sensor_data]}},
        last_update_success=True,
    )

    config_entry_de = SimpleNamespace(data={"api_language": "de"})
    sensor_de = OpenDataBZMeteoSensor(
        coordinator, config_entry_de, station_code, sensor_data
    )
    assert sensor_de.device_info["name"] == "Station DE"

    config_entry_it = SimpleNamespace(data={"api_language": "it"})
    sensor_it = OpenDataBZMeteoSensor(
        coordinator, config_entry_it, station_code, sensor_data
    )
    assert sensor_it.device_info["name"] == "Station IT"

    config_entry_lld = SimpleNamespace(data={"api_language": "lld"})
    sensor_lld = OpenDataBZMeteoSensor(
        coordinator, config_entry_lld, station_code, sensor_data
    )
    assert sensor_lld.device_info["name"] == "Station LLD"

    # missing station yields None
    coordinator_empty = SimpleNamespace(data={}, last_update_success=True)
    sensor_none = OpenDataBZMeteoSensor(
        coordinator_empty, config_entry_de, station_code, sensor_data
    )
    assert sensor_none.device_info is None


def test_sensor_uses_options_language_over_data():
    station_code = "83200ms"
    station = SimpleNamespace(
        station_code=station_code,
        name_deu="Station DE",
        name_ita="Station IT",
        name_lld="Station LLD",
    )
    sensor_data = SimpleNamespace(
        type="LT",
        unit="°C",
        value="20",
        description_deu="Temperatur",
        description_ita="Temperatura",
        description_lld="Temperatura",
    )
    coordinator = SimpleNamespace(
        data={
            station_code: {
                "station": station,
                "sensors": [sensor_data],
            }
        },
        last_update_success=True,
    )
    config_entry = SimpleNamespace(
        data={"api_language": "de"}, options={"api_language": "it"}
    )

    sensor = OpenDataBZMeteoSensor(coordinator, config_entry, station_code, sensor_data)

    assert sensor.name == "Temperatura"
    assert sensor.device_info["name"] == "Station IT"


def test_sensor_name_and_native_value_edge_cases():
    station_code = "83200ms"
    sensor_data = SimpleNamespace(
        type="LT",
        unit="hPa",
        value="10",
        description_deu="Temperatur",
        description_ita="Temperatura",
        description_lld="Temperatura",
    )

    # hPa unit mapping should be converted.
    coordinator = SimpleNamespace(
        data={
            station_code: {
                "station": SimpleNamespace(
                    name_deu="Station DE",
                    name_ita="Station IT",
                    name_lld="Station LLD",
                    station_code=station_code,
                ),
                "sensors": [sensor_data],
            }
        },
        last_update_success=True,
    )
    config_entry = SimpleNamespace(data={"api_language": "de"})

    sensor = OpenDataBZMeteoSensor(coordinator, config_entry, station_code, sensor_data)
    assert sensor._attr_native_unit_of_measurement == UnitOfPressure.HPA

    # name returns the sensor type when station_data unavailable
    coordinator_empty = SimpleNamespace(data={}, last_update_success=True)
    sensor2 = OpenDataBZMeteoSensor(
        coordinator_empty, config_entry, station_code, sensor_data
    )
    assert sensor2.name == "LT"

    # missing sensor_data yields sensor type label
    coordinator2 = SimpleNamespace(
        data={
            station_code: {
                "station": SimpleNamespace(
                    name_deu="Station DE",
                    name_ita="Station IT",
                    name_lld="Station LLD",
                    station_code=station_code,
                ),
                "sensors": [],
            }
        },
        last_update_success=True,
    )
    sensor3 = OpenDataBZMeteoSensor(
        coordinator2, config_entry, station_code, sensor_data
    )
    assert sensor3.name == "LT"

    # native_value None when sensor missing
    assert sensor3.native_value is None


def test_async_unload_entry_returns_false_if_platform_unload_fails():
    class ConfigEntries:
        async def async_unload_platforms(self, entry, platforms):
            return False

    hass = SimpleNamespace(
        data={"ha_open_data_bz_meteo": {"entry_id": {}}},
        config_entries=ConfigEntries(),
    )
    entry = SimpleNamespace(entry_id="entry_id", options={}, data={})

    assert asyncio.run(integration.async_unload_entry(hass, entry)) is False


def test_async_unload_entry_keeps_domain_if_other_stations_exist():
    class ConfigEntries:
        async def async_unload_platforms(self, entry, platforms):
            return True

    hass = SimpleNamespace(
        data={
            "ha_open_data_bz_meteo": {
                "entry_id": {"device_listener": lambda: None},
                "other_entry": {"device_listener": lambda: None},
            }
        },
        config_entries=ConfigEntries(),
    )
    entry = SimpleNamespace(entry_id="entry_id", options={}, data={})

    assert asyncio.run(integration.async_unload_entry(hass, entry)) is True
    assert "ha_open_data_bz_meteo" in hass.data


def test_sensor_unknown_type_device_class_and_unit_passthrough():
    station_code = "83200ms"
    sensor_data = SimpleNamespace(
        type="XXX",
        unit="unknownunit",
        value="55",
        description_deu="Unbekannt",
        description_ita="Sconosciuto",
        description_lld="Nesciüt",
    )
    coordinator = SimpleNamespace(
        data={
            station_code: {
                "station": SimpleNamespace(
                    name_deu="Station DE",
                    name_ita="Station IT",
                    name_lld="Station LLD",
                    station_code=station_code,
                ),
                "sensors": [sensor_data],
            }
        },
        last_update_success=True,
    )
    config_entry = SimpleNamespace(data={"api_language": "de"})

    sensor = OpenDataBZMeteoSensor(coordinator, config_entry, station_code, sensor_data)
    assert sensor._attr_device_class is None
    assert sensor._attr_state_class == SensorStateClass.MEASUREMENT
    assert sensor._attr_native_unit_of_measurement == "unknownunit"


# --- Single config entry with station subentries ---------------------------


def _subentry(code):
    return ConfigSubentry(
        data=MappingProxyType({"station_code": code}),
        subentry_type="station",
        title=code,
        unique_id=code,
    )


def _entry(codes, data=None, options=None):
    subentries = {s.subentry_id: s for s in map(_subentry, codes)}
    return SimpleNamespace(
        entry_id="entry_id",
        data=data or {"api_language": "de", "api_url": "https://example.test/v1"},
        options=options or {},
        subentries=subentries,
    )


def _station(code, name=None):
    return SimpleNamespace(
        station_code=code,
        name_deu=name,
        name_ita=name,
        name_lld=name,
        name_eng=f"{code} eng",
    )


async def _run_in_executor(callable_, *args, **kwargs):
    return callable_(*args, **kwargs)


def _fake_client(stations, record=None, fail=False):
    class FakeClient:
        def __init__(self, base_url=None):
            if record is not None:
                record.append(base_url)

        def get_stations(self):
            if fail:
                raise RuntimeError("fail")
            return stations

        def get_sensors(self, station):
            return [SimpleNamespace(type="LT", unit="°C", value="10")]

    return FakeClient


def test_sensor_platform_adds_entities_per_subentry():
    sensor_data = SimpleNamespace(
        type="LT",
        unit="°C",
        value="20",
        description_deu="T",
        description_ita="T",
        description_lld="T",
    )
    coordinator = SimpleNamespace(
        # The API lists some sensors twice.
        data={"A1": {"station": None, "sensors": [sensor_data, sensor_data]}},
        last_update_success=True,
        async_add_listener=lambda listener: "unsubscribe",
    )
    entry = _entry(["A1", "MISSING"])
    on_unload = []
    entry.async_on_unload = on_unload.append
    hass = SimpleNamespace(
        data={"ha_open_data_bz_meteo": {"entry_id": {"coordinator": coordinator}}}
    )

    added = []

    def fake_add_entities(entities, update=False, *, config_subentry_id=None):
        # The coordinator has just fetched, so no second update is needed.
        assert update is False
        added.append((len(entities), config_subentry_id))

    asyncio.run(sensor_platform.async_setup_entry(hass, entry, fake_add_entities))

    a1_id = next(
        s.subentry_id for s in entry.subentries.values() if s.unique_id == "A1"
    )
    assert added == [(1, a1_id)]
    assert on_unload == ["unsubscribe"]


def test_fetch_station_options_and_errors(monkeypatch):
    calls = []
    hass = SimpleNamespace(async_add_executor_job=_run_in_executor)
    stations = [_station("B2", "Bravo"), _station("A1", "Alpha"), _station("C3")]
    monkeypatch.setattr(config_flow, "Client", _fake_client(stations, calls))

    options = asyncio.run(
        config_flow.async_fetch_station_options(hass, "https://x/v1", "de", ["B2"])
    )
    assert options == {"A1": "Alpha (A1)", "C3": "C3 eng (C3)"}
    assert calls == ["https://x/v1"]

    monkeypatch.setattr(config_flow, "Client", _fake_client([], fail=True))
    with pytest.raises(config_flow.CannotConnect):
        asyncio.run(config_flow.async_fetch_station_options(hass, "u", "de", []))


def test_config_flow_user_step_creates_entry_or_shows_error(monkeypatch):
    flow = config_flow.OpenDataBZMeteoConfigFlow()
    flow.hass = SimpleNamespace(async_add_executor_job=_run_in_executor)

    form = asyncio.run(flow.async_step_user())
    assert form["type"] == "form"

    user_input = {"api_language": "it", "api_url": " https://x/v1 "}

    monkeypatch.setattr(config_flow, "Client", _fake_client([], fail=True))
    failed = asyncio.run(flow.async_step_user(user_input))
    assert failed["type"] == "form"
    assert failed["errors"] == {"base": "cannot_connect"}

    monkeypatch.setattr(config_flow, "Client", _fake_client([_station("A1", "Alpha")]))
    created = asyncio.run(flow.async_step_user(user_input))
    assert created["type"] == "create_entry"
    assert created["data"] == {"api_language": "it", "api_url": "https://x/v1"}
    assert flow.VERSION == 2


def test_station_subentry_flow(monkeypatch):
    entry = _entry(["A1"])
    flow = config_flow.StationSubentryFlowHandler()
    flow.hass = SimpleNamespace(async_add_executor_job=_run_in_executor)
    flow._get_entry = lambda: entry
    flow.context = {"source": "user"}
    flow.handler = ("entry_id", "station")

    calls = []
    stations = [_station("A1", "Alpha"), _station("B2", "Bravo")]
    monkeypatch.setattr(config_flow, "Client", _fake_client(stations, calls))

    form = asyncio.run(flow.async_step_user())
    assert form["type"] == "form"
    assert list(form["data_schema"].schema["station_code"].container) == ["B2"]
    assert calls == ["https://example.test/v1"]

    created = asyncio.run(flow.async_step_user({"station_code": "B2"}))
    assert created["type"] == "create_entry"
    assert created["data"] == {"station_code": "B2"}
    assert created["unique_id"] == "B2"
    assert created["title"] == "Bravo (B2)"

    monkeypatch.setattr(config_flow, "Client", _fake_client([_station("A1", "Alpha")]))
    assert asyncio.run(flow.async_step_user())["reason"] == "no_stations_available"

    monkeypatch.setattr(config_flow, "Client", _fake_client([], fail=True))
    assert asyncio.run(flow.async_step_user())["reason"] == "cannot_connect"


def test_subentry_types_registered():
    types = config_flow.OpenDataBZMeteoConfigFlow.async_get_supported_subentry_types(
        _entry([])
    )
    assert types == {"station": config_flow.StationSubentryFlowHandler}


def test_options_flow_saves_language_and_url(monkeypatch):
    entry = _entry(["A1"], options={"api_language": "lld"})
    flow = OpenDataBZMeteoConfigFlow.async_get_options_flow(entry)
    assert isinstance(flow, OpenDataBZMeteoOptionsFlow)
    flow.hass = SimpleNamespace(async_add_executor_job=_run_in_executor)

    # The form is prefilled from the options, falling back to the entry data.
    form = asyncio.run(flow.async_step_init())
    assert form["type"] == "form"
    assert form["data_schema"]({}) == {
        "api_language": "lld",
        "api_url": "https://example.test/v1",
    }

    # An unreachable API is not saved, and the form keeps the input.
    user_input = {"api_language": "it", "api_url": " https://y/v1 "}
    monkeypatch.setattr(config_flow, "Client", _fake_client([], fail=True))
    failed = asyncio.run(flow.async_step_init(user_input))
    assert failed["type"] == "form"
    assert failed["errors"] == {"base": "cannot_connect"}
    assert failed["data_schema"]({}) == user_input

    monkeypatch.setattr(config_flow, "Client", _fake_client([]))
    result = asyncio.run(flow.async_step_init(user_input))
    assert result["type"] == "create_entry"
    assert result["data"] == {"api_language": "it", "api_url": "https://y/v1"}


@pytest.mark.parametrize("flow_name", ["config", "options"])
@pytest.mark.parametrize(
    "url", ["", "not a url", "example.test/v1", "file:///etc/passwd", "ftp://x/v1"]
)
def test_flows_reject_invalid_url(monkeypatch, flow_name, url):
    calls = []
    monkeypatch.setattr(config_flow, "Client", _fake_client([], calls))
    if flow_name == "config":
        flow = config_flow.OpenDataBZMeteoConfigFlow()
        step = flow.async_step_user
    else:
        flow = config_flow.OpenDataBZMeteoOptionsFlow(_entry([]))
        step = flow.async_step_init
    flow.hass = SimpleNamespace(async_add_executor_job=_run_in_executor)

    result = asyncio.run(step({"api_language": "de", "api_url": url}))
    assert result["type"] == "form"
    assert result["errors"] == {"api_url": "invalid_url"}
    assert calls == []  # Nothing was requested


def test_translations_cover_all_flow_errors():
    files = list((Path(integration.__file__).parent / "translations").glob("*.json"))
    assert len(files) == 3
    for file in files:
        texts = json.loads(file.read_text(encoding="utf-8"))
        for flow in ("config", "options"):
            assert set(texts[flow]["error"]) == {"cannot_connect", "invalid_url"}


def _setup_integration(monkeypatch, stations, record=None, fail=False):
    monkeypatch.setattr(integration, "Client", _fake_client(stations, record, fail))

    class DummyCoordinator:
        def __init__(self, hass, logger, *, update_method, **kwargs):
            self.data = {}
            self._update_method = update_method
            self._listeners = []

        def async_add_listener(self, listener):
            self._listeners.append(listener)
            return lambda: self._listeners.remove(listener)

        async def async_config_entry_first_refresh(self):
            self.data = await self._update_method()
            for listener in self._listeners:
                listener()

    monkeypatch.setattr(integration, "DataUpdateCoordinator", DummyCoordinator)

    class ConfigEntries:
        async def async_forward_entry_setups(self, entry, platforms):
            return True

        async def async_unload_platforms(self, entry, platforms):
            return True

        def async_update_subentry(self, entry, subentry, *, title):
            object.__setattr__(subentry, "title", title)

    hass = SimpleNamespace(
        data={},
        async_add_executor_job=_run_in_executor,
        config_entries=ConfigEntries(),
    )
    return hass


def test_setup_and_unload_entry(monkeypatch):
    calls = []
    hass = _setup_integration(monkeypatch, [_station("A1")], calls)
    entry = _entry(["A1"])
    listeners = []
    entry.add_update_listener = lambda cb: cb
    entry.async_on_unload = listeners.append

    assert asyncio.run(integration.async_setup_entry(hass, entry)) is True
    assert calls == ["https://example.test/v1"]
    coordinator = hass.data["ha_open_data_bz_meteo"]["entry_id"]["coordinator"]
    assert list(coordinator.data) == ["A1"]
    assert listeners == [integration._async_update_listener]

    assert asyncio.run(integration.async_unload_entry(hass, entry)) is True
    assert "ha_open_data_bz_meteo" not in hass.data


def test_setup_options_override_url_and_missing_station(monkeypatch):
    calls = []
    hass = _setup_integration(monkeypatch, [], calls)
    entry = _entry(["A1"], options={"api_url": "https://opt/v1"})
    entry.add_update_listener = lambda cb: cb
    entry.async_on_unload = lambda cb: None

    # Station absent from the list: skipped with warning.
    asyncio.run(integration.async_setup_entry(hass, entry))
    assert calls == ["https://opt/v1"]
    coordinator = hass.data["ha_open_data_bz_meteo"]["entry_id"]["coordinator"]
    assert coordinator.data == {}


def test_setup_fails_on_api_failure(monkeypatch):
    hass = _setup_integration(monkeypatch, [], fail=True)

    with pytest.raises(integration.UpdateFailed, match="stations"):
        asyncio.run(integration.async_setup_entry(hass, _entry(["A1"])))


def test_station_problems_do_not_affect_other_stations(monkeypatch, caplog):
    stations = [_station("A1", "Alpha"), _station("B2", "Bravo")]
    hass = _setup_integration(monkeypatch, stations)
    failing = {"B2"}
    downloads = []

    def get_stations(self):
        downloads.append(1)
        return stations

    def get_sensors(self, station):
        if station.station_code in failing:
            raise ValueError("broken")
        return [SimpleNamespace(type="LT", unit="°C", value=1)]

    monkeypatch.setattr(integration.Client, "get_stations", get_stations)
    monkeypatch.setattr(integration.Client, "get_sensors", get_sensors)
    entry = _entry(["A1", "B2", "GONE"])
    entry.add_update_listener = lambda cb: cb
    entry.async_on_unload = lambda cb: None

    asyncio.run(integration.async_setup_entry(hass, entry))
    coordinator = hass.data["ha_open_data_bz_meteo"]["entry_id"]["coordinator"]

    def poll():
        asyncio.run(coordinator.async_config_entry_first_refresh())
        return {code: len(d["sensors"]) for code, d in coordinator.data.items()}

    # Each problem is logged once, not on every poll.
    assert poll() == {"A1": 1, "B2": 0}
    messages = [r.getMessage() for r in caplog.records]
    assert messages == [
        "Could not fetch sensors of station B2: broken",
        "Configured station GONE not available from API",
    ]
    # A missing station does not cause additional downloads of the list.
    assert len(downloads) == 2

    # After a recovery, a new problem is logged again.
    failing.clear()
    assert poll() == {"A1": 1, "B2": 1}
    failing.add("B2")
    poll()
    assert len(caplog.records) == 3

    # Nothing could be fetched at all.
    failing.add("A1")
    with pytest.raises(integration.UpdateFailed, match="broken"):
        poll()


def test_update_listener_reloads_entry():
    reloaded = []

    async def async_reload(entry_id):
        reloaded.append(entry_id)

    hass = SimpleNamespace(config_entries=SimpleNamespace(async_reload=async_reload))
    asyncio.run(integration._async_update_listener(hass, _entry([])))
    assert reloaded == ["entry_id"]


def _run_in_hass(populate, after=None):
    """Run the migration twice on a real hass filled by `populate(add_entry)`.

    `after(hass)` is an optional coroutine function to run afterwards.
    """

    domain = "ha_open_data_bz_meteo"

    async def scenario():
        config_dir = tempfile.mkdtemp()
        hass = HomeAssistant(config_dir)
        hass.config.config_dir = config_dir
        hass.config_entries = ce.ConfigEntries(hass, {})
        loader.async_setup(hass)
        registries = (ar, fr, lr, cr, dr, er, ir)
        for registry in registries:
            if hasattr(registry, "async_setup"):
                registry.async_setup(hass)
        for registry in registries:
            await registry.async_load(hass)

        def add_entry(data, devices, version=1, stations=()):
            """Add an entry; `devices` maps device identifiers to unique IDs."""
            entry = ConfigEntry(
                data=data,
                discovery_keys={},
                domain=domain,
                minor_version=1,
                options={},
                source="user",
                subentries_data=[
                    {
                        "data": {"station_code": code},
                        "subentry_type": "station",
                        "title": code,
                        "unique_id": code,
                    }
                    for code in stations
                ],
                title="OPENdata BZ Meteo",
                unique_id=None,
                version=version,
            )
            hass.config_entries._entries[entry.entry_id] = entry
            for code, unique_ids in devices.items():
                device = dr.async_get(hass).async_get_or_create(
                    config_entry_id=entry.entry_id,
                    identifiers={(domain, code)},
                    name=code,
                )
                for unique_id in unique_ids:
                    er.async_get(hass).async_get_or_create(
                        "sensor",
                        domain,
                        unique_id,
                        config_entry=entry,
                        device_id=device.id,
                    )
            return entry

        populate(add_entry)
        await integration.async_setup(hass, {})
        # Running again must be a no-op.
        await integration.async_setup(hass, {})
        if after is not None:
            await after(hass)
        return hass

    return asyncio.run(scenario())


def test_migration_merges_station_entries_into_subentries():
    domain = "ha_open_data_bz_meteo"

    def populate(add_entry):
        for code, language in (("A1", "it"), ("B2", "de")):
            add_entry(
                {"configured_stations": [code], "api_language": language},
                {code: [f"{code}_LT", f"{code}_LD.RED"]},
            )

    hass = _run_in_hass(populate)

    (entry,) = hass.config_entries.async_entries(domain)
    assert entry.version == 2
    assert entry.data["api_language"] == "it"
    assert entry.data["api_url"].startswith("https://")
    by_code = {s.data["station_code"]: s.subentry_id for s in entry.subentries.values()}
    assert set(by_code) == {"A1", "B2"}

    entities = er.async_get(hass).entities.values()
    assert {e.unique_id for e in entities} == {
        "A1_LT",
        "A1_LD.RED",
        "B2_LT",
        "B2_LD.RED",
    }
    for e in entities:
        assert e.config_entry_id == entry.entry_id
        assert e.config_subentry_id == by_code[e.unique_id.split("_")[0]]
    for d in dr.async_get(hass).devices.values():
        assert d.config_entry_id == entry.entry_id
        assert d.config_subentry_id == by_code[d.name]


def test_migration_into_existing_entry():
    domain = "ha_open_data_bz_meteo"
    settings = {"api_language": "lld", "api_url": "https://current.test/v1"}
    current = []

    def populate(add_entry):
        current.append(add_entry(settings, {}, version=2, stations=["A1"]))
        # A1 is already a subentry and is listed by both legacy entries. A1 is
        # also a prefix of A1_X, so the longest matching code has to win.
        add_entry(
            {"configured_stations": ["A1", "A1_X"], "api_language": "de"},
            {"A1": ["A1_LT"], "A1_X": ["A1_X_LT"]},
        )
        # OLD belongs to no configured station.
        add_entry(
            {"configured_stations": ["A1"], "api_language": "de"},
            {"OLD": ["OLD_LT"]},
        )

    hass = _run_in_hass(populate)

    # The existing entry survives with its settings; stations are not duplicated.
    (entry,) = hass.config_entries.async_entries(domain)
    assert entry.entry_id == current[0].entry_id
    assert dict(entry.data) == settings
    assert sorted(s.unique_id for s in entry.subentries.values()) == ["A1", "A1_X"]
    by_code = {s.unique_id: s.subentry_id for s in entry.subentries.values()}

    # Known stations are moved; leftovers go away with their legacy entry.
    entities = er.async_get(hass).entities.values()
    owners = {e.unique_id: (e.config_entry_id, e.config_subentry_id) for e in entities}
    assert owners == {
        "A1_LT": (entry.entry_id, by_code["A1"]),
        "A1_X_LT": (entry.entry_id, by_code["A1_X"]),
    }
    devices = dr.async_get(hass).devices.values()
    assert {d.name: d.config_subentry_id for d in devices} == by_code


def test_subentry_titles_follow_language(monkeypatch):
    station = SimpleNamespace(
        station_code="A1",
        name_deu="Alpha DE",
        name_ita="Alpha IT",
        name_lld=None,
        name_eng="Alpha EN",
    )
    hass = _setup_integration(monkeypatch, [station])
    entry = _entry(["A1"])
    entry.add_update_listener = lambda cb: cb
    entry.async_on_unload = lambda cb: None

    def titles():
        return [s.title for s in entry.subentries.values()]

    asyncio.run(integration.async_setup_entry(hass, entry))
    assert titles() == ["Alpha DE (A1)"]

    entry.options = {"api_language": "it"}
    asyncio.run(integration.async_setup_entry(hass, entry))
    assert titles() == ["Alpha IT (A1)"]

    entry.options = {"api_language": "lld"}
    asyncio.run(integration.async_setup_entry(hass, entry))
    assert titles() == ["Alpha EN (A1)"]


# --- API responses without DATE and/or VALUE (open-data-bz-meteo >= 1.0.1) --


def _api_sensor(sensor_type, unit, **reading):
    """Return a raw API sensor record; DATE and VALUE only if given."""
    return {
        "SCODE": "A1",
        "TYPE": sensor_type,
        "UNIT": unit,
        "DESC_D": f"{sensor_type} DE",
        "DESC_I": f"{sensor_type} IT",
        "DESC_L": f"{sensor_type} LLD",
        **reading,
    }


def _api_client(sensor_records):
    """Return a real API client class whose HTTP session serves canned records."""

    station = {
        "SCODE": "A1",
        "NAME_D": "Alpha DE",
        "NAME_I": "Alpha IT",
        "NAME_L": "Alpha LLD",
        "NAME_E": "Alpha EN",
        "ALT": 254,
        "LAT": 46.5,
        "LONG": 11.3,
    }

    class FakeSession:
        def get(self, url, params=None, timeout=None):
            if url.endswith("/stations"):
                payload = {"features": [{"properties": station}]}
            else:
                payload = sensor_records
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)

    return lambda base_url: Client(base_url=base_url, session=FakeSession())


def _setup_api_sensors(monkeypatch, sensor_records):
    """Set up the integration on raw API records; return coordinator and entities."""

    hass = _setup_integration(monkeypatch, [])
    monkeypatch.setattr(integration, "Client", _api_client(sensor_records))
    entry = _entry(["A1"])
    entry.add_update_listener = lambda cb: cb
    entry.async_on_unload = lambda cb: None

    entities = {}

    def add_entities(new_entities, update=False, *, config_subentry_id=None):
        entities.update({entity.sensor_type: entity for entity in new_entities})

    async def setup():
        await integration.async_setup_entry(hass, entry)
        await sensor_platform.async_setup_entry(hass, entry, add_entities)

    asyncio.run(setup())
    coordinator = hass.data["ha_open_data_bz_meteo"]["entry_id"]["coordinator"]
    coordinator.last_update_success = True
    return coordinator, entities


@pytest.mark.parametrize(
    ("reading", "available", "native_value"),
    [
        pytest.param({}, False, None, id="no-date-no-value"),
        pytest.param({"DATE": None, "VALUE": None}, False, None, id="null-date-value"),
        pytest.param({"DATE": "2026-12-20T18:00:00CET"}, False, None, id="no-value"),
        pytest.param({"VALUE": 90}, True, 90.0, id="no-date"),
        pytest.param({"VALUE": "90"}, True, 90.0, id="numeric-text"),
        pytest.param({"VALUE": ""}, False, None, id="empty"),
        pytest.param({"VALUE": "n/a"}, False, None, id="text"),
        pytest.param({"VALUE": "nan"}, False, None, id="nan"),
        pytest.param({"VALUE": "inf"}, False, None, id="infinite"),
    ],
)
def test_sensor_with_incomplete_api_reading(
    monkeypatch, reading, available, native_value
):
    _, entities = _setup_api_sensors(
        monkeypatch,
        [
            _api_sensor("WR", "°", **reading),
            _api_sensor("LT", "°C", DATE="2026-12-20T18:00:00CET", VALUE=3.5),
        ],
    )

    # The entity is still created, with its metadata intact.
    incomplete = entities["WR"]
    assert incomplete.name == "WR DE"
    assert incomplete.native_unit_of_measurement == "°"
    assert incomplete.available is available
    assert incomplete.native_value == native_value
    assert ("cardinal_direction" in incomplete.extra_state_attributes) is available

    # Other sensors of the same station are unaffected.
    assert entities["LT"].available is True
    assert entities["LT"].native_value == 3.5


def test_sensor_availability_follows_api_value(monkeypatch):
    records = [_api_sensor("LT", "°C")]
    coordinator, entities = _setup_api_sensors(monkeypatch, records)
    sensor = entities["LT"]
    assert sensor.available is False

    # The reading appears on a later poll.
    records[0] = _api_sensor("LT", "°C", DATE="2026-12-20T18:00:00CET", VALUE=3.5)
    asyncio.run(coordinator.async_config_entry_first_refresh())
    assert sensor.available is True
    assert sensor.native_value == 3.5

    # And disappears again.
    records[0] = _api_sensor("LT", "°C")
    asyncio.run(coordinator.async_config_entry_first_refresh())
    assert sensor.available is False
    assert sensor.native_value is None


@pytest.mark.parametrize(
    ("api_unit", "expected"),
    [
        ("°C", "°C"),
        ("m/s", "m/s"),
        ("km/h", "km/h"),
        ("hPa", "hPa"),
        ("mm", "mm"),
        ("W/m²", "W/m²"),
        ("%", "%"),
        ("s", "s"),
        ("°", "°"),
        (" % ", "%"),
        ("", ""),
    ],
)
def test_native_unit_mapping(monkeypatch, api_unit, expected):
    _, entities = _setup_api_sensors(monkeypatch, [_api_sensor("X", api_unit, VALUE=1)])
    assert entities["X"].native_unit_of_measurement == expected


def test_zero_is_a_valid_reading(monkeypatch):
    _, entities = _setup_api_sensors(
        monkeypatch, [_api_sensor("N", "mm", VALUE=0), _api_sensor("WR", "°", VALUE=0)]
    )
    assert entities["N"].available is True
    assert entities["N"].native_value == 0
    assert entities["WR"].extra_state_attributes == {"cardinal_direction": "N"}


def test_sensor_unavailable_when_dropped_from_api_or_update_fails(monkeypatch):
    coordinator, entities = _setup_api_sensors(
        monkeypatch, [_api_sensor("LT", "°C", VALUE=3.5)]
    )
    sensor = entities["LT"]
    assert sensor.available is True

    # A failed update makes the sensor unavailable although old data remains.
    coordinator.last_update_success = False
    assert sensor.available is False
    coordinator.last_update_success = True

    # The sensor, then the whole station, disappears from the API.
    coordinator.data["A1"]["sensors"] = []
    assert sensor.available is False
    coordinator.data.clear()
    assert sensor.available is False
    assert sensor.native_value is None


def test_unchanged_subentry_title_is_not_rewritten(monkeypatch):
    hass = _setup_integration(monkeypatch, [_station("A1", "Alpha")])
    entry = _entry(["A1"])
    entry.add_update_listener = lambda cb: cb
    entry.async_on_unload = lambda cb: None
    asyncio.run(integration.async_setup_entry(hass, entry))

    # Every update reloads the entry, so a second setup must not cause one.
    updates = []
    hass.config_entries.async_update_subentry = lambda *a, **kw: updates.append(kw)
    asyncio.run(integration.async_setup_entry(hass, entry))
    assert updates == []


# --- Stations without a name in some or all languages ----------------------


@pytest.mark.parametrize(
    ("names", "expected_name", "expected_title"),
    [
        pytest.param(
            {"name_lld": "L", "name_eng": "E", "name_deu": "D"}, "L", "L (A1)", id="own"
        ),
        pytest.param({"name_eng": "E", "name_deu": "D"}, "E", "E (A1)", id="english"),
        pytest.param({"name_deu": "D"}, "D", "D (A1)", id="german"),
        pytest.param({"name_ita": "I"}, "A1", "A1", id="other-language-only"),
        pytest.param({}, "A1", "A1", id="no-name"),
    ],
)
def test_station_name_fallback(monkeypatch, names, expected_name, expected_title):
    no_names = dict.fromkeys(("name_deu", "name_ita", "name_lld", "name_eng"))
    station = SimpleNamespace(**{"station_code": "A1", **no_names, **names})
    sensor_data = SimpleNamespace(
        type="LT",
        unit="°C",
        value=1,
        description_deu="Temperatur",
        description_ita="Temperatura",
        description_lld="Temperatura",
    )
    coordinator = SimpleNamespace(
        data={"A1": {"station": station, "sensors": [sensor_data]}},
        last_update_success=True,
    )
    entry = _entry(["A1"], options={"api_language": "lld"})

    # Device; the sensor name never contains the station
    sensor = OpenDataBZMeteoSensor(coordinator, entry, "A1", sensor_data)
    assert sensor.name == "Temperatura"
    assert sensor.device_info["name"] == expected_name

    # Station picker, next to a station that does have a name
    other = _station("B2", "Bravo")
    monkeypatch.setattr(config_flow, "Client", _fake_client([station, other]))
    hass = SimpleNamespace(async_add_executor_job=_run_in_executor)
    options = asyncio.run(
        config_flow.async_fetch_station_options(hass, "https://x/v1", "lld", [])
    )
    assert options == {"A1": expected_title, "B2": "Bravo (B2)"}

    # Subentry title
    hass = _setup_integration(monkeypatch, [station])
    entry.add_update_listener = lambda cb: cb
    entry.async_on_unload = lambda cb: None
    asyncio.run(integration.async_setup_entry(hass, entry))
    assert [s.title for s in entry.subentries.values()] == [expected_title]


@pytest.mark.parametrize("empty", [None, ""])
@pytest.mark.parametrize("station_name", ["Alpha", None])
@pytest.mark.parametrize(
    ("descriptions", "expected_label"),
    [
        pytest.param({"lld": "L", "deu": "D"}, "L", id="own"),
        pytest.param({"deu": "D"}, "D", id="german"),
        pytest.param({"ita": "I"}, "LT", id="other-language-only"),
        pytest.param({}, "LT", id="no-description"),
    ],
)
def test_sensor_name_fallback(empty, station_name, descriptions, expected_label):
    station = _station("A1", station_name)
    station.name_eng = None
    sensor_data = SimpleNamespace(
        type="LT",
        unit="°C",
        value=1,
        **{
            f"description_{lang}": descriptions.get(lang, empty)
            for lang in ("deu", "ita", "lld")
        },
    )
    coordinator = SimpleNamespace(
        data={"A1": {"station": station, "sensors": [sensor_data]}},
        last_update_success=True,
    )
    entry = _entry(["A1"], options={"api_language": "lld"})

    sensor = OpenDataBZMeteoSensor(coordinator, entry, "A1", sensor_data)
    assert sensor.name == expected_label


@pytest.mark.parametrize(
    ("station_name", "friendly_prefix", "id_prefix"),
    [
        ("Jaufenkamm", "Jaufenkamm", "jaufenkamm_35100ws"),
        # Without a station name, the station code must not appear twice.
        (None, "35100WS", "35100ws"),
    ],
)
def test_names_and_entity_ids_in_home_assistant(
    station_name, friendly_prefix, id_prefix
):
    domain = "ha_open_data_bz_meteo"
    code = "35100WS"
    station = _station(code, station_name)
    station.name_eng = None
    sensors = [
        SimpleNamespace(
            type=sensor_type,
            unit=unit,
            value=1,
            description_deu=None,
            description_ita=None,
            description_lld=None,
        )
        for sensor_type, unit in (("LT", "°C"), ("LD.RED", "hPa"), ("LF", "%"))
    ]
    coordinator = SimpleNamespace(
        data={code: {"station": station, "sensors": sensors}},
        last_update_success=True,
        async_add_listener=lambda *args: lambda: None,
    )
    entries = []

    def populate(add_entry):
        data = {"api_language": "de"}
        entries.append(add_entry(data, {}, version=2, stations=[code]))

    async def add_sensors(hass):
        (entry,) = entries
        # Registered by an earlier version of the integration.
        er.async_get(hass).async_get_or_create(
            "sensor",
            domain,
            f"{code}_LF",
            config_entry=entry,
            suggested_object_id="existing_id",
        )
        platform = EntityPlatform(
            hass=hass,
            logger=logging.getLogger(__name__),
            domain="sensor",
            platform_name=domain,
            platform=None,
            scan_interval=timedelta(minutes=10),
            entity_namespace=None,
        )
        platform.config_entry = entry
        await platform.async_add_entities(
            [OpenDataBZMeteoSensor(coordinator, entry, code, s) for s in sensors],
            config_subentry_id=next(iter(entry.subentries)),
        )

    hass = _run_in_hass(populate, after=add_sensors)

    # New sensors get "[<station name>_]<station code>_<sensor code>"; existing
    # IDs are kept.
    names = {
        f"sensor.{id_prefix}_lt": "LT",
        f"sensor.{id_prefix}_ld_red": "LD.RED",
        "sensor.existing_id": "LF",
    }
    registered = er.async_get(hass).entities.values()
    assert {e.entity_id: e.original_name for e in registered} == names
    # HA itself puts the device name in front for display.
    assert {s.entity_id: s.name for s in hass.states.async_all("sensor")} == {
        entity_id: f"{friendly_prefix} {name}" for entity_id, name in names.items()
    }


def test_failing_and_late_sensors_in_home_assistant(monkeypatch):
    """Run setup and polls with the real coordinator and entity platform."""

    domain = "ha_open_data_bz_meteo"

    def reading(sensor_type, value):
        return SimpleNamespace(
            type=sensor_type,
            unit="°C",
            value=value,
            description_deu=sensor_type,
            description_ita=sensor_type,
            description_lld=sensor_type,
        )

    # Sensors by station; None makes the request fail.
    api = {"A1": None, "B2": None}

    class FakeClient:
        def __init__(self, base_url=None):
            pass

        def get_stations(self):
            return [_station("A1", "Alpha"), _station("B2", "Bravo")]

        def get_sensors(self, station):
            if api[station.station_code] is None:
                raise RuntimeError("broken")
            return api[station.station_code]

    monkeypatch.setattr(integration, "Client", FakeClient)
    entries = []
    snapshots = []

    def populate(add_entry):
        data = {"api_language": "de"}
        entries.append(add_entry(data, {}, version=2, stations=["A1", "B2"]))

    async def run(hass):
        (entry,) = entries
        object.__setattr__(entry, "state", ConfigEntryState.SETUP_IN_PROGRESS)

        async def forward(entry, platforms):
            platform = EntityPlatform(
                hass=hass,
                logger=logging.getLogger(__name__),
                domain="sensor",
                platform_name=domain,
                platform=None,
                scan_interval=timedelta(minutes=10),
                entity_namespace=None,
            )
            platform.config_entry = entry

            def add_entities(entities, *, config_subentry_id):
                hass.async_create_task(
                    platform.async_add_entities(
                        entities, config_subentry_id=config_subentry_id
                    )
                )

            await sensor_platform.async_setup_entry(hass, entry, add_entities)

        monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", forward)

        # Nothing can be fetched: HA has to retry the setup.
        with pytest.raises(ConfigEntryNotReady):
            await integration.async_setup_entry(hass, entry)

        async def snapshot():
            await hass.async_block_till_done()
            states = hass.states.async_all("sensor")
            snapshots.append({s.entity_id: s.state for s in states})

        # B2 fails during setup; A1 is listed twice and works.
        api["A1"] = [reading("LT", 1), reading("LT", 1)]
        await integration.async_setup_entry(hass, entry)
        await snapshot()

        coordinator = hass.data[domain][entry.entry_id]["coordinator"]
        # B2 recovers, A1 gets a new sensor and an invalid value.
        api["A1"] = [reading("LT", "n/a"), reading("WT", 2)]
        api["B2"] = [reading("LT", 3)]
        await coordinator.async_refresh()
        await snapshot()

        # WT is no longer provided, LT is back.
        api["A1"] = [reading("LT", 4)]
        await coordinator.async_refresh()
        await snapshot()
        await coordinator.async_shutdown()

    _run_in_hass(populate, after=run)

    assert snapshots == [
        {"sensor.alpha_a1_lt": "1.0"},
        {
            "sensor.alpha_a1_lt": "unavailable",
            "sensor.alpha_a1_wt": "2.0",
            "sensor.bravo_b2_lt": "3.0",
        },
        {
            "sensor.alpha_a1_lt": "4.0",
            "sensor.alpha_a1_wt": "unavailable",
            "sensor.bravo_b2_lt": "3.0",
        },
    ]
