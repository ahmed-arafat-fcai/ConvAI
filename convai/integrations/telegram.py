"""Telegram adapters for admin notifications and customer messages.

Design notes:
- no ``Bot`` client is created at import time; the client is created lazily on
  the first send and only when a token is configured;
- all dynamic values placed into HTML messages are escaped;
- the admin bot only accepts updates from configured admin chats/users
  (``TELEGRAM_ADMIN_CHAT_ID``, ``TELEGRAM_ADMIN_CHAT_IDS``,
  ``TELEGRAM_ADMIN_USER_IDS``); an empty allow-list denies everything;
- failures are logged without secrets and returned as ``False``.
"""
from __future__ import annotations

import html
import logging
import re
from collections.abc import Callable
from typing import Any

from convai.domain.models import HitlAction

logger = logging.getLogger(__name__)

_ID_SPLIT = re.compile(r"[\s,;]+")

_ACTION_TITLES = {
    "new_question": "استفسار عميل جديد يتطلب الاعتماد",
    "broadcast_campaign": "حملة تسويقية بانتظار الاعتماد",
    "objection": "اعتراض عميل بانتظار المراجعة",
    "escalation": "محادثة محوّلة لموظف بشري",
}


def parse_id_set(raw: str | None) -> frozenset[str]:
    """Parse a comma/space separated list of Telegram ids."""
    return frozenset(part for part in _ID_SPLIT.split(str(raw or "").strip()) if part)


def default_bot_factory(token: str) -> Any:
    from telegram import Bot

    return Bot(token=token)


class TelegramMessageSender:
    """Customer-facing Telegram sender implementing ``MessageSender``.

    Structurally also satisfies ``CampaignMessageSender``.
    """

    def __init__(
        self,
        token: str,
        *,
        bot_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._token = str(token or "").strip()
        self._bot_factory = bot_factory or default_bot_factory
        self._bot: Any | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self._token)

    def _get_bot(self) -> Any | None:
        if self._bot is None and self._token:
            self._bot = self._bot_factory(self._token)
        return self._bot

    async def send_message(
        self, chat_id: str | int, text: str, *, parse_mode: str | None = None
    ) -> bool:
        bot = self._get_bot()
        if bot is None or not str(chat_id).strip():
            logger.error("Telegram customer sender is not configured")
            return False
        kwargs: dict[str, Any] = {"chat_id": chat_id, "text": str(text)}
        if parse_mode:
            kwargs["parse_mode"] = parse_mode
        try:
            await bot.send_message(**kwargs)
            return True
        except Exception:
            # Never log message bodies or tokens here.
            logger.exception("Telegram customer message delivery failed")
            return False


class TelegramActionNotifier:
    """Admin notifications implementing ``ActionNotifier``.

    Also owns the admin update allow-list used by the legacy admin bot.
    """

    def __init__(
        self,
        token: str,
        admin_chat_id: str,
        *,
        admin_chat_ids: str = "",
        admin_user_ids: str = "",
        bot_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._token = str(token or "").strip()
        self._admin_chat_id = str(admin_chat_id or "").strip()
        self._bot_factory = bot_factory or default_bot_factory
        self._bot: Any | None = None
        allowed_chats = set(parse_id_set(admin_chat_ids))
        if self._admin_chat_id:
            allowed_chats.add(self._admin_chat_id)
        self._allowed_chat_ids = frozenset(allowed_chats)
        self._allowed_user_ids = parse_id_set(admin_user_ids)

    @property
    def admin_chat_id(self) -> str:
        return self._admin_chat_id

    @property
    def allowed_chat_ids(self) -> frozenset[str]:
        return self._allowed_chat_ids

    @property
    def allowed_user_ids(self) -> frozenset[str]:
        return self._allowed_user_ids

    def is_configured(self) -> bool:
        return bool(self._token and self._admin_chat_id)

    def is_authorized_update(self, *, chat_id: object = None, user_id: object = None) -> bool:
        """Check an incoming admin-bot update against the configured allow-list.

        Fail-closed: when no admin chats/users are configured nobody is allowed.
        """
        if not self._allowed_chat_ids and not self._allowed_user_ids:
            return False
        if chat_id is not None and str(chat_id) in self._allowed_chat_ids:
            return True
        if user_id is not None and str(user_id) in self._allowed_user_ids:
            return True
        return False

    def _get_bot(self) -> Any | None:
        if self._bot is None and self._token:
            self._bot = self._bot_factory(self._token)
        return self._bot

    async def send_simple_alert(self, text: str) -> bool:
        bot = self._get_bot()
        if bot is None or not self._admin_chat_id:
            logger.error("HITL Telegram credentials are missing")
            return False
        try:
            await bot.send_message(
                chat_id=self._admin_chat_id,
                text=str(text),
                parse_mode="HTML",
            )
            return True
        except Exception:
            logger.exception("HITL alert delivery failed")
            return False

    async def send_action_request(
        self,
        action_id: int,
        action_type: str,
        title: str,
        details: str,
        proposed_response: str | None = None,
    ) -> bool:
        """Send an escaped admin notification with approve/edit/reject buttons.

        ``title``, ``details`` and ``proposed_response`` are treated as plain
        text and HTML-escaped here so callers cannot inject markup.
        """
        bot = self._get_bot()
        if bot is None or not self._admin_chat_id:
            logger.error("HITL Telegram credentials are missing")
            return False

        from telegram import InlineKeyboardButton, InlineKeyboardMarkup

        safe_title = html.escape(str(title or ""), quote=False)
        safe_details = html.escape(str(details or ""), quote=False)
        text = f"🚨 <b>تدخل بشري مطلوب: {safe_title}</b>\n\n"
        text += f"📋 <b>التفاصيل:</b>\n{safe_details}\n\n"
        if proposed_response:
            safe_proposal = html.escape(str(proposed_response), quote=False)
            text += f"💡 <b>الرد المقترح من الذكاء الاصطناعي:</b>\n<code>{safe_proposal}</code>\n\n"
        text += "اختر الإجراء المناسب:"

        try:
            numeric_id = int(action_id)
        except (TypeError, ValueError):
            numeric_id = 0
        keyboard = [
            [
                InlineKeyboardButton("✅ موافقة وإرسال", callback_data=f"approve_{numeric_id}"),
                InlineKeyboardButton("✏️ تعديل الرد", callback_data=f"edit_{numeric_id}"),
            ],
            [InlineKeyboardButton("❌ رفض الإجراء", callback_data=f"reject_{numeric_id}")],
        ]
        try:
            await bot.send_message(
                chat_id=self._admin_chat_id,
                text=text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="HTML",
            )
            return True
        except Exception:
            logger.exception("HITL action notification failed")
            return False

    async def notify_action(self, action: HitlAction) -> bool:
        title = _ACTION_TITLES.get(action.action_type, "إجراء يتطلب مراجعة")
        payload = action.input_payload if isinstance(action.input_payload, dict) else {}
        lines = [
            f"👤 العميل: {action.customer_name or '—'}",
            f"🧵 المحادثة: {action.thread_id or '—'}",
        ]
        question = payload.get("question")
        if question:
            lines.append(f"❓ السؤال: {question}")
        campaign_id = payload.get("campaign_id")
        if campaign_id is not None:
            lines.append(f"📣 الحملة: #{campaign_id}")
            segment = payload.get("target_segment")
            if segment:
                lines.append(f"🎯 الشريحة: {segment}")
        reason = payload.get("reason")
        if reason:
            lines.append(f"📝 السبب: {reason}")
        return await self.send_action_request(
            action.id or 0,
            action.action_type,
            title,
            "\n".join(lines),
            action.proposed_response,
        )


__all__ = [
    "TelegramActionNotifier",
    "TelegramMessageSender",
    "default_bot_factory",
    "parse_id_set",
]
