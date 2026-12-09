"""Config entry setup and the nearby-place websocket command."""

from typing import TYPE_CHECKING, Final, TypedDict

import probatio as vol
from aiohttp import ClientError
from homeassistant.components import websocket_api
from homeassistant.const import CONF_API_KEY
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .finder import PlaceFinder, PlacesClient

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_FINDER: Final[HassKey[PlaceFinder]] = HassKey(DOMAIN)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = PlacesClient(async_get_clientsession(hass), entry.data[CONF_API_KEY], hass.config.language)
    hass.data[_FINDER] = await PlaceFinder.load(hass, client)
    websocket_api.async_register_command(hass, _ws_nearby)
    return True


class _NearbyMessage(TypedDict):
    id: int
    type: str
    latitude: float
    longitude: float


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "google_places/nearby",
    vol.Required("latitude"): cv.latitude,
    vol.Required("longitude"): cv.longitude,
})
@websocket_api.async_response  # ty: ignore[invalid-argument-type]  # Home Assistant types messages as dict[str, Any]; the schema above guarantees these keys
async def _ws_nearby(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: _NearbyMessage) -> None:
    # The command stays registered after an unload, so it checks for a finder on every call.
    if (finder := hass.data.get(_FINDER)) is None:
        connection.send_error(msg["id"], "not_loaded", "Google Places is not set up")
        return
    try:
        place = await finder.nearby(msg["latitude"], msg["longitude"])
    except (ClientError, TimeoutError) as error:
        connection.send_error(msg["id"], "lookup_failed", str(error) or type(error).__name__)
        return
    connection.send_result(msg["id"], place)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:  # ruff: ignore[unused-async, unused-function-argument]  # Home Assistant calls it with this signature and awaits it
    del hass.data[_FINDER]
    return True


__all__ = [
    "async_setup_entry",
    "async_unload_entry",
]
