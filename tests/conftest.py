"""Shared fixtures for the safe automated test suite.

Network blocking, dummy credentials and dotenv isolation live in the repository
root `conftest.py`, so they are active before any application import.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def clean_webhook_state():
    """Reset webhook module-level state before and after a test."""
    import webhook.main as web

    web._seen.clear()
    web._chat_locks.clear()
    web.sessions.clear()
    yield web
    web._seen.clear()
    web._chat_locks.clear()
    web.sessions.clear()
