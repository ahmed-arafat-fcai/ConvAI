"""hitl/gatekeeper.py - compatibility facade for verified knowledge + escalation.

Uses :class:`convai.services.knowledge.KnowledgeService` and
:class:`convai.services.hitl.HitlService` through the composition root. The
database connection and admin notification are still lazy; nothing is contacted
at import time. ``POSTGRES_DB_URL`` and ``get_db_connection`` are preserved for
legacy callers.
"""
from __future__ import annotations

import inspect
import logging
import os
from typing import Any

from convai.compat import run_sync
from convai.composition import build_core_services
from convai.domain.models import HitlAction
from convai.integrations.telegram import _ACTION_TITLES
from hitl.notifier import send_action_request, send_simple_alert

POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL")
logger = logging.getLogger(__name__)

WAITING_REPLY = (
    "أهلاً بك! جاري مراجعة طلبك بدقة مع مسؤول الكورسات، "
    "وسأوافيك بالتفاصيل الصحيحة خلال دقيقة."
)


def get_db_connection():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for HITL operations")
    import psycopg

    return psycopg.connect(POSTGRES_DB_URL)


class _ModuleNotifier:
    """ActionNotifier adapter delegating to the module-level notifier functions.

    Keeping this indirection means existing monkeypatches of
    ``hitl.gatekeeper.send_action_request`` keep working.
    """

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
        result: Any = send_action_request(
            action.id or 0,
            action.action_type,
            title,
            "\n".join(lines),
            action.proposed_response,
        )
        if inspect.isawaitable(result):
            result = await result
        return bool(result)


def _services():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for HITL operations")
    return build_core_services(dsn=POSTGRES_DB_URL, notifier=_ModuleNotifier())


def search_verified_knowledge(question: str) -> str | None:
    """Return the verified answer for ``question`` or ``None``."""
    services = _services()
    return run_sync(services.knowledge.get_verified_answer(question))


async def process_customer_query(
    thread_id: str,
    customer_name: str,
    user_message: str,
    ai_suggested_answer: str | None = None,
) -> dict[str, Any]:
    """Answer from verified knowledge or open an idempotent HITL ticket."""
    services = _services()
    verified_answer = await services.knowledge.get_verified_answer(user_message)
    if verified_answer:
        return {
            "status": "auto_answered",
            "reply": verified_answer,
            "requires_hitl": False,
        }

    escalation = await services.hitl.escalate(
        str(thread_id),
        customer_name or "عميل",
        user_message,
        ai_suggested_answer,
    )
    return {
        "status": "pending_approval",
        "action_id": escalation.action_id,
        "reply": WAITING_REPLY,
        "requires_hitl": True,
    }


async def notify_sales_conversion(
    customer_name: str, course_name: str, contact_number: str
) -> bool:
    """Alert the admin about a new booking/conversion (plain text, escaped)."""
    msg = (
        "🎯 تنبيه مبيعات جديد (Conversion)!\n\n"
        f"👤 الاسم: {customer_name}\n"
        f"📚 الدورة: {course_name}\n"
        f"📞 الهاتف: {contact_number}\n\n"
        "يرجى متابعة تأكيد الحجز وإرسال الفاتورة."
    )
    result: Any = send_simple_alert(msg)
    if inspect.isawaitable(result):
        result = await result
    return bool(result)


__all__ = [
    "POSTGRES_DB_URL",
    "WAITING_REPLY",
    "get_db_connection",
    "notify_sales_conversion",
    "process_customer_query",
    "search_verified_knowledge",
]
