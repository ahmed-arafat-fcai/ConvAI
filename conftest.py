"""Test isolation guard for ConvAI.

Loaded by pytest for any test collection under this repository. It does three
things *before* any application module is imported:

1. Puts the repository root on ``sys.path``.
2. Replaces every credential with a harmless dummy value and disables
   ``python-dotenv`` so the real local ``.env`` is never read into the test
   process.
3. Blocks outbound TCP connections to non-loopback hosts so an accidentally
   unmocked call (Telegram, Gemini, SMTP, PostgreSQL) fails loudly instead of
   performing a real external action.

Loopback connections are allowed because ``asyncio`` on Windows emulates
socket pairs over 127.0.0.1.
"""
from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# --- Dummy environment (placeholders only, never real credentials) ----------
# Telegram tokens are assembled at runtime so no token-shaped literal is stored
# in the repository, while still satisfying python-telegram-bot's format check
# if a test imports a module that constructs `telegram.Bot` at import time.
_DUMMY_TELEGRAM_CUSTOMER_TOKEN = "0" * 9 + ":" + "TEST_ONLY_bot_token_" + "0" * 32
_DUMMY_TELEGRAM_ADMIN_TOKEN = "0" * 9 + ":" + "TEST_ONLY_admin_token_" + "0" * 32

os.environ.update(
    {
        "GOOGLE_API_KEY": "test-only-google-key",
        "LLM_MODEL": "gemini-3.6-flash",
        "LLM_TEMPERATURE": "0.6",
        "POSTGRES_DB_URL": "postgresql://testuser@127.0.0.1:1/convai_test",
        "TELEGRAM_BOT_TOKEN": _DUMMY_TELEGRAM_CUSTOMER_TOKEN,
        "TELEGRAM_ADMIN_BOT_TOKEN": _DUMMY_TELEGRAM_ADMIN_TOKEN,
        "TELEGRAM_ADMIN_CHAT_ID": "0",
        "TELEGRAM_WEBHOOK_SECRET": "",
        "SMTP_SERVER": "",
        "SMTP_PORT": "587",
        "SMTP_USER": "",
        "SMTP_PASSWORD": "",
        "EXECUTIVE_EMAIL_RECIPIENT": "",
        "ESCROW_PAYMENT_NUMBER": "TEST-PAYMENT-NUMBER",
        "LEAD_THREAD_ID": "0",
    }
)

# --- Never read the real local .env during tests ----------------------------
try:
    import dotenv

    dotenv.load_dotenv = lambda *args, **kwargs: False  # type: ignore[assignment]
    import dotenv.main as _dotenv_main

    _dotenv_main.load_dotenv = lambda *args, **kwargs: False  # type: ignore[assignment]
except Exception:  # pragma: no cover - dotenv is a declared dependency
    pass

# --- Offline guard -----------------------------------------------------------
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", ""}
_ORIG_CONNECT = socket.socket.connect
_ORIG_CONNECT_EX = socket.socket.connect_ex


def _external_target(sock: socket.socket, address: object) -> str | None:
    if sock.family not in (socket.AF_INET, socket.AF_INET6):
        return None
    host = address[0] if isinstance(address, tuple) and address else str(address)
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    if host in _LOOPBACK_HOSTS:
        return None
    return host


def _guarded_connect(self: socket.socket, address: object):
    host = _external_target(self, address)
    if host is not None:
        raise RuntimeError(
            f"External network access is disabled during automated tests (target: {host})"
        )
    return _ORIG_CONNECT(self, address)


def _guarded_connect_ex(self: socket.socket, address: object) -> int:
    host = _external_target(self, address)
    if host is not None:
        raise RuntimeError(
            f"External network access is disabled during automated tests (target: {host})"
        )
    return _ORIG_CONNECT_EX(self, address)


socket.socket.connect = _guarded_connect  # type: ignore[assignment]
socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[assignment]
