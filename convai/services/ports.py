"""Repository and external-provider ports (protocols).

Services depend only on these protocols. Production adapters use PostgreSQL,
Telegram, Gemini or SMTP; tests use in-memory implementations from
``convai.testing.in_memory``. No port performs import-time I/O.
"""
from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from convai.domain.enums import HitlStatus
from convai.domain.models import (
    AuditEntry,
    BookingRecord,
    Campaign,
    CampaignDelivery,
    Contact,
    HitlAction,
    KnowledgeEntry,
    PlacementRecord,
    ReceiptClaim,
    ReceiptExtraction,
    VoiceEvaluation,
)


@runtime_checkable
class BookingRepository(Protocol):
    async def add(self, booking: BookingRecord) -> BookingRecord: ...
    async def update(self, booking: BookingRecord) -> BookingRecord: ...
    async def get(self, booking_id: str) -> BookingRecord | None: ...
    async def get_by_thread(self, thread_id: str) -> BookingRecord | None: ...


@runtime_checkable
class ReceiptRepository(Protocol):
    async def get(self, transaction_id: str) -> ReceiptClaim | None: ...
    async def create_if_absent(self, claim: ReceiptClaim) -> tuple[ReceiptClaim, bool]: ...
    async def update(self, claim: ReceiptClaim) -> ReceiptClaim: ...
    async def list_claims(self) -> list[ReceiptClaim]: ...


@runtime_checkable
class PlacementRepository(Protocol):
    async def add(self, record: PlacementRecord) -> PlacementRecord: ...
    async def list_for_thread(self, thread_id: str) -> list[PlacementRecord]: ...


@runtime_checkable
class KnowledgeRepository(Protocol):
    async def add(self, entry: KnowledgeEntry) -> KnowledgeEntry: ...
    async def list_all(self) -> list[KnowledgeEntry]: ...


@runtime_checkable
class HitlRepository(Protocol):
    async def add(self, action: HitlAction) -> HitlAction: ...
    async def update(self, action: HitlAction) -> HitlAction: ...
    async def get(self, action_id: int) -> HitlAction | None: ...
    async def list(self, statuses: set[HitlStatus] | None = None) -> list[HitlAction]: ...
    async def find_by_idempotency_key(self, key: str) -> HitlAction | None: ...


@runtime_checkable
class AuditRepository(Protocol):
    async def add(self, entry: AuditEntry) -> AuditEntry: ...
    async def list(self) -> list[AuditEntry]: ...


@runtime_checkable
class CampaignRepository(Protocol):
    async def add_campaign(self, campaign: Campaign) -> Campaign: ...
    async def update_campaign(self, campaign: Campaign) -> Campaign: ...
    async def get_campaign(self, campaign_id: int) -> Campaign | None: ...
    async def list_campaigns(self) -> list[Campaign]: ...
    async def due_campaign_ids(self, now: datetime, limit: int) -> list[int]: ...
    async def try_claim_campaign(self, campaign_id: int, now: datetime) -> Campaign | None: ...
    async def upsert_contact(self, contact: Contact) -> Contact: ...
    async def get_contact(self, thread_id: str) -> Contact | None: ...
    async def list_contacts(self, segment: str | None = None) -> list[Contact]: ...
    async def record_delivery(self, delivery: CampaignDelivery) -> CampaignDelivery: ...
    async def list_deliveries(self, campaign_id: int) -> list[CampaignDelivery]: ...


@runtime_checkable
class ActionNotifier(Protocol):
    async def notify_action(self, action: HitlAction) -> bool: ...
    async def send_simple_alert(self, text: str) -> bool: ...


@runtime_checkable
class MessageSender(Protocol):
    async def send_message(self, chat_id: str, text: str, *, parse_mode: str | None = None) -> bool: ...


@runtime_checkable
class ReceiptExtractor(Protocol):
    async def extract(self, image_bytes: bytes, mime_type: str = "image/jpeg") -> ReceiptExtraction: ...


@runtime_checkable
class PaymentVerifier(Protocol):
    async def confirm(self, claim: ReceiptClaim) -> PaymentVerificationResult: ...


@runtime_checkable
class VoiceAssessor(Protocol):
    async def assess(
        self, audio_bytes: bytes, mime_type: str, target_language: str
    ) -> VoiceEvaluation: ...


@runtime_checkable
class CampaignMessageSender(Protocol):
    async def send_message(self, chat_id: str, text: str) -> bool: ...


class PaymentVerificationResult:
    def __init__(
        self,
        *,
        verified: bool = False,
        status: str = "pending",
        reference: str | None = None,
        reason: str | None = None,
    ) -> None:
        self.verified = verified
        self.status = status
        self.reference = reference
        self.reason = reason

    def __repr__(self) -> str:  # pragma: no cover - diagnostics
        return (
            f"PaymentVerificationResult(verified={self.verified!r}, status={self.status!r}, "
            f"reference={self.reference!r}, reason={self.reason!r})"
        )


class PendingPaymentVerifier:
    """Default provider adapter: contacts no external service and never verifies.

    Receipt extraction remains ``extracted_pending_verification`` until a real
    payment-provider adapter is configured or an authorized reviewer verifies
    the claim manually.
    """

    async def confirm(self, claim: ReceiptClaim) -> PaymentVerificationResult:
        return PaymentVerificationResult(
            verified=False,
            status="pending",
            reason="no_payment_provider_configured",
        )


__all__ = [
    "ActionNotifier",
    "AuditRepository",
    "BookingRepository",
    "CampaignMessageSender",
    "CampaignRepository",
    "HitlRepository",
    "KnowledgeRepository",
    "MessageSender",
    "PaymentVerificationResult",
    "PaymentVerifier",
    "PendingPaymentVerifier",
    "PlacementRepository",
    "ReceiptExtractor",
    "ReceiptRepository",
    "VoiceAssessor",
]
