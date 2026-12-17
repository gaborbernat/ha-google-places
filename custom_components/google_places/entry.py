"""Config entry setup and the nearby-place websocket command."""

from typing import TYPE_CHECKING, Final, TypedDict

import probatio as vol
from aiohttp import ClientError
from homeassistant.components import websocket_api
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .finder import PlaceCache, PlaceFinder, PlacesClient
from .usage import RequestCounter

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_FINDER: Final[HassKey[PlaceFinder]] = HassKey(DOMAIN)
# Both outlive reloads, so a lookup still running when the entry reloads writes into the one copy that gets saved.
_COUNTER: Final[HassKey[RequestCounter]] = HassKey(f"{DOMAIN}.usage")
_CACHE: Final[HassKey[PlaceCache]] = HassKey(f"{DOMAIN}.cache")
_PLATFORMS: Final[list[Platform]] = [Platform.SENSOR]

type GooglePlacesConfigEntry = ConfigEntry[RequestCounter]


async def async_setup_entry(hass: HomeAssistant, entry: GooglePlacesConfigEntry) -> bool:
    client = PlacesClient(async_get_clientsession(hass), entry.data[CONF_API_KEY], hass.config.language)
    if (counter := hass.data.get(_COUNTER)) is None:
        counter = hass.data[_COUNTER] = await RequestCounter.load(hass)
    entry.runtime_data = counter
    if (cache := hass.data.get(_CACHE)) is None:
        cache = hass.data[_CACHE] = await PlaceCache.load(hass)
    hass.data[_FINDER] = PlaceFinder(client, counter, cache)
    websocket_api.async_register_command(hass, _ws_nearby)
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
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


async def async_unload_entry(hass: HomeAssistant, entry: GooglePlacesConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, _PLATFORMS):
        return False
    del hass.data[_FINDER]
    return True


__all__ = [
    "GooglePlacesConfigEntry",
    "async_setup_entry",
    "async_unload_entry",
]
