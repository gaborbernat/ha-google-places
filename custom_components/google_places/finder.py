"""Nearest-place lookups against Google Places API (New), cached in Home Assistant storage."""

from typing import TYPE_CHECKING, NotRequired, TypedDict, TypeIs

from aiohttp import ClientPayloadError
from homeassistant.helpers.storage import Store

if TYPE_CHECKING:
    from aiohttp import ClientSession
    from homeassistant.core import HomeAssistant


class PlaceFinder:
    def __init__(
        self, client: PlacesClient, store: Store[dict[str, Place | None]], cache: dict[str, Place | None]
    ) -> None:
        self._client = client
        self._store = store
        self._cache = cache

    @classmethod
    async def load(cls, hass: HomeAssistant, client: PlacesClient) -> PlaceFinder:
        store: Store[dict[str, Place | None]] = Store(hass, 1, "google_places.cache")
        return cls(client, store, await store.async_load() or {})

    async def nearby(self, latitude: float, longitude: float) -> Place | None:
        # About 11 m: stops at the same spot share one lookup.
        key = f"{latitude:.4f},{longitude:.4f}"
        if key in self._cache:
            return self._cache[key]
        # Large places such as parks and trails are often farther than the first search radius from where people stop.
        outdoor = ("park", "city_park", "dog_park", "national_park", "state_park", "hiking_area", "beach", "playground")
        place = await self._client.search(latitude, longitude, 50, ()) or await self._client.search(
            latitude, longitude, 500, outdoor
        )
        self._cache[key] = place
        self._store.async_delay_save(lambda: self._cache, 10)
        return place


class PlacesClient:
    def __init__(self, session: ClientSession, api_key: str, language: str) -> None:
        self._session = session
        self._api_key = api_key
        self._language = language

    async def search(self, latitude: float, longitude: float, radius: int, types: tuple[str, ...]) -> Place | None:
        body = {
            "locationRestriction": {
                "circle": {"center": {"latitude": latitude, "longitude": longitude}, "radius": radius}
            },
            "rankPreference": "DISTANCE",
            "maxResultCount": 1,
            "languageCode": self._language,
            **({"includedTypes": list(types)} if types else {}),
        }
        headers = {
            "X-Goog-Api-Key": self._api_key,
            # Pro fields only; an Enterprise field in the mask bills every request at the Enterprise rate.
            "X-Goog-FieldMask": "places.displayName,places.primaryTypeDisplayName,places.shortFormattedAddress",
        }
        async with self._session.post(
            "https://places.googleapis.com/v1/places:searchNearby", json=body, headers=headers
        ) as response:
            response.raise_for_status()
            payload = await response.json()
        if not _is_response(payload):
            msg = f"unexpected Places response: {payload!r}"
            raise ClientPayloadError(msg)
        if not (places := payload.get("places", [])):
            return None
        found = places[0]
        return Place(
            name=found["displayName"]["text"],
            kind=found.get("primaryTypeDisplayName", {}).get("text"),
            address=found.get("shortFormattedAddress"),
        )


def _is_response(value: object) -> TypeIs[_ApiResponse]:
    # Google omits "places" when nothing matches; every place carries displayName because the field mask asks for it.
    return isinstance(value, dict) and all(
        isinstance(place, dict) and isinstance(place.get("displayName"), dict) for place in value.get("places", [])
    )


class Place(TypedDict):
    name: str
    kind: str | None
    address: str | None


class _ApiResponse(TypedDict):
    places: NotRequired[list[_ApiPlace]]


class _ApiPlace(TypedDict):
    displayName: _Text
    primaryTypeDisplayName: NotRequired[_Text]
    shortFormattedAddress: NotRequired[str]


class _Text(TypedDict):
    text: str


__all__ = [
    "Place",
    "PlaceFinder",
    "PlacesClient",
]
