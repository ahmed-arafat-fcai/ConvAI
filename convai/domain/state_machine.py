"""State machines and alias normalization for all ConvAI workflows.

Every business transition is validated here. AI-proposed conversation stages
pass through :func:`normalize_stage` and :func:`validate_conversation_transition`.
"""
from __future__ import annotations

from enum import Enum
from typing import TypeVar

from convai.domain.enums import (
    CampaignStatus,
    ConsentStatus,
    ConversationStage,
    HitlStatus,
    ReceiptStatus,
)
from convai.errors import DomainValidationError, InvalidStateTransitionError

EnumT = TypeVar("EnumT", bound=Enum)


def _coerce(enum_cls: type[EnumT], value: EnumT | str) -> EnumT:
    if isinstance(value, enum_cls):
        return value
    try:
        return enum_cls(str(value).strip().lower())
    except ValueError as exc:
        allowed = ", ".join(item.value for item in enum_cls)
        raise DomainValidationError(
            f"Unknown {enum_cls.__name__} value. Allowed values: {allowed}"
        ) from exc


def _validate(
    enum_cls: type[EnumT],
    transitions: dict[EnumT, frozenset[EnumT]],
    current: EnumT | str,
    target: EnumT | str,
    *,
    allow_same: bool = True,
) -> EnumT:
    source = _coerce(enum_cls, current)
    destination = _coerce(enum_cls, target)
    if allow_same and source == destination:
        return destination
    if destination not in transitions.get(source, frozenset()):
        raise InvalidStateTransitionError(
            f"{enum_cls.__name__} transition {source.value!r} -> {destination.value!r} is not allowed",
            details={"current": source.value, "target": destination.value},
        )
    return destination


# --- Conversation ---------------------------------------------------------

CONVERSATION_ALIASES: dict[str, ConversationStage] = {
    "new": ConversationStage.NEW,
    "qualifying": ConversationStage.QUALIFYING,
    "answering": ConversationStage.QUALIFYING,
    "assessing": ConversationStage.ASSESSING,
    "testing": ConversationStage.ASSESSING,
    "negotiating": ConversationStage.NEGOTIATING,
    "objection": ConversationStage.NEGOTIATING,
    "awaiting_deposit": ConversationStage.AWAITING_DEPOSIT,
    "awaiting_receipt": ConversationStage.AWAITING_DEPOSIT,
    "booking": ConversationStage.AWAITING_DEPOSIT,
    "booked": ConversationStage.BOOKED,
    "completed": ConversationStage.COMPLETED,
    "escalated": ConversationStage.ESCALATED,
    "human": ConversationStage.ESCALATED,
    "closed": ConversationStage.CLOSED,
}

CONVERSATION_TRANSITIONS: dict[ConversationStage, frozenset[ConversationStage]] = {
    ConversationStage.NEW: frozenset(
        {
            ConversationStage.QUALIFYING,
            ConversationStage.ASSESSING,
            ConversationStage.ESCALATED,
            ConversationStage.CLOSED,
        }
    ),
    ConversationStage.QUALIFYING: frozenset(
        {
            ConversationStage.ASSESSING,
            ConversationStage.NEGOTIATING,
            ConversationStage.AWAITING_DEPOSIT,
            ConversationStage.ESCALATED,
            ConversationStage.CLOSED,
        }
    ),
    ConversationStage.ASSESSING: frozenset(
        {
            ConversationStage.QUALIFYING,
            ConversationStage.NEGOTIATING,
            ConversationStage.AWAITING_DEPOSIT,
            ConversationStage.ESCALATED,
            ConversationStage.CLOSED,
        }
    ),
    ConversationStage.NEGOTIATING: frozenset(
        {
            ConversationStage.ASSESSING,
            ConversationStage.AWAITING_DEPOSIT,
            ConversationStage.ESCALATED,
            ConversationStage.CLOSED,
        }
    ),
    ConversationStage.AWAITING_DEPOSIT: frozenset(
        {
            ConversationStage.NEGOTIATING,
            # BOOKED is additionally gated on verification in validate below.
            ConversationStage.BOOKED,
            ConversationStage.ESCALATED,
            ConversationStage.CLOSED,
        }
    ),
    ConversationStage.BOOKED: frozenset(
        {ConversationStage.COMPLETED, ConversationStage.ESCALATED, ConversationStage.CLOSED}
    ),
    ConversationStage.COMPLETED: frozenset(
        {ConversationStage.ESCALATED, ConversationStage.CLOSED}
    ),
    ConversationStage.ESCALATED: frozenset(
        {
            ConversationStage.QUALIFYING,
            ConversationStage.ASSESSING,
            ConversationStage.NEGOTIATING,
            ConversationStage.AWAITING_DEPOSIT,
            ConversationStage.CLOSED,
        }
    ),
    ConversationStage.CLOSED: frozenset(),
}


def normalize_stage(value: ConversationStage | str | None, *, default: ConversationStage = ConversationStage.QUALIFYING) -> ConversationStage:
    """Normalize a stage value or legacy alias."""
    if value is None:
        return default
    if isinstance(value, ConversationStage):
        return value
    normalized = str(value).strip().lower()
    if normalized in CONVERSATION_ALIASES:
        return CONVERSATION_ALIASES[normalized]
    # Fall back to the default rather than letting arbitrary model text set state.
    return default


def validate_conversation_transition(
    current: ConversationStage | str,
    target: ConversationStage | str,
    *,
    deposit_verified: bool = False,
) -> ConversationStage:
    """Validate a conversation stage change.

    ``awaiting_deposit -> booked`` and ``booked -> completed`` are denied unless
    the caller confirms that a payment provider or authorized reviewer has
    verified the deposit. AI model output alone can never satisfy this.
    """
    source = _coerce(ConversationStage, current)
    destination = _coerce(ConversationStage, target)
    if source == destination:
        return destination
    if destination in {ConversationStage.BOOKED, ConversationStage.COMPLETED} and not deposit_verified:
        raise InvalidStateTransitionError(
            f"Stage {destination.value!r} requires verified payment confirmation",
            code="payment_verification_required",
            details={"current": source.value, "target": destination.value},
        )
    return _validate(ConversationStage, CONVERSATION_TRANSITIONS, source, destination)


# --- Receipts -------------------------------------------------------------

RECEIPT_TRANSITIONS: dict[ReceiptStatus, frozenset[ReceiptStatus]] = {
    ReceiptStatus.EXTRACTED_PENDING_VERIFICATION: frozenset(
        {
            ReceiptStatus.PROVIDER_VERIFIED,
            ReceiptStatus.MANUAL_VERIFIED,
            ReceiptStatus.REJECTED,
            ReceiptStatus.DUPLICATE_FLAGGED,
        }
    ),
    ReceiptStatus.LEGACY_UNVERIFIED: frozenset(
        {
            ReceiptStatus.MANUAL_VERIFIED,
            ReceiptStatus.PROVIDER_VERIFIED,
            ReceiptStatus.REJECTED,
        }
    ),
    ReceiptStatus.PROVIDER_VERIFIED: frozenset(),
    ReceiptStatus.MANUAL_VERIFIED: frozenset(),
    ReceiptStatus.REJECTED: frozenset(),
    ReceiptStatus.DUPLICATE_FLAGGED: frozenset({ReceiptStatus.REJECTED}),
}


def validate_receipt_transition(current: ReceiptStatus | str, target: ReceiptStatus | str) -> ReceiptStatus:
    # Same-status calls are rejected too, so terminal verified/rejected claims
    # cannot be re-verified or silently overwritten.
    return _validate(ReceiptStatus, RECEIPT_TRANSITIONS, current, target, allow_same=False)


# --- HITL -----------------------------------------------------------------

HITL_TRANSITIONS: dict[HitlStatus, frozenset[HitlStatus]] = {
    HitlStatus.PENDING: frozenset(
        {
            HitlStatus.EDITING,
            HitlStatus.APPROVED,
            HitlStatus.MODIFIED,
            HitlStatus.APPROVED_PENDING_DISPATCH,
            HitlStatus.REJECTED,
            HitlStatus.EXPIRED,
        }
    ),
    HitlStatus.EDITING: frozenset(
        {
            HitlStatus.APPROVED,
            HitlStatus.MODIFIED,
            HitlStatus.APPROVED_PENDING_DISPATCH,
            HitlStatus.REJECTED,
        }
    ),
    HitlStatus.APPROVED: frozenset(
        {HitlStatus.APPROVED_PENDING_DISPATCH, HitlStatus.DISPATCHED, HitlStatus.DISPATCH_FAILED}
    ),
    HitlStatus.MODIFIED: frozenset(
        {HitlStatus.APPROVED_PENDING_DISPATCH, HitlStatus.DISPATCHED, HitlStatus.DISPATCH_FAILED}
    ),
    HitlStatus.APPROVED_PENDING_DISPATCH: frozenset(
        {HitlStatus.DISPATCHED, HitlStatus.DISPATCH_FAILED, HitlStatus.REJECTED}
    ),
    HitlStatus.DISPATCH_FAILED: frozenset(
        {HitlStatus.APPROVED_PENDING_DISPATCH, HitlStatus.DISPATCHED, HitlStatus.REJECTED}
    ),
    HitlStatus.DISPATCHED: frozenset(),
    HitlStatus.REJECTED: frozenset(),
    HitlStatus.EXPIRED: frozenset(),
}


def validate_hitl_transition(current: HitlStatus | str, target: HitlStatus | str) -> HitlStatus:
    return _validate(HitlStatus, HITL_TRANSITIONS, current, target)


# --- Campaigns ------------------------------------------------------------

CAMPAIGN_TRANSITIONS: dict[CampaignStatus, frozenset[CampaignStatus]] = {
    CampaignStatus.DRAFT: frozenset({CampaignStatus.PENDING_APPROVAL, CampaignStatus.CANCELLED}),
    CampaignStatus.PENDING_APPROVAL: frozenset(
        {CampaignStatus.APPROVED, CampaignStatus.CANCELLED}
    ),
    CampaignStatus.APPROVED: frozenset(
        {
            CampaignStatus.SCHEDULED,
            CampaignStatus.READY,
            CampaignStatus.RUNNING,
            CampaignStatus.CANCELLED,
        }
    ),
    CampaignStatus.SCHEDULED: frozenset(
        {CampaignStatus.READY, CampaignStatus.RUNNING, CampaignStatus.CANCELLED, CampaignStatus.FAILED}
    ),
    CampaignStatus.READY: frozenset({CampaignStatus.RUNNING, CampaignStatus.CANCELLED, CampaignStatus.FAILED}),
    CampaignStatus.RUNNING: frozenset(
        {
            CampaignStatus.COMPLETED,
            CampaignStatus.COMPLETED_WITH_ERRORS,
            CampaignStatus.FAILED,
        }
    ),
    CampaignStatus.COMPLETED: frozenset(),
    CampaignStatus.COMPLETED_WITH_ERRORS: frozenset(),
    CampaignStatus.FAILED: frozenset(),
    CampaignStatus.CANCELLED: frozenset(),
}


def validate_campaign_transition(current: CampaignStatus | str, target: CampaignStatus | str) -> CampaignStatus:
    return _validate(CampaignStatus, CAMPAIGN_TRANSITIONS, current, target, allow_same=False)


# --- Consent --------------------------------------------------------------

CONSENT_TRANSITIONS: dict[ConsentStatus, frozenset[ConsentStatus]] = {
    ConsentStatus.UNKNOWN: frozenset({ConsentStatus.OPTED_IN, ConsentStatus.OPTED_OUT}),
    ConsentStatus.OPTED_IN: frozenset({ConsentStatus.OPTED_OUT}),
    ConsentStatus.OPTED_OUT: frozenset({ConsentStatus.OPTED_IN}),
}


def validate_consent_transition(current: ConsentStatus | str, target: ConsentStatus | str) -> ConsentStatus:
    return _validate(ConsentStatus, CONSENT_TRANSITIONS, current, target)


__all__ = [
    "CAMPAIGN_TRANSITIONS",
    "CONSENT_TRANSITIONS",
    "CONVERSATION_ALIASES",
    "CONVERSATION_TRANSITIONS",
    "HITL_TRANSITIONS",
    "RECEIPT_TRANSITIONS",
    "normalize_stage",
    "validate_campaign_transition",
    "validate_consent_transition",
    "validate_conversation_transition",
    "validate_hitl_transition",
    "validate_receipt_transition",
]
