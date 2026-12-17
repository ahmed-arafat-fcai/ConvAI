"""core_engine/engine.py - High-converting Sales Agent (legacy compatibility)."""
from __future__ import annotations

import json
import os
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from core_engine.state_schema import AgentState, LeadProfile

# Lazy model initialization to avoid import-time side effects.
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-3.6-flash")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
_llm = None

SALES_PROMPT = """أنت "مايا"، خبيرة مبيعات واستشارات تعليمية في أكاديمية Markaz.
مهمتك الوحيدة: بناء علاقة ثقة وتوجيه العميل بلباقة لحجز "اختبار تحديد المستوى المجاني" (Placement Test).

القواعد:
- لهجة مصرية عامية ودودة وواثقة.
- الرد لا يتعدى 50-80 كلمة.
- سؤال واحد فقط في نهاية كل رسالة.
- لا تخترع أسعاراً أو سياسات غير موجودة في الحقائق أدناه.

الحقائق:
- Group Course: 4,500 EGP.
- Semi-Private: 7,000 EGP.
- 1-on-1: 10 sessions = 6,000 EGP, 20 sessions = 10,500 EGP.
- المواعيد مرنة والاختبار المجاني أونلاين 30 دقيقة.

أخرج JSON صالح فقط:
{
  "lead_updates": {"name": null, "target_language": null, "motivation": null, "current_level": null, "timeline": null, "budget_signal": null, "preferred_slot": null},
  "stage": "qualifying | answering | objection | booking | booked",
  "reply": "..."
}
"""


def get_llm() -> ChatGoogleGenerativeAI:
    global _llm
    if _llm is None:
        _llm = ChatGoogleGenerativeAI(
            model=LLM_MODEL,
            google_api_key=GOOGLE_API_KEY or None,
            temperature=0.3,
        )
    return _llm


async def sales_agent_node(state: AgentState) -> dict[str, Any]:
    """معالجة الرسالة وتحديث بيانات العميل."""
    messages = state.get("messages", [])
    lead = state.get("lead", {})
    recent_history = messages[-6:] if len(messages) > 6 else messages
    prompt_messages = [
        SystemMessage(content=SALES_PROMPT),
        SystemMessage(content=f"بيانات العميل الحالية المسجلة: {json.dumps(lead, ensure_ascii=False)}"),
        *recent_history,
    ]
    response = await get_llm().ainvoke(prompt_messages)
    clean_json = str(response.content).replace("```json", "").replace("```", "").strip()
    try:
        data = json.loads(clean_json)
    except Exception:
        data = {"lead_updates": {}, "stage": state.get("stage", "qualifying"), "reply": str(response.content)}
    updated_lead: LeadProfile = {**lead}
    for field, value in (data.get("lead_updates") or {}).items():
        if value:
            updated_lead[field] = value
    reply_text = data.get("reply", "أهلاً بيك! حابب تطور لغة إيه؟")
    return {"messages": [AIMessage(content=reply_text)], "lead": updated_lead, "stage": data.get("stage", "qualifying"), "final_reply": reply_text}
