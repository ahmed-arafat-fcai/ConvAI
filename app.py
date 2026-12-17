"""Unified Streamlit control center for HITL, campaigns, and academy knowledge."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Coroutine

import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

from followup.broadcast_sender import send_campaign_broadcast
from followup.campaign_agent import generate_campaign_proposal
from followup.campaign_manager import save_campaign
from hitl.cli_manager import append_to_sop_file, save_to_knowledge_base
from hitl.dispatcher import dispatch_approved_response

load_dotenv()
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")
BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)

st.set_page_config(page_title="ConvAI Control Center", page_icon="🎓", layout="wide")


def _run_async(coro: Coroutine[Any, Any, Any]) -> Any:
    """Run an async service from Streamlit without nesting its event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


def _db_required() -> psycopg.Connection:
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is not configured")
    return psycopg.connect(POSTGRES_DB_URL)


@st.cache_data(ttl=15)
def pending_actions() -> pd.DataFrame:
    with _db_required() as conn:
        return pd.read_sql(
            """
            SELECT id, action_type, customer_name, input_payload,
                   proposed_response, status
            FROM hitl_actions
            WHERE status IN ('pending', 'editing')
            ORDER BY id ASC
            """,
            conn,
        )


def resolve_action(action_id: int, status: str, response: str | None) -> dict[str, Any] | None:
    with _db_required() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE hitl_actions
                SET status = %s, final_response = COALESCE(%s, proposed_response),
                    resolved_at = NOW()
                WHERE id = %s
                RETURNING input_payload, proposed_response, final_response
                """,
                (status, response, action_id),
            )
            row = cur.fetchone()
            conn.commit()
    if not row:
        return None
    payload = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    return {"payload": payload, "response": row[2] or row[1]}


def knowledge_search(query: str) -> pd.DataFrame:
    with _db_required() as conn:
        return pd.read_sql(
            """
            SELECT topic, question, approved_answer, source
            FROM knowledge_base
            WHERE question ILIKE %s OR approved_answer ILIKE %s
            ORDER BY id DESC
            LIMIT 100
            """,
            conn,
            params=(f"%{query}%", f"%{query}%"),
        )


def render_hitl() -> None:
    st.subheader("طلبات المراجعة البشرية")
    try:
        actions = pending_actions()
    except Exception as exc:
        st.error(f"تعذر تحميل طلبات المراجعة: {exc}")
        return
    if actions.empty:
        st.info("لا توجد طلبات معلقة.")
        return
    for _, action in actions.iterrows():
        payload = action["input_payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        question = payload.get("question", str(payload))
        with st.expander(f"#{int(action['id'])} - {action['customer_name'] or 'عميل'}"):
            st.write(question)
            response = st.text_area(
                "الرد المعتمد",
                value=action["proposed_response"] or "",
                key=f"hitl_response_{int(action['id'])}",
            )
            left, right = st.columns(2)
            if left.button("اعتماد وإرسال", key=f"approve_{int(action['id'])}"):
                result = resolve_action(int(action["id"]), "approved", response)
                if result:
                    sent = _run_async(dispatch_approved_response(int(action["id"]), result["response"]))
                    if sent:
                        save_to_knowledge_base(question, result["response"])
                        st.success("تم الاعتماد والإرسال.")
                        pending_actions.clear()
                        st.rerun()
                    else:
                        st.error("تم الحفظ لكن تعذر إرسال الرد للعميل.")
            if right.button("رفض", key=f"reject_{int(action['id'])}"):
                resolve_action(int(action["id"]), "rejected", None)
                pending_actions.clear()
                st.rerun()

    st.divider()
    st.caption("يمكن اعتماد الأسئلة الجديدة لتحديث قاعدة المعرفة وملف academy_sop.txt.")


def render_campaigns() -> None:
    st.subheader("مركز الحملات التسويقية")
    idea = st.text_input("فكرة الحملة")
    audience = st.text_input("تلميح الشريحة", value="جميع المهتمين")
    if st.button("توليد مقترح") and idea:
        st.session_state["campaign_draft"] = generate_campaign_proposal(idea, audience)
    draft = st.session_state.get("campaign_draft")
    if not draft:
        return
    name = st.text_input("اسم الحملة", value=draft.get("campaign_name", ""))
    copy = st.text_area("نص الرسالة", value=draft.get("message_copy", ""), height=180)
    segment = st.text_input("الشريحة", value=draft.get("target_segment", "all"))
    cta = st.text_input("الدعوة للإجراء", value=draft.get("call_to_action", ""))
    if st.button("حفظ الحملة"):
        result = save_campaign(
            {
                "campaign_name": name,
                "message_copy": copy,
                "target_segment": segment,
                "call_to_action": cta,
            }
        )
        st.session_state["saved_campaign_id"] = result["campaign_id"]
        st.success(f"تم حفظ الحملة #{result['campaign_id']} للمراجعة.")
    campaign_id = st.session_state.get("saved_campaign_id")
    if campaign_id and st.button("إطلاق الحملة المعتمدة"):
        result = _run_async(send_campaign_broadcast(int(campaign_id)))
        st.success(f"تم الإرسال: {result.get('sent', 0)} رسالة.")


def render_knowledge() -> None:
    st.subheader("قاعدة المعرفة وملف السياسات")
    query = st.text_input("بحث")
    if query:
        try:
            st.dataframe(knowledge_search(query), use_container_width=True)
        except Exception as exc:
            st.error(f"تعذر البحث: {exc}")
    with st.form("knowledge_entry"):
        question = st.text_input("السؤال")
        answer = st.text_area("الإجابة المعتمدة")
        submitted = st.form_submit_button("إضافة إجابة موثقة")
    if submitted:
        if not question.strip() or not answer.strip():
            st.warning("السؤال والإجابة مطلوبان.")
        else:
            save_to_knowledge_base(question.strip(), answer.strip())
            st.success("تم تحديث قاعدة المعرفة وacademy_sop.txt.")


st.title("🎓 ConvAI Control Center")
tab1, tab2, tab3 = st.tabs(["HITL Console", "AI Campaigns Hub", "Knowledge Base & SOP"])
with tab1:
    render_hitl()
with tab2:
    render_campaigns()
with tab3:
    render_knowledge()
