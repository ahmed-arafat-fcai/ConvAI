"""core_engine/follow_up_agent.py - Context-Aware Re-engagement Copywriter."""
from __future__ import annotations

import json
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
client = None


def get_client():
    global client
    if client is None:
        client = genai.Client(api_key=GOOGLE_API_KEY)
    return client


async def generate_tailored_follow_up(
    customer_profile: dict,
    campaign_type: str,
    extra_context: str = ""
) -> str:
    """توليد رسالة متابعة مخصصة بالكامل بالعامية المصرية حسب نوع الحملة وحالة العميل."""
    prompt = f"""
أنت خبير علاقات عملاء وتسويق ذكي لأكاديمية لغات.
مهمتك كتابة رسالة متابعة مخصصة جداً ولطيفة وغير مزعجة بالعامية المصرية.

بيانات العميل:
{json.dumps(customer_profile, ensure_ascii=False, indent=2)}

نوع المتابعة المطلوب: {campaign_type}
سياق إضافي / تفاصيل العرض: {extra_context}

القواعد الإلزامية:
1. نبرة الحديث: ودية، شخصية، تبدأ باسم العميل إن وجد، بدون أي إلحاح مبالغ فيه.
2. التخصيص: اربط الرسالة بالهدف الذي ذكره العميل أو مستواه السابق.
3. التوجيه (CTA): سؤال واحد بسيط يسهل الإجابة عليه في كلمة أو كلمتين لفتح المحادثة مجدداً.
4. الطول: لا تتجاوز 3 أو 4 أسطر قصيرة.

أرجع فقط نص الرسالة النهائي الموجه للعميل دون أي مقدمات أو علامات إضافية.
"""

    try:
        response = get_client().models.generate_content(
            model="gemini-3.6-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.3
            )
        )
        return response.text.strip()
    except Exception as e:
        print(f"⚠️ خطأ أثناء توليد رسالة المتابعة: {e}")
        return f"أهلاً بك! حابين نطمن عليك ونعرف لو حابب تستكمل خطوات الحجز معانا؟"