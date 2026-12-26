"""Event channel of the Livebox.

The Livebox pushes its events through HTTP long polling on the same URL as the
API calls, not through a WebSocket.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import logging
import socket
from typing import TYPE_CHECKING, Any

from aiohttp import ClientError

from .exceptions import (
    HttpRequestFailed,
    RetrieveFailed,
    TimeoutExceededError,
    UnexpectedResponse,
)
from .redact import redact_events

if TYPE_CHECKING:
    from .auth import Auth

_LOGGER = logging.getLogger(__name__)
CONTENT_TYPE = "application/x-sah-event-4-call+json; charset=UTF-8"
POLL_TIMEOUT = 30
# Pause after a response without event, in case the livebox does not hold it.
EMPTY_RESPONSE_DELAY = 1


class EventChannel:
    """Receive the events of the Livebox.

    The session (token, cookies) is the one of the API calls, held by Auth.
    """

    def __init__(self, auth: Auth) -> None:
        """Init."""
        self._auth = auth
        self._channel_id: int | None = None
        self._channel_token: str | None = None
        self._callbacks: list[Callable[[dict[str, Any]], None]] = []

    @property
    def channel_id(self) -> int | None:
        """Return the current channel, None when it is not open.

        A channel is lost when the session it belongs to is renewed.
        """
        if self._channel_token != self._auth.session_token:
            return None
        return self._channel_id

    def reset(self) -> None:
        """Forget the channel, the next request opens a new one."""
        self._channel_id = None
        self._channel_token = None

    async def async_poll(
        self, handlers: list[str], timeout: float = POLL_TIMEOUT
    ) -> list[dict[str, Any]]:
        """Send one long polling request and return the events received.

        Arguments:
            handlers: objects to listen to, e.g. ["Devices.Device"]
            timeout: seconds to wait for a response

        Raises TimeoutExceededError when nothing is received in time, which is
        expected on a quiet network. The channel is kept in that case, and
        forgotten on any other error. Nothing is retried.

        """
        try:
            return await self._async_poll(handlers, timeout)
        except HttpRequestFailed:
            self.reset()
            raise

    async def _async_poll(
        self, handlers: list[str], timeout: float
    ) -> list[dict[str, Any]]:
        """Send the request and decode the response."""
        headers = await self._auth.async_get_session_headers()
        token = self._auth.session_token
        headers.update(
            {
                "Accept": "*/*",
                "Authorization": f"X-Sah {token}",
                "Content-Type": CONTENT_TYPE,
            }
        )
        payload: dict[str, Any] = {"events": handlers}
        if channel_id := self.channel_id:
            payload["channelid"] = channel_id

        # CancelledError is not caught: a listening task must stay cancellable.
        _LOGGER.debug("EVENTS >>> %s", payload)
        try:
            async with asyncio.timeout(timeout):
                response = await self._auth.session.request(
                    method="post",
                    url=self._auth.base_url,
                    json=payload,
                    headers=headers,
                    verify_ssl=self._auth.verify_tls,
                )
                body = await response.text()
        except TimeoutError as error:
            raise TimeoutExceededError(
                "No event received before the timeout"
            ) from error
        except (ClientError, socket.gaierror) as error:
            raise HttpRequestFailed(
                "Error occurred while communicating with Livebox"
            ) from error

        if response.status >= 400:
            raise HttpRequestFailed(body)

        # The livebox may append "null" to the JSON document.
        try:
            data = json.loads(body.strip().removesuffix("null"))
        except ValueError as error:
            raise UnexpectedResponse("Invalid JSON in the event response") from error

        result = data.get("result", data) if isinstance(data, dict) else None
        if not isinstance(result, dict):
            raise UnexpectedResponse("Unexpected event response")
        if errors := result.get("errors") or data.get("errors"):
            raise RetrieveFailed(errors)

        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug("EVENTS <<< %s", redact_events(handlers, result))
        self._channel_id = result.get("channelid")
        self._channel_token = token
        return result.get("events") or []

    async def async_listen(
        self, handlers: list[str], timeout: float = POLL_TIMEOUT
    ) -> None:
        """Listen until cancelled, and give each event to the callbacks.

        Errors other than a quiet channel are raised: the caller decides when
        to listen again.
        """
        while True:
            try:
                events = await self.async_poll(handlers, timeout)
            except TimeoutExceededError:
                continue
            for event in events:
                self._run_callbacks(event)
            if not events:
                await asyncio.sleep(EMPTY_RESPONSE_DELAY)

    def register_callback(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Register a function called with each event."""
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def unregister_callback(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Unregister a function called with each event."""
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    def _run_callbacks(self, event: dict[str, Any]) -> None:
        """Give an event to the registered functions."""
        for callback in list(self._callbacks):
            callback(event)
