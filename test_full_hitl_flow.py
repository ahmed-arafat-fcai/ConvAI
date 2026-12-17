# =============================================================================
# MANUAL INTEGRATION SCRIPT - NOT FOR AUTOMATED TESTS OR CI
# Side effects: inserts a pending row into hitl_actions and sends a Telegram
# notification with inline buttons to the configured admin chat.
# See docs/testing/test-strategy.md.
# =============================================================================
import os
import json
import asyncio
import psycopg
from dotenv import load_dotenv
from hitl.notifier import send_action_request

load_dotenv()
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL")

async def test():
    # 1. إدراج طلب مراجعة في جدول hitl_actions
    question = "هل عندكم خصم لو سجلت في مستويين مع بعض؟"
    prop_ans = "نعم، بنوفر خصم 15% عند الحجز لمستويين متتاليين مع خطة تقسيط."
    
    with psycopg.connect(POSTGRES_DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO hitl_actions (action_type, thread_id, customer_name, input_payload, proposed_response, status)
                VALUES ('new_question', 'test_user_101', 'أحمد محمود', %s, %s, 'pending')
                RETURNING id;
            """, (json.dumps({"question": question}), prop_ans))
            action_id = cur.fetchone()[0]
            conn.commit()

    print(f"تم تسجيل الإجراء برقم: {action_id}")

    # 2. إرسال الإشعار التفاعلي للمشرف
    await send_action_request(
        action_id=action_id,
        action_type="new_question",
        title="استفسار أسعار وعروض جديد",
        details=f"العميل: أحمد محمود\nالسؤال: {question}",
        proposed_response=prop_ans
    )
    print("تم إرسال الطلب لتيليجرام!")

if __name__ == "__main__":
    asyncio.run(test())