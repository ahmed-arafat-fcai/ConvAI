"""hitl/controller.py - admin Telegram interaction listener over ``HitlService``.

Security and correctness properties:
- admin updates are checked against the configured allow-list
  (``TELEGRAM_ADMIN_CHAT_ID`` / ``_IDS`` / ``_USER_IDS``); an empty allow-list
  denies every update (fail-closed);
- callback data is parsed defensively; malformed payloads are ignored;
- all state transitions (approve/edit/reject) go through the canonical
  ``HitlService`` state machine which also dispatches the reply, records audit
  entries and publishes approved question/answer pairs to the knowledge base;
- the local private ``academy_sop.txt`` is never written; SOP appends require
  ``CONVAI_SOP_WRITE_PATH``.

Legacy exports (``BOT_TOKEN``, ``POSTGRES_DB_URL``, ``SOP_FILE_PATH``,
``get_db_connection``, ``append_to_sop_file``, ``save_to_knowledge_base``,
``set_action_editing_state``, ``get_active_editing_action``,
``update_action_resolved``, ``send_response_to_customer``, ``extract_question``,
``handle_callback_query``, ``handle_all_incoming_updates``,
``run_hitl_listener``) are preserved.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
from typing import Any

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    ContextTypes,
    TypeHandler,
)

from convai.compat import configure_event_loop_policy, run_sync
from convai.composition import build_core_services
from convai.domain.enums import HitlStatus, UserRole
from convai.domain.models import HitlAction
from convai.errors import ConvAIError
from convai.integrations.telegram import TelegramActionNotifier
from convai.security.rbac import Principal
from convai.services.knowledge import append_to_configured_sop
from convai.settings import get_settings

BOT_TOKEN = os.getenv("TELEGRAM_ADMIN_BOT_TOKEN")
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Kept for backwards compatibility only; never written by this module.
SOP_FILE_PATH = os.path.join(BASE_DIR, "academy_sop.txt")

logger = logging.getLogger(__name__)
_ADMIN = Principal(username="admin-bot", role=UserRole.ADMIN)
_CALLBACK_PATTERN = re.compile(r"^(approve|reject|edit)_(\d+)$")


def get_db_connection():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for HITL operations")
    import psycopg

    return psycopg.connect(POSTGRES_DB_URL)


def _services():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for HITL operations")
    return build_core_services(dsn=POSTGRES_DB_URL)


def _is_authorized(update: Any) -> bool:
    """Fail-closed allow-list check shared with the Telegram adapter."""
    settings = get_settings()
    checker = TelegramActionNotifier(
        settings.telegram_admin_bot_token,
        settings.telegram_admin_chat_id,
        admin_chat_ids=settings.telegram_admin_chat_ids,
        admin_user_ids=settings.telegram_admin_user_ids,
    )
    chat = getattr(update, "effective_chat", None)
    user = getattr(update, "effective_user", None)
    return checker.is_authorized_update(
        chat_id=getattr(chat, "id", None),
        user_id=getattr(user, "id", None),
    )


def append_to_sop_file(question: str, approved_answer: str) -> bool:
    """Deprecated alias: writes only when ``CONVAI_SOP_WRITE_PATH`` is set."""
    return append_to_configured_sop(question, approved_answer)


def save_to_knowledge_base(
    question: str, approved_answer: str, topic: str = "general"
) -> bool:
    try:
        services = _services()
        run_sync(
            services.knowledge.add_verified(
                question,
                approved_answer,
                topic=topic,
                principal=_ADMIN,
                write_sop=True,
            )
        )
    except Exception as exc:
        print(f"⚠️ [DB Error] خطأ حفظ في قاعدة المعرفة: {exc}")
        return False
    print("✅ [DB Knowledge Base] تم حفظ السؤال والإجابة بنجاح.")
    return True


def _resolve_action(
    action_id: int,
    status: str,
    final_response: str | None = None,
    principal: Principal = _ADMIN,
) -> HitlAction | None:
    """Resolve an action through the canonical service; ``None`` if impossible."""
    try:
        services = _services()
        hitl = services.hitl
        normalized = str(status or "").strip().lower()
        if normalized == "approved":
            return run_sync(hitl.approve(int(action_id), principal, final_response=final_response))
        if normalized == "modified":
            current = run_sync(hitl.get_action(int(action_id)))
            if current.status != HitlStatus.EDITING:
                run_sync(hitl.edit(int(action_id), principal))
            return run_sync(hitl.submit_edit(int(action_id), principal, final_response or ""))
        if normalized == "rejected":
            return run_sync(hitl.reject(int(action_id), principal))
    except ConvAIError as exc:
        logger.warning("HITL action %s could not be resolved: %s", action_id, exc.message)
        return None
    except Exception:
        logger.exception("HITL action %s resolution failed", action_id)
        return None
    logger.warning("Unsupported HITL status %r", status)
    return None


def set_action_editing_state(action_id: int) -> bool:
    try:
        services = _services()
        run_sync(services.hitl.edit(int(action_id), _ADMIN))
    except ConvAIError as exc:
        logger.warning("HITL action %s cannot enter editing: %s", action_id, exc.message)
        return False
    print(f"📌 [Action #{action_id}] تحولت حالته إلى editing.")
    return True


def get_active_editing_action():
    try:
        services = _services()
        actions = run_sync(services.hitl.list_actions({HitlStatus.EDITING}))
    except Exception:
        logger.exception("Unable to load editing HITL actions")
        return None
    if not actions:
        return None
    action = actions[0]
    return (action.id, action.input_payload, action.thread_id)


def update_action_resolved(
    action_id: int, status: str, final_response: str | None = None
):
    """Legacy tuple wrapper: ``(input_payload, final_response, action_type, thread_id)``."""
    updated = _resolve_action(action_id, status, final_response)
    if updated is None:
        return None
    return (
        updated.input_payload,
        updated.final_response or updated.proposed_response,
        updated.action_type,
        updated.thread_id,
    )


async def send_response_to_customer(
    thread_id: str, message_text: str, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    if not thread_id or thread_id == "test_user_101" or str(thread_id).startswith("test_"):
        print(f"[Customer Dispatch] معرف تجريبي ({thread_id}) - تم تخطي الإرسال.")
        return True
    try:
        await context.bot.send_message(chat_id=thread_id, text=message_text)
        print(f"✅ تم إرسال الرد لشات العميل: {thread_id}")
        return True
    except Exception as exc:
        print(f"⚠️ تعذر إرسال الرد لشات العميل: {exc}")
        return False


def extract_question(payload: Any) -> str:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            return ""
    if isinstance(payload, dict):
        value = payload.get("question", "")
        return value if isinstance(value, str) else str(value or "")
    return ""


def _status_note(updated: HitlAction) -> str:
    if updated.status == HitlStatus.DISPATCHED:
        return (
            "━━━━━━━━━━━━━━━\n"
            "✅ <b>تمت الموافقة والاعتماد بنجاح!</b>\n"
            "💾 تم إرسال الرد للعميل وتحديث قاعدة المعرفة."
        )
    if updated.status == HitlStatus.DISPATCH_FAILED:
        return (
            "━━━━━━━━━━━━━━━\n"
            "⚠️ <b>تم الاعتماد لكن تعذر إرسال الرد للعميل.</b>\n"
            "يمكن إعادة المحاولة لاحقاً."
        )
    if updated.status == HitlStatus.APPROVED:
        return "━━━━━━━━━━━━━━━\n✅ <b>تم اعتماد الإجراء بنجاح!</b>"
    if updated.status == HitlStatus.REJECTED:
        return "━━━━━━━━━━━━━━━\n❌ <b>تم رفض هذا الإجراء وإلغاؤه.</b>"
    return f"━━━━━━━━━━━━━━━\nℹ️ <b>الحالة الحالية:</b> {html.escape(updated.status.value)}"


async def handle_callback_query(update: Any, context: ContextTypes.DEFAULT_TYPE):
    query = getattr(update, "callback_query", None)
    if query is None:
        return
    if not _is_authorized(update):
        logger.warning("Rejected unauthorized admin callback query")
        try:
            await query.answer("غير مصرح", show_alert=False)
        except Exception:
            pass
        return
    try:
        await query.answer()
    except BadRequest:
        pass
    except Exception:
        logger.debug("Callback answer failed", exc_info=True)

    data = str(getattr(query, "data", "") or "").strip()
    match = _CALLBACK_PATTERN.fullmatch(data)
    if not match:
        logger.warning("Ignored malformed admin callback data")
        return
    action, action_id = match.group(1), int(match.group(2))
    base_text = getattr(getattr(query, "message", None), "text", "") or ""

    if action == "approve":
        updated = _resolve_action(action_id, "approved")
        if updated is None:
            return
        await query.edit_message_text(
            text=f"{base_text}\n\n{_status_note(updated)}",
            parse_mode="HTML",
        )
    elif action == "reject":
        updated = _resolve_action(action_id, "rejected")
        if updated is None:
            return
        await query.edit_message_text(
            text=f"{base_text}\n\n{_status_note(updated)}",
            parse_mode="HTML",
        )
    elif action == "edit":
        if not set_action_editing_state(action_id):
            return
        target_chat = update.effective_chat.id
        await context.bot.send_message(
            chat_id=target_chat,
            text=(
                f"✏️ <b>أدخل الرد المعتمد البديل للإجراء رقم #{action_id}:</b>\n\n"
                "اكتب نصك الآن مباشرة في الشات وسيعتمده النظام فوراً."
            ),
            parse_mode="HTML",
        )


async def handle_all_incoming_updates(update: Any, context: ContextTypes.DEFAULT_TYPE):
    """Handle the admin's replacement text while an action is in editing state."""
    if getattr(update, "callback_query", None):
        return
    if not _is_authorized(update):
        logger.warning("Ignored update from unauthorized chat/user")
        return

    msg = getattr(update, "effective_message", None)
    text = getattr(msg, "text", None)
    if not msg or not text:
        return
    incoming_text = str(text).strip()
    if not incoming_text:
        return
    chat_id = update.effective_chat.id

    active_action = get_active_editing_action()
    if not active_action:
        logger.info("Incoming admin message ignored: no action is being edited")
        return
    act_id = active_action[0]
    updated = _resolve_action(act_id, "modified", incoming_text)
    if updated is None:
        await context.bot.send_message(
            chat_id=chat_id,
            text="⚠️ <b>تعذر اعتماد الرد المعدل.</b>",
            parse_mode="HTML",
        )
        return

    safe_text = html.escape(incoming_text, quote=False)
    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            "✅ <b>تم اعتماد الرد المعدل وتحديث المنظومة بنجاح!</b>\n\n"
            f"📝 <b>الرد المعتمد:</b>\n<i>{safe_text}</i>\n\n"
            "💾 تم التحديث في قاعدة البيانات."
        ),
        parse_mode="HTML",
    )
    _ = updated


def run_hitl_listener() -> None:  # pragma: no cover - live Telegram polling
    settings = get_settings()
    token = BOT_TOKEN if BOT_TOKEN is not None else settings.telegram_admin_bot_token
    if not token:
        raise RuntimeError("TELEGRAM_ADMIN_BOT_TOKEN is required to run the HITL listener")
    app = ApplicationBuilder().token(token).build()
    app.add_handler(CallbackQueryHandler(handle_callback_query))
    app.add_handler(TypeHandler(Update, handle_all_incoming_updates))
    print("🚀 [HITL Controller] المستمع التفاعلي الشامل يعمل الآن...")
    app.run_polling()


if __name__ == "__main__":  # pragma: no cover
    configure_event_loop_policy()
    run_hitl_listener()
