"""webhook/main.py - Fast & resilient async webhook receiver for Telegram."""
from __future__ import annotations

import asyncio
import time
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from langchain_core.messages import HumanMessage, AIMessage

import config
from integrations.telegram_client import send_message
from graph import workflow
from core_engine.state_schema import AgentState

app = FastAPI(title="Markaz Sales Bot Webhook")

# تخزين لحماية النظام من تكرار التيليجرام
_seen: dict[int, float] = {}
_SEEN_TTL = 3600  # مسح المعرفات بعد ساعة

# أقفال لتسلسل الرسائل لنفس المحادثة لمنع تضارب الردود
_chat_locks: set[str] = set()

# جلسات العملاء المؤقتة
sessions: dict[str, AgentState] = {}


def _already_seen(update_id: int) -> bool:
    """منع معالجة نفس التحديث أكثر من مرة في حالة إعادة المحاولة من تيليجرام."""
    now = time.time()
    # تنظيف المعرفات القديمة
    expired = [k for k, t in _seen.items() if now - t > _SEEN_TTL]
    for k in expired:
        _seen.pop(k, None)

    if update_id in _seen:
        return True
    _seen[update_id] = now
    return False


class TelegramUpdate(BaseModel):
    update_id: int | None = None
    message: dict | None = None


@app.get("/healthz")
async def health_check():
    return {"status": "healthy", "service": "webhook_layer"}


@app.post("/telegram/webhook")
async def telegram_webhook(
    update: TelegramUpdate,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    # فحص رمز الحماية السري لو تم تفعيله في .env
    if config.TELEGRAM_WEBHOOK_SECRET and (
        x_telegram_bot_api_secret_token != config.TELEGRAM_WEBHOOK_SECRET
    ):
        raise HTTPException(status_code=403, detail="Bad secret token")

    # فحص منع التكرار
    if update.update_id is not None and _already_seen(update.update_id):
        return {"ok": True, "status": "duplicate_skipped"}

    msg = update.message or {}
    text = (msg.get("text") or "").strip()
    chat_id = str((msg.get("chat") or {}).get("id", ""))
    first_name = (msg.get("from") or {}).get("first_name") or "عزيزي العميل"

    if not text or not chat_id:
        return {"ok": True, "status": "empty_text_or_chat"}

    # إعادة تهيئة الجلسة عند إرسال /start أو /new
    if text in ["/start", "/new"]:
        sessions[chat_id] = {
            "telegram_id": chat_id,
            "messages": [],
            "lead": {"name": first_name},
            "stage": "new",
            "rag_context": [],
            "risk_flags": [],
            "final_reply": None,
            "booking_confirmed": False,
        }
        welcome_text = (
            f"أهلاً بك يا {first_name} في أكاديمية Markaz لتعليم اللغات 🌟\n"
            "حابب تبدأ بتعلم لغة إيه معانا النهاردة؟ (إنجليزي، ألماني، فرنسي، إسباني)"
        )
        await send_message(chat_id, welcome_text)
        return {"ok": True, "status": "session_reset"}

    # تنظيم التتابع في حال أرسل العميل رسالتين وراء بعض بسرعة
    while chat_id in _chat_locks:
        await asyncio.sleep(0.3)
    _chat_locks.add(chat_id)

    try:
        # جلب حالة الجلسة أو إنشاء جلسة جديدة
        state = sessions.get(chat_id)
        if state is None:
            state = {
                "telegram_id": chat_id,
                "messages": [],
                "lead": {"name": first_name},
                "stage": "new",
                "rag_context": [],
                "risk_flags": [],
                "final_reply": None,
                "booking_confirmed": False,
            }

        # إضافة رسالة العميل إلى التاريخ
        state["messages"].append(HumanMessage(content=text))

        # معالجة الرسالة داخل الـ Graph غير المتزامن
        result_state = await workflow.ainvoke(state)

        # استخراج الرد وتحديث الجلسة
        reply_text = (
            result_state.get("final_reply")
            or "أهلاً بك! كيف يمكنني مساعدتك في حجز الكورس اليوم؟"
        )
        state["messages"].append(AIMessage(content=reply_text))
        state["stage"] = result_state.get("stage", state["stage"])
        sessions[chat_id] = state

        # إرسال الرد للعميل عبر طبقة الـ integrations المنفصلة
        await send_message(chat_id, reply_text)

    finally:
        _chat_locks.discard(chat_id)

    return {"ok": True, "status": "processed"}