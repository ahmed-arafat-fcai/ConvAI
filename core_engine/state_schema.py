"""core_engine/state_schema.py - Optimized State for Telegram Sales Engine."""
from __future__ import annotations

from typing import Annotated, Any, Dict, List, Optional
from typing_extensions import TypedDict
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage
from typing import Literal

Stage = Literal[
    "new", "qualifying", "answering", "objection",
    "booking", "booked", "escalated"
]


class LeadProfile(TypedDict, total=False):
    telegram_id: str
    name: str | None
    target_language: str | None
    motivation: str | None
    current_level: str | None
    timeline: str | None
    budget_signal: str | None
    preferred_slot: str | None


class AgentState(TypedDict):
    messages: Annotated[List[BaseMessage], add_messages]
    telegram_id: Optional[str]
    lead: Dict[str, Any]
    stage: str                          # qualifying | negotiating | objection | booking | awaiting_receipt | booked | completed
    risk_flags: List[str]
    rag_context: List[str]
    final_reply: str
    booking_confirmed: bool
    deposit_confirmed: bool
    last_booking_id: Optional[str]
    receipt_data: Optional[Dict[str, Any]]
    is_waiting_for_human: bool
    pending_action_id: Optional[int]
    latest_user_query: Optional[str]
    suggested_ai_response: Optional[str]
    verified_knowledge_answer: Optional[str]

    # --- حقول اختبار تحديد المستوى ---
    mode: Optional[str]  # 'sales' أو 'testing'
    test_history: Optional[list[dict[str, str]]]  # سجل الأسئلة والإجابات
    test_question_count: Optional[int]  # عداد الأسئلة الحالية
