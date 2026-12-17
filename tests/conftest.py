from typing import TYPE_CHECKING

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.google_places.const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
    from pytest_homeassistant_custom_component.typing import MockHAClientWebSocket, WebSocketGenerator


@pytest.fixture(autouse=True)  # ruff: ignore[pytest-fixture-autouse]  # Home Assistant loads custom integrations only with this fixture active
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    pass


@pytest.fixture
async def entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> MockConfigEntry:  # ruff: ignore[unused-function-parameter]  # the integration keeps the session it gets at setup, so the mock must exist first
    config_entry = MockConfigEntry(domain=DOMAIN, data={"api_key": "test-key"})
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry


@pytest.fixture
async def ws_client(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> MockHAClientWebSocket:
    return await hass_ws_client(hass)
