"""
Provides authentication and raw access to Livebox.
"""

from .aiosysbus import AIOSysbus
from .events import EventChannel
from .exceptions import (
    AiosysbusException,
    AuthenticationFailed,
    HttpRequestFailed,
    InsufficientPermissionsError,
    RetrieveFailed,
    TimeoutExceededError,
    UnexpectedResponse,
)

__all__ = [
    "AIOSysbus",
    "AiosysbusException",
    "AuthenticationFailed",
    "EventChannel",
    "HttpRequestFailed",
    "InsufficientPermissionsError",
    "RetrieveFailed",
    "TimeoutExceededError",
    "UnexpectedResponse",
]
