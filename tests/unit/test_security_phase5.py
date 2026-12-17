from __future__ import annotations

import pytest

from convai.errors import AuthenticationError, RateLimitError
from convai.security.auth import (
    hash_password,
    principal_from_session,
    sign_session,
    verify_password,
    verify_session,
)
from convai.security.rate_limit import InMemoryRateLimiter


def test_password_hash_and_verify():
    hashed = hash_password("secret-pass-123")
    assert hashed != "secret-pass-123"
    assert verify_password("secret-pass-123", hashed) is True
    assert verify_password("wrong", hashed) is False
    assert verify_password("", hashed) is False


def test_signed_session_round_trip_and_expiry():
    token = sign_session({"sub": "admin", "role": "admin"}, secret="x" * 32, ttl_seconds=60)
    payload = verify_session(token, secret="x" * 32)
    assert payload["sub"] == "admin"
    principal = principal_from_session(payload)
    assert principal.username == "admin"
    assert principal.role.value == "admin"

    with pytest.raises(AuthenticationError):
        verify_session(token, secret="y" * 32)

    expired = sign_session({"sub": "admin", "role": "admin"}, secret="x" * 32, ttl_seconds=-1)
    with pytest.raises(AuthenticationError):
        verify_session(expired, secret="x" * 32)


def test_rate_limiter_blocks_after_limit():
    limiter = InMemoryRateLimiter(limit_per_minute=2)
    limiter.check("ip:1")
    limiter.check("ip:1")
    with pytest.raises(RateLimitError):
        limiter.check("ip:1")
    # different key is independent
    limiter.check("ip:2")
