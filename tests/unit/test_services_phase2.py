"""Offline unit tests for the Phase 2 application services.

All repositories and external ports are in-memory fakes; no database, LLM,
Telegram, payment provider or SMTP service is contacted.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from convai.domain.enums import (
    CampaignStatus,
    ConsentStatus,
    DeliveryStatus,
    HitlStatus,
    ReceiptStatus,
)
from convai.domain.models import (
    HitlAction,
    ReceiptExtraction,
    VoiceEvaluation,
)
from convai.errors import (
    AuthorizationError,
    ConflictError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from convai.security.rbac import Permission, Principal, principal_for_role
from convai.services.bookings import BookingService
from convai.services.campaigns import CampaignService
from convai.services.hitl import HitlService, detect_escalation
from convai.services.knowledge import KnowledgeService, normalize_question
from convai.services.placement import PlacementService, detect_audio_mime
from convai.services.ports import PaymentVerificationResult, PendingPaymentVerifier
from convai.services.receipts import ReceiptService
from convai.testing.in_memory import (
    FakeActionNotifier,
    FakeMessageSender,
    FakePaymentVerifier,
    FakeReceiptExtractor,
    FakeVoiceAssessor,
    InMemoryAuditRepository,
    InMemoryBookingRepository,
    InMemoryCampaignRepository,
    InMemoryHitlRepository,
    InMemoryKnowledgeRepository,
    InMemoryPlacementRepository,
    InMemoryReceiptRepository,
)


def run(coro):
    return asyncio.run(coro)


ADMIN = principal_for_role("root", "admin")
OPERATOR = principal_for_role("ops", "operator")
VIEWER = principal_for_role("guest", "viewer")


def _extraction(**overrides) -> ReceiptExtraction:
    payload = {
        "is_valid_receipt": True,
        "transaction_id": "TX-1001",
        "amount": 250.0,
        "payment_method": "InstaPay",
        "sender": "0100000000",
        "receiver": "0150000000",
        "fraud_signals": [],
    }
    payload.update(overrides)
    return ReceiptExtraction(**payload)


# --- RBAC ---------------------------------------------------------------


def test_rbac_roles_are_hierarchical():
    assert VIEWER.has(Permission.ANALYTICS_READ)
    assert not VIEWER.has(Permission.HITL_RESOLVE)
    assert OPERATOR.has(Permission.HITL_RESOLVE)
    assert OPERATOR.has(Permission.HITL_DISPATCH)
    assert not OPERATOR.has(Permission.CAMPAIGNS_APPROVE)
    assert not OPERATOR.has(Permission.RECEIPT_VERIFY)
    assert ADMIN.has(Permission.CAMPAIGNS_APPROVE)
    assert ADMIN.has(Permission.RECEIPT_VERIFY)
    assert ADMIN.has(Permission.KNOWLEDGE_WRITE)

    with pytest.raises(AuthorizationError):
        VIEWER.require(Permission.HITL_RESOLVE)
    with pytest.raises(ValueError):
        principal_for_role("x", "superuser")


# --- Bookings -----------------------------------------------------------


def test_booking_codes_retry_on_collision_and_are_idempotent_per_thread():
    repo = InMemoryBookingRepository()
    codes = iter(["MK-0001", "MK-0001", "MK-0002", "MK-0003"])
    service = BookingService(repo, code_generator=lambda: next(codes))

    first = run(service.create_booking("thread-1", {"name": "Ali"}))
    assert first.booking_id == "MK-0001"
    assert first.status == "pending_deposit"

    second = run(service.create_booking("thread-2", {"name": "Sara"}))
    assert second.booking_id == "MK-0002"

    again = run(service.create_booking("thread-1", {"name": "Ali"}))
    assert again.booking_id == "MK-0001"

    assert len(run(repo.get_by_thread("thread-1")).booking_id) == 7


def test_booking_code_exhaustion_raises_conflict():
    repo = InMemoryBookingRepository()
    run(BookingService(repo, code_generator=lambda: "MK-0001").create_booking("a", {}))
    service = BookingService(repo, code_generator=lambda: "MK-0001", max_code_attempts=3)
    with pytest.raises(ConflictError):
        run(service.create_booking("b", {}))


def test_mark_deposit_verified_only_for_real_booking_codes():
    repo = InMemoryBookingRepository()
    service = BookingService(repo)

    async def scenario():
        booking = await service.create_booking("thread-1", {"name": "Ali"})
        assert await service.mark_deposit_verified("N/A") is None
        assert await service.mark_deposit_verified("VOICE-TEST") is None
        assert await service.mark_deposit_verified("MK-9999") is None
        updated = await service.mark_deposit_verified(booking.booking_id)
        assert updated is not None
        assert updated.payment_status == "verified"
        assert updated.status == "confirmed"

    run(scenario())


# --- Receipts -----------------------------------------------------------


def _receipt_service(*, extraction=None, verifier=None, bookings=None):
    repo = InMemoryReceiptRepository()
    audit = InMemoryAuditRepository()
    extractor = FakeReceiptExtractor(extraction or _extraction())
    service = ReceiptService(
        repo,
        extractor,
        payment_verifier=verifier or PendingPaymentVerifier(),
        bookings=bookings,
        audit_repository=audit,
    )
    return service, repo, audit, extractor


def test_receipt_extraction_persists_pending_and_never_verified():
    service, repo, audit, _ = _receipt_service()

    result = run(service.extract_and_record(b"image-bytes", "thread-1", "MK-1"))

    assert result.status == "extracted_pending_verification"
    assert result.claim is not None
    assert result.claim.status is ReceiptStatus.EXTRACTED_PENDING_VERIFICATION
    assert result.claim.is_verified is False
    stored = run(repo.get("TX-1001"))
    assert stored.status is ReceiptStatus.EXTRACTED_PENDING_VERIFICATION
    events = [entry.action for entry in run(audit.list())]
    assert "receipt_extracted" in events
    assert "receipt_provider_verified" not in events
    assert run(service.verified_claims()) == []


def test_receipt_duplicate_is_flagged_without_overwriting_claim():
    service, repo, audit, _ = _receipt_service()

    run(service.extract_and_record(b"image-1", "thread-1", "MK-1"))
    second = run(service.extract_and_record(b"image-2", "thread-2", "MK-2"))

    assert second.status == "duplicate_flagged"
    assert second.duplicate is True
    assert second.claim.thread_id == "thread-1"
    stored = run(repo.get("TX-1001"))
    assert stored.thread_id == "thread-1"
    assert stored.booking_id == "MK-1"
    events = [entry.action for entry in run(audit.list())]
    assert "receipt_duplicate_flagged" in events


def test_receipt_invalid_or_failed_extraction_is_rejected_or_error():
    invalid_service, repo, _, _ = _receipt_service(
        extraction=ReceiptExtraction(is_valid_receipt=False)
    )
    assert run(invalid_service.extract_and_record(b"img", "t")).status == "rejected"
    assert run(repo.list_claims()) == []

    failing_service, repo2, _, _ = _receipt_service(
        extraction=None,
    )
    failing_service._extractor = FakeReceiptExtractor(RuntimeError("vision down"))
    result = run(failing_service.extract_and_record(b"img", "t"))
    assert result.status == "error"
    assert run(repo2.list_claims()) == []


def test_receipt_empty_or_oversized_upload_rejected_without_calling_extractor():
    service, _, _, extractor = _receipt_service()
    service._max_upload_bytes = 10

    assert run(service.extract_and_record(b"", "t")).status == "error"
    assert run(service.extract_and_record(b"x" * 11, "t")).status == "error"
    assert extractor.calls == []


def test_receipt_provider_verification_confirms_booking():
    verifier = FakePaymentVerifier(
        PaymentVerificationResult(
            verified=True, status="verified", reference="PP-REF-9", reason="bank_confirmed"
        )
    )

    async def scenario():
        booking_repo = InMemoryBookingRepository()
        bookings = BookingService(booking_repo)
        booking = await bookings.create_booking("thread-1", {"name": "Ali"})
        service, repo, audit, _ = _receipt_service(verifier=verifier, bookings=bookings)
        result = await service.extract_and_record(b"img", "thread-1", booking.booking_id)
        assert result.status == "provider_verified"
        assert result.claim.status is ReceiptStatus.PROVIDER_VERIFIED
        assert result.claim.verified_by == "payment_provider"
        assert result.claim.verification_reference == "PP-REF-9"
        confirmed = await booking_repo.get(booking.booking_id)
        assert confirmed.payment_status == "verified"
        assert confirmed.status == "confirmed"
        assert [c.transaction_id for c in await service.verified_claims()] == ["TX-1001"]
        events = [e.action for e in await audit.list()]
        assert "receipt_provider_verified" in events

    run(scenario())


def test_receipt_manual_verification_requires_permission_and_reference():
    async def scenario():
        booking_repo = InMemoryBookingRepository()
        bookings = BookingService(booking_repo)
        booking = await bookings.create_booking("thread-1", {"name": "Ali"})
        service, repo, audit, _ = _receipt_service(bookings=bookings)
        result = await service.extract_and_record(b"img", "thread-1", booking.booking_id)
        assert result.status == "extracted_pending_verification"

        with pytest.raises(AuthorizationError):
            await service.verify_manually("TX-1001", OPERATOR, reference="R", reason="x")
        with pytest.raises(AuthorizationError):
            await service.verify_manually("TX-1001", VIEWER, reference="R", reason="x")
        with pytest.raises(DomainValidationError):
            await service.verify_manually("TX-1001", ADMIN, reference="", reason="checked")
        with pytest.raises(DomainValidationError):
            await service.verify_manually("TX-1001", ADMIN, reference="REF", reason="  ")
        with pytest.raises(NotFoundError):
            await service.verify_manually("TX-404", ADMIN, reference="REF", reason="checked")

        claim = await service.verify_manually(
            "TX-1001", ADMIN, reference="BANK-STMT-77", reason="Matched bank statement"
        )
        assert claim.status is ReceiptStatus.MANUAL_VERIFIED
        assert claim.verified_by == "root"
        assert claim.verification_reference == "BANK-STMT-77"
        confirmed = await booking_repo.get(booking.booking_id)
        assert confirmed.payment_status == "verified"

        # Terminal verified claims cannot be re-verified or rejected.
        with pytest.raises(InvalidStateTransitionError):
            await service.verify_manually("TX-1001", ADMIN, reference="X", reason="again")
        with pytest.raises(InvalidStateTransitionError):
            await service.reject("TX-1001", ADMIN, reason="too late")

        events = [e.action for e in await audit.list()]
        assert "receipt_manually_verified" in events

    run(scenario())


def test_receipt_reject_requires_permission_and_audits():
    async def scenario():
        service, repo, audit, _ = _receipt_service()
        await service.extract_and_record(b"img", "thread-1", "MK-1")
        with pytest.raises(AuthorizationError):
            await service.reject("TX-1001", OPERATOR)
        rejected = await service.reject("TX-1001", ADMIN, reason="forged screenshot")
        assert rejected.status is ReceiptStatus.REJECTED
        assert rejected.verification_reason == "forged screenshot"
        assert await service.verified_claims() == []
        events = [e.action for e in await audit.list()]
        assert "receipt_rejected" in events

    run(scenario())


# --- HITL ---------------------------------------------------------------


def _hitl_service(*, knowledge=None, campaign_approver=None, sender=None, notifier=None):
    repo = InMemoryHitlRepository()
    audit = InMemoryAuditRepository()
    notifier = notifier or FakeActionNotifier()
    sender = sender or FakeMessageSender()
    service = HitlService(
        repo,
        notifier,
        sender,
        knowledge=knowledge,
        audit_repository=audit,
        campaign_approver=campaign_approver,
    )
    return service, repo, audit, notifier, sender


def test_escalation_detection_arabic_and_english():
    assert detect_escalation("عايز أتكلم مع حد بشري") == (True, "human_requested")
    assert detect_escalation("عندي شكوى من الخدمة") == (True, "complaint")
    assert detect_escalation("I want a real person please")[0] is True
    assert detect_escalation("بكام الكورس؟") == (False, None)
    assert detect_escalation("") == (False, None)


def test_escalation_creates_idempotent_ticket_and_notifies():
    service, repo, audit, notifier, _ = _hitl_service()

    first = run(service.escalate("123", "Ali", "ممكن أتكلم مع مشرف؟", "اقتراح"))
    second = run(service.escalate("123", "Ali", "ممكن أتكلم مع مشرف؟", "اقتراح"))

    assert first.required is True
    assert first.action_id == second.action_id
    actions = run(repo.list())
    assert len(actions) == 1
    assert actions[0].status is HitlStatus.PENDING
    assert actions[0].action_type == "new_question"
    assert len(notifier.actions) == 1
    assert "hitl_action_created" in [e.action for e in run(audit.list())]


def test_approve_dispatches_and_publishes_knowledge():
    async def scenario():
        knowledge_repo = InMemoryKnowledgeRepository()
        knowledge = KnowledgeService(knowledge_repo, sop_write_path="")
        service, repo, audit, _, sender = _hitl_service(knowledge=knowledge)
        escalation = await service.escalate("123", "Ali", "هل فيه خصم للأخوات؟")
        action_id = escalation.action_id

        with pytest.raises(AuthorizationError):
            await service.approve(action_id, VIEWER)

        approved = await service.approve(action_id, OPERATOR, final_response="أيوه فيه خصم 10%")
        assert approved.status is HitlStatus.DISPATCHED
        assert approved.dispatch_attempts == 1
        assert sender.messages == [("123", "أيوه فيه خصم 10%")]
        assert approved.final_response == "أيوه فيه خصم 10%"

        entries = await knowledge_repo.list_all()
        assert len(entries) == 1
        assert entries[0].approved_answer == "أيوه فيه خصم 10%"
        events = [e.action for e in await audit.list()]
        assert "hitl_action_approved_pending_dispatch" in events
        assert "hitl_response_dispatched" in events

        # Terminal ticket cannot be approved or rejected again.
        with pytest.raises(InvalidStateTransitionError):
            await service.approve(action_id, OPERATOR)
        with pytest.raises(InvalidStateTransitionError):
            await service.reject(action_id, OPERATOR)

    run(scenario())


def test_approve_requires_non_empty_response():
    async def scenario():
        service, _, _, _, sender = _hitl_service()
        escalation = await service.escalate("123", "Ali", "سؤال جديد")
        with pytest.raises(DomainValidationError):
            await service.approve(escalation.action_id, OPERATOR, final_response="   ")
        assert sender.messages == []
        action = await service.get_action(escalation.action_id)
        assert action.status is HitlStatus.PENDING

    run(scenario())


def test_dispatch_failure_is_recorded_and_retryable():
    async def scenario():
        sender = FakeMessageSender(fail_for={"123"})
        service, repo, audit, _, _ = _hitl_service(sender=sender)
        escalation = await service.escalate("123", "Ali", "سؤال")
        failed = await service.approve(escalation.action_id, OPERATOR, final_response="رد")
        assert failed.status is HitlStatus.DISPATCH_FAILED
        assert failed.dispatch_attempts == 1
        assert failed.last_error == "sender returned failure"

        sender.fail_for.clear()
        retried = await service.approve(escalation.action_id, OPERATOR)
        assert retried.status is HitlStatus.DISPATCHED
        assert retried.dispatch_attempts == 2
        assert sender.messages == [("123", "رد")]
        events = [e.action for e in await audit.list()]
        assert "hitl_response_dispatch_failed" in events
        assert "hitl_response_dispatched" in events

    run(scenario())


def test_dispatch_exception_is_redacted_in_last_error():
    async def scenario():
        phone = "010" + "12345678"

        class BoomSender:
            async def send_message(self, chat_id, text, *, parse_mode=None):
                raise RuntimeError(
                    f"failed with token=secret-value-1234567890 for {phone}"
                )

        service, _, audit, _, _ = _hitl_service(sender=BoomSender())
        escalation = await service.escalate("123", "Ali", "سؤال")
        action = await service.approve(escalation.action_id, OPERATOR, final_response="رد")
        assert action.status is HitlStatus.DISPATCH_FAILED
        assert "secret-value-1234567890" not in (action.last_error or "")
        assert phone not in (action.last_error or "")
        stored_audit = await audit.list()
        failed_entry = [e for e in stored_audit if e.action == "hitl_response_dispatch_failed"][0]
        assert "secret-value-1234567890" not in str(failed_entry.payload)

    run(scenario())


def test_edit_flow_preserves_editor_ownership_and_dispatches_new_text():
    async def scenario():
        service, _, _, _, sender = _hitl_service()
        escalation = await service.escalate("123", "Ali", "سؤال")
        editing = await service.edit(escalation.action_id, OPERATOR)
        assert editing.status is HitlStatus.EDITING
        assert editing.editing_by == "ops"

        # Reject dispatch before edit submission is completed.
        with pytest.raises(InvalidStateTransitionError):
            await service.dispatch(escalation.action_id, OPERATOR)

        other_operator = principal_for_role("ops2", "operator")
        with pytest.raises(AuthorizationError):
            await service.submit_edit(escalation.action_id, other_operator, "رد تاني")
        with pytest.raises(DomainValidationError):
            await service.submit_edit(escalation.action_id, OPERATOR, "   ")

        dispatched = await service.submit_edit(escalation.action_id, OPERATOR, "الرد المعدل")
        assert dispatched.status is HitlStatus.DISPATCHED
        assert dispatched.final_response == "الرد المعدل"
        assert sender.messages == [("123", "الرد المعدل")]

    run(scenario())


def test_reject_is_terminal_and_requires_resolver_role():
    async def scenario():
        service, repo, audit, _, sender = _hitl_service()
        escalation = await service.escalate("123", "Ali", "سؤال")
        with pytest.raises(AuthorizationError):
            await service.reject(escalation.action_id, VIEWER)
        rejected = await service.reject(escalation.action_id, OPERATOR, reason="مكرر")
        assert rejected.status is HitlStatus.REJECTED
        assert rejected.resolved_at is not None
        assert [e.action for e in await audit.list()].count("hitl_action_rejected") == 1
        with pytest.raises(InvalidStateTransitionError):
            await service.approve(escalation.action_id, OPERATOR)
        assert sender.messages == []

    run(scenario())


def test_test_threads_are_not_sent_to_customer_sender():
    async def scenario():
        service, _, _, _, sender = _hitl_service()
        escalation = await service.escalate("test_thread", "Test", "سؤال")
        action = await service.approve(escalation.action_id, OPERATOR, final_response="رد")
        assert action.status is HitlStatus.DISPATCHED
        assert sender.messages == []

    run(scenario())


def test_campaign_action_uses_approver_callback_not_customer_sender():
    async def scenario():
        calls: list[tuple[int, Principal]] = []

        async def approver(action: HitlAction, principal: Principal) -> None:
            calls.append((action.id or 0, principal))

        service, repo, _, _, sender = _hitl_service(campaign_approver=approver)
        action = await service.create_action(
            action_type="broadcast_campaign",
            thread_id="campaign_broadcast",
            customer_name="all",
            input_payload={"campaign_id": 7},
            proposed_response="عرض جديد",
        )
        approved = await service.approve(action.id, ADMIN)
        assert approved.status is HitlStatus.APPROVED
        assert calls and calls[0][0] == action.id
        assert sender.messages == []

        # Idempotent approval of an already-approved campaign ticket.
        again = await service.approve(action.id, ADMIN)
        assert again.status is HitlStatus.APPROVED
        assert len(calls) == 1

        # Campaign tickets never go through customer dispatch.
        dispatched = await service.dispatch(action.id, ADMIN)
        assert dispatched.status is HitlStatus.APPROVED
        assert sender.messages == []

    run(scenario())


def test_campaign_action_without_approver_fails_loudly():
    async def scenario():
        service, repo, _, _, _ = _hitl_service()
        action = await service.create_action(
            action_type="broadcast_campaign",
            thread_id="campaign_broadcast",
            customer_name="all",
            input_payload={"campaign_id": 7},
            proposed_response="عرض",
        )
        with pytest.raises(InvalidStateTransitionError) as exc_info:
            await service.approve(action.id, ADMIN)
        assert exc_info.value.code == "campaign_approver_unavailable"
        stored = await repo.get(action.id)
        assert stored.status is HitlStatus.PENDING

    run(scenario())


# --- Campaigns ----------------------------------------------------------


def _campaign_stack(*, sender=None, approver_wired=True, max_attempts=3):
    campaign_repo = InMemoryCampaignRepository()
    hitl_repo = InMemoryHitlRepository()
    audit = InMemoryAuditRepository()
    notifier = FakeActionNotifier()
    hitl_sender = FakeMessageSender()
    sender = sender or FakeMessageSender()

    async def no_sleep(_seconds: float) -> None:
        return None

    hitl = HitlService(
        hitl_repo, notifier, hitl_sender, audit_repository=audit
    )
    campaigns = CampaignService(
        campaign_repo,
        hitl,
        sender,
        audit_repository=audit,
        max_attempts=max_attempts,
        retry_backoff_seconds=0,
        message_delay_seconds=0,
        sleep=no_sleep,
    )
    if approver_wired:
        hitl.set_campaign_approver(
            lambda action, principal: campaigns.approve_campaign(
                int(action.input_payload["campaign_id"]), principal
            )
        )
    return campaigns, hitl, campaign_repo, hitl_repo, audit, sender


@pytest.mark.parametrize("require_hitl", [True, False])
def test_campaign_creation_always_requires_approval(require_hitl):
    campaigns, hitl, repo, hitl_repo, audit, _ = _campaign_stack()

    async def scenario():
        campaign = await campaigns.create_campaign(
            {
                "campaign_name": "عرض ديسمبر",
                "message_copy": "أهلاً {name}، عندنا عرض جديد",
                "target_segment": "vip",
            },
            scheduled_at=datetime(2026, 12, 20, 12, 0),
            require_hitl=require_hitl,
        )
        assert campaign.status is CampaignStatus.PENDING_APPROVAL
        assert campaign.approval_action_id is not None
        action = await hitl_repo.get(campaign.approval_action_id)
        assert action.action_type == "broadcast_campaign"
        assert action.status is HitlStatus.PENDING
        assert action.input_payload["campaign_id"] == campaign.id
        assert action.proposed_response == "أهلاً {name}، عندنا عرض جديد"
        events = [e.action for e in await audit.list()]
        assert "campaign_created_pending_approval" in events

        with pytest.raises(InvalidStateTransitionError) as exc_info:
            await campaigns.dispatch_campaign(campaign.id)
        assert exc_info.value.code == "campaign_not_approved"

    run(scenario())


def test_campaign_validation_rejects_missing_fields():
    campaigns, *_ = _campaign_stack()
    with pytest.raises(DomainValidationError):
        run(campaigns.create_campaign({"campaign_name": "", "message_copy": "x"}))
    with pytest.raises(DomainValidationError):
        run(campaigns.create_campaign({"campaign_name": "x", "message_copy": " "}))


def test_campaign_approval_requires_admin_and_then_runs_with_consent_filters():
    async def scenario():
        sender = FakeMessageSender()
        campaigns, hitl, repo, hitl_repo, audit, _ = _campaign_stack(sender=sender)

        # Contacts: two opted-in, one unknown, one opted-out, one test thread.
        await campaigns.record_consent("111", "Ali", ConsentStatus.OPTED_IN, segment="vip")
        await campaigns.record_consent("222", "Sara", "opted_in", segment="vip")
        await campaigns.register_contact("333", "Noha", segment="vip")
        await campaigns.record_consent("444", "Khaled", "opted_out", segment="vip")
        await campaigns.record_consent("test_999", "Tester", "opted_in", segment="vip")
        await campaigns.record_consent("555", "Other", "opted_in", segment="other")

        campaign = await campaigns.create_campaign(
            {
                "campaign_name": "VIP",
                "message_copy": "أهلاً {name}",
                "target_segment": "vip",
            }
        )
        action_id = campaign.approval_action_id

        # Operators cannot approve campaigns via the callback.
        with pytest.raises(AuthorizationError):
            await hitl.approve(action_id, OPERATOR)
        action_after_failure = await hitl_repo.get(action_id)
        assert action_after_failure.status is HitlStatus.PENDING
        still_pending = await repo.get_campaign(campaign.id)
        assert still_pending.status is CampaignStatus.PENDING_APPROVAL

        approved_ticket = await hitl.approve(action_id, ADMIN)
        assert approved_ticket.status is HitlStatus.APPROVED
        approved_campaign = await repo.get_campaign(campaign.id)
        assert approved_campaign.status is CampaignStatus.APPROVED
        assert approved_campaign.approved_by == "root"

        result = await campaigns.dispatch_campaign(campaign.id)
        assert result.sent == 2
        assert result.skipped == 3
        assert result.failed == 0
        assert result.campaign.status is CampaignStatus.COMPLETED
        assert sender.messages == [("111", "أهلاً Ali"), ("222", "أهلاً Sara")]

        deliveries = await repo.list_deliveries(campaign.id)
        statuses = {d.thread_id: d.status for d in deliveries}
        assert statuses == {
            "111": DeliveryStatus.SENT,
            "222": DeliveryStatus.SENT,
            "333": DeliveryStatus.SKIPPED_NO_CONSENT,
            "444": DeliveryStatus.SKIPPED_NO_CONSENT,
            "test_999": DeliveryStatus.SKIPPED_TEST,
        }
        events = [e.action for e in await audit.list()]
        assert "campaign_approved" in events
        assert "campaign_run_finished" in events

        # Completed campaigns cannot be dispatched again.
        with pytest.raises(InvalidStateTransitionError):
            await campaigns.dispatch_campaign(campaign.id)
        assert len(sender.messages) == 2

    run(scenario())


def test_campaign_failures_are_retried_and_logged():
    async def scenario():
        sender = FakeMessageSender(fail_for={"222"})
        campaigns, hitl, repo, _, _, _ = _campaign_stack(sender=sender, max_attempts=2)
        await campaigns.record_consent("111", "Ali", "opted_in")
        await campaigns.record_consent("222", "Sara", "opted_in")
        campaign = await campaigns.create_campaign(
            {"campaign_name": "C", "message_copy": "hi {name}"}
        )
        await hitl.approve(campaign.approval_action_id, ADMIN)
        result = await campaigns.dispatch_campaign(campaign.id)
        assert result.sent == 1
        assert result.failed == 1
        assert result.campaign.status is CampaignStatus.COMPLETED_WITH_ERRORS
        deliveries = {d.thread_id: d for d in await repo.list_deliveries(campaign.id)}
        assert deliveries["111"].status is DeliveryStatus.SENT
        assert deliveries["222"].status is DeliveryStatus.FAILED
        assert deliveries["222"].attempts == 2
        assert deliveries["222"].error == "sender returned failure"

    run(scenario())


def test_campaign_all_failed_marks_failed():
    async def scenario():
        sender = FakeMessageSender(result=False)
        campaigns, hitl, repo, *_ = _campaign_stack(sender=sender, max_attempts=1)
        await campaigns.record_consent("111", "Ali", "opted_in")
        campaign = await campaigns.create_campaign(
            {"campaign_name": "C", "message_copy": "hi"}
        )
        await hitl.approve(campaign.approval_action_id, ADMIN)
        result = await campaigns.dispatch_campaign(campaign.id)
        assert result.campaign.status is CampaignStatus.FAILED
        assert result.failed == 1

    run(scenario())


def test_campaign_claim_is_atomic_and_worker_processes_due_campaigns():
    async def scenario():
        sender = FakeMessageSender()
        campaigns, hitl, repo, _, _, _ = _campaign_stack(sender=sender)
        await campaigns.record_consent("111", "Ali", "opted_in")

        campaign = await campaigns.create_campaign(
            {"campaign_name": "Due", "message_copy": "hi"}
        )
        await hitl.approve(campaign.approval_action_id, ADMIN)

        now = datetime.now(UTC)
        assert await repo.try_claim_campaign(campaign.id, now) is not None
        assert await repo.try_claim_campaign(campaign.id, now) is None

        # Re-create a fresh approved campaign for the worker path.
        second = await campaigns.create_campaign(
            {"campaign_name": "Due2", "message_copy": "hello {name}"}
        )
        await hitl.approve(second.approval_action_id, ADMIN)
        results = await campaigns.process_due_campaigns(now=now + timedelta(seconds=1))
        assert len(results) == 1
        assert results[0].sent == 1
        assert [m for m in sender.messages] == [("111", "hello Ali")]

        # Future scheduled campaign is not due.
        future = await campaigns.create_campaign(
            {"campaign_name": "Future", "message_copy": "later"},
            scheduled_at=now + timedelta(days=2),
        )
        # Simulate scheduled status after approval.
        approved_future = await campaigns.approve_campaign(future.id, ADMIN)
        assert approved_future.status is CampaignStatus.APPROVED
        assert await repo.due_campaign_ids(now, 10) == []

    run(scenario())


def test_campaign_cancel_requires_manage_permission_and_valid_state():
    async def scenario():
        campaigns, *_ = _campaign_stack()
        campaign = await campaigns.create_campaign(
            {"campaign_name": "Cancel me", "message_copy": "x"}
        )
        with pytest.raises(AuthorizationError):
            await campaigns.cancel_campaign(campaign.id, OPERATOR)
        cancelled = await campaigns.cancel_campaign(campaign.id, ADMIN)
        assert cancelled.status is CampaignStatus.CANCELLED
        with pytest.raises(InvalidStateTransitionError):
            await campaigns.cancel_campaign(campaign.id, ADMIN)

    run(scenario())


def test_contact_consent_record_requires_manage_permission():
    async def scenario():
        campaigns, *_ = _campaign_stack()
        with pytest.raises(AuthorizationError):
            await campaigns.record_consent("1", "A", "opted_in", principal=OPERATOR)
        contact = await campaigns.record_consent("1", "A", "opted_in", principal=ADMIN)
        assert contact.consent_status is ConsentStatus.OPTED_IN
        assert contact.is_test is False
        test_contact = await campaigns.record_consent("test_1", "T", "opted_in", principal=ADMIN)
        assert test_contact.is_test is True

    run(scenario())


# --- Placement / voice --------------------------------------------------


def test_audio_mime_detection():
    assert detect_audio_mime(b"OggS" + b"\x00" * 20) == "audio/ogg"
    assert detect_audio_mime(b"RIFF" + b"\x00" * 4 + b"WAVEfmt ") == "audio/wav"
    assert detect_audio_mime(b"ID3" + b"\x00" * 20) == "audio/mpeg"
    assert detect_audio_mime(b"\x00" * 4 + b"ftypM4A " + b"\x00") == "audio/mp4"
    assert detect_audio_mime(b"\x1a\x45\xdf\xa3" + b"\x00" * 10) == "audio/webm"
    assert detect_audio_mime(b"not-audio") is None
    assert detect_audio_mime(b"") is None


def test_placement_rejects_invalid_or_unsupported_audio_without_calling_assessor():
    repo = InMemoryPlacementRepository()
    assessor = FakeVoiceAssessor(
        VoiceEvaluation(status="evaluated", assessed_level="B1", reply_to_user="جيد")
    )
    service = PlacementService(repo, assessor, max_upload_bytes=64)

    empty = run(service.process_voice("t1", b""))
    assert empty.evaluation.status == "rejected"
    assert empty.evaluation.assessed_level is None
    assert empty.persisted is False

    unsupported = run(service.process_voice("t1", b"not-audio-bytes"))
    assert unsupported.evaluation.status == "rejected"
    assert unsupported.evaluation.assessed_level is None

    oversized = run(service.process_voice("t1", b"OggS" + b"\x00" * 100))
    assert oversized.evaluation.status == "rejected"
    assert assessor.calls == []
    assert run(repo.list_for_thread("t1")) == []


def test_placement_valid_evaluation_is_persisted():
    repo = InMemoryPlacementRepository()
    assessor = FakeVoiceAssessor(
        VoiceEvaluation(
            status="evaluated",
            assessed_level="B1",
            transcription="I am learning English",
            strengths="clear pronunciation",
            areas_for_growth="fluency",
            reply_to_user="مستواك B1",
        )
    )
    service = PlacementService(repo, assessor)

    outcome = run(
        service.process_voice("t1", b"OggS" + b"\x00" * 32, "الإنجليزية", booking_id="MK-1")
    )

    assert outcome.evaluation.status == "evaluated"
    assert outcome.evaluation.assessed_level == "B1"
    assert outcome.persisted is True
    assert assessor.calls == [(36, "audio/ogg", "الإنجليزية")]
    records = run(repo.list_for_thread("t1"))
    assert len(records) == 1
    assert records[0].assessed_level == "B1"
    assert records[0].booking_id == "MK-1"


def test_placement_missing_or_malformed_level_never_fabricates_fallback():
    raw_invalid = VoiceEvaluation.model_construct(
        status="evaluated",
        assessed_level="Z9",
        transcription="hello",
        strengths="",
        areas_for_growth="",
        reply_to_user="مستواك Z9",
        error=None,
    )
    for assessor_result in (
        raw_invalid,
        VoiceEvaluation(status="evaluated", assessed_level=None),
        VoiceEvaluation(status="unavailable", assessed_level=None),
        RuntimeError("model outage"),
    ):
        repo = InMemoryPlacementRepository()
        assessor = FakeVoiceAssessor(assessor_result)
        service = PlacementService(repo, assessor)
        outcome = run(service.process_voice("t1", b"OggS" + b"\x00" * 16))
        assert outcome.evaluation.status == "unavailable"
        assert outcome.evaluation.assessed_level is None
        assert outcome.persisted is True
        records = run(repo.list_for_thread("t1"))
        assert len(records) == 1
        assert records[0].status == "unavailable"
        assert records[0].assessed_level is None


# --- Knowledge ----------------------------------------------------------


def test_normalize_question_handles_arabic_variants():
    assert normalize_question("  الأسعَار؟  ") == "الاسعار"
    assert normalize_question("هِلْ فيه خصم") == "هل فيه خصم"
    assert normalize_question("Price, please!") == "price please"
    assert normalize_question("") == ""


def test_knowledge_search_matches_normalized_questions():
    async def scenario():
        repo = InMemoryKnowledgeRepository()
        service = KnowledgeService(repo, sop_write_path="")
        await service.add_verified("هل يوجد خصم للأخوات؟", "نعم خصم 10%", principal=ADMIN)
        exact = await service.search_verified("هل يوجد خصم للاخوات")
        assert exact.entry is not None
        assert exact.exact is True
        assert await service.get_verified_answer("هل يوجد خصم للاخوات") == "نعم خصم 10%"
        partial = await service.search_verified("معلش سؤال: هل يوجد خصم للأخوات؟")
        assert partial.entry is not None
        assert partial.exact is False
        missing = await service.search_verified("مواعيد الدراسة")
        assert missing.entry is None
        assert await service.get_verified_answer("x") is None

    run(scenario())


def test_knowledge_write_guard_never_touches_unconfigured_sop(tmp_path):
    repo = InMemoryKnowledgeRepository()
    audit = InMemoryAuditRepository()
    service = KnowledgeService(repo, sop_write_path="", audit_repository=audit)

    result = run(
        service.add_verified("سؤال", "إجابة", principal=ADMIN, topic="pricing")
    )
    assert result.created is True
    assert result.sop_written is False
    assert result.entry.topic == "pricing"
    assert service.sop_write_path == ""
    assert list(tmp_path.iterdir()) == []
    events = run(audit.list())
    assert events[0].action == "knowledge_added"
    assert events[0].payload["sop_written"] is False


def test_knowledge_write_appends_to_explicitly_configured_path(tmp_path):
    target = tmp_path / "private" / "sop.md"
    repo = InMemoryKnowledgeRepository()
    service = KnowledgeService(repo, sop_write_path=target)

    result = run(service.add_verified("سؤال جديد", "إجابة معتمدة", principal=ADMIN))
    assert result.created is True
    assert result.sop_written is True
    content = target.read_text(encoding="utf-8")
    assert "سؤال جديد" in content
    assert "إجابة معتمدة" in content

    # Re-adding the same exact Q/A is idempotent and does not duplicate the SOP.
    again = run(service.add_verified("سؤال جديد", "إجابة معتمدة", principal=ADMIN))
    assert again.created is False
    assert again.sop_written is False
    assert len(target.read_text(encoding="utf-8")) == len(content)


def test_knowledge_write_requires_permission_and_valid_content():
    repo = InMemoryKnowledgeRepository()
    service = KnowledgeService(repo, sop_write_path="")

    async def scenario():
        with pytest.raises(AuthorizationError):
            await service.add_verified("q", "a", principal=OPERATOR)
        with pytest.raises(AuthorizationError):
            await service.add_verified("q", "a", principal=VIEWER)
        with pytest.raises(DomainValidationError):
            await service.add_verified("  ", "a", principal=ADMIN)
        with pytest.raises(DomainValidationError):
            await service.add_verified("q", "", principal=ADMIN)
        with pytest.raises(DomainValidationError):
            await service.add_verified("q" * 1001, "a", principal=ADMIN)
        with pytest.raises(DomainValidationError):
            await service.add_verified("q", "a" * 4001, principal=ADMIN)
        assert await repo.list_all() == []

    run(scenario())
