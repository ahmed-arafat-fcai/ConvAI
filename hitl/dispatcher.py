"""hitl/dispatcher.py - compatibility facade over ``HitlService``.

Approved responses go through the canonical service state machine
(``approved_pending_dispatch -> dispatched | dispatch_failed``). The customer
sender is created lazily; ``BOT_TOKEN``, ``POSTGRES_DB_URL`` and ``bot`` remain
module attributes for legacy patch seams.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from convai.compat import run_sync
from convai.composition import build_core_services
from convai.domain.enums import HitlStatus, UserRole
from convai.integrations.telegram import TelegramMessageSender
from convai.security.rbac import Principal
from convai.settings import get_settings

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL")
# Legacy patch seam. ``None`` means a sender is created lazily when needed.
bot: Any | None = None
logger = logging.getLogger(__name__)

_LEGACY_ADMIN = Principal(username="legacy-dispatcher", role=UserRole.ADMIN)


def get_db_connection():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for HITL operations")
    import psycopg

    return psycopg.connect(POSTGRES_DB_URL)


class _LegacySender:
    """MessageSender that honours the legacy module-level ``bot`` seam."""

    def __init__(self) -> None:
        settings = get_settings()
        token = BOT_TOKEN if BOT_TOKEN is not None else settings.telegram_bot_token
        self._token = str(token or "").strip()
        self._delegate: TelegramMessageSender | None = None

    async def send_message(
        self, chat_id: str | int, text: str, *, parse_mode: str | None = None
    ) -> bool:
        if bot is not None:
            try:
                kwargs: dict[str, Any] = {"chat_id": chat_id, "text": str(text)}
                if parse_mode:
                    kwargs["parse_mode"] = parse_mode
                await bot.send_message(**kwargs)
                return True
            except Exception:
                logger.exception("Approved response dispatch failed")
                return False
        if self._delegate is None:
            self._delegate = TelegramMessageSender(self._token)
        return await self._delegate.send_message(chat_id, text, parse_mode=parse_mode)


def _services():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for HITL operations")
    return build_core_services(dsn=POSTGRES_DB_URL, sender=_LegacySender())


async def dispatch_approved_response(action_id: int, final_response: str) -> bool:
    """Approve + dispatch an action through the canonical HITL workflow."""
    try:
        services = _services()
        updated = await services.hitl.approve(
            int(action_id), _LEGACY_ADMIN, final_response=final_response
        )
    except Exception:
        logger.exception("Approved response dispatch failed for action %s", action_id)
        return False
    if updated.status == HitlStatus.DISPATCHED:
        logger.info("Dispatched approved response to %s", updated.thread_id)
        return True
    logger.error(
        "HITL action %s was not dispatched (status=%s)",
        action_id,
        updated.status.value,
    )
    return False


async def _load_history(thread_id: str, limit: int) -> list[tuple[Any, ...]]:
    services = _services()
    actions = await services.hitl.list_actions(
        {HitlStatus.APPROVED, HitlStatus.MODIFIED, HitlStatus.DISPATCHED}
    )
    rows = [
        (action.action_type, action.input_payload, action.final_response, action.created_at)
        for action in actions
        if str(action.thread_id) == str(thread_id)
    ]
    rows.sort(key=lambda row: row[3], reverse=True)
    return rows[: max(0, int(limit))]


def get_customer_context_history(thread_id: str, limit: int = 5) -> list[tuple[Any, ...]]:
    """Return recent resolved HITL interactions for a customer thread."""
    return run_sync(_load_history(thread_id, limit))


__all__ = [
    "BOT_TOKEN",
    "POSTGRES_DB_URL",
    "bot",
    "dispatch_approved_response",
    "get_customer_context_history",
    "get_db_connection",
]
