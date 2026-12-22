"""Structured JSON audit logging with strict redaction of secrets, tokens, and prompts."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("twiggy.audit")

_FORBIDDEN_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "password",
        "password_hash",
        "token",
        "raw_token",
        "access_token",
        "prompt",
        "system_prompt",
        "messages",
        "content",
    }
)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, dict):
        return _sanitize_fields(value)
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_value(item) for item in value]
    return value


def _sanitize_fields(fields: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in fields.items():
        if isinstance(key, str) and key.lower() in _FORBIDDEN_KEYS:
            clean[key] = "[REDACTED]"
        else:
            clean[key] = _sanitize_value(value)
    return clean


def log_event(event: str, *, level: int = logging.INFO, **fields: Any) -> None:
    """Emit a single-line structured JSON audit record without secrets/prompts/tokens."""
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **_sanitize_fields(fields),
    }
    logger.log(level, json.dumps(record, default=str))
