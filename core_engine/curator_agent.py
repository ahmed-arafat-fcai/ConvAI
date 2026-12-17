"""core_engine/curator_agent.py - Real-time autonomous knowledge updater."""
from __future__ import annotations

import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI

load_dotenv()

POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")

BASE_DIR = Path(__file__).resolve().parent.parent
SOP_FILE = BASE_DIR / "knowledge_base" / "sop.md"
if not SOP_FILE.exists():
    SOP_FILE = BASE_DIR / "sop.md"

llm = ChatGoogleGenerativeAI(
    model="gemini-3.6-flash",
    google_api_key=GOOGLE_API_KEY,
    temperature=0.2
)


async def learn_and_update_sop(thread_id: str, query_text: str, resolved_answer: str) -> str:
    """صياغة قاعدة المعرفة الجديدة واستخراج النص الصافي بدون أي ميتا-داتا."""
    prompt = f"""
أنت مهندس إدارة معرفة خبير لأكاديمية لغات.
ورد استفسار أو اعتراض جديد من عميل لم يكن موجوداً في الدليل، وتم حله بالرد التالي:
- استفسار العميل: {query_text}
- الرد المقدم: {resolved_answer}

المطلوب:
صياغة بند Markdown قياسي واحد وموجز (سطر واحد يبدأ بـ - **) لتوثيق هذه السياسة رسمياً في الدليل تحت قسم "الأسئلة والاعتراضات الشائعة".
لا تذكر أي مقدمات، فقط سطر الماركداون.
مثال:
- **فروع المحافظات**: جميع برامجنا تفاعلية أونلاين عبر Zoom بجودة عالية ولا توجد فروع حضورية بالإسكندرية أو المحافظات حالياً.
"""
    try:
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        
        # استخراج النص الصافي وتجاهل الميتا-داتا والتوقيعات الرقمية
        if isinstance(response.content, list):
            sop_rule = "".join(
                item.get("text", "") if isinstance(item, dict) else getattr(item, "text", str(item))
                for item in response.content
            ).strip()
        else:
            sop_rule = str(response.content).strip()

        if not sop_rule:
            return ""

        # 1. تحديث ملف sop.md بنص الماركداون النظيف فقط
        if SOP_FILE.exists():
            content = SOP_FILE.read_text(encoding="utf-8")
            updated_content = content.rstrip() + "\n" + sop_rule + "\n"
            SOP_FILE.write_text(updated_content, encoding="utf-8")
            print(f"📝 [Auto-Learned Clean] تمت إضافة قاعدة جديدة في الـ SOP:\n   {sop_rule}")

        # 2. حفظ السجل في قاعدة بيانات Neon
        if POSTGRES_DB_URL:
            query = """
            INSERT INTO pending_objections (thread_id, customer_query, proposed_reply, status)
            VALUES (%s, %s, %s, 'auto_learned');
            """
            async with await psycopg.AsyncConnection.connect(POSTGRES_DB_URL, autocommit=True) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(query, (str(thread_id), query_text, sop_rule))

        return sop_rule
    except Exception as e:
        print(f"⚠️ خطأ أثناء التعلم الذاتي: {e}")
        return ""