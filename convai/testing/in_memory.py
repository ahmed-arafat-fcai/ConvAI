"""In-memory repositories and fake ports mirroring the PostgreSQL contracts.

Used by unit/service tests and offline tooling. They intentionally implement the
same transition guards as production adapters (unique claims, atomic campaign
claims, delivery deduplication) so service tests are meaningful.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from convai.domain.enums import CampaignStatus, HitlStatus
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
    utcnow,
)
from convai.domain.state_machine import validate_campaign_transition
from convai.errors import ConflictError, NotFoundError
from convai.services.ports import PaymentVerificationResult, PendingPaymentVerifier


def _next_id(store: dict[int, Any]) -> int:
    return max(store.keys(), default=0) + 1


class InMemoryBookingRepository:
    def __init__(self) -> None:
        self._bookings: dict[str, BookingRecord] = {}

    async def add(self, booking: BookingRecord) -> BookingRecord:
        if booking.booking_id in self._bookings:
            raise ConflictError("Booking code already exists")
        self._bookings[booking.booking_id] = booking.model_copy(deep=True)
        return booking

    async def update(self, booking: BookingRecord) -> BookingRecord:
        if booking.booking_id not in self._bookings:
            raise NotFoundError("Booking not found")
        self._bookings[booking.booking_id] = booking.model_copy(deep=True)
        return booking

    async def get(self, booking_id: str) -> BookingRecord | None:
        item = self._bookings.get(booking_id)
        return item.model_copy(deep=True) if item else None

    async def get_by_thread(self, thread_id: str) -> BookingRecord | None:
        for item in self._bookings.values():
            if item.thread_id == thread_id:
                return item.model_copy(deep=True)
        return None


class InMemoryReceiptRepository:
    def __init__(self) -> None:
        self._claims: dict[str, ReceiptClaim] = {}

    async def get(self, transaction_id: str) -> ReceiptClaim | None:
        item = self._claims.get(transaction_id)
        return item.model_copy(deep=True) if item else None

    async def create_if_absent(self, claim: ReceiptClaim) -> tuple[ReceiptClaim, bool]:
        existing = self._claims.get(claim.transaction_id)
        if existing is not None:
            return existing.model_copy(deep=True), False
        self._claims[claim.transaction_id] = claim.model_copy(deep=True)
        return claim, True

    async def update(self, claim: ReceiptClaim) -> ReceiptClaim:
        if claim.transaction_id not in self._claims:
            raise NotFoundError("Receipt claim not found")
        updated = claim.model_copy(update={"updated_at": utcnow()})
        self._claims[claim.transaction_id] = updated.model_copy(deep=True)
        return updated

    async def list_claims(self) -> list[ReceiptClaim]:
        return [item.model_copy(deep=True) for item in self._claims.values()]


class InMemoryPlacementRepository:
    def __init__(self) -> None:
        self._records: list[PlacementRecord] = []

    async def add(self, record: PlacementRecord) -> PlacementRecord:
        self._records.append(record.model_copy(deep=True))
        return record

    async def list_for_thread(self, thread_id: str) -> list[PlacementRecord]:
        return [r.model_copy(deep=True) for r in self._records if r.thread_id == thread_id]


class InMemoryKnowledgeRepository:
    def __init__(self) -> None:
        self._entries: dict[int, KnowledgeEntry] = {}

    async def add(self, entry: KnowledgeEntry) -> KnowledgeEntry:
        entry_id = entry.id or _next_id(self._entries)
        stored = entry.model_copy(update={"id": entry_id}, deep=True)
        self._entries[entry_id] = stored
        return stored.model_copy(deep=True)

    async def list_all(self) -> list[KnowledgeEntry]:
        return [
            self._entries[key].model_copy(deep=True) for key in sorted(self._entries.keys())
        ]


class InMemoryHitlRepository:
    def __init__(self) -> None:
        self._actions: dict[int, HitlAction] = {}

    async def add(self, action: HitlAction) -> HitlAction:
        if action.idempotency_key:
            for existing in self._actions.values():
                if existing.idempotency_key == action.idempotency_key:
                    raise ConflictError(
                        "HITL idempotency key already exists",
                        details={"idempotency_key": action.idempotency_key},
                    )
        action_id = action.id or _next_id(self._actions)
        stored = action.model_copy(update={"id": action_id}, deep=True)
        self._actions[action_id] = stored
        return stored.model_copy(deep=True)

    async def update(self, action: HitlAction) -> HitlAction:
        if action.id is None or action.id not in self._actions:
            raise NotFoundError("HITL action not found")
        updated = action.model_copy(update={"updated_at": utcnow()}, deep=True)
        self._actions[action.id] = updated
        return updated.model_copy(deep=True)

    async def get(self, action_id: int) -> HitlAction | None:
        item = self._actions.get(action_id)
        return item.model_copy(deep=True) if item else None

    async def list(self, statuses: set[HitlStatus] | None = None) -> list[HitlAction]:
        items = [self._actions[key] for key in sorted(self._actions.keys())]
        if statuses is not None:
            items = [item for item in items if item.status in statuses]
        return [item.model_copy(deep=True) for item in items]

    async def find_by_idempotency_key(self, key: str) -> HitlAction | None:
        for item in self._actions.values():
            if item.idempotency_key == key:
                return item.model_copy(deep=True)
        return None


class InMemoryAuditRepository:
    def __init__(self) -> None:
        self._entries: dict[int, AuditEntry] = {}

    async def add(self, entry: AuditEntry) -> AuditEntry:
        entry_id = entry.id or _next_id(self._entries)
        stored = entry.model_copy(update={"id": entry_id}, deep=True)
        self._entries[entry_id] = stored
        return stored.model_copy(deep=True)

    async def list(self) -> list[AuditEntry]:
        return [self._entries[key].model_copy(deep=True) for key in sorted(self._entries.keys())]


class InMemoryCampaignRepository:
    def __init__(self) -> None:
        self._campaigns: dict[int, Campaign] = {}
        self._contacts: dict[str, Contact] = {}
        self._deliveries: dict[tuple[int, str], CampaignDelivery] = {}

    async def add_campaign(self, campaign: Campaign) -> Campaign:
        campaign_id = campaign.id or _next_id(self._campaigns)
        stored = campaign.model_copy(update={"id": campaign_id}, deep=True)
        self._campaigns[campaign_id] = stored
        return stored.model_copy(deep=True)

    async def update_campaign(self, campaign: Campaign) -> Campaign:
        if campaign.id is None or campaign.id not in self._campaigns:
            raise NotFoundError("Campaign not found")
        updated = campaign.model_copy(update={"updated_at": utcnow()}, deep=True)
        self._campaigns[campaign.id] = updated
        return updated.model_copy(deep=True)

    async def get_campaign(self, campaign_id: int) -> Campaign | None:
        item = self._campaigns.get(campaign_id)
        return item.model_copy(deep=True) if item else None

    async def list_campaigns(self) -> list[Campaign]:
        return [
            self._campaigns[key].model_copy(deep=True) for key in sorted(self._campaigns.keys())
        ]

    def _is_due(self, campaign: Campaign, now: datetime) -> bool:
        if campaign.status == CampaignStatus.READY:
            return True
        if campaign.status == CampaignStatus.SCHEDULED:
            return campaign.scheduled_at is None or campaign.scheduled_at <= now
        if campaign.status == CampaignStatus.APPROVED:
            return campaign.scheduled_at is None or campaign.scheduled_at <= now
        return False

    async def due_campaign_ids(self, now: datetime, limit: int) -> list[int]:
        due = [
            key
            for key in sorted(self._campaigns.keys())
            if self._is_due(self._campaigns[key], now)
        ]
        return due[:limit]

    async def try_claim_campaign(self, campaign_id: int, now: datetime) -> Campaign | None:
        # No await inside the critical section: atomic on a single event loop and
        # mirrors the SQL SELECT ... FOR UPDATE SKIP LOCKED claim.
        campaign = self._campaigns.get(campaign_id)
        if campaign is None or not self._is_due(campaign, now):
            return None
        validate_campaign_transition(campaign.status, CampaignStatus.RUNNING)
        claimed = campaign.model_copy(
            update={"status": CampaignStatus.RUNNING, "updated_at": utcnow()}, deep=True
        )
        self._campaigns[campaign_id] = claimed
        return claimed.model_copy(deep=True)

    async def upsert_contact(self, contact: Contact) -> Contact:
        stored = contact.model_copy(update={"updated_at": utcnow()}, deep=True)
        self._contacts[contact.thread_id] = stored
        return stored.model_copy(deep=True)

    async def get_contact(self, thread_id: str) -> Contact | None:
        item = self._contacts.get(thread_id)
        return item.model_copy(deep=True) if item else None

    async def list_contacts(self, segment: str | None = None) -> list[Contact]:
        items = [self._contacts[key] for key in sorted(self._contacts.keys())]
        if segment and segment != "all":
            items = [item for item in items if item.segment == segment]
        return [item.model_copy(deep=True) for item in items]

    async def record_delivery(self, delivery: CampaignDelivery) -> CampaignDelivery:
        key = (delivery.campaign_id, delivery.thread_id)
        existing = self._deliveries.get(key)
        if existing is not None and existing.status.value == "sent":
            raise ConflictError("Delivery for this recipient was already recorded as sent")
        stored = delivery.model_copy(update={"updated_at": utcnow()}, deep=True)
        self._deliveries[key] = stored
        return stored.model_copy(deep=True)

    async def list_deliveries(self, campaign_id: int) -> list[CampaignDelivery]:
        return [
            delivery.model_copy(deep=True)
            for (cid, _), delivery in sorted(self._deliveries.items())
            if cid == campaign_id
        ]


# --- Fake ports -------------------------------------------------------------


class FakeActionNotifier:
    def __init__(self, result: bool = True) -> None:
        self.result = result
        self.actions: list[HitlAction] = []
        self.alerts: list[str] = []

    async def notify_action(self, action: HitlAction) -> bool:
        self.actions.append(action.model_copy(deep=True))
        return self.result

    async def send_simple_alert(self, text: str) -> bool:
        self.alerts.append(text)
        return self.result


class FakeMessageSender:
    def __init__(self, result: bool = True, fail_for: set[str] | None = None) -> None:
        self.result = result
        self.fail_for = fail_for or set()
        self.messages: list[tuple[str, str]] = []

    async def send_message(self, chat_id: str, text: str, *, parse_mode: str | None = None) -> bool:
        if chat_id in self.fail_for:
            return False
        self.messages.append((str(chat_id), text))
        return self.result


class FakeReceiptExtractor:
    def __init__(self, extraction: ReceiptExtraction | Exception) -> None:
        self.extraction = extraction
        self.calls: list[tuple[bytes, str]] = []

    async def extract(self, image_bytes: bytes, mime_type: str = "image/jpeg") -> ReceiptExtraction:
        self.calls.append((image_bytes, mime_type))
        if isinstance(self.extraction, Exception):
            raise self.extraction
        return self.extraction.model_copy(deep=True)


class FakePaymentVerifier:
    def __init__(self, result: PaymentVerificationResult) -> None:
        self.result = result
        self.calls: list[ReceiptClaim] = []

    async def confirm(self, claim: ReceiptClaim) -> PaymentVerificationResult:
        self.calls.append(claim.model_copy(deep=True))
        return self.result


class FakeVoiceAssessor:
    def __init__(self, evaluation: VoiceEvaluation | Exception) -> None:
        self.evaluation = evaluation
        self.calls: list[tuple[int, str, str]] = []

    async def assess(
        self, audio_bytes: bytes, mime_type: str, target_language: str
    ) -> VoiceEvaluation:
        self.calls.append((len(audio_bytes), mime_type, target_language))
        if isinstance(self.evaluation, Exception):
            raise self.evaluation
        return self.evaluation.model_copy(deep=True)


__all__ = [
    "FakeActionNotifier",
    "FakeMessageSender",
    "FakePaymentVerifier",
    "FakeReceiptExtractor",
    "FakeVoiceAssessor",
    "InMemoryAuditRepository",
    "InMemoryBookingRepository",
    "InMemoryCampaignRepository",
    "InMemoryHitlRepository",
    "InMemoryKnowledgeRepository",
    "InMemoryPlacementRepository",
    "InMemoryReceiptRepository",
    "PendingPaymentVerifier",
]
