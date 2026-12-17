"""Receipt service: extraction is never payment verification.

AI output is persisted only as ``extracted_pending_verification``. A receipt can
become verified solely through a payment-provider confirmation or an explicit,
permission-checked manual verification with an auditable reference.
"""
from __future__ import annotations

import logging

from pydantic import BaseModel

from convai.domain.enums import ReceiptStatus
from convai.domain.models import (
    AuditEntry,
    ReceiptClaim,
    ReceiptExtraction,
    utcnow,
)
from convai.domain.state_machine import validate_receipt_transition
from convai.errors import ConfigurationError, DomainValidationError, NotFoundError
from convai.security.rbac import Permission, Principal
from convai.services.bookings import BookingService
from convai.services.ports import (
    AuditRepository,
    PaymentVerifier,
    ReceiptExtractor,
    ReceiptRepository,
)
from convai.settings import Settings, get_settings

logger = logging.getLogger(__name__)

_MESSAGES = {
    "error": "تعذر فحص الصورة تلقائياً، يرجى إرسال صورة واضحة للإيصال.",
    "rejected": (
        "الصورة لا تظهر إيصال تحويل معتمد أو رقم العملية غير واضح. "
        "يرجى إعادة إرسال لقطة شاشة واضحة لإشعار التحويل."
    ),
    "duplicate": (
        "⚠️ تم استخدام هذا الإيصال ورقم العملية مسبقاً في حجز آخر. "
        "لا يمكن اعتماد نفس عملية التحويل مرتين."
    ),
    "pending": (
        "تم استلام الإيصال وتسجيل بياناته للمراجعة. "
        "سيتم تأكيد الدفع بعد التحقق من مزود الدفع أو مراجعة بشرية معتمدة."
    ),
    "verified": "تم تأكيد الدفع بنجاح.",
}


class ReceiptProcessingResult(BaseModel):
    status: str
    claim: ReceiptClaim | None = None
    extraction: ReceiptExtraction | None = None
    message: str = ""
    duplicate: bool = False


class ReceiptService:
    def __init__(
        self,
        repository: ReceiptRepository,
        extractor: ReceiptExtractor,
        *,
        payment_verifier: PaymentVerifier,
        bookings: BookingService | None = None,
        audit_repository: AuditRepository | None = None,
        settings: Settings | None = None,
        max_upload_bytes: int | None = None,
    ) -> None:
        self._repo = repository
        self._extractor = extractor
        self._verifier = payment_verifier
        self._bookings = bookings
        self._audit = audit_repository
        self._settings = settings or get_settings()
        self._max_upload_bytes = max_upload_bytes or self._settings.max_upload_bytes

    async def _record_audit(
        self, actor: str, action: str, entity_id: str, payload: dict
    ) -> None:
        if self._audit is None:
            return
        await self._audit.add(
            AuditEntry(
                actor=actor,
                action=action,
                entity_type="receipt",
                entity_id=entity_id,
                payload=payload,
            )
        )

    async def extract_and_record(
        self,
        image_bytes: bytes,
        thread_id: str,
        booking_id: str = "N/A",
        *,
        mime_type: str = "image/jpeg",
    ) -> ReceiptProcessingResult:
        """Extract receipt fields, persist a pending claim, ask provider if configured."""
        if not image_bytes:
            return ReceiptProcessingResult(status="error", message=_MESSAGES["error"])
        if len(image_bytes) > self._max_upload_bytes:
            return ReceiptProcessingResult(
                status="error", message="حجم الصورة أكبر من الحد المسموح به."
            )
        try:
            extraction = await self._extractor.extract(image_bytes, mime_type)
        except Exception:  # provider failure must not be treated as receipt data
            logger.exception("Receipt extraction failed")
            return ReceiptProcessingResult(status="error", message=_MESSAGES["error"])

        if not extraction.is_valid_receipt or not extraction.transaction_id:
            return ReceiptProcessingResult(
                status="rejected",
                extraction=extraction,
                message=_MESSAGES["rejected"],
            )

        claim = ReceiptClaim(
            transaction_id=extraction.transaction_id,
            booking_id=str(booking_id or "N/A"),
            thread_id=str(thread_id),
            amount=extraction.amount,
            sender_account=extraction.sender,
            receiver_account=extraction.receiver,
            payment_method=extraction.payment_method,
            status=ReceiptStatus.EXTRACTED_PENDING_VERIFICATION,
            fraud_signals=list(extraction.fraud_signals),
        )
        try:
            existing, created = await self._repo.create_if_absent(claim)
        except ConfigurationError as exc:
            return ReceiptProcessingResult(status="error", message=str(exc))
        except Exception:
            logger.exception("Receipt persistence failed")
            return ReceiptProcessingResult(
                status="error",
                message="تعذر حفظ الإيصال بأمان، يرجى المحاولة لاحقاً.",
            )
        if not created:
            await self._record_audit(
                "system",
                "receipt_duplicate_flagged",
                claim.transaction_id,
                {
                    "thread_id": claim.thread_id,
                    "existing_thread_id": existing.thread_id,
                    "existing_status": existing.status.value,
                },
            )
            return ReceiptProcessingResult(
                status="duplicate_flagged",
                claim=existing,
                extraction=extraction,
                message=_MESSAGES["duplicate"],
                duplicate=True,
            )

        await self._record_audit(
            "system",
            "receipt_extracted",
            claim.transaction_id,
            {
                "thread_id": claim.thread_id,
                "booking_id": claim.booking_id,
                "status": claim.status.value,
                "has_fraud_signals": bool(claim.fraud_signals),
            },
        )

        # Optional provider confirmation. Default adapter is deliberately pending.
        try:
            provider_result = await self._verifier.confirm(claim)
        except Exception:
            logger.exception("Payment provider verification check failed")
            provider_result = None

        if provider_result is not None and provider_result.verified:
            validate_receipt_transition(claim.status, ReceiptStatus.PROVIDER_VERIFIED)
            claim = claim.model_copy(
                update={
                    "status": ReceiptStatus.PROVIDER_VERIFIED,
                    "verified_by": "payment_provider",
                    "verification_reference": provider_result.reference,
                    "verification_reason": provider_result.reason,
                    "updated_at": utcnow(),
                }
            )
            claim = await self._repo.update(claim)
            await self._confirm_booking(claim.booking_id)
            await self._record_audit(
                "payment_provider",
                "receipt_provider_verified",
                claim.transaction_id,
                {
                    "reference": provider_result.reference,
                    "booking_id": claim.booking_id,
                },
            )
            return ReceiptProcessingResult(
                status=ReceiptStatus.PROVIDER_VERIFIED.value,
                claim=claim,
                extraction=extraction,
                message=_MESSAGES["verified"],
            )

        return ReceiptProcessingResult(
            status=ReceiptStatus.EXTRACTED_PENDING_VERIFICATION.value,
            claim=claim,
            extraction=extraction,
            message=_MESSAGES["pending"],
        )

    async def _confirm_booking(self, booking_id: str) -> None:
        if self._bookings is None:
            return
        await self._bookings.mark_deposit_verified(booking_id)

    async def verify_manually(
        self,
        transaction_id: str,
        principal: Principal,
        *,
        reference: str,
        reason: str,
    ) -> ReceiptClaim:
        """Authorized manual verification with a mandatory reference and reason."""
        principal.require(Permission.RECEIPT_VERIFY)
        reference = (reference or "").strip()
        reason = (reason or "").strip()
        if not reference or not reason:
            raise DomainValidationError(
                "Manual receipt verification requires a non-empty reference and reason"
            )
        claim = await self._repo.get(transaction_id)
        if claim is None:
            raise NotFoundError("Receipt claim not found")
        validate_receipt_transition(claim.status, ReceiptStatus.MANUAL_VERIFIED)
        updated = claim.model_copy(
            update={
                "status": ReceiptStatus.MANUAL_VERIFIED,
                "verified_by": principal.username,
                "verification_reference": reference[:200],
                "verification_reason": reason[:500],
                "updated_at": utcnow(),
            }
        )
        updated = await self._repo.update(updated)
        await self._confirm_booking(updated.booking_id)
        await self._record_audit(
            principal.username,
            "receipt_manually_verified",
            transaction_id,
            {
                "reference": reference[:200],
                "reason": reason[:500],
                "booking_id": updated.booking_id,
                "role": principal.role.value,
            },
        )
        return updated

    async def reject(
        self, transaction_id: str, principal: Principal, *, reason: str = ""
    ) -> ReceiptClaim:
        principal.require(Permission.RECEIPT_VERIFY)
        claim = await self._repo.get(transaction_id)
        if claim is None:
            raise NotFoundError("Receipt claim not found")
        validate_receipt_transition(claim.status, ReceiptStatus.REJECTED)
        updated = claim.model_copy(
            update={
                "status": ReceiptStatus.REJECTED,
                "verified_by": principal.username,
                "verification_reason": (reason or "")[:500] or None,
                "updated_at": utcnow(),
            }
        )
        updated = await self._repo.update(updated)
        await self._record_audit(
            principal.username,
            "receipt_rejected",
            transaction_id,
            {"reason": (reason or "")[:500], "role": principal.role.value},
        )
        return updated

    async def verified_claims(self) -> list[ReceiptClaim]:
        """Only provider/manual verified claims count as confirmed payments."""
        claims = await self._repo.list_claims()
        return [claim for claim in claims if claim.is_verified]


__all__ = ["ReceiptProcessingResult", "ReceiptService"]
