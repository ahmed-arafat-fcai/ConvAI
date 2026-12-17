"""core_engine/placement_agent.py - compatibility facade for voice placement.

Delegates validation/persistence to the modern services. There is no
import-time Gemini client and no fabricated fallback CEFR level: failed or
unsupported evaluations are returned/persisted as ``unavailable``/``rejected``
with ``assessed_level=None``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

from convai.db.database import DirectAsyncDatabase
from convai.db.repositories import PostgresPlacementRepository
from convai.domain.models import PlacementRecord, VoiceEvaluation
from convai.services.placement import CEFR_LEVELS, PlacementService
from convai.services.ports import PlacementRepository, VoiceAssessor
from convai.settings import get_settings

load_dotenv()

POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
client = None
logger = logging.getLogger(__name__)


def get_client():
    global client
    if client is None:
        client = genai.Client(api_key=GOOGLE_API_KEY)
    return client


def _build_prompt(target_language: str) -> str:
    return f"""
أنت خبير تقييم لغوي معتمد وفق الإطار الأوروبي المشترك (CEFR).
استمع إلى هذا التسجيل الصوتي لطالب يختبر مستواه في لغة: ({target_language}).

المطلوب:
1. فرّغ النص المنطوق باختصار (Transcription).
2. قيّم جوانب:
   - النطق ومخارج الحروف (Pronunciation & Accent clarity).
   - الطلاقة والتردد (Fluency & Pauses).
   - القواعد وحصيلة الكلمات (Grammar & Vocabulary).
3. حدد المستوى التقديري (A1, A2, B1, B2, C1).
4. صغ رسالة تشجيعية واضحة ومختصرة بالعامية المصرية توجهها للطالب فيها:
   - مستواه التقديري.
   - أبرز نقطة قوة عنده.
   - نصيحة سريعة لتطوير النطق أو الطلاقة.
   - التأكيد على موعد جلسته الحية المعتمدة مع المحاضر.

أرجع الإجابة بتنسيق JSON Valid فقط بالشكل التالي:
{{
  "assessed_level": "B1",
  "transcription": "نص ما قاله الطالب باختصار",
  "strengths": "نقاط القوة اللغوية",
  "areas_for_growth": "نقاط التطوير",
  "reply_to_user": "الرسالة النهائية المشجعة الموجهة للطالب بالعامية المصرية"
}}
"""


class _LegacyGeminiVoiceAssessor(VoiceAssessor):
    async def assess(
        self, audio_bytes: bytes, mime_type: str, target_language: str
    ) -> VoiceEvaluation:
        response = await asyncio.to_thread(
            get_client().models.generate_content,
            model=os.getenv("LLM_MODEL", "gemini-3.6-flash"),
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                _build_prompt(target_language),
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json", temperature=0.2
            ),
        )
        data = json.loads(response.text.strip())
        if not isinstance(data, dict):
            return VoiceEvaluation(status="unavailable", error="malformed_model_output")
        level = data.get("assessed_level")
        if level not in CEFR_LEVELS:
            return VoiceEvaluation(
                status="unavailable",
                transcription=str(data.get("transcription") or ""),
                error="invalid_or_missing_level",
                reply_to_user=str(data.get("reply_to_user") or ""),
            )
        return VoiceEvaluation(
            status="evaluated",
            assessed_level=level,
            transcription=str(data.get("transcription") or ""),
            strengths=str(data.get("strengths") or ""),
            areas_for_growth=str(data.get("areas_for_growth") or ""),
            reply_to_user=str(data.get("reply_to_user") or ""),
        )


class _NullPlacementRepository(PlacementRepository):
    async def add(self, record: PlacementRecord) -> PlacementRecord:
        return record

    async def list_for_thread(self, thread_id: str) -> list[PlacementRecord]:
        return []


def _persistent_placement_repository() -> PlacementRepository:
    dsn = POSTGRES_DB_URL
    if not dsn:
        raise RuntimeError("POSTGRES_DB_URL is not configured")
    return PostgresPlacementRepository(DirectAsyncDatabase(dsn))


async def evaluate_voice_test(
    audio_bytes: bytes, target_language: str = "الإنجليزية"
) -> dict:
    """Evaluate a voice note via PlacementService and return a safe result dict."""
    service = PlacementService(
        _NullPlacementRepository(),
        _LegacyGeminiVoiceAssessor(),
        settings=get_settings(),
    )
    outcome = await service.process_voice(
        "inline-evaluation", audio_bytes, target_language, persist=False
    )
    return outcome.evaluation.model_dump()


async def save_evaluation_result(
    thread_id: str,
    target_language: str,
    result: dict,
    booking_id: str = "N/A",
) -> None:
    """Persist a validated placement result; never stores an invented level."""
    if not POSTGRES_DB_URL:
        return
    level = result.get("assessed_level")
    status = result.get("status")
    if level not in CEFR_LEVELS:
        status = "unavailable" if status not in {"rejected"} else "rejected"
        level = None
    if status not in {"evaluated", "unavailable", "rejected"}:
        status = "evaluated" if level else "unavailable"
    record = PlacementRecord(
        thread_id=str(thread_id),
        booking_id=str(booking_id or "N/A"),
        target_language=target_language,
        status=status,
        assessed_level=level,
        transcription=str(result.get("transcription") or ""),
        strengths=str(result.get("strengths") or ""),
        areas_for_growth=str(result.get("areas_for_growth") or ""),
        feedback_summary=str(result.get("reply_to_user") or ""),
    )
    try:
        await _persistent_placement_repository().add(record)
    except Exception:
        logger.exception("Placement persistence failed")
