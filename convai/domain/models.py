"""Typed domain models shared by services, repositories and interfaces.

These models are plain Pydantic data containers. They contain no I/O and never
grant privileged state on their own; services validate transitions explicitly.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from convai.domain.enums import (
    CampaignStatus,
    ConsentStatus,
    DeliveryStatus,
    HitlStatus,
    ReceiptStatus,
)

CEFRLevel = Literal["A1", "A2", "B1", "B2", "C1", "C2"]


def utcnow() -> datetime:
    return datetime.now(UTC)


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="ignore", use_enum_values=False)


# --- Conversation / lead ---------------------------------------------------


class LeadProfile(DomainModel):
    telegram_id: str | None = None
    name: str | None = None
    target_language: str | None = None
    motivation: str | None = None
    current_level: str | None = None
    timeline: str | None = None
    budget_signal: str | None = None
    preferred_slot: str | None = None
    job_title: str | None = None
    target_goal: str | None = None

    def merged(self, updates: dict[str, Any]) -> LeadProfile:
        """Merge only non-empty known fields from a model-proposed update."""
        known = set(type(self).model_fields)
        cleaned = {
            key: value
            for key, value in updates.items()
            if key in known and value not in (None, "")
        }
        return self.model_copy(update=cleaned)


class LLMConversationDecision(DomainModel):
    """Structured output expected from the conversation model.

    ``stage`` is intentionally a plain string because model output is untrusted;
    the graph normalizes and validates it against the transition table.
    """

    lead_updates: dict[str, Any] = Field(default_factory=dict)
    stage: str = "qualifying"
    reply: str = Field(min_length=1, max_length=4000)

    @field_validator("lead_updates", mode="before")
    @classmethod
    def _coerce_lead_updates(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}


# --- Receipts --------------------------------------------------------------


class ReceiptExtraction(DomainModel):
    """Candidate fields extracted from an image. Never proof of payment."""

    is_valid_receipt: bool = False
    transaction_id: str | None = None
    amount: float | None = Field(default=None, ge=0)
    payment_method: str | None = None
    sender: str | None = None
    receiver: str | None = None
    fraud_signals: list[str] = Field(default_factory=list)

    @field_validator("transaction_id", mode="before")
    @classmethod
    def _clean_transaction_id(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @field_validator("fraud_signals", mode="before")
    @classmethod
    def _coerce_signals(cls, value: Any) -> list[str]:
        if not value:
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, (list, tuple, set)):
            return [str(item) for item in value if str(item).strip()]
        return []


class ReceiptClaim(DomainModel):
    transaction_id: str
    booking_id: str = "N/A"
    thread_id: str
    amount: float | None = Field(default=None, ge=0)
    sender_account: str | None = None
    receiver_account: str | None = None
    payment_method: str | None = None
    status: ReceiptStatus = ReceiptStatus.EXTRACTED_PENDING_VERIFICATION
    fraud_signals: list[str] = Field(default_factory=list)
    verified_by: str | None = None
    verification_reference: str | None = None
    verification_reason: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def is_verified(self) -> bool:
        return self.status.is_verified


# --- Placement / voice -----------------------------------------------------


class VoiceEvaluation(DomainModel):
    status: Literal["evaluated", "unavailable", "rejected"] = "unavailable"
    assessed_level: CEFRLevel | None = None
    transcription: str = ""
    strengths: str = ""
    areas_for_growth: str = ""
    reply_to_user: str = ""
    error: str | None = None

    @property
    def has_valid_level(self) -> bool:
        return self.status == "evaluated" and self.assessed_level is not None


class PlacementRecord(DomainModel):
    thread_id: str
    booking_id: str = "N/A"
    target_language: str = "الإنجليزية"
    status: Literal["evaluated", "unavailable", "rejected"]
    assessed_level: CEFRLevel | None = None
    transcription: str = ""
    strengths: str = ""
    areas_for_growth: str = ""
    feedback_summary: str = ""
    created_at: datetime = Field(default_factory=utcnow)


# --- Bookings --------------------------------------------------------------


class BookingRecord(DomainModel):
    booking_id: str
    thread_id: str
    customer_name: str = "عميل الأكاديمية"
    target_language: str = "غير محدد"
    preferred_slot: str = "غير محدد"
    status: Literal["pending_deposit", "confirmed", "cancelled"] = "pending_deposit"
    payment_status: Literal["pending_verification", "verified", "rejected"] = (
        "pending_verification"
    )
    created_at: datetime = Field(default_factory=utcnow)


# --- HITL ------------------------------------------------------------------


class HitlAction(DomainModel):
    id: int | None = None
    action_type: str = "new_question"
    thread_id: str = ""
    customer_name: str = ""
    input_payload: dict[str, Any] = Field(default_factory=dict)
    proposed_response: str | None = None
    final_response: str | None = None
    status: HitlStatus = HitlStatus.PENDING
    idempotency_key: str | None = None
    editing_by: str | None = None
    dispatch_attempts: int = 0
    last_error: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    resolved_at: datetime | None = None
    updated_at: datetime = Field(default_factory=utcnow)


class AuditEntry(DomainModel):
    id: int | None = None
    actor: str = "system"
    action: str
    entity_type: str
    entity_id: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)


# --- Knowledge -------------------------------------------------------------


class KnowledgeEntry(DomainModel):
    id: int | None = None
    topic: str = "general"
    question: str
    approved_answer: str
    source: str = "human_verified"
    created_at: datetime = Field(default_factory=utcnow)


class KnowledgeSearchResult(DomainModel):
    entry: KnowledgeEntry | None = None
    score: float = 0.0
    exact: bool = False


# --- Campaigns / consent ---------------------------------------------------


class Contact(DomainModel):
    thread_id: str
    name: str = "عميل"
    consent_status: ConsentStatus = ConsentStatus.UNKNOWN
    segment: str = "all"
    is_test: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Campaign(DomainModel):
    id: int | None = None
    campaign_name: str = "حملة تسويقية جديدة"
    target_segment: str = "all"
    message_copy: str = ""
    call_to_action: str = ""
    status: CampaignStatus = CampaignStatus.DRAFT
    approval_action_id: int | None = None
    scheduled_at: datetime | None = None
    sent_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    created_by: str | None = None
    approved_by: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class CampaignDelivery(DomainModel):
    campaign_id: int
    thread_id: str
    status: DeliveryStatus = DeliveryStatus.PENDING
    attempts: int = 0
    error: str | None = None
    sent_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class EscalationResult(DomainModel):
    required: bool = False
    action_id: int | None = None
    reason: str | None = None
    reply: str = (
        "أهلاً بك! جاري مراجعة طلبك بدقة مع مسؤول الكورسات، وسأوافيك بالتفاصيل الصحيحة خلال دقيقة."
    )


__all__ = [
    "AuditEntry",
    "BookingRecord",
    "CEFRLevel",
    "Campaign",
    "CampaignDelivery",
    "Contact",
    "DomainModel",
    "EscalationResult",
    "HitlAction",
    "KnowledgeEntry",
    "KnowledgeSearchResult",
    "LLMConversationDecision",
    "LeadProfile",
    "PlacementRecord",
    "ReceiptClaim",
    "ReceiptExtraction",
    "VoiceEvaluation",
    "utcnow",
]
