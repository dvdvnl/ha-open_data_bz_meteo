"""Config flow for the OPENdata BZ Meteo custom component.

The config entry stores the API URL and the language. Weather stations are
added to it as `station` subentries.
"""

from __future__ import annotations

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigSubentryFlow, SubentryFlowResult
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from open_data_bz_meteo import Client

from .const import (
    CONF_API_LANGUAGE,
    CONF_API_URL,
    CONF_STATION_CODE,
    DEFAULT_API_URL,
    DOMAIN,
    SUBENTRY_TYPE_STATION,
)
from .helpers import station_title

_LOGGER = logging.getLogger(__name__)

# Supported languages for API responses and UI labels
LANGUAGE_OPTIONS = {
    "de": "Deutsch",
    "it": "Italiano",
    "lld": "Ladin",
}


class CannotConnect(HomeAssistantError):
    """Exception raised when the config flow cannot reach the remote API."""


async def async_fetch_station_options(
    hass: HomeAssistant,
    api_url: str,
    api_language: str,
    configured_stations: list[str],
) -> dict[str, str]:
    """Fetch the selectable stations from the API.

    Excludes already configured stations and localizes the station names.

    Raises:
        CannotConnect: when the station list cannot be fetched.

    Returns:
        A mapping of station_code to human-readable display string.
    """
    client = Client(base_url=api_url)

    try:
        stations = await hass.async_add_executor_job(client.get_stations)
    except Exception as err:  # pylint: disable=broad-except
        _LOGGER.error("Could not fetch stations: %s", err)
        raise CannotConnect from err

    options = {
        station.station_code: station_title(station, api_language)
        for station in stations
        if station.station_code not in configured_stations
    }

    return dict(sorted(options.items(), key=lambda item: item[1]))


async def _async_validate_settings(
    hass: HomeAssistant, user_input: dict[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    """Check the API URL by fetching the stations.

    Returns:
        The cleaned settings and the form errors (empty if valid).
    """
    settings = {
        CONF_API_LANGUAGE: user_input[CONF_API_LANGUAGE],
        CONF_API_URL: user_input[CONF_API_URL].strip(),
    }
    try:
        cv.url(settings[CONF_API_URL])  # Only accepts http(s)
    except vol.Invalid:
        return settings, {CONF_API_URL: "invalid_url"}

    try:
        await async_fetch_station_options(
            hass, settings[CONF_API_URL], settings[CONF_API_LANGUAGE], []
        )
    except CannotConnect:
        return settings, {"base": "cannot_connect"}
    return settings, {}


def _settings_schema(api_language: str, api_url: str) -> vol.Schema:
    """Build the schema shared by the setup and options forms."""
    return vol.Schema(
        {
            vol.Required(CONF_API_LANGUAGE, default=api_language): vol.In(
                LANGUAGE_OPTIONS
            ),
            vol.Required(CONF_API_URL, default=api_url): str,
        }
    )


class OpenDataBZMeteoConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the config flow for OPENdata BZ Meteo."""

    VERSION = 2

    async def async_step_user(self, user_input=None):
        """Ask for the API URL and language and create the (single) entry."""
        errors: dict[str, str] = {}

        if user_input is not None:
            settings, errors = await _async_validate_settings(self.hass, user_input)
            if not errors:
                return self.async_create_entry(title="OPENdata BZ Meteo", data=settings)

        defaults = user_input or {}
        return self.async_show_form(
            step_id="user",
            data_schema=_settings_schema(
                defaults.get(CONF_API_LANGUAGE, "de"),
                defaults.get(CONF_API_URL, DEFAULT_API_URL),
            ),
            errors=errors,
        )

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: config_entries.ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the subentry types supported by this integration."""
        return {SUBENTRY_TYPE_STATION: StationSubentryFlowHandler}

    @staticmethod
    def async_get_options_flow(config_entry):
        """Return the options flow for this config entry."""
        return OpenDataBZMeteoOptionsFlow(config_entry)


class StationSubentryFlowHandler(ConfigSubentryFlow):
    """Add a weather station as subentry."""

    async def async_step_user(self, user_input=None) -> SubentryFlowResult:
        """Let the user pick a station that is not configured yet."""
        entry = self._get_entry()
        configured = [
            subentry.data[CONF_STATION_CODE] for subentry in entry.subentries.values()
        ]

        try:
            options = await async_fetch_station_options(
                self.hass,
                entry.options.get(CONF_API_URL, entry.data.get(CONF_API_URL)),
                entry.options.get(
                    CONF_API_LANGUAGE, entry.data.get(CONF_API_LANGUAGE, "de")
                ),
                configured,
            )
        except CannotConnect:
            return self.async_abort(reason="cannot_connect")

        if not options:
            return self.async_abort(reason="no_stations_available")

        if user_input is None:
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema(
                    {vol.Required(CONF_STATION_CODE): vol.In(options)}
                ),
            )

        station_code = user_input[CONF_STATION_CODE]
        return self.async_create_entry(
            title=options[station_code],
            data={CONF_STATION_CODE: station_code},
            unique_id=station_code,
        )


class OpenDataBZMeteoOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for OPENdata BZ Meteo."""

    def __init__(self, config_entry):
        self._config_entry = config_entry

    async def async_step_init(self, user_input=None):
        """Manage the options flow."""
        errors: dict[str, str] = {}

        if user_input is not None:
            settings, errors = await _async_validate_settings(self.hass, user_input)
            if not errors:
                # Triggers the update listener, which reloads the entry.
                return self.async_create_entry(title="", data=settings)

        entry = self._config_entry
        defaults = {**entry.data, **entry.options, **(user_input or {})}
        return self.async_show_form(
            step_id="init",
            data_schema=_settings_schema(
                defaults.get(CONF_API_LANGUAGE, "de"),
                defaults.get(CONF_API_URL, DEFAULT_API_URL),
            ),
            errors=errors,
        )
