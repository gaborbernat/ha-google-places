from datetime import timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Final

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse
from yarl import URL

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
    from pytest_homeassistant_custom_component.typing import MockHAClientWebSocket, WebSocketGenerator

type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None

_SEARCH_URL: Final[str] = "https://places.googleapis.com/v1/places:searchNearby"
_PARK: Final[dict[str, JsonValue]] = {
    "places": [
        {
            "displayName": {"text": "Serrania Park", "languageCode": "en"},
            "primaryTypeDisplayName": {"text": "Park", "languageCode": "en"},
            "shortFormattedAddress": "20864 Wells Dr, Woodland Hills",
        }
    ]
}


@pytest.fixture
async def ws_client(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> MockHAClientWebSocket:
    return await hass_ws_client(hass)


@pytest.mark.usefixtures("entry")
async def test_nearby_returns_closest_place(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(_SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)

    assert (await ws_client.receive_json())["result"] == {
        "name": "Serrania Park",
        "kind": "Park",
        "address": "20864 Wells Dr, Woodland Hills",
    }


async def ask_nearby(ws_client: MockHAClientWebSocket) -> None:
    await ws_client.send_json_auto_id({"type": "google_places/nearby", "latitude": 34.15981, "longitude": -118.59313})


@pytest.mark.usefixtures("entry")
async def test_nearby_sends_key_mask_and_circle(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(_SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)
    await ws_client.receive_json()

    assert aioclient_mock.mock_calls == [
        (
            "POST",
            URL(_SEARCH_URL),
            {
                "locationRestriction": {
                    "circle": {"center": {"latitude": 34.15981, "longitude": -118.59313}, "radius": 50}
                },
                "rankPreference": "DISTANCE",
                "maxResultCount": 1,
                "languageCode": "en",
            },
            {
                "X-Goog-Api-Key": "test-key",
                "X-Goog-FieldMask": "places.displayName,places.primaryTypeDisplayName,places.shortFormattedAddress",
            },
        )
    ]


@pytest.mark.usefixtures("entry")
async def test_nearby_falls_back_to_outdoor_places(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    async def by_radius(  # ruff: ignore[unused-async]  # aioclient_mock awaits side effects
        _method: str, url: URL, data: dict[str, dict[str, dict[str, int]]]
    ) -> AiohttpClientMockResponse:
        found = _PARK if data["locationRestriction"]["circle"]["radius"] == 500 else {}
        return AiohttpClientMockResponse("post", url, json=found)

    aioclient_mock.post(_SEARCH_URL, side_effect=by_radius)

    await ask_nearby(ws_client)

    assert ((await ws_client.receive_json())["result"], aioclient_mock.mock_calls[1][2]["includedTypes"]) == (
        {"name": "Serrania Park", "kind": "Park", "address": "20864 Wells Dr, Woodland Hills"},
        ["park", "city_park", "dog_park", "national_park", "state_park", "hiking_area", "beach", "playground"],
    )


@pytest.mark.usefixtures("entry")
async def test_nearby_without_place_returns_none(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(_SEARCH_URL, json={})

    await ask_nearby(ws_client)
    response = await ws_client.receive_json()

    assert (response["success"], response["result"], aioclient_mock.call_count) == (True, None, 2)


@pytest.mark.usefixtures("entry")
async def test_nearby_asks_google_once_per_spot(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(_SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)
    await ws_client.receive_json()
    await ask_nearby(ws_client)
    response = await ws_client.receive_json()

    assert (response["result"]["name"], aioclient_mock.call_count) == ("Serrania Park", 1)


@pytest.mark.usefixtures("entry")
async def test_nearby_saves_cache(
    hass: HomeAssistant,
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
    hass_storage: dict[str, dict[str, JsonValue]],
) -> None:
    aioclient_mock.post(_SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)
    await ws_client.receive_json()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done()

    assert hass_storage["google_places.cache"]["data"] == {
        "34.1598,-118.5931": {"name": "Serrania Park", "kind": "Park", "address": "20864 Wells Dr, Woodland Hills"}
    }


async def test_nearby_reads_saved_cache(
    hass: HomeAssistant,
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
    hass_storage: dict[str, dict[str, JsonValue]],
    entry: MockConfigEntry,
) -> None:
    hass_storage["google_places.cache"] = {
        "version": 1,
        "key": "google_places.cache",
        "data": {"34.1598,-118.5931": {"name": "Serrania Park", "kind": "Park", "address": None}},
    }
    await hass.config_entries.async_reload(entry.entry_id)

    await ask_nearby(ws_client)
    response = await ws_client.receive_json()

    assert (response["result"], aioclient_mock.call_count) == (
        {"name": "Serrania Park", "kind": "Park", "address": None},
        0,
    )


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param({"status": HTTPStatus.TOO_MANY_REQUESTS}, id="quota"),
        pytest.param({"json": {"places": [{"id": "abc"}]}}, id="malformed"),
    ],
)
@pytest.mark.usefixtures("entry")
async def test_nearby_reports_google_failure(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker, reply: dict[str, JsonValue]
) -> None:
    aioclient_mock.post(_SEARCH_URL, **reply)

    await ask_nearby(ws_client)

    assert (await ws_client.receive_json())["error"]["code"] == "lookup_failed"


async def test_nearby_without_entry_is_an_error(
    hass: HomeAssistant, ws_client: MockHAClientWebSocket, entry: MockConfigEntry
) -> None:
    await hass.config_entries.async_unload(entry.entry_id)

    await ask_nearby(ws_client)

    assert (await ws_client.receive_json())["error"] == {"code": "not_loaded", "message": "Google Places is not set up"}
