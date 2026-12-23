"""Tests for the event channel."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import aiohttp
from multidict import CIMultiDict
import pytest

from aiosysbus import (
    AIOSysbus,
    HttpRequestFailed,
    RetrieveFailed,
    TimeoutExceededError,
    UnexpectedResponse,
)


def create_resp():
    """Mock aiohttp session request."""
    mock = AsyncMock()
    mock.return_value.headers = CIMultiDict()
    mock.return_value.status = 200
    return mock


def create_api() -> AIOSysbus:
    """Return a client with an open session."""
    api = AIOSysbus("username", "password", verify_tls=False)
    api._auth.session_token = "123456789"
    api._auth._cookies = {"sessid": "abc"}
    return api


HANDLERS = ["Devices.Device"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        '{"channelid": 7, "events": [{"data": {}}]}',
        '{"channelid": 7, "events": [{"data": {}}]}null',
        '{"result": {"channelid": 7, "events": [{"data": {}}]}}\n',
    ],
)
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_poll(mock_post, body) -> None:
    """Test the channel is opened, then reused until the session changes."""
    mock_post.return_value.text.return_value = body
    api = create_api()
    channel = api.event_channel

    assert await channel.async_poll(HANDLERS) == [{"data": {}}]
    assert channel.channel_id == 7
    kwargs = mock_post.call_args.kwargs
    assert kwargs["url"] == api._auth.base_url
    assert kwargs["json"] == {"events": HANDLERS}
    assert kwargs["verify_ssl"] is False
    assert kwargs["headers"] == {
        "Accept": "*/*",
        "Authorization": "X-Sah 123456789",
        "Content-Type": "application/x-sah-event-4-call+json; charset=UTF-8",
        "X-Context": "123456789",
        "Cookie": "sessid=abc",
    }

    await channel.async_poll(HANDLERS)
    assert mock_post.call_args.kwargs["json"] == {"events": HANDLERS, "channelid": 7}

    # An API call renewed the session: the channel is gone with the old one.
    api._auth.session_token = "renewed"
    assert channel.channel_id is None
    await channel.async_poll(HANDLERS)
    assert mock_post.call_args.kwargs["json"] == {"events": HANDLERS}


@pytest.mark.asyncio
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_poll_opens_session(mock_post) -> None:
    """Test a session is opened when there is none."""
    mock_post.return_value.text.return_value = '{"channelid": 7}'
    api = AIOSysbus("username", "password")
    with patch(
        "aiosysbus.auth.Auth.async_get_session_token", return_value=("new", "admin")
    ):
        assert await api.event_channel.async_poll(HANDLERS) == []

    assert mock_post.call_args.kwargs["headers"]["X-Context"] == "new"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body", "exception"),
    [
        (200, '{"errors": [{"error": 13}]}', RetrieveFailed),
        (200, '{"result": {"errors": [{"error": 13}]}}', RetrieveFailed),
        (200, "<html>", UnexpectedResponse),
        (200, "null", UnexpectedResponse),
        (200, "[]", UnexpectedResponse),
        (401, "denied", HttpRequestFailed),
    ],
)
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_poll_refused(mock_post, status, body, exception) -> None:
    """Test an error is raised without retry, and closes only the channel."""
    api = create_api()
    mock_post.return_value.text.return_value = '{"channelid": 7}'
    await api.event_channel.async_poll(HANDLERS)
    mock_post.reset_mock()
    mock_post.return_value.status = status
    mock_post.return_value.text.return_value = body

    with pytest.raises(exception):
        await api.event_channel.async_poll(HANDLERS)

    mock_post.assert_called_once()
    assert api.event_channel.channel_id is None
    assert api._auth.session_token == "123456789"


@pytest.mark.asyncio
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_poll_timeout_keeps_channel(mock_post) -> None:
    """Test a quiet channel times out and stays open."""
    api = create_api()
    mock_post.return_value.text.return_value = '{"channelid": 7}'
    await api.event_channel.async_poll(HANDLERS)

    async def _hang(**kwargs):
        await asyncio.Event().wait()

    mock_post.side_effect = _hang
    with pytest.raises(TimeoutExceededError):
        await api.event_channel.async_poll(HANDLERS, timeout=0.01)

    assert api.event_channel.channel_id == 7


@pytest.mark.asyncio
@patch("aiosysbus.events.EMPTY_RESPONSE_DELAY", 0)
async def test_listen() -> None:
    """Test events reach the callbacks and errors stop the loop."""
    channel = create_api().event_channel
    received = []
    removed = []
    channel.register_callback(received.append)
    channel.register_callback(removed.append)
    channel.unregister_callback(removed.append)

    with (
        patch.object(
            channel,
            "async_poll",
            side_effect=[
                [{"id": 1}, {"id": 2}],
                TimeoutExceededError,
                [],
                [{"id": 3}],
                RetrieveFailed,
            ],
        ),
        pytest.raises(RetrieveFailed),
    ):
        await channel.async_listen(HANDLERS)

    assert received == [{"id": 1}, {"id": 2}, {"id": 3}]
    assert removed == []


@pytest.mark.asyncio
@patch("aiohttp.ClientSession.request")
async def test_listen_cancel(mock_post) -> None:
    """Test a listening task can be cancelled."""
    started = asyncio.Event()

    async def _hang(**kwargs):
        started.set()
        await asyncio.Event().wait()

    mock_post.side_effect = _hang
    task = asyncio.create_task(create_api().event_channel.async_listen(HANDLERS))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_poll_unreachable(mock_post) -> None:
    """Test a connection error."""
    mock_post.side_effect = aiohttp.ClientError

    with pytest.raises(HttpRequestFailed):
        await create_api().event_channel.async_poll(HANDLERS)


@pytest.mark.asyncio
@patch("aiohttp.ClientSession.request", new_callable=create_resp)
async def test_single_session(mock_post) -> None:
    """Test simultaneous requests open only one session."""
    mock_post.return_value.text.return_value = '{"channelid": 7}'
    api = AIOSysbus("username", "password")

    async def _login():
        await asyncio.sleep(0)
        return ("new", "admin")

    with patch(
        "aiosysbus.auth.Auth.async_get_session_token", side_effect=_login
    ) as login:
        await asyncio.gather(
            api.event_channel.async_poll(HANDLERS),
            api.event_channel.async_poll(HANDLERS),
        )

    login.assert_awaited_once()
