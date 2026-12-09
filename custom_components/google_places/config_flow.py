"""Set up Google Places with an API key."""

from http import HTTPStatus
from typing import TYPE_CHECKING, override

import probatio as vol
from aiohttp import ClientError, ClientResponseError
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_KEY
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .finder import PlacesClient

if TYPE_CHECKING:
    from collections.abc import Mapping


# Home Assistant finds the flow through the subclass registration that importing this module triggers.
class GooglePlacesConfigFlow(ConfigFlow, domain=DOMAIN):  # simplint: ignore[unused-definition, unexported-public-name]
    VERSION = 1

    @override
    async def async_step_user(self, user_input: Mapping[str, str] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            client = PlacesClient(
                async_get_clientsession(self.hass), user_input[CONF_API_KEY], self.hass.config.language
            )
            try:
                await client.search(self.hass.config.latitude, self.hass.config.longitude, 50, ())
            except ClientResponseError as error:
                # Google answers 400 for an unknown key and 403 when Places API (New) is off for the key's project.
                rejected = error.status in {HTTPStatus.BAD_REQUEST, HTTPStatus.FORBIDDEN}
                errors["base"] = "invalid_api_key" if rejected else "cannot_connect"
            except ClientError, TimeoutError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(title="Google Places", data=dict(user_input))
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema({vol.Required(CONF_API_KEY): str}), errors=errors
        )


__all__ = []
