"""Pure domain layer: enums, state machines, typed models and errors."""
from __future__ import annotations

from convai.domain.enums import (
    CampaignStatus,
    ConsentStatus,
    ConversationStage,
    HitlStatus,
    ReceiptStatus,
)
from convai.domain.models import (
    LeadProfile,
    LLMConversationDecision,
    ReceiptClaim,
    ReceiptExtraction,
    VoiceEvaluation,
)

__all__ = [
    "CampaignStatus",
    "ConsentStatus",
    "ConversationStage",
    "HitlStatus",
    "LLMConversationDecision",
    "LeadProfile",
    "ReceiptClaim",
    "ReceiptExtraction",
    "ReceiptStatus",
    "VoiceEvaluation",
]
