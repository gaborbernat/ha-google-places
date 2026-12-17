"""Count of requests sent to Google Places this calendar month, kept in Home Assistant storage."""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, TypedDict

from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

USAGE_UPDATED: Final[str] = "google_places_usage_updated"


class RequestCounter:
    def __init__(self, hass: HomeAssistant, store: Store[_Usage], usage: _Usage) -> None:
        self._hass = hass
        self._store = store
        self._usage = usage

    @classmethod
    async def load(cls, hass: HomeAssistant) -> RequestCounter:
        store: Store[_Usage] = Store(hass, 1, "google_places.usage")
        return cls(hass, store, await store.async_load() or _Usage(month="", requests=0))

    async def count(self) -> None:
        self._usage = _Usage(month=_month_key(), requests=self.requests + 1)
        async_dispatcher_send(self._hass, USAGE_UPDATED)
        # Saved on every request: a delayed save loses a burst to a crash, and an under-count hides a bill.
        await self._store.async_save(self._usage)

    @property
    def requests(self) -> int:
        return self._usage["requests"] if self._usage["month"] == _month_key() else 0


class _Usage(TypedDict):
    month: str
    requests: int


def _month_key() -> str:
    return dt_util.now().strftime("%Y-%m")


def next_month_start() -> datetime:
    return dt_util.start_of_local_day((month_start().date() + timedelta(days=32)).replace(day=1))


def month_start() -> datetime:
    return dt_util.start_of_local_day(dt_util.now().date().replace(day=1))


__all__ = [
    "USAGE_UPDATED",
    "RequestCounter",
    "month_start",
    "next_month_start",
]
