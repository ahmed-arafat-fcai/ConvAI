"""Unit tests for canonical domain state machines, models and settings (Phase 2)."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from convai.domain.enums import (
    CampaignStatus,
    ConsentStatus,
    ConversationStage,
    HitlStatus,
    ReceiptStatus,
)
from convai.domain.models import (
    BookingRecord,
    LeadProfile,
    LLMConversationDecision,
    ReceiptExtraction,
    VoiceEvaluation,
)
from convai.domain.state_machine import (
    normalize_stage,
    validate_campaign_transition,
    validate_consent_transition,
    validate_conversation_transition,
    validate_hitl_transition,
    validate_receipt_transition,
)
from convai.errors import DomainValidationError, InvalidStateTransitionError
from convai.settings import Settings

# --- Conversation stages ---------------------------------------------------


def test_legacy_stage_aliases_are_normalized():
    assert normalize_stage("awaiting_receipt") is ConversationStage.AWAITING_DEPOSIT
    assert normalize_stage("booking") is ConversationStage.AWAITING_DEPOSIT
    assert normalize_stage("objection") is ConversationStage.NEGOTIATING
    assert normalize_stage("unknown-garbage") is ConversationStage.QUALIFYING


def test_valid_conversation_transition():
    assert (
        validate_conversation_transition("qualifying", "assessing")
        is ConversationStage.ASSESSING
    )
    assert (
        validate_conversation_transition("qualifying", "awaiting_deposit")
        is ConversationStage.AWAITING_DEPOSIT
    )


def test_booked_requires_verified_deposit():
    with pytest.raises(InvalidStateTransitionError) as exc_info:
        validate_conversation_transition("awaiting_deposit", "booked", deposit_verified=False)
    assert exc_info.value.code == "payment_verification_required"

    assert (
        validate_conversation_transition("awaiting_deposit", "booked", deposit_verified=True)
        is ConversationStage.BOOKED
    )


def test_completed_requires_verified_deposit_and_valid_source():
    with pytest.raises(InvalidStateTransitionError):
        validate_conversation_transition("booked", "completed", deposit_verified=False)
    assert (
        validate_conversation_transition("booked", "completed", deposit_verified=True)
        is ConversationStage.COMPLETED
    )
    with pytest.raises(InvalidStateTransitionError):
        validate_conversation_transition("qualifying", "booked", deposit_verified=True)


def test_invalid_conversation_jump_is_rejected():
    with pytest.raises(InvalidStateTransitionError):
        validate_conversation_transition("qualifying", "booked", deposit_verified=True)
    with pytest.raises(InvalidStateTransitionError):
        validate_conversation_transition("closed", "qualifying")


def test_unknown_stage_name_raises_validation_error():
    with pytest.raises(DomainValidationError):
        validate_conversation_transition("qualifying", "not_a_stage")


# --- Receipts --------------------------------------------------------------


def test_receipt_extraction_can_only_move_to_verification_or_rejection():
    assert (
        validate_receipt_transition(
            ReceiptStatus.EXTRACTED_PENDING_VERIFICATION, ReceiptStatus.MANUAL_VERIFIED
        )
        is ReceiptStatus.MANUAL_VERIFIED
    )
    assert (
        validate_receipt_transition("extracted_pending_verification", "provider_verified")
        is ReceiptStatus.PROVIDER_VERIFIED
    )
    assert (
        validate_receipt_transition("legacy_unverified", "manual_verified")
        is ReceiptStatus.MANUAL_VERIFIED
    )
    with pytest.raises(InvalidStateTransitionError):
        validate_receipt_transition("provider_verified", "manual_verified")
    with pytest.raises(InvalidStateTransitionError):
        validate_receipt_transition("rejected", "manual_verified")
    assert ReceiptStatus.PROVIDER_VERIFIED.is_verified is True
    assert ReceiptStatus.EXTRACTED_PENDING_VERIFICATION.is_verified is False
    assert ReceiptStatus.LEGACY_UNVERIFIED.is_verified is False


# --- HITL / campaigns / consent -------------------------------------------


def test_hitl_transitions_require_dispatch_gate():
    assert (
        validate_hitl_transition("pending", "approved_pending_dispatch")
        is HitlStatus.APPROVED_PENDING_DISPATCH
    )
    assert (
        validate_hitl_transition("dispatch_failed", "dispatched") is HitlStatus.DISPATCHED
    )
    assert (
        validate_hitl_transition("dispatch_failed", "approved_pending_dispatch")
        is HitlStatus.APPROVED_PENDING_DISPATCH
    )
    with pytest.raises(InvalidStateTransitionError):
        validate_hitl_transition("pending", "dispatched")
    with pytest.raises(InvalidStateTransitionError):
        validate_hitl_transition("dispatched", "rejected")
    assert HitlStatus.DISPATCHED.is_terminal
    assert not HitlStatus.DISPATCH_FAILED.is_terminal


def test_campaign_cannot_jump_from_pending_approval_to_running():
    assert (
        validate_campaign_transition("pending_approval", "approved")
        is CampaignStatus.APPROVED
    )
    assert validate_campaign_transition("approved", "running") is CampaignStatus.RUNNING
    with pytest.raises(InvalidStateTransitionError):
        validate_campaign_transition("pending_approval", "running")
    with pytest.raises(InvalidStateTransitionError):
        validate_campaign_transition("pending_approval", "ready")
    with pytest.raises(InvalidStateTransitionError):
        validate_campaign_transition("draft", "draft")


def test_consent_transitions():
    assert validate_consent_transition("unknown", "opted_in") is ConsentStatus.OPTED_IN
    assert validate_consent_transition("opted_in", "opted_out") is ConsentStatus.OPTED_OUT
    assert validate_consent_transition("opted_out", "opted_in") is ConsentStatus.OPTED_IN
    assert validate_consent_transition("unknown", "unknown") is ConsentStatus.UNKNOWN
    with pytest.raises(InvalidStateTransitionError):
        validate_consent_transition("opted_in", "unknown")
    with pytest.raises(InvalidStateTransitionError):
        validate_consent_transition("opted_out", "unknown")


# --- Models ----------------------------------------------------------------


def test_models_reject_invalid_values_and_clean_inputs():
    with pytest.raises(ValidationError):
        ReceiptExtraction(amount=-5)
    with pytest.raises(ValidationError):
        VoiceEvaluation(assessed_level="Z9")
    with pytest.raises(ValidationError):
        LLMConversationDecision(reply="")

    extraction = ReceiptExtraction(
        is_valid_receipt=True,
        transaction_id="  TX-1  ",
        amount=100,
        fraud_signals="blurry",
    )
    assert extraction.transaction_id == "TX-1"
    assert extraction.fraud_signals == ["blurry"]

    profile = LeadProfile(name="Ali", untrusted_note="x").merged(
        {"name": "Omar", "target_goal": "IELTS", "unknown": "ignored", "job_title": ""}
    )
    assert profile.name == "Omar"
    assert profile.target_goal == "IELTS"
    assert profile.job_title is None

    booking = BookingRecord(booking_id="MK-0001", thread_id="123")
    assert booking.status == "pending_deposit"
    assert booking.payment_status == "pending_verification"


# --- Settings / security primitives ---------------------------------------


def test_safe_summary_never_exposes_secrets():
    settings = Settings(
        postgres_db_url="postgresql://user:supersecret@localhost/db",
        google_api_key="AIza" + "x" * 30,
        telegram_bot_token="123456:abcdefghijklmnopqrstuvwxyz",
        session_secret="s" * 40,
        admin_password="admin-password-value",
        admin_password_hash="$2b$12$" + "y" * 40,
    )
    summary = settings.safe_summary()
    rendered = repr(settings) + repr(summary)
    assert "supersecret" not in rendered
    assert "AIza" not in rendered
    assert "abcdefghijklmnopqrstuvwxyz" not in rendered
    assert "admin-password-value" not in rendered
    assert "$2b$12$" not in rendered
    assert summary["postgres_configured"] is True
    assert summary["session_secret_configured"] is True


def test_production_settings_fail_closed_without_secure_session_config():
    with pytest.raises(ValidationError):
        Settings(environment="production", cookie_secure=False, session_secret="s" * 40)
    with pytest.raises(ValidationError):
        Settings(environment="production", cookie_secure=True, session_secret="short")
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            cookie_secure=True,
            session_secret="replace_with_a_real_secret_value_1234567890",
        )
    settings = Settings(
        environment="production",
        cookie_secure=True,
        session_secret="s" * 40,
        telegram_webhook_secret="w" * 40,
        postgres_db_url="postgresql://user:pass@db.internal/convai",
        admin_password_hash="$2b$12$" + "y" * 40,
        telegram_admin_chat_id="12345",
        telegram_bot_token="123456:abcdefghijklmnopqrstuvwxyz",
        escrow_payment_number="PAYMENT_NUMBER_TEST",
    )
    assert settings.is_production is True
    assert settings.validate_startup(role="all") is None


def test_production_configuration_issues_report_keys_not_values():
    settings = Settings(
        environment="production",
        cookie_secure=True,
        session_secret="s" * 40,
        telegram_webhook_secret="",
        postgres_db_url="",
        admin_password_hash="",
        admin_password="",
        google_api_key="",
    )
    issues = settings.configuration_issues(role="api")
    joined = " | ".join(issues)
    assert "POSTGRES_DB_URL" in joined
    assert "TELEGRAM_WEBHOOK_SECRET" in joined
    assert "Admin password/hash" in joined


def test_sop_path_resolution_prefers_explicit_override(tmp_path):
    custom = tmp_path / "private.md"
    custom.write_text("# custom", encoding="utf-8")
    settings = Settings(sop_path=str(custom))
    assert settings.resolved_sop_path == custom


def test_admin_allowlists_ignore_placeholders():
    settings = Settings(
        telegram_admin_chat_ids="111, 222, not_configured, placeholder_chat",
        telegram_admin_chat_id="333",
        telegram_admin_user_ids="9, 10",
    )
    assert settings.admin_chat_allowlist == {"111", "222", "333"}
    assert settings.admin_user_allowlist == {"9", "10"}
