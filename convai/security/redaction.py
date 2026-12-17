"""Secret and PII redaction helpers for logs, audit payloads and errors."""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

REDACTED = "[REDACTED]"

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Google / Gemini API keys and similar sk- style tokens
    (re.compile(r"AIza[0-9A-Za-z_\-]{16,}"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"), REDACTED),
    # Telegram bot tokens (digits:token)
    (re.compile(r"\b\d{6,12}:[A-Za-z0-9_\-]{20,}\b"), REDACTED),
    # Credentials embedded in database / broker URLs
    (re.compile(r"(?i)((?:postgres(?:ql)?|redis|amqp|mysql)://[^:/\s]+:)([^@\s]+)(@)"), r"\1" + REDACTED + r"\3"),
    # Bearer tokens / Authorization headers
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]{8,}"), r"\1" + REDACTED),
    # Common secret assignments in free text / tracebacks
    (
        re.compile(
            r"(?i)\b(api[_-]?key|token|secret|password|passwd|pwd)\s*[:=]\s*[^\s,;\"']+"
        ),
        lambda match: f"{match.group(1)}={REDACTED}",
    ),
    # Email addresses (PII)
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), REDACTED),
    # Egyptian mobile numbers (01xxxxxxxxx) and generic long digit account-like ids
    (re.compile(r"(?<!\d)01[0125]\d{8}(?!\d)"), REDACTED),
    # Redact long digit sequences that look like chat ids / account numbers, but
    # keep the last four digits for correlation where useful.
    (re.compile(r"(?<!\d)(\d{3})\d{5,}(\d{3})(?!\d)"), r"\1***\2"),
)


def _secret_values(extra_secrets: Iterable[str] | None) -> list[str]:
    if not extra_secrets:
        return []
    values = [str(item) for item in extra_secrets if item and len(str(item)) >= 4]
    # Longest first so a token containing another value is fully replaced.
    return sorted(set(values), key=len, reverse=True)


def redact_text(text: str, *, extra_secrets: Iterable[str] | None = None) -> str:
    """Return ``text`` with tokens, credentials and common PII masked."""
    if not text:
        return text
    result = str(text)
    for secret in _secret_values(extra_secrets):
        result = result.replace(secret, REDACTED)
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact_mapping(
    data: dict[str, Any],
    *,
    extra_secrets: Iterable[str] | None = None,
    sensitive_keys: frozenset[str] = frozenset(
        {
            "password",
            "passwd",
            "pwd",
            "secret",
            "token",
            "api_key",
            "authorization",
            "cookie",
            "session_secret",
            "password_hash",
            "postgres_db_url",
            "sender_account",
            "receiver_account",
        }
    ),
) -> dict[str, Any]:
    """Recursively redact a mapping for logs/audit payloads."""
    result: dict[str, Any] = {}
    for key, value in data.items():
        lowered = str(key).lower()
        if lowered in sensitive_keys or any(marker in lowered for marker in ("password", "secret", "token")):
            result[str(key)] = REDACTED
        elif isinstance(value, dict):
            result[str(key)] = redact_mapping(
                value, extra_secrets=extra_secrets, sensitive_keys=sensitive_keys
            )
        elif isinstance(value, (list, tuple)):
            result[str(key)] = [
                redact_mapping(item, extra_secrets=extra_secrets, sensitive_keys=sensitive_keys)
                if isinstance(item, dict)
                else redact_text(str(item), extra_secrets=extra_secrets)
                for item in value
            ]
        elif isinstance(value, str):
            result[str(key)] = redact_text(value, extra_secrets=extra_secrets)
        else:
            result[str(key)] = value
    return result


__all__ = ["REDACTED", "redact_mapping", "redact_text"]
