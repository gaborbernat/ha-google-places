"""Sensor for the requests sent to Google Places this month, so usage can be watched against the free tier."""

from typing import TYPE_CHECKING, override

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_point_in_time

from .const import DOMAIN
from .usage import USAGE_UPDATED, month_start, next_month_start

if TYPE_CHECKING:
    from datetime import datetime

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .entry import GooglePlacesConfigEntry
    from .usage import RequestCounter


# Home Assistant loads the platform by module name, then calls and awaits this with its fixed signature.
async def async_setup_entry(  # ruff: ignore[unused-async]  # simplint: ignore[unused-definition, unexported-public-name]
    hass: HomeAssistant,  # ruff: ignore[unused-function-parameter]  # Home Assistant passes it
    entry: GooglePlacesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([_MonthlyRequestsSensor(entry.entry_id, entry.runtime_data)])


class _MonthlyRequestsSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "monthly_requests"
    _attr_native_unit_of_measurement = "requests"
    _attr_state_class = SensorStateClass.TOTAL
    _attr_should_poll = False

    def __init__(self, entry_id: str, counter: RequestCounter) -> None:
        self._counter = counter
        self._attr_native_value = counter.requests
        self._attr_last_reset = month_start()
        self._attr_unique_id = f"{entry_id}-monthly_requests"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)}, name="Google Places", entry_type=DeviceEntryType.SERVICE
        )

    @override
    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, USAGE_UPDATED, self._refresh))
        self._track_month()

    @callback
    def _refresh(self) -> None:
        self._attr_native_value = self._counter.requests
        self._attr_last_reset = month_start()
        self.async_write_ha_state()

    @callback
    def _track_month(self) -> None:
        self.async_on_remove(async_track_point_in_time(self.hass, self._new_month, next_month_start()))

    @callback
    def _new_month(self, _now: datetime) -> None:
        self._refresh()
        self._track_month()


__all__ = []
