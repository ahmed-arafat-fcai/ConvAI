"""followup/broadcast_sender.py - compatibility facade over ``CampaignService``.

A campaign is only sent after HITL approval, only to opted-in contacts, with an
atomic worker claim, per-recipient delivery records and retries. ``BOT_TOKEN``
and ``bot`` remain module attributes; the Telegram client is created lazily and
never at import time.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from convai.composition import build_core_services
from convai.domain.enums import UserRole
from convai.errors import ConvAIError
from convai.integrations.telegram import TelegramMessageSender
from convai.security.rbac import Principal
from convai.settings import get_settings

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
# Legacy patch seam. ``None`` means a sender is created lazily when needed.
bot: Any | None = None
logger = logging.getLogger(__name__)
_ADMIN = Principal(username="legacy-broadcast-sender", role=UserRole.ADMIN)


class _LegacyCampaignSender:
    """CampaignMessageSender that honours the legacy module-level ``bot``."""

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
                logger.warning("Telegram delivery failed for chat %s", chat_id)
                return False
        if self._delegate is None:
            self._delegate = TelegramMessageSender(self._token)
        return await self._delegate.send_message(chat_id, text, parse_mode=parse_mode)


def _services(delay_between_messages: float | None):
    settings = get_settings()
    return build_core_services(
        settings=settings,
        sender=_LegacyCampaignSender(),
        campaign_message_delay_seconds=delay_between_messages,
    )


async def send_campaign_broadcast(
    campaign_id: int, delay_between_messages: float = 0.1
) -> dict[str, Any]:
    """Dispatch an already-approved campaign and return the legacy result dict."""
    try:
        services = _services(delay_between_messages)
    except Exception:
        logger.exception("Campaign service configuration failed")
        return {"success": False, "error": "Campaign service is not configured"}

    try:
        result = await services.campaigns.dispatch_campaign(
            int(campaign_id), principal=_ADMIN
        )
    except ConvAIError as exc:
        logger.warning("Campaign %s was not dispatched: %s", campaign_id, exc.message)
        return {"success": False, "error": exc.message}
    except Exception:
        logger.exception("Campaign %s dispatch failed", campaign_id)
        return {"success": False, "error": "Campaign dispatch failed"}

    logger.info(
        "Campaign %s finished: status=%s sent=%s failed=%s skipped=%s",
        campaign_id,
        result.campaign.status.value,
        result.sent,
        result.failed,
        result.skipped,
    )
    return {
        "success": True,
        "campaign_id": int(campaign_id),
        "status": result.campaign.status.value,
        "sent": result.sent,
        "failed": result.failed,
        "skipped": result.skipped,
    }


__all__ = [
    "BOT_TOKEN",
    "bot",
    "send_campaign_broadcast",
]
