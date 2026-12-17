"""config.py - Central configuration loaded from .env."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable
from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")

# --- Gemini LLM Settings ---
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-3.6-flash")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.6"))

# --- Telegram Settings ---
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")
TELEGRAM_ADMIN_BOT_TOKEN = os.getenv("TELEGRAM_ADMIN_BOT_TOKEN", "")
TELEGRAM_ADMIN_CHAT_ID = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "")

# --- Sales operations ---
# Deposit destination shown to customers. Kept out of source so the repository
# can be shared without publishing a real payment identifier.
ESCROW_PAYMENT_NUMBER = os.getenv(
    "ESCROW_PAYMENT_NUMBER", "PAYMENT_NUMBER_NOT_CONFIGURED"
)


def llm_configured() -> bool:
    """التحقق من وجود مفتاح الـ API."""
    return bool(GOOGLE_API_KEY)


def missing_environment(keys: Iterable[str]) -> list[str]:
    """Return required environment keys that are not configured."""
    return [key for key in keys if not os.getenv(key)]


def validate_environment(*, require_database: bool = True) -> None:
    """Fail fast with an actionable message when a process lacks its secrets."""
    required = ["TELEGRAM_BOT_TOKEN", "GOOGLE_API_KEY"]
    if require_database:
        required.append("POSTGRES_DB_URL")
    missing = missing_environment(required)
    if missing:
        raise RuntimeError(
            "Missing required environment variables: " + ", ".join(missing)
        )