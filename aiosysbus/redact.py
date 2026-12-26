"""Mask the sensitive values before they are written to the logs."""

from __future__ import annotations

import re
from typing import Any

MASK = "**REDACTED**"

# The key "Key" alone is not masked: the Livebox uses it for MAC addresses.
_SENSITIVE_NAME = re.compile(
    r"passw|passphrase|passwd|secret|token|credential|contextid|sessid"
    r"|cookie|authorization|psk|(?:wep|shared|private|encryption)_?key|pin$"
    r"|^salt$|^puk$|registrationid",
    re.IGNORECASE,
)


# Contacts and call list: personal data, whatever the key.
_PERSONAL_SERVICES = ("Phonebook", "VoiceService.VoiceApplication")


def is_sensitive(name: Any) -> bool:
    """Return True when a key, parameter or method name refers to a secret."""
    return isinstance(name, str) and _SENSITIVE_NAME.search(name) is not None


def redact(data: Any) -> Any:
    """Return a copy of data with the sensitive values masked."""
    if isinstance(data, dict):
        # NeMo parameters are given as {"name": "KeyPassPhrase", "value": "..."}
        named_secret = any(
            is_sensitive(value)
            for key, value in data.items()
            if isinstance(key, str) and key.lower() == "name"
        )
        return {
            key: _mask(value)
            if is_sensitive(key)
            or (named_secret and isinstance(key, str) and key.lower() == "value")
            else redact(value)
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [redact(item) for item in data]
    return data


def redact_request(request: dict[str, Any] | None) -> Any:
    """Return a copy of a request with the sensitive values masked."""
    if request and request.get("service") in _PERSONAL_SERVICES:
        return {**request, "parameters": _mask(request.get("parameters"))}
    return redact(request)


def redact_response(request: dict[str, Any] | None, response: Any) -> Any:
    """Return a copy of a response with the sensitive values masked.

    Some calls return the secret alone, without a key that tells what it is
    (e.g. getPIN): the whole response is masked when the request asks for one,
    or when it is sent to a service that holds personal data.
    """
    request = request or {}
    if request.get("service") in _PERSONAL_SERVICES:
        return MASK
    parameters = request.get("parameters")
    name = parameters.get("name") if isinstance(parameters, dict) else None
    if is_sensitive(request.get("method")) or is_sensitive(name):
        return MASK
    return redact(response)


def _mask(value: Any) -> Any:
    """Mask a value, but keep the ones that only tell whether it is set."""
    return value if value is None or isinstance(value, bool) else MASK
