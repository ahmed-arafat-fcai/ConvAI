"""
followup/campaign_agent.py
وكيل الذكاء الاصطناعي لتخطيط وصياغة حملات المتابعة والعروض الترويجية
بناءً على سياسات الأكاديمية (SOP).
"""
import os
import json
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOP_FILE_PATH = os.path.join(BASE_DIR, "academy_sop.txt")


def load_sop_guidelines() -> str:
    """قراءة سياسات ونبرة الأكاديمية من ملف الـ SOP إن وجد"""
    try:
        target_path = SOP_FILE_PATH
        if not os.path.exists(target_path) and os.path.exists("academy_sop.txt"):
            target_path = "academy_sop.txt"

        if os.path.exists(target_path):
            with open(target_path, "r", encoding="utf-8") as f:
                return f.read()
    except Exception as e:
        print(f"⚠️ [SOP Reader] تعذر قراءة الملف: {e}")
    return "الأكاديمية تقدم كورسات تعليمية باحترافية ونبرة ودودة وتشجيعية."


def generate_campaign_proposal(campaign_idea: str, target_audience_hint: str = "جميع المهتمين") -> dict:
    """
    توليد مقترح حملة تسويقية متكامل (نص الرسالة + الشريحة المستهدفة + الخطة)
    """
    if not GOOGLE_API_KEY:
        return {
            "error": "GOOGLE_API_KEY غير موجود في متغيرات البيئة (.env)"
        }

    sop_context = load_sop_guidelines()
    client = genai.Client(api_key=GOOGLE_API_KEY)

    prompt = f"""
أنت خبير تسويق واستبقاء عملاء (Retention & Marketing AI Agent) لأكاديمية تعليمية.
بناءً على السياسات التالية للأكاديمية:
---
{sop_context}
---

المطلوب تخطيط حملة تسويقية/متابعة جديدة:
- فكرة الحملة أو المناسبة: {campaign_idea}
- تلميح الشريحة: {target_audience_hint}

قم بإنشاء مقترح احترافي يتضمن:
1. campaign_name: اسم مختصر وجذاب للحملة.
2. message_copy: نص الرسالة التسويقية الموجهة للعميل (يجب أن تحتوي على {{name}} في البداية لتخصيص الاسم)، بنبرة محفزة، واضحة، وبها Call-to-Action (دعوة لاتخاذ إجراء).
3. target_segment: الشريحة الأنسب (اختر قيمة برمجية واحدة مثل: 'all' أو 'unbooked' أو 'cold_leads').
4. call_to_action: الهدف المباشر من الرسالة (مثال: الرد لحجز المقعد، زيارة الرابط، الاستفسار عن المواعيد).

أخرج النتيجة بصيغة JSON فقط بهذا الشكل:
{{
  "campaign_name": "...",
  "message_copy": "...",
  "target_segment": "...",
  "call_to_action": "..."
}}
"""

    response = client.models.generate_content(
        model="gemini-3.6-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.7,
        ),
    )

    try:
        return json.loads(response.text)
    except Exception:
        return {
            "campaign_name": campaign_idea,
            "message_copy": response.text,
            "target_segment": "all",
            "call_to_action": "التواصل لتأكيد الحجز"
        }