from __future__ import annotations

import math

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    DEGREE,
    UnitOfIrradiance,
    UnitOfPrecipitationDepth,
    UnitOfPressure,
    UnitOfRatio,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_STATION_CODE, DOMAIN
from .helpers import localized_sensor_name, localized_station_name


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Open Data BZ Meteo sensors from a config entry.

    Sensors that the API provides only later are added as soon as they appear.
    """
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    known: set[str | None] = set()

    @callback
    def add_new_sensors() -> None:
        """Add entities for all sensors that do not have one yet."""
        for subentry in entry.subentries.values():
            station_code = subentry.data[CONF_STATION_CODE]
            station_data = coordinator.data.get(station_code)
            if station_data is None:
                continue

            entities = []
            for sensor_data in station_data["sensors"]:
                entity = OpenDataBZMeteoSensor(
                    coordinator, entry, station_code, sensor_data
                )
                # The API lists some sensors twice.
                if entity.unique_id not in known:
                    known.add(entity.unique_id)
                    entities.append(entity)

            if entities:
                async_add_entities(entities, config_subentry_id=subentry.subentry_id)

    add_new_sensors()
    entry.async_on_unload(coordinator.async_add_listener(add_new_sensors))


class OpenDataBZMeteoSensor(CoordinatorEntity, SensorEntity):
    """Sensor entity for OPENdata BZ Meteo data."""

    # The name describes only the sensor; HA adds the device (station) name.
    _attr_has_entity_name = True

    def __init__(self, coordinator, config_entry, station_code, sensor_data):
        """Initialize the sensor entity with coordinator and API sensor data."""
        super().__init__(coordinator)

        self.config_entry = config_entry
        self.sensor_type = sensor_data.type
        self.station_code = station_code
        self._attr_unique_id = f"{station_code}_{self.sensor_type}"

        # Map raw API units to HA standardized units for automatic conversion.
        native_unit = (sensor_data.unit or "").strip()

        # Temperature (°C)
        if native_unit == "°C":
            native_unit = UnitOfTemperature.CELSIUS

        # Speed (m/s)
        elif native_unit == "m/s":
            native_unit = UnitOfSpeed.METERS_PER_SECOND

        # Speed (km/h)
        elif native_unit == "km/h":
            native_unit = UnitOfSpeed.KILOMETERS_PER_HOUR

        # Pressure (hPa)
        elif native_unit == "hPa":
            native_unit = UnitOfPressure.HPA

        # Precipitation depth (mm)
        elif native_unit == "mm":
            native_unit = UnitOfPrecipitationDepth.MILLIMETERS

        # Irradiance (W/m²)
        elif native_unit == "W/m²":
            native_unit = UnitOfIrradiance.WATTS_PER_SQUARE_METER

        # Ratio
        elif native_unit == "%":
            native_unit = UnitOfRatio.PERCENTAGE

        # Time (s)
        elif native_unit == "s":
            native_unit = UnitOfTime.SECONDS

        # Degrees
        elif native_unit == "°":
            native_unit = DEGREE

        self._attr_device_class = self._get_device_class(sensor_data.type)
        self._attr_native_unit_of_measurement = native_unit
        self._attr_state_class = self._get_state_class(sensor_data.type)

    @property
    def suggested_object_id(self) -> str | None:
        """Suggest an object ID, which HA prefixes with the device name.

        The device of a station without a name is named after the station code,
        so the code is left out here to not have it in the entity ID twice.
        """
        device_info = self.device_info
        if device_info is not None and device_info["name"] == self.station_code:
            return self.sensor_type
        return self.unique_id

    @property
    def device_info(self):
        """Return device information for the station the sensor belongs to."""
        station_data = self.coordinator.data.get(self.station_code, {}).get("station")
        if station_data is None:
            return None

        return {
            "identifiers": {(DOMAIN, self.station_code)},
            "model": station_data.station_code,
            "name": self._get_station_name(station_data),
        }

    @property
    def name(self):
        """Return the localized sensor name, without the station."""
        sensor_data = self._get_sensor_data()
        if sensor_data is None:
            return self.sensor_type
        return localized_sensor_name(sensor_data, self._api_language())

    @property
    def native_value(self):
        """Return the numeric sensor value, or None if there is no valid one."""
        sensor_data = self._get_sensor_data()
        if sensor_data is None:
            return None

        try:
            value = float(sensor_data.value)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    @property
    def available(self):
        """Return True if the last update succeeded and has a valid value."""
        return self.coordinator.last_update_success and self.native_value is not None

    @property
    def extra_state_attributes(self):
        """Return additional state attributes for the sensor entity."""
        attrs = {}

        # Provide cardinal direction for wind direction sensors
        if self.sensor_type == "WR":
            deg = self.native_value
            if deg is not None:
                attrs["cardinal_direction"] = self._deg_to_cardinal(deg)
        return attrs

    @staticmethod
    def _get_state_class(sensor_type: str):
        """Return the Home Assistant state class for a given sensor type."""
        # Wind direction should use measurement_angle (not generic measurement)
        if sensor_type == "WR":
            return SensorStateClass.MEASUREMENT_ANGLE

        # Other numeric sensors are generic measurements
        return SensorStateClass.MEASUREMENT

    @staticmethod
    def _get_device_class(sensor_type: str):
        """Return the Home Assistant device class for a given sensor type."""

        # Air temperature (LT), Water temperature (WT)
        if sensor_type in ("LT", "WT"):
            return SensorDeviceClass.TEMPERATURE

        # Humidity (LF)
        if sensor_type == "LF":
            return SensorDeviceClass.HUMIDITY

        # Pressure (LD.RED)
        if sensor_type == "LD.RED":
            return SensorDeviceClass.ATMOSPHERIC_PRESSURE

        # Wind speed (WG, WG.BOE)
        if sensor_type in ("WG", "WG.BOE"):
            return SensorDeviceClass.WIND_SPEED

        # Solar radiation (GS)
        if sensor_type == "GS":
            return SensorDeviceClass.IRRADIANCE

        # Wind direction (WR)
        if sensor_type == "WR":
            return SensorDeviceClass.WIND_DIRECTION

        # Precipitation (N)
        if sensor_type == "N":
            return SensorDeviceClass.PRECIPITATION

        # Flow rate (Q)
        if sensor_type == "Q":
            return SensorDeviceClass.VOLUME_FLOW_RATE

        # Height of snow (HS) and water level (W)
        if sensor_type in ("HS", "W"):
            return SensorDeviceClass.DISTANCE

        # Sunshine duration (SD)
        if sensor_type == "SD":
            return SensorDeviceClass.DURATION

        return None  # Unknown sensor type

    @staticmethod
    def _deg_to_cardinal(deg: float) -> str:
        """Convert degrees to a 16-point cardinal direction string."""
        directions = [
            "N",
            "NNE",
            "NE",
            "ENE",
            "E",
            "ESE",
            "SE",
            "SSE",
            "S",
            "SSW",
            "SW",
            "WSW",
            "W",
            "WNW",
            "NW",
            "NNW",
        ]
        idx = int((deg + 11.25) / 22.5) % 16
        return directions[idx]

    def _get_sensor_data(self):
        """Retrieve the latest sensor object for this entity from coordinator data."""
        station_entry = self.coordinator.data.get(self.station_code)
        if station_entry is None:
            return None

        sensors = station_entry.get("sensors", [])
        return next(
            (sensor for sensor in sensors if sensor.type == self.sensor_type), None
        )

    def _get_station_name(self, station_data) -> str:
        """Return the localized station name, or its code if it has no name."""
        return (
            localized_station_name(station_data, self._api_language())
            or self.station_code
        )

    def _api_language(self) -> str:
        """Return the configured API language, preferring options over data."""
        options = getattr(self.config_entry, "options", {}) or {}
        return options.get(
            "api_language", self.config_entry.data.get("api_language", "de")
        )
