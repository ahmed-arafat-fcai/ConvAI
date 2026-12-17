"""hitl/cli_manager.py - terminal HITL console facade over ``HitlService``.

Legacy exports (``get_db_connection``, ``append_to_sop_file``,
``save_to_knowledge_base``, ``list_pending_actions``, ``resolve_action``,
``main_cli``) are preserved. Knowledge approvals are now persisted through
``KnowledgeService`` and the local private ``academy_sop.txt`` is never written:
SOP appends only happen when ``CONVAI_SOP_WRITE_PATH`` is configured.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from convai.compat import run_sync
from convai.composition import build_core_services
from convai.domain.enums import HitlStatus, UserRole
from convai.domain.models import HitlAction
from convai.errors import ConvAIError
from convai.security.rbac import Principal
from convai.services.knowledge import append_to_configured_sop

POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL")
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Kept for backwards compatibility only; never written by this module.
SOP_FILE_PATH = os.path.join(BASE_DIR, "academy_sop.txt")

logger = logging.getLogger(__name__)
_ADMIN = Principal(username="legacy-cli", role=UserRole.ADMIN)


def get_db_connection():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for HITL operations")
    import psycopg

    return psycopg.connect(POSTGRES_DB_URL)


def _services():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for HITL operations")
    return build_core_services(dsn=POSTGRES_DB_URL)


def append_to_sop_file(question: str, approved_answer: str) -> bool:
    """Deprecated alias: writes only when ``CONVAI_SOP_WRITE_PATH`` is set."""
    written = append_to_configured_sop(question, approved_answer)
    if written:
        print("✅ [SOP] تم التدوين في مسار الحفظ المُعدّ.")
    else:
        print("ℹ️ [SOP] تم تخطي الكتابة: CONVAI_SOP_WRITE_PATH غير مُعدّ.")
    return written


def save_to_knowledge_base(question: str, approved_answer: str) -> bool:
    try:
        services = _services()
        run_sync(
            services.knowledge.add_verified(
                question,
                approved_answer,
                actor=_ADMIN.username,
                write_sop=True,
            )
        )
    except Exception as exc:
        print(f"⚠️ [DB Error] خطأ حفظ في قاعدة المعرفة: {exc}")
        return False
    print("✅ [DB] تم حفظ السؤال والإجابة في قاعدة المعرفة.")
    return True


def list_pending_actions() -> list[tuple[Any, ...]]:
    """Return pending/editing actions in the legacy tuple shape."""
    services = _services()
    actions = run_sync(
        services.hitl.list_actions({HitlStatus.PENDING, HitlStatus.EDITING})
    )
    return [
        (
            action.id,
            action.action_type,
            action.customer_name,
            action.input_payload,
            action.proposed_response,
            action.status.value,
        )
        for action in actions
    ]


def _resolve(action_id: int, new_status: str, final_text: str | None = None) -> HitlAction:
    services = _services()
    hitl = services.hitl
    status = str(new_status or "").strip().lower()
    if status == "approved":
        return run_sync(hitl.approve(int(action_id), _ADMIN, final_response=final_text))
    if status == "modified":
        current = run_sync(hitl.get_action(int(action_id)))
        if current.status != HitlStatus.EDITING:
            run_sync(hitl.edit(int(action_id), _ADMIN))
        return run_sync(hitl.submit_edit(int(action_id), _ADMIN, final_text or ""))
    if status == "rejected":
        return run_sync(hitl.reject(int(action_id), _ADMIN))
    raise ValueError(f"Unsupported HITL status: {new_status}")


def resolve_action(action_id: int, new_status: str, final_text: str | None = None):
    """Resolve one action via the service; returns ``(input_payload, action_type)``."""
    updated = _resolve(action_id, new_status, final_text)
    return (updated.input_payload, updated.action_type)


def _describe_outcome(updated: HitlAction, action_id: int) -> str:
    if updated.status == HitlStatus.DISPATCHED:
        return f"✅ تم اعتماد الطلب #{action_id} وإرسال الرد للعميل بنجاح."
    if updated.status == HitlStatus.DISPATCH_FAILED:
        return (
            f"⚠️ تم اعتماد الطلب #{action_id} لكن تعذر إرسال الرد للعميل: "
            f"{updated.last_error or 'سبب غير معروف'}"
        )
    if updated.status == HitlStatus.APPROVED:
        return f"✅ تم اعتماد الطلب #{action_id} بنجاح."
    return f"ℹ️ حالة الطلب #{action_id}: {updated.status.value}"


def main_cli() -> None:  # pragma: no cover - interactive terminal loop
    print("=" * 60)
    print("🚀 [ConvAI] لوحة تحكم المشرف البشري (Terminal HITL)")
    print("=" * 60)

    try:
        rows = list_pending_actions()
    except Exception as exc:
        print(f"⚠️ تعذر تحميل الطلبات: {exc}")
        return
    if not rows:
        print("🎉 لا توجد طلبات معلقة حالياً! كل شيء تم اعتماده.")
        return

    print(f"📌 يوجد ({len(rows)}) طلبات تنتظر مراجعتك:\n")
    for row in rows:
        act_id, _act_type, cust_name, payload, prop_resp, status = row
        if isinstance(payload, dict):
            q_text = payload.get("question", "")
        elif isinstance(payload, str):
            q_text = payload
        else:
            q_text = ""
        print(f"🔹 [طلب #{act_id}] | العميل: {cust_name} | الحالة: {status}")
        print(f"   ❓ السؤال: {q_text}")
        print(f"   💡 الرد المقترح: {prop_resp}")
        print("-" * 50)

    choice = input("\nأدخل رقم الطلب الذي تريد تعديله أو اعتماده (أو اضغط Enter للخروج): ").strip()
    if not choice or not choice.isdigit():
        return

    target_id = int(choice)
    if not any(row[0] == target_id for row in rows):
        print("❌ رقم طلب غير صحيح.")
        return

    print(f"\nاختر الإجراء للطلب #{target_id}:")
    print("1. موافقة فورية على الرد المقترح (Approve)")
    print("2. تعديل الرد وكتابة إجابة جديدة (Edit & Approve)")
    print("3. رفض الطلب (Reject)")
    op = input("خيارك (1/2/3): ").strip()

    try:
        if op == "1":
            updated = _resolve(target_id, "approved")
            print(_describe_outcome(updated, target_id))
        elif op == "2":
            new_resp = input("\n📝 اكتب الرد الجديد المعتمد: ").strip()
            if not new_resp:
                print("⚠️ لم يتم إدخال رد جديد؛ تم إلغاء العملية.")
                return
            updated = _resolve(target_id, "modified", new_resp)
            print(_describe_outcome(updated, target_id))
        elif op == "3":
            _resolve(target_id, "rejected")
            print(f"❌ تم رفض الطلب #{target_id}.")
        else:
            print("خيار غير معروف.")
    except (ConvAIError, ValueError, RuntimeError) as exc:
        print(f"⚠️ تعذر تنفيذ الإجراء: {exc}")


if __name__ == "__main__":  # pragma: no cover
    main_cli()
