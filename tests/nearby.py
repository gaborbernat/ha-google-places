from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from pytest_homeassistant_custom_component.typing import MockHAClientWebSocket

type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None

SEARCH_URL: Final[str] = "https://places.googleapis.com/v1/places:searchNearby"


async def ask_nearby(ws_client: MockHAClientWebSocket, latitude: float = 34.15981) -> None:
    await ws_client.send_json_auto_id({"type": "google_places/nearby", "latitude": latitude, "longitude": -118.59313})
