from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .secret_store import get_secret


# These names are deliberately kept in one place so every response and error
# path applies the same redaction policy.  The values are never returned.
SECRET_NAMES = frozenset(
    {
        "REINFOLIB_API_KEY",
        "MLIT_API_KEY",
        "NTA_APP_ID",
        "NTA_APPLICATION_ID",
        "DOBOX_CLIENT_ID",
        "DOBOX_CLIENT_SECRET",
        "DOBOX_USERNAME",
        "DOBOX_PASSWORD",
        "DOBOX_ALT_USERNAME",
        "DOBOX_ALT_PASSWORD",
        "DOBOX_ALT_CLIENT_ID",
        "DOBOX_ALT_CLIENT_SECRET",
        "DOBOX_WEB_USERNAME",
        "DOBOX_WEB_PASSWORD",
        "DOBOX_ACCESS_TOKEN",
        "ESTAT_APP_ID",
        "EKISPERT_API_KEY",
        "JAPANPOST_CLIENT_ID",
        "JAPANPOST_CLIENT_SECRET",
        "GSPACE_API_TOKEN",
        "YAHOO_CLIENT_ID",
        "MCP_SHARED_SECRET",
        "REA_MCP_MASTER_KEY",
        "REA_MCP_SETUP_TOKEN",
    }
)

SENSITIVE_FIELD_NAMES = frozenset(
    {
        "api_key",
        "apikey",
        "application_id",
        "app_id",
        "secret_key",
        "client_id",
        "client_secret",
        "password",
        "access_token",
        "refresh_token",
        "token",
        "setup_token",
        "authorization",
    }
)


def secret_values() -> list[str]:
    values: list[str] = []
    for name in SECRET_NAMES:
        value = os.getenv(name, "").strip()
        if not value:
            try:
                value = get_secret(name)
            except Exception:  # pragma: no cover - defensive during startup
                value = ""
        # One-character values such as DoboX's client id are protected by
        # field-level masking, but replacing them globally would corrupt
        # harmless status codes and ordinary prose (for example HTTP 400).
        if value and len(value) >= 3 and value not in values:
            values.append(value)
    return values


def redact_text(value: str) -> str:
    text = str(value)
    for secret in secret_values():
        text = text.replace(secret, "***")
    return text


def redact_object(value: Any) -> Any:
    """Recursively remove credential fields and credential values from output."""
    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        for key, item in value.items():
            normalized = str(key).lower().replace("-", "_")
            if normalized in SENSITIVE_FIELD_NAMES or any(
                marker in normalized
                for marker in ("client_secret", "access_token", "refresh_token", "password")
            ):
                result[key] = "***"
            else:
                result[key] = redact_object(item)
        return result
    if isinstance(value, list):
        return [redact_object(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_object(item) for item in value)
    if isinstance(value, str):
        return redact_text(value)
    return value


def safe_error(exc: BaseException, *, default: str = "request failed") -> str:
    """Return a short client-safe error without request URLs or secret values."""
    message = redact_text(str(exc)).strip()
    if not message:
        message = default
    return message[:500]


def public_endpoint(value: str) -> str:
    """Keep only the non-sensitive origin/path of a configured endpoint."""
    try:
        parts = urlsplit(value)
        if not parts.scheme or not parts.netloc:
            return "configured"
        return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))
    except ValueError:
        return "configured"
