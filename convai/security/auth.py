"""Authentication primitives (offline/testable).

Uses bcrypt for password hashing and HMAC-SHA256 signed session tokens.
No external identity provider is required.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import bcrypt

from convai.domain.enums import UserRole
from convai.errors import AuthenticationError, ConfigurationError
from convai.security.rbac import Principal, principal_for_role


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("password must not be empty")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def sign_session(payload: dict[str, Any], *, secret: str, ttl_seconds: int) -> str:
    if not secret or len(secret) < 16:
        raise ConfigurationError("Session secret is not configured")
    now = int(time.time())
    body = {
        **payload,
        "iat": now,
        "exp": now + int(ttl_seconds),
    }
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).digest()
    return f"{_b64(raw)}.{_b64(sig)}"


def verify_session(token: str, *, secret: str) -> dict[str, Any]:
    if not token or "." not in token:
        raise AuthenticationError("Invalid session token")
    try:
        raw_b64, sig_b64 = token.split(".", 1)
        raw = _unb64(raw_b64)
        expected = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(sig_b64)):
            raise AuthenticationError("Invalid session signature")
        payload = json.loads(raw.decode("utf-8"))
    except AuthenticationError:
        raise
    except Exception as exc:
        raise AuthenticationError("Invalid session token") from exc
    exp = int(payload.get("exp") or 0)
    if exp < int(time.time()):
        raise AuthenticationError("Session expired")
    return payload


def principal_from_session(payload: dict[str, Any]) -> Principal:
    username = str(payload.get("sub") or payload.get("username") or "").strip()
    role_name = str(payload.get("role") or UserRole.VIEWER.value).strip().lower()
    if not username:
        raise AuthenticationError("Invalid session principal")
    try:
        return principal_for_role(username, role_name, session_id=payload.get("sid"))
    except Exception as exc:
        raise AuthenticationError("Invalid session role") from exc
