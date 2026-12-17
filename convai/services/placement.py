"""Placement service: validated voice evaluation without fabricated levels."""
from __future__ import annotations

import logging

from pydantic import BaseModel

from convai.domain.models import PlacementRecord, VoiceEvaluation
from convai.services.ports import PlacementRepository, VoiceAssessor
from convai.settings import Settings, get_settings

logger = logging.getLogger(__name__)

SUPPORTED_AUDIO_MIME = {
    "audio/ogg",
    "audio/wav",
    "audio/mpeg",
    "audio/mp4",
    "audio/webm",
}
CEFR_LEVELS = {"A1", "A2", "B1", "B2", "C1", "C2"}
_UNAVAILABLE_REPLY = (
    "تعذر تحليل التسجيل الصوتي الآن. من فضلك أعد إرسال المقطع الصوتي لاحقاً "
    "أو انتظر جلسة التقييم المعتمدة مع المحاضر."
)
_REJECTED_REPLY = (
    "صيغة الملف الصوتي غير مدعومة أو أن الملف فارغ. "
    "من فضلك أرسل مقطعاً صوتياً بصيغة OGG أو MP3 أو WAV."
)


class PlacementOutcome(BaseModel):
    evaluation: VoiceEvaluation
    record: PlacementRecord | None = None
    persisted: bool = False


def detect_audio_mime(audio_bytes: bytes) -> str | None:
    """Detect a small allow-list of audio containers from magic bytes."""
    if not audio_bytes:
        return None
    if audio_bytes.startswith(b"OggS"):
        return "audio/ogg"
    if audio_bytes.startswith(b"RIFF") and audio_bytes[8:12] == b"WAVE":
        return "audio/wav"
    if audio_bytes.startswith(b"ID3") or audio_bytes[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if len(audio_bytes) > 12 and audio_bytes[4:8] == b"ftyp":
        return "audio/mp4"
    if audio_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"
    return None


class PlacementService:
    def __init__(
        self,
        repository: PlacementRepository,
        assessor: VoiceAssessor,
        *,
        settings: Settings | None = None,
        max_upload_bytes: int | None = None,
    ) -> None:
        self._repo = repository
        self._assessor = assessor
        self._settings = settings or get_settings()
        self._max_upload_bytes = max_upload_bytes or self._settings.max_upload_bytes

    async def process_voice(
        self,
        thread_id: str,
        audio_bytes: bytes,
        target_language: str = "الإنجليزية",
        *,
        booking_id: str = "N/A",
        persist: bool = True,
    ) -> PlacementOutcome:
        thread_id = str(thread_id)
        target_language = (target_language or "الإنجليزية")[:100]
        if not audio_bytes or len(audio_bytes) > self._max_upload_bytes:
            evaluation = VoiceEvaluation(status="rejected", reply_to_user=_REJECTED_REPLY)
            return PlacementOutcome(evaluation=evaluation)
        mime_type = detect_audio_mime(audio_bytes)
        if mime_type not in SUPPORTED_AUDIO_MIME:
            evaluation = VoiceEvaluation(status="rejected", reply_to_user=_REJECTED_REPLY)
            return PlacementOutcome(evaluation=evaluation)

        try:
            raw = await self._assessor.assess(audio_bytes, mime_type, target_language)
        except Exception:
            logger.exception("Voice assessment failed")
            raw = VoiceEvaluation(status="unavailable", reply_to_user=_UNAVAILABLE_REPLY)

        level = raw.assessed_level if raw.assessed_level in CEFR_LEVELS else None
        if raw.status == "evaluated" and level is not None:
            evaluation = raw.model_copy(
                update={
                    "status": "evaluated",
                    "assessed_level": level,
                    "reply_to_user": raw.reply_to_user
                    or "تم تقييم مستوى التسجيل بنجاح، وسيتم تأكيد المستوى النهائي مع المحاضر.",
                }
            )
        else:
            # Never invent or persist an encouraging fallback CEFR level.
            evaluation = VoiceEvaluation(
                status="unavailable",
                assessed_level=None,
                transcription=raw.transcription,
                strengths=raw.strengths,
                areas_for_growth=raw.areas_for_growth,
                reply_to_user=_UNAVAILABLE_REPLY,
                error=raw.error or "invalid_or_unavailable_evaluation",
            )

        record = PlacementRecord(
            thread_id=thread_id,
            booking_id=str(booking_id or "N/A"),
            target_language=target_language,
            status=evaluation.status,
            assessed_level=evaluation.assessed_level,
            transcription=evaluation.transcription,
            strengths=evaluation.strengths,
            areas_for_growth=evaluation.areas_for_growth,
            feedback_summary=evaluation.reply_to_user,
        )
        persisted = False
        if persist:
            try:
                await self._repo.add(record)
                persisted = True
            except Exception:
                logger.exception("Placement persistence failed")
        return PlacementOutcome(evaluation=evaluation, record=record, persisted=persisted)


__all__ = [
    "CEFR_LEVELS",
    "SUPPORTED_AUDIO_MIME",
    "PlacementOutcome",
    "PlacementService",
    "detect_audio_mime",
]
