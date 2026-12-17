import asyncio
from datetime import timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, Final
from unittest.mock import patch

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse
from yarl import URL

from custom_components.google_places.const import DOMAIN
from tests.nearby import SEARCH_URL, ask_nearby

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
    from pytest_homeassistant_custom_component.typing import MockHAClientWebSocket, WebSocketGenerator

    from tests.nearby import JsonValue

_PARK: Final[dict[str, JsonValue]] = {
    "places": [
        {
            "displayName": {"text": "Serrania Park", "languageCode": "en"},
            "primaryTypeDisplayName": {"text": "Park", "languageCode": "en"},
            "shortFormattedAddress": "20864 Wells Dr, Woodland Hills",
        }
    ]
}


@pytest.mark.usefixtures("entry")
async def test_nearby_returns_closest_place(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)

    assert (await ws_client.receive_json())["result"] == {
        "name": "Serrania Park",
        "kind": "Park",
        "address": "20864 Wells Dr, Woodland Hills",
    }


@pytest.mark.usefixtures("entry")
async def test_nearby_sends_key_mask_and_circle(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)
    await ws_client.receive_json()

    assert aioclient_mock.mock_calls == [
        (
            "POST",
            URL(SEARCH_URL),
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
        found = _PARK if data["locationRestriction"]["circle"]["radius"] == 150 else {}
        return AiohttpClientMockResponse("post", url, json=found)

    aioclient_mock.post(SEARCH_URL, side_effect=by_radius)

    await ask_nearby(ws_client)

    assert ((await ws_client.receive_json())["result"], aioclient_mock.mock_calls[1][2]["includedTypes"]) == (
        {"name": "Serrania Park", "kind": "Park", "address": "20864 Wells Dr, Woodland Hills"},
        ["park", "city_park", "dog_park", "national_park", "state_park", "hiking_area", "beach", "playground"],
    )


@pytest.mark.usefixtures("entry")
async def test_nearby_without_place_returns_none(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, json={})

    await ask_nearby(ws_client)
    response = await ws_client.receive_json()

    assert (response["success"], response["result"], aioclient_mock.call_count) == (True, None, 2)


@pytest.mark.usefixtures("entry")
async def test_nearby_asks_google_once_per_spot(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)
    await ws_client.receive_json()
    await ask_nearby(ws_client)
    response = await ws_client.receive_json()

    assert (response["result"]["name"], aioclient_mock.call_count) == ("Serrania Park", 1)


@pytest.mark.usefixtures("entry")
async def test_nearby_saves_cache(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
    hass_storage: dict[str, dict[str, JsonValue]],
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    freezer.move_to("2026-12-09T08:00:00+00:00")
    await ask_nearby(ws_client)
    await ws_client.receive_json()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done()

    assert hass_storage["google_places.cache"]["data"] == {
        "34.1598,-118.5931": {
            "place": {"name": "Serrania Park", "kind": "Park", "address": "20864 Wells Dr, Woodland Hills"},
            "fetched": 1796803200.0,
        }
    }


@pytest.fixture
def stored_place(request: pytest.FixtureRequest, hass_storage: dict[str, dict[str, JsonValue]]) -> None:
    hass_storage["google_places.cache"] = {
        "version": 1,
        "key": "google_places.cache",
        "data": {
            "34.1598,-118.5931": {
                "place": {"name": "Old Name", "kind": "Park", "address": None},
                "fetched": (dt_util.utcnow() - request.param).timestamp(),
            }
        },
    }


@pytest.mark.parametrize(
    ("stored_place", "expected"),
    [
        pytest.param(timedelta(days=29), ("Old Name", 0), id="fresh"),
        pytest.param(timedelta(days=31), ("Serrania Park", 1), id="expired"),
    ],
    indirect=["stored_place"],
)
@pytest.mark.usefixtures("stored_place")
async def test_nearby_reads_saved_cache(
    hass: HomeAssistant,
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
    expected: tuple[str, int],
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)
    await hass.config_entries.async_reload(entry.entry_id)

    await ask_nearby(ws_client)
    response = await ws_client.receive_json()

    assert (response["result"]["name"], aioclient_mock.call_count) == expected


@pytest.mark.usefixtures("entry")
async def test_nearby_shares_concurrent_lookups(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)
    await ask_nearby(ws_client)
    results = [(await ws_client.receive_json())["result"]["name"], (await ws_client.receive_json())["result"]["name"]]

    assert (results, aioclient_mock.call_count) == (["Serrania Park", "Serrania Park"], 1)


@pytest.mark.usefixtures("entry")
async def test_nearby_requires_admin(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    read_only = await hass_ws_client(hass, hass_read_only_access_token)

    await ask_nearby(read_only)

    assert ((await read_only.receive_json())["error"]["code"], aioclient_mock.call_count) == ("unauthorized", 0)


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param({"status": HTTPStatus.TOO_MANY_REQUESTS}, id="quota"),
        pytest.param({"json": {"places": [{"id": "abc"}]}}, id="malformed"),
        pytest.param({"exc": TimeoutError()}, id="timeout"),
    ],
)
@pytest.mark.usefixtures("entry")
async def test_nearby_reports_google_failure(
    ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker, reply: dict[str, JsonValue]
) -> None:
    aioclient_mock.post(SEARCH_URL, **reply)

    await ask_nearby(ws_client)

    assert (await ws_client.receive_json())["error"]["code"] == "lookup_failed"


async def test_nearby_without_entry_is_an_error(
    hass: HomeAssistant, ws_client: MockHAClientWebSocket, entry: MockConfigEntry
) -> None:
    await hass.config_entries.async_unload(entry.entry_id)

    await ask_nearby(ws_client)

    assert (await ws_client.receive_json())["error"] == {"code": "not_loaded", "message": "Google Places is not set up"}


async def test_nearby_reuses_cache_after_reload(
    hass: HomeAssistant, ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)
    await ask_nearby(ws_client)
    await ws_client.receive_json()

    await hass.config_entries.async_reload(entry.entry_id)
    await ask_nearby(ws_client)
    response = await ws_client.receive_json()

    assert (response["result"]["name"], aioclient_mock.call_count) == ("Serrania Park", 1)


# The sensor stays set up after the failed unload, so its month-start timer is still pending at teardown.
@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_failed_unload_keeps_lookups_working(
    hass: HomeAssistant, ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    with patch.object(hass.config_entries, "async_unload_platforms", autospec=True, return_value=False):
        await hass.config_entries.async_unload(entry.entry_id)
    await ask_nearby(ws_client)

    assert (await ws_client.receive_json())["result"]["name"] == "Serrania Park"


@pytest.mark.usefixtures("entry")
async def test_reload_keeps_lookups_from_both_sides_in_saved_cache(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
    hass_storage: dict[str, dict[str, JsonValue]],
) -> None:
    started, release = asyncio.Event(), asyncio.Event()

    async def held_first_request(_method: str, url: URL, _data: dict[str, JsonValue]) -> AiohttpClientMockResponse:
        if not started.is_set():
            started.set()
            await release.wait()
        return AiohttpClientMockResponse("post", url, json={})

    aioclient_mock.post(SEARCH_URL, side_effect=held_first_request)
    freezer.move_to("2026-12-09T08:00:00+00:00")
    await ask_nearby(ws_client, 34.1)
    await started.wait()
    await hass.config_entries.async_reload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    await ask_nearby(ws_client, 34.2)
    await ws_client.receive_json()
    release.set()
    await ws_client.receive_json()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done()

    assert hass_storage["google_places.cache"]["data"] == {
        "34.1000,-118.5931": {"place": None, "fetched": 1796803200.0},
        "34.2000,-118.5931": {"place": None, "fetched": 1796803200.0},
    }
