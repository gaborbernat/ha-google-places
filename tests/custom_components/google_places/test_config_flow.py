from http import HTTPStatus
from typing import TYPE_CHECKING, Final

import pytest
from aiohttp import ClientError
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType

from custom_components.google_places.const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowResult
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

_SEARCH_URL: Final[str] = "https://places.googleapis.com/v1/places:searchNearby"


async def test_valid_key_creates_entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.post(_SEARCH_URL, json={})

    result = await submit_key(hass)

    assert (result["type"], result["title"], result["data"]) == (
        FlowResultType.CREATE_ENTRY,
        "Google Places",
        {"api_key": "test-key"},
    )


async def submit_key(hass: HomeAssistant) -> ConfigFlowResult:
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    return await hass.config_entries.flow.async_configure(flow["flow_id"], {"api_key": "test-key"})


@pytest.mark.parametrize(
    ("status", "error"),
    [
        pytest.param(HTTPStatus.BAD_REQUEST, "invalid_api_key", id="unknown-key"),
        pytest.param(HTTPStatus.FORBIDDEN, "invalid_api_key", id="api-disabled"),
        pytest.param(HTTPStatus.INTERNAL_SERVER_ERROR, "cannot_connect", id="server-error"),
    ],
)
async def test_rejected_key_shows_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: HTTPStatus, error: str
) -> None:
    aioclient_mock.post(_SEARCH_URL, status=status)

    result = await submit_key(hass)

    assert (result["type"], result["errors"]) == (FlowResultType.FORM, {"base": error})


@pytest.mark.parametrize(
    "error", [pytest.param(ClientError(), id="network"), pytest.param(TimeoutError(), id="timeout")]
)
async def test_unreachable_google_shows_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, error: Exception
) -> None:
    aioclient_mock.post(_SEARCH_URL, exc=error)

    result = await submit_key(hass)

    assert (result["type"], result["errors"]) == (FlowResultType.FORM, {"base": "cannot_connect"})
