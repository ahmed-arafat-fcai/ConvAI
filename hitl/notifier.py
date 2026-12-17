"""hitl/notifier.py - compatibility facade over ``convai.integrations.telegram``.

No ``telegram.Bot`` is created at import time. ``BOT_TOKEN``, ``ADMIN_CHAT_ID``
and ``bot`` remain module attributes so legacy scripts/tests can patch them.
All dynamic values passed to ``send_simple_alert`` / ``send_action_request`` are
treated as plain text and HTML-escaped before delivery.
"""
from __future__ import annotations

import html
import logging
import os
from typing import Any

from convai.integrations.telegram import TelegramActionNotifier, default_bot_factory
from convai.settings import get_settings

BOT_TOKEN = os.getenv("TELEGRAM_ADMIN_BOT_TOKEN")
ADMIN_CHAT_ID = os.getenv("TELEGRAM_ADMIN_CHAT_ID")
# Legacy patch seam. When left as ``None`` the bot is created lazily on first
# send (only if a token is configured).
bot: Any | None = None
logger = logging.getLogger(__name__)


def _build_notifier() -> TelegramActionNotifier:
    settings = get_settings()
    token = BOT_TOKEN if BOT_TOKEN is not None else settings.telegram_admin_bot_token
    chat_id = ADMIN_CHAT_ID if ADMIN_CHAT_ID is not None else settings.telegram_admin_chat_id

    def _factory(resolved_token: str) -> Any:
        if bot is not None:
            return bot
        return default_bot_factory(resolved_token)

    return TelegramActionNotifier(
        token or "",
        chat_id or "",
        admin_chat_ids=settings.telegram_admin_chat_ids,
        admin_user_ids=settings.telegram_admin_user_ids,
        bot_factory=_factory,
    )


async def send_simple_alert(message_text: str) -> bool:
    """Send a plain-text alert to the admin chat (HTML-escaped here)."""
    safe_text = html.escape(str(message_text or ""), quote=False)
    return await _build_notifier().send_simple_alert(safe_text)


async def send_action_request(
    action_id: int,
    action_type: str,
    title: str,
    details: str,
    proposed_response: str | None = None,
) -> bool:
    """Send an interactive approval request; all fields are HTML-escaped."""
    return await _build_notifier().send_action_request(
        action_id,
        action_type,
        title,
        details,
        proposed_response,
    )


__all__ = [
    "ADMIN_CHAT_ID",
    "BOT_TOKEN",
    "bot",
    "send_action_request",
    "send_simple_alert",
]
