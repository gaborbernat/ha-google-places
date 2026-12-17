"""Nearest-place lookups against Google Places API (New), cached in Home Assistant storage."""

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING, NotRequired, TypedDict, TypeIs

from aiohttp import ClientPayloadError, ClientTimeout
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from aiohttp import ClientSession
    from homeassistant.core import HomeAssistant

    from .usage import RequestCounter


class PlaceFinder:
    def __init__(self, client: PlacesClient, counter: RequestCounter, cache: PlaceCache) -> None:
        self._client = client
        self._counter = counter
        self._cache = cache
        self._lookups: dict[str, asyncio.Task[Place | None]] = {}

    async def nearby(self, latitude: float, longitude: float) -> Place | None:
        # About 11 m: stops at the same spot share one lookup.
        key = f"{latitude:.4f},{longitude:.4f}"
        if (cached := self._cache.get(key)) is not None:
            return cached["place"]
        # Two browsers rendering the same day ask at once; both wait on one billed lookup.
        if (lookup := self._lookups.get(key)) is None:
            lookup = self._lookups[key] = asyncio.create_task(self._lookup(key, latitude, longitude))
            lookup.add_done_callback(lambda _: self._lookups.pop(key))
        return await lookup

    async def _lookup(self, key: str, latitude: float, longitude: float) -> Place | None:
        # A large park's single point can sit far from where people stop in it, so parks get a wider search; it stays
        # small enough that a house near a park is not named after it.
        outdoor = ("park", "city_park", "dog_park", "national_park", "state_park", "hiking_area", "beach", "playground")
        place = await self._search(latitude, longitude, 50, ()) or await self._search(latitude, longitude, 150, outdoor)
        self._cache.put(key, place)
        return place

    async def _search(self, latitude: float, longitude: float, radius: int, types: tuple[str, ...]) -> Place | None:
        # Counted before sending: Google may bill a request that then fails or times out here.
        await self._counter.count()
        return await self._client.search(latitude, longitude, radius, types)


class PlaceCache:
    def __init__(self, store: Store[dict[str, _CachedPlace]], places: dict[str, _CachedPlace]) -> None:
        self._store = store
        self._places = places

    @classmethod
    async def load(cls, hass: HomeAssistant) -> PlaceCache:
        store: Store[dict[str, _CachedPlace]] = Store(hass, 1, "google_places.cache")
        cutoff = _expiry_cutoff()
        stored = await store.async_load() or {}
        return cls(store, {key: cached for key, cached in stored.items() if cached["fetched"] > cutoff})

    def get(self, key: str) -> _CachedPlace | None:
        if (cached := self._places.get(key)) is not None and cached["fetched"] > _expiry_cutoff():
            return cached
        return None

    def put(self, key: str, place: Place | None) -> None:
        self._places[key] = _CachedPlace(place=place, fetched=dt_util.utcnow().timestamp())
        self._store.async_delay_save(lambda: self._places, 10)


def _expiry_cutoff() -> float:
    # Google's terms allow caching Places content only for a limited time; a month also picks up renamed places.
    return (dt_util.utcnow() - timedelta(days=30)).timestamp()


class _CachedPlace(TypedDict):
    place: Place | None
    fetched: float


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
            "https://places.googleapis.com/v1/places:searchNearby",
            json=body,
            headers=headers,
            timeout=ClientTimeout(total=15),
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
    "PlaceCache",
    "PlaceFinder",
    "PlacesClient",
]
