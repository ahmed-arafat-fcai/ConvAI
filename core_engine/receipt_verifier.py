"""core_engine/receipt_verifier.py - compatibility facade for receipt intake.

Delegates to :class:`convai.services.receipts.ReceiptService`. Extraction now
persists claims as ``extracted_pending_verification``; the AI image reading is
never treated as confirmed payment. Provider confirmation (or authorized manual
verification) is required before a receipt becomes verified.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

import psycopg  # noqa: F401 - preserved patch seam for legacy tests/tools
from dotenv import load_dotenv
from google import genai
from google.genai import types

from convai.db.database import DirectAsyncDatabase
from convai.db.repositories import PostgresReceiptRepository
from convai.domain.models import ReceiptExtraction
from convai.errors import ConfigurationError
from convai.services.ports import PendingPaymentVerifier, ReceiptExtractor
from convai.services.receipts import ReceiptService
from convai.settings import get_settings

load_dotenv()

POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
client = None
logger = logging.getLogger(__name__)

_RECEIPT_PROMPT = """
أنت مدقق مالي خبير لكشف التزوير في إيصالات التحويل المالي (Vodafone Cash, InstaPay, Fawry, Bank Transfer).
قم بفحص الصورة واستخراج البيانات التالية بصيغة JSON صارمة فقط:

1. is_valid_receipt: (bool) هل الصورة إيصال تحويل حقيقي مكتمل وليس لقطة شاشة عادية أو محادثة؟
2. transaction_id: (str أو null) الرقم المرجعي أو كود العملية الفريد (Ref ID / Sequence ID).
3. amount: (float أو null) المبلغ المحول بالأرقام.
4. payment_method: (str) Vodafone Cash أو InstaPay أو غيرها.
5. sender: (str أو null) رقم أو اسم المحول.
6. receiver: (str أو null) رقم أو حساب المستلم.
7. fraud_signals: (list of str) أي ملاحظات تشير لتعديل أو مسح في الصورة بالفوتوشوب أو عدم وضوح.

نسق الرد:
{
  "is_valid_receipt": true,
  "transaction_id": "123456789",
  "amount": 200.0,
  "payment_method": "InstaPay",
  "sender": "010...",
  "receiver": "015...",
  "fraud_signals": []
}
"""


def get_client():
    global client
    if client is None:
        client = genai.Client(api_key=GOOGLE_API_KEY)
    return client


class _LegacyGeminiReceiptExtractor(ReceiptExtractor):
    async def extract(
        self, image_bytes: bytes, mime_type: str = "image/jpeg"
    ) -> ReceiptExtraction:
        response = await asyncio.to_thread(
            get_client().models.generate_content,
            model=os.getenv("LLM_MODEL", "gemini-3.6-flash"),
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                _RECEIPT_PROMPT,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json", temperature=0.0
            ),
        )
        parsed = json.loads(response.text.strip())
        return ReceiptExtraction.model_validate(parsed)


def _receipt_repository() -> PostgresReceiptRepository:
    """Shared repository over a direct connection (preserves legacy seams)."""
    dsn = POSTGRES_DB_URL
    if not dsn:
        raise ConfigurationError(
            "لا يمكن اعتماد الإيصال قبل تفعيل اتصال قاعدة البيانات."
        )
    return PostgresReceiptRepository(DirectAsyncDatabase(dsn))


def _build_service(database: Any = None) -> ReceiptService:
    repository = (
        PostgresReceiptRepository(database) if database is not None else _receipt_repository()
    )
    return ReceiptService(
        repository,
        _LegacyGeminiReceiptExtractor(),
        payment_verifier=PendingPaymentVerifier(),
        settings=get_settings(),
    )


async def verify_payment_receipt(
    image_bytes: bytes, thread_id: str, booking_id: str = "N/A"
) -> dict:
    """Extract receipt data and persist a claim pending verification."""
    try:
        service = _build_service()
    except ConfigurationError as exc:
        return {"status": "error", "message": str(exc)}
    result = await service.extract_and_record(
        image_bytes, str(thread_id), booking_id, mime_type="image/jpeg"
    )
    if result.status == "rejected":
        return {"status": "rejected", "message": result.message}
    if result.status == "duplicate_flagged":
        return {"status": "fraud_detected", "message": result.message}
    if result.status == "error":
        return {"status": "error", "message": result.message}
    data = result.extraction.model_dump() if result.extraction else {}
    claim = result.claim.model_dump(mode="json") if result.claim else None
    return {
        "status": result.status,
        "message": result.message,
        "data": data,
        "claim": claim,
        "verified": bool(result.claim and result.claim.is_verified),
    }
