"""core_engine/objections_manager.py - Persistence for unresolved queries."""
import os
import psycopg
from dotenv import load_dotenv

load_dotenv()
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")


async def save_pending_objection(thread_id: str, query_text: str, proposed_reply: str) -> None:
    """حفظ السؤال والاعتراض غير المحلول في قاعدة البيانات للمراجعة البشرية."""
    if not POSTGRES_DB_URL:
        return

    insert_query = """
    INSERT INTO pending_objections (thread_id, customer_query, proposed_reply, status)
    VALUES (%s, %s, %s, 'pending');
    """
    try:
        async with await psycopg.AsyncConnection.connect(POSTGRES_DB_URL, autocommit=True) as conn:
            async with conn.cursor() as cur:
                await cur.execute(insert_query, (thread_id, query_text, proposed_reply))
                print(f"📌 [Human Alert] تم تسجيل سؤال جديد للمراجعة في الداتابيز: {query_text}")
    except Exception as e:
        print(f"⚠️ خطأ أثناء تسجيل الاعتراض المعلق: {e}")