"""Tests that the secrets are not written to the logs."""

from __future__ import annotations

import json
import logging
from unittest.mock import AsyncMock, patch

from multidict import CIMultiDict
import pytest

from aiosysbus import AIOSysbus
from aiosysbus.redact import MASK, redact, redact_request, redact_response

SECRET = "s3cr3t-value"


def create_resp():
    """Mock aiohttp session request."""
    mock = AsyncMock()
    mock.return_value.headers = CIMultiDict({"Content-Type": "application/json"})
    mock.return_value.status = 200
    return mock


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"old_password": SECRET}, {"old_password": MASK}),
        ({"KeyPassPhrase": SECRET}, {"KeyPassPhrase": MASK}),
        ({"WEPKey": SECRET}, {"WEPKey": MASK}),
        ({"PreSharedKey": SECRET}, {"PreSharedKey": MASK}),
        ({"RadiusSecret": SECRET}, {"RadiusSecret": MASK}),
        ({"contextID": SECRET}, {"contextID": MASK}),
        ({"clientPIN": SECRET}, {"clientPIN": MASK}),
        ({"salt": SECRET}, {"salt": MASK}),
        ({"puk": SECRET}, {"puk": MASK}),
        ({"RegistrationID": SECRET}, {"RegistrationID": MASK}),
        # A secret given as a name and a value
        (
            {"name": "KeyPassPhrase", "value": SECRET},
            {"name": "KeyPassPhrase", "value": MASK},
        ),
        # Credentials in a URL, the rest of the URL is kept
        (
            {"URL": f"ftp://bob:{SECRET}@nas/cfg"},
            {"URL": f"ftp://{MASK}@nas/cfg"},
        ),
        (
            {"urls": [f"see http://bob:a@{SECRET}@nas:80/a and http://nas/b@c"]},
            {"urls": [f"see http://{MASK}@nas:80/a and http://nas/b@c"]},
        ),
        # Values that help to debug are kept
        ({"Key": "00:11:22:33:44:55"}, {"Key": "00:11:22:33:44:55"}),
        ({"ping": 3, "password": None}, {"ping": 3, "password": None}),
        ({"name": "SSID", "value": "home"}, {"name": "SSID", "value": "home"}),
    ],
)
def test_redact(data, expected) -> None:
    """Test only the sensitive values are masked, at any depth."""
    assert redact({"status": [{"wl0": data}]}) == {"status": [{"wl0": expected}]}


@pytest.mark.parametrize(
    "request_data",
    [
        {"method": "getPIN", "parameters": None},
        {"method": "getFirstParameter", "parameters": {"name": "KeyPassPhrase"}},
    ],
)
def test_redact_response_without_key(request_data) -> None:
    """Test a secret returned alone is masked."""
    assert redact_response(request_data, {"status": SECRET}) == MASK


@pytest.mark.parametrize("service", ["Phonebook", "VoiceService.VoiceApplication"])
def test_redact_personal_data(service) -> None:
    """Test the contacts and the calls are masked, not the method called."""
    request = {
        "service": service,
        "method": "get",
        "parameters": {"formattedName": "Jane"},
    }

    assert redact_request(request) == {**request, "parameters": MASK}
    assert redact_response(request, {"status": [{"remoteNumber": "0102"}]}) == MASK


@pytest.mark.asyncio
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_api_call_logs(mock_post, caplog) -> None:
    """Test neither the session token, the parameters nor the response leak."""
    caplog.set_level(logging.DEBUG)
    mock_post.return_value.json.side_effect = [
        {"data": {"contextID": f"token-{SECRET}", "groups": "admin"}},
        {"result": {"status": {"KeyPassPhrase": SECRET, "SSID": "home"}}},
    ]
    api = AIOSysbus("username", f"login-{SECRET}")

    result = await api._auth.post("UserManagement", "addUser", {"password": SECRET})

    # The caller and the Livebox still get the real values.
    assert result["status"]["KeyPassPhrase"] == SECRET
    assert mock_post.call_args.kwargs["json"]["parameters"] == {"password": SECRET}
    assert SECRET not in caplog.text
    assert "DATA:" in caplog.text
    assert "home" in caplog.text


@pytest.mark.asyncio
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_event_logs(mock_post, caplog) -> None:
    """Test the events do not leak a secret."""
    caplog.set_level(logging.DEBUG)
    mock_post.return_value.text.return_value = (
        f'{{"channelid": 7, "events": [{{"KeyPassPhrase": "{SECRET}"}}]}}'
    )
    api = AIOSysbus("username", "password")
    api._auth.session_token = "123456789"

    events = await api.event_channel.async_poll(["NeMo.Intf"])

    assert events == [{"KeyPassPhrase": SECRET}]
    assert SECRET not in caplog.text
    assert "EVENTS <<<" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "handlers",
    [
        ["Phonebook"],
        ["Devices.Device", "VoiceService.VoiceApplication"],
        # An object above or below the service
        ["VoiceService"],
        ["VoiceService.VoiceApplication.CallList"],
        # The channel may still send the events of a previous request
        ["Devices.Device"],
    ],
)
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_event_logs_personal_data(mock_post, handlers, caplog) -> None:
    """Test the events of the contacts and the calls are masked in the logs."""
    caplog.set_level(logging.DEBUG)
    event = {
        "data": {
            "handler": "VoiceService.VoiceApplication",
            "object": {"attributes": {"remoteNumber": "0102030405"}},
        }
    }
    mock_post.return_value.text.return_value = json.dumps(
        {"channelid": 7, "events": [event]}
    )
    api = AIOSysbus("username", "password")
    api._auth.session_token = "123456789"

    assert await api.event_channel.async_poll(handlers) == [event]
    assert "0102030405" not in caplog.text
    assert "'channelid': 7" in caplog.text
