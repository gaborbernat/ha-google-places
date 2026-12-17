import asyncio
from typing import TYPE_CHECKING, Final

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.google_places.const import DOMAIN
from custom_components.google_places.usage import USAGE_UPDATED
from tests.nearby import SEARCH_URL, ask_nearby

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant, State
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
    from pytest_homeassistant_custom_component.typing import MockHAClientWebSocket
    from yarl import URL

    from tests.nearby import JsonValue

_SENSOR: Final[str] = "sensor.google_places_requests_this_month"
_PARK: Final[dict[str, JsonValue]] = {"places": [{"displayName": {"text": "Serrania Park"}}]}


@pytest.fixture(autouse=True)  # ruff: ignore[pytest-fixture-autouse]  # every test reads a month-dependent count
def mid_december(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-17T12:00:00-08:00")


@pytest.mark.usefixtures("entry")
def test_sensor_starts_at_zero_for_the_month(hass: HomeAssistant) -> None:
    state = sensor(hass)

    assert (state.state, state.attributes) == (
        "0",
        {
            "friendly_name": "Google Places Requests this month",
            "unit_of_measurement": "requests",
            "state_class": "total",
            "last_reset": "2026-12-01T00:00:00-08:00",
        },
    )


def sensor(hass: HomeAssistant) -> State:
    state = hass.states.get(_SENSOR)
    assert state is not None
    return state


@pytest.mark.usefixtures("entry")
async def test_sensor_counts_both_searches_of_a_fallback(
    hass: HomeAssistant, ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, json={})

    await look_up(ws_client)

    assert (sensor(hass).state, aioclient_mock.call_count) == ("2", 2)


async def look_up(ws_client: MockHAClientWebSocket, latitude: float = 34.15981) -> None:
    await ask_nearby(ws_client, latitude)
    await ws_client.receive_json()


@pytest.mark.usefixtures("entry")
async def test_sensor_skips_cache_hits(
    hass: HomeAssistant, ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    await look_up(ws_client)
    await look_up(ws_client)

    assert (sensor(hass).state, aioclient_mock.call_count) == ("1", 1)


@pytest.mark.usefixtures("entry")
async def test_sensor_counts_a_shared_lookup_once(
    hass: HomeAssistant, ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    await ask_nearby(ws_client)
    await ask_nearby(ws_client)
    await ws_client.receive_json()
    await ws_client.receive_json()

    assert (sensor(hass).state, aioclient_mock.call_count) == ("1", 1)


@pytest.mark.usefixtures("entry")
async def test_sensor_counts_failed_requests(
    hass: HomeAssistant, ws_client: MockHAClientWebSocket, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(SEARCH_URL, exc=TimeoutError())

    await look_up(ws_client)

    assert sensor(hass).state == "1"


@pytest.mark.usefixtures("entry")
async def test_sensor_resets_at_each_local_month_start(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)
    await look_up(ws_client)
    resets = []
    for start, latitude in (("2027-01-01", 34.2), ("2027-02-01", 34.3)):
        freezer.move_to(f"{start}T00:00:01-08:00")
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        resets.append((sensor(hass).state, sensor(hass).attributes["last_reset"]))
        await look_up(ws_client, latitude)

    assert (resets, sensor(hass).state) == (
        [("0", "2027-01-01T00:00:00-08:00"), ("0", "2027-02-01T00:00:00-08:00")],
        "1",
    )


@pytest.mark.usefixtures("entry")
async def test_sensor_saves_every_request_at_once(
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
    hass_storage: dict[str, dict[str, JsonValue]],
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)

    await look_up(ws_client)

    assert hass_storage["google_places.usage"]["data"] == {"month": "2026-12", "requests": 1}


async def test_sensor_keeps_count_across_reload(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
    hass_storage: dict[str, dict[str, JsonValue]],
) -> None:
    aioclient_mock.post(SEARCH_URL, json=_PARK)
    for latitude in (34.1, 34.2, 34.3):
        await look_up(ws_client, latitude)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await look_up(ws_client, 34.4)

    assert (sensor(hass).state, hass_storage["google_places.usage"]["data"]) == (
        "4",
        {"month": "2026-12", "requests": 4},
    )


async def test_sensor_counts_lookup_running_across_reload(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    ws_client: MockHAClientWebSocket,
    aioclient_mock: AiohttpClientMocker,
    hass_storage: dict[str, dict[str, JsonValue]],
) -> None:
    started, release = asyncio.Event(), asyncio.Event()

    async def held_first_search(
        _method: str, url: URL, data: dict[str, dict[str, dict[str, int]]]
    ) -> AiohttpClientMockResponse:
        if data["locationRestriction"]["circle"]["radius"] == 50:
            started.set()
            await release.wait()
        return AiohttpClientMockResponse("post", url, json={})

    aioclient_mock.post(SEARCH_URL, side_effect=held_first_search)
    await ask_nearby(ws_client)
    await started.wait()
    await hass.config_entries.async_reload(entry.entry_id)
    release.set()
    await ws_client.receive_json()

    assert (sensor(hass).state, hass_storage["google_places.usage"]["data"]) == (
        "2",
        {"month": "2026-12", "requests": 2},
    )


@pytest.fixture
def saved_usage(request: pytest.FixtureRequest, hass_storage: dict[str, dict[str, JsonValue]]) -> None:
    hass_storage["google_places.usage"] = {
        "version": 1,
        "key": "google_places.usage",
        "data": {"month": request.param, "requests": 41},
    }


@pytest.mark.parametrize(
    ("saved_usage", "now", "expected"),
    [
        pytest.param("2026-12", "2026-12-17T12:00:00-08:00", ("41", "2026-12-01T00:00:00-08:00"), id="this-month"),
        # Already January in UTC, still December at home.
        pytest.param("2026-12", "2026-12-31T20:00:00-08:00", ("41", "2026-12-01T00:00:00-08:00"), id="month-end"),
        pytest.param("2026-11", "2026-12-17T12:00:00-08:00", ("0", "2026-12-01T00:00:00-08:00"), id="last-month"),
    ],
    indirect=["saved_usage"],
)
@pytest.mark.usefixtures("saved_usage")
async def test_sensor_reads_saved_count(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, entry: MockConfigEntry, now: str, expected: tuple[str, str]
) -> None:
    freezer.move_to(now)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert (sensor(hass).state, sensor(hass).attributes["last_reset"]) == expected


def test_sensor_keeps_unique_id(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    unique_id = f"{entry.entry_id}-monthly_requests"

    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, unique_id) == _SENSOR


async def test_sensor_stops_listening_after_unload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_unload(entry.entry_id)

    assert USAGE_UPDATED not in hass.data.get("dispatcher", {})
