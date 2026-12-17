"""Canonical workflow enums."""
from __future__ import annotations

from enum import Enum


class ConversationStage(str, Enum):
    NEW = "new"
    QUALIFYING = "qualifying"
    ASSESSING = "assessing"
    NEGOTIATING = "negotiating"
    AWAITING_DEPOSIT = "awaiting_deposit"
    BOOKED = "booked"
    COMPLETED = "completed"
    ESCALATED = "escalated"
    CLOSED = "closed"


class ReceiptStatus(str, Enum):
    EXTRACTED_PENDING_VERIFICATION = "extracted_pending_verification"
    PROVIDER_VERIFIED = "provider_verified"
    MANUAL_VERIFIED = "manual_verified"
    REJECTED = "rejected"
    DUPLICATE_FLAGGED = "duplicate_flagged"
    LEGACY_UNVERIFIED = "legacy_unverified"

    @property
    def is_verified(self) -> bool:
        return self in {ReceiptStatus.PROVIDER_VERIFIED, ReceiptStatus.MANUAL_VERIFIED}


class HitlStatus(str, Enum):
    PENDING = "pending"
    EDITING = "editing"
    APPROVED = "approved"
    MODIFIED = "modified"
    APPROVED_PENDING_DISPATCH = "approved_pending_dispatch"
    DISPATCHED = "dispatched"
    DISPATCH_FAILED = "dispatch_failed"
    REJECTED = "rejected"
    EXPIRED = "expired"

    @property
    def is_terminal(self) -> bool:
        return self in {HitlStatus.DISPATCHED, HitlStatus.REJECTED, HitlStatus.EXPIRED}


class CampaignStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    SCHEDULED = "scheduled"
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {
            CampaignStatus.COMPLETED,
            CampaignStatus.COMPLETED_WITH_ERRORS,
            CampaignStatus.FAILED,
            CampaignStatus.CANCELLED,
        }


class ConsentStatus(str, Enum):
    UNKNOWN = "unknown"
    OPTED_IN = "opted_in"
    OPTED_OUT = "opted_out"


class DeliveryStatus(str, Enum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED_NO_CONSENT = "skipped_no_consent"
    SKIPPED_TEST = "skipped_test"


class UserRole(str, Enum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


__all__ = [
    "CampaignStatus",
    "ConsentStatus",
    "ConversationStage",
    "DeliveryStatus",
    "HitlStatus",
    "ReceiptStatus",
    "UserRole",
]
