"""Shared fixtures: a fake Blue Iris server and a config entry factory."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMockResponse,
)

from custom_components.blueiris.helpers.const import (
    CONF_ALLOWED_CAMERA,
    DOMAIN,
)

CAMERA_ID = "driveway"
CONNECTION = {
    CONF_HOST: "blueiris.test",
    # Not the default port, so that code which ignores the given one is noticed.
    CONF_PORT: 8181,
    CONF_SSL: False,
    CONF_VERIFY_SSL: False,
    CONF_USERNAME: "blueiris-user",
    CONF_PASSWORD: "blueiris-pass",
}
SESSION_ID = "fake-session"
# MD5 of "<username>:<SESSION_ID>:<password>" for the values above.
LOGIN_RESPONSE = "c3ea5b0d12760ca9e6e8b81060611235"


@pytest.fixture(autouse=True)
def custom_integrations(request):
    """Let Home Assistant load the integration from this repository."""
    # enable_custom_integrations sets up hass. The fake server has to come first,
    # so that it is torn down last and sees what unloading sends.
    if "blue_iris" in request.fixturenames:
        request.getfixturevalue("blue_iris")
    request.getfixturevalue("enable_custom_integrations")


class FakeBlueIris:
    """Answer the JSON API from attributes a test can change at any time."""

    def __init__(self) -> None:
        self.login_data: dict[str, Any] = {
            "system name": "Test Server",
            "version": "5.9.9.1",
            "admin": True,
            "profiles": ["Inactive", "Home", "Away"],
            "schedules": ["Default", "Vacation"],
        }
        self.status: dict[str, Any] = {
            "profile": 1,
            "schedule": "Default",
            "uptime": "1:02:03:04",
        }
        self.cameras: list[dict[str, Any]] = [
            {
                "optionValue": CAMERA_ID,
                "optionDisplay": "Driveway",
                "type": 4,
                "isOnline": True,
                "isEnabled": True,
            }
        ]
        # Full reply bodies by command, used instead of the defaults.
        self.replies: dict[str, dict[str, Any]] = {}
        self.unexpected: list[dict[str, Any]] = []

    async def handle(self, method, url, data) -> AiohttpClientMockResponse:
        """Reply to one POST according to its command."""
        # The mock matches URLs without looking at the port.
        if url.port != CONNECTION[CONF_PORT]:
            self.unexpected.append({**data, "port": url.port})
            reply = {"result": "fail", "data": {"reason": "wrong port"}}
        else:
            reply = self._reply(data)
        return AiohttpClientMockResponse(method, url, json=reply)

    def _reply(self, data: dict[str, Any]) -> dict[str, Any]:
        cmd = data.get("cmd")
        if cmd in self.replies:
            return self.replies[cmd]
        if cmd == "login":
            if "response" not in data:
                return {"result": "fail", "session": SESSION_ID}
            if data["response"] != LOGIN_RESPONSE:
                return {"result": "fail", "data": {"reason": "wrong response"}}
            return {"result": "success", "session": SESSION_ID, "data": self.login_data}
        if cmd == "status":
            return {"result": "success", "data": self.status}
        if cmd == "camlist":
            return {"result": "success", "data": self.cameras}
        # Raising here would be swallowed and retried by the API client.
        self.unexpected.append(data)
        return {"result": "fail", "data": {"reason": "unexpected command"}}


@pytest.fixture
def blue_iris(aioclient_mock):
    """Serve a healthy fake Blue Iris server."""
    server = FakeBlueIris()
    aioclient_mock.post(
        f"http://{CONNECTION[CONF_HOST]}:{CONNECTION[CONF_PORT]}/json",
        side_effect=server.handle,
    )
    yield server
    assert not server.unexpected, "the fake server has no reply for these requests"


@pytest.fixture
def create_entry():
    """Build a config entry for the fake server."""

    def _create(options: dict[str, Any] | None = None) -> MockConfigEntry:
        return MockConfigEntry(
            domain=DOMAIN,
            # Not the default name, which setup would replace and then reload.
            title="Test Entry",
            data=CONNECTION,
            options={CONF_ALLOWED_CAMERA: [CAMERA_ID], **(options or {})},
        )

    return _create
