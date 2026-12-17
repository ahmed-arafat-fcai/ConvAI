"""Campaign service: mandatory approval, consent-aware sending, auditable runs."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from pydantic import BaseModel

from convai.domain.enums import CampaignStatus, ConsentStatus, DeliveryStatus
from convai.domain.models import (
    AuditEntry,
    Campaign,
    CampaignDelivery,
    Contact,
    utcnow,
)
from convai.domain.state_machine import (
    validate_campaign_transition,
    validate_consent_transition,
)
from convai.errors import (
    ConflictError,
    DomainValidationError,
    InvalidStateTransitionError,
)
from convai.security.rbac import SYSTEM_PRINCIPAL, Permission, Principal
from convai.security.redaction import redact_mapping, redact_text
from convai.services.hitl import HitlService
from convai.services.ports import (
    AuditRepository,
    CampaignMessageSender,
    CampaignRepository,
)
from convai.settings import Settings, get_settings

logger = logging.getLogger(__name__)

_CLAIMABLE = {
    CampaignStatus.APPROVED,
    CampaignStatus.READY,
    CampaignStatus.SCHEDULED,
}


class CampaignRunResult(BaseModel):
    campaign: Campaign
    sent: int = 0
    failed: int = 0
    skipped: int = 0


class CampaignService:
    def __init__(
        self,
        repository: CampaignRepository,
        hitl_service: HitlService,
        sender: CampaignMessageSender,
        *,
        audit_repository: AuditRepository | None = None,
        settings: Settings | None = None,
        max_attempts: int | None = None,
        retry_backoff_seconds: float = 0.0,
        message_delay_seconds: float | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._repo = repository
        self._hitl = hitl_service
        self._sender = sender
        self._audit = audit_repository
        self._settings = settings or get_settings()
        self._max_attempts = max_attempts or self._settings.campaign_max_attempts
        self._retry_backoff_seconds = retry_backoff_seconds
        self._message_delay_seconds = (
            message_delay_seconds
            if message_delay_seconds is not None
            else self._settings.campaign_message_delay_seconds
        )
        self._sleep = sleep or asyncio.sleep

    async def _record_audit(
        self, actor: str, action: str, entity_id: str, payload: dict
    ) -> None:
        if self._audit is None:
            return
        await self._audit.add(
            AuditEntry(
                actor=actor,
                action=action,
                entity_type="campaign",
                entity_id=entity_id,
                payload=redact_mapping(payload),
            )
        )

    async def create_campaign(
        self,
        data: dict,
        *,
        principal: Principal | None = None,
        scheduled_at: datetime | None = None,
        require_hitl: bool = True,  # retained for compatibility; bypass is ignored
    ) -> Campaign:
        """Create a campaign that is always pending approval with a HITL ticket."""
        actor = principal or SYSTEM_PRINCIPAL
        if principal is not None:
            principal.require(Permission.CAMPAIGNS_MANAGE)
        name = str(data.get("campaign_name") or "").strip()
        message_copy = str(data.get("message_copy") or "").strip()
        target_segment = str(data.get("target_segment") or "all").strip() or "all"
        call_to_action = str(data.get("call_to_action") or "").strip()
        if not name or not message_copy:
            raise DomainValidationError("Campaign name and message copy are required")
        if len(name) > 200 or len(message_copy) > 4000:
            raise DomainValidationError("Campaign name or message copy is too long")
        # ``require_hitl`` is intentionally ignored: approval can never be bypassed.
        _ = require_hitl
        if scheduled_at is not None and scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=UTC)

        campaign = await self._repo.add_campaign(
            Campaign(
                campaign_name=name,
                target_segment=target_segment[:100],
                message_copy=message_copy,
                call_to_action=call_to_action[:500],
                status=CampaignStatus.PENDING_APPROVAL,
                scheduled_at=scheduled_at,
                created_by=actor.username,
            )
        )
        await self._record_audit(
            actor.username,
            "campaign_created_pending_approval",
            str(campaign.id),
            {
                "target_segment": campaign.target_segment,
                "scheduled": scheduled_at is not None,
                "require_hitl_bypass_requested": not require_hitl,
            },
        )
        action = await self._hitl.create_action(
            action_type="broadcast_campaign",
            thread_id="campaign_broadcast",
            customer_name=f"الشريحة: {campaign.target_segment}",
            input_payload={
                "campaign_id": campaign.id,
                "target_segment": campaign.target_segment,
                "call_to_action": campaign.call_to_action,
            },
            proposed_response=campaign.message_copy,
            idempotency_key=f"campaign:{campaign.id}",
            notify=True,
        )
        campaign = campaign.model_copy(update={"approval_action_id": action.id})
        campaign = await self._repo.update_campaign(campaign)
        return campaign

    async def approve_campaign(self, campaign_id: int, principal: Principal) -> Campaign:
        """Approve a pending campaign. Called by HitlService after a ticket approval."""
        principal.require(Permission.CAMPAIGNS_APPROVE)
        campaign = await self._repo.get_campaign(int(campaign_id))
        if campaign is None:
            raise DomainValidationError("Campaign not found")
        if campaign.status == CampaignStatus.APPROVED:
            return campaign
        validate_campaign_transition(campaign.status, CampaignStatus.APPROVED)
        updated = campaign.model_copy(
            update={"status": CampaignStatus.APPROVED, "approved_by": principal.username}
        )
        updated = await self._repo.update_campaign(updated)
        await self._record_audit(
            principal.username,
            "campaign_approved",
            str(campaign_id),
            {"role": principal.role.value},
        )
        return updated

    async def cancel_campaign(self, campaign_id: int, principal: Principal) -> Campaign:
        principal.require(Permission.CAMPAIGNS_MANAGE)
        campaign = await self._repo.get_campaign(int(campaign_id))
        if campaign is None:
            raise DomainValidationError("Campaign not found")
        validate_campaign_transition(campaign.status, CampaignStatus.CANCELLED)
        updated = campaign.model_copy(update={"status": CampaignStatus.CANCELLED})
        updated = await self._repo.update_campaign(updated)
        await self._record_audit(
            principal.username, "campaign_cancelled", str(campaign_id), {}
        )
        return updated

    async def record_consent(
        self,
        thread_id: str,
        name: str,
        status: ConsentStatus | str,
        *,
        segment: str = "all",
        principal: Principal | None = None,
    ) -> Contact:
        if principal is not None:
            principal.require(Permission.CAMPAIGNS_MANAGE)
        thread_id = str(thread_id).strip()
        if not thread_id:
            raise DomainValidationError("thread_id is required")
        existing = await self._repo.get_contact(thread_id)
        current = existing.consent_status if existing else ConsentStatus.UNKNOWN
        target = status if isinstance(status, ConsentStatus) else ConsentStatus(str(status).lower())
        validate_consent_transition(current, target)
        contact = Contact(
            thread_id=thread_id,
            name=(name or (existing.name if existing else "عميل"))[:200],
            consent_status=target,
            segment=(segment or (existing.segment if existing else "all"))[:100],
            is_test=thread_id.startswith("test_"),
        )
        stored = await self._repo.upsert_contact(contact)
        await self._record_audit(
            (principal.username if principal else "system"),
            "contact_consent_updated",
            thread_id,
            {"consent_status": target.value, "segment": stored.segment},
        )
        return stored

    async def register_contact(
        self, thread_id: str, name: str = "عميل", *, segment: str = "all"
    ) -> Contact:
        """Register an inbound contact without assuming marketing consent."""
        thread_id = str(thread_id).strip()
        existing = await self._repo.get_contact(thread_id)
        if existing is not None:
            return existing
        return await self._repo.upsert_contact(
            Contact(
                thread_id=thread_id,
                name=(name or "عميل")[:200],
                consent_status=ConsentStatus.UNKNOWN,
                segment=segment[:100] or "all",
                is_test=thread_id.startswith("test_"),
            )
        )

    async def dispatch_campaign(
        self,
        campaign_id: int,
        *,
        principal: Principal | None = None,
        now: datetime | None = None,
    ) -> CampaignRunResult:
        """Claim and run one approved/ready/due campaign exactly once."""
        if principal is not None:
            principal.require(Permission.CAMPAIGNS_MANAGE)
        actor = principal or SYSTEM_PRINCIPAL
        now = now or utcnow()
        campaign = await self._repo.get_campaign(int(campaign_id))
        if campaign is None:
            raise DomainValidationError("Campaign not found")
        if campaign.status not in _CLAIMABLE:
            raise InvalidStateTransitionError(
                f"Campaign in status {campaign.status.value!r} cannot be sent; "
                "it must be approved first",
                code="campaign_not_approved",
            )
        if (
            campaign.status == CampaignStatus.SCHEDULED
            and campaign.scheduled_at is not None
            and campaign.scheduled_at > now
        ):
            raise DomainValidationError("Scheduled campaign is not due yet")

        claimed = await self._repo.try_claim_campaign(int(campaign_id), now)
        if claimed is None:
            raise ConflictError(
                "Campaign is already running or was claimed by another worker"
            )
        campaign = claimed
        segment = campaign.target_segment

        contacts = await self._repo.list_contacts(segment)
        existing_deliveries = await self._repo.list_deliveries(int(campaign_id))
        already_sent = {
            d.thread_id for d in existing_deliveries if d.status == DeliveryStatus.SENT
        }

        sent = failed = skipped = 0
        for contact in contacts:
            thread_id = contact.thread_id
            if thread_id in already_sent:
                skipped += 1
                continue
            if contact.is_test or thread_id.startswith("test_"):
                await self._record_delivery(
                    campaign.id or int(campaign_id),
                    thread_id,
                    DeliveryStatus.SKIPPED_TEST,
                    attempts=0,
                    error=None,
                )
                skipped += 1
                continue
            if contact.consent_status != ConsentStatus.OPTED_IN:
                await self._record_delivery(
                    campaign.id or int(campaign_id),
                    thread_id,
                    DeliveryStatus.SKIPPED_NO_CONSENT,
                    attempts=0,
                    error=None,
                )
                skipped += 1
                continue

            personalized = campaign.message_copy.replace("{name}", contact.name or "عزيزي العميل")
            attempts = 0
            delivered = False
            last_error: str | None = None
            for attempt in range(1, max(1, self._max_attempts) + 1):
                attempts = attempt
                try:
                    delivered = bool(await self._sender.send_message(thread_id, personalized))
                    if not delivered:
                        last_error = "sender returned failure"
                except Exception as exc:
                    delivered = False
                    last_error = redact_text(str(exc))[:300]
                if delivered:
                    break
                if attempt < self._max_attempts and self._retry_backoff_seconds > 0:
                    await self._sleep(self._retry_backoff_seconds * attempt)
            if delivered:
                await self._record_delivery(
                    campaign.id or int(campaign_id),
                    thread_id,
                    DeliveryStatus.SENT,
                    attempts=attempts,
                    error=None,
                )
                sent += 1
                if self._message_delay_seconds > 0:
                    await self._sleep(self._message_delay_seconds)
            else:
                await self._record_delivery(
                    campaign.id or int(campaign_id),
                    thread_id,
                    DeliveryStatus.FAILED,
                    attempts=attempts,
                    error=last_error or "delivery failed",
                )
                failed += 1

        if failed == 0:
            final_status = CampaignStatus.COMPLETED
        elif sent > 0:
            final_status = CampaignStatus.COMPLETED_WITH_ERRORS
        else:
            final_status = CampaignStatus.FAILED
        validate_campaign_transition(campaign.status, final_status)
        final_campaign = campaign.model_copy(
            update={
                "status": final_status,
                "sent_count": sent,
                "failed_count": failed,
                "skipped_count": skipped,
            }
        )
        final_campaign = await self._repo.update_campaign(final_campaign)
        await self._record_audit(
            actor.username,
            "campaign_run_finished",
            str(campaign_id),
            {
                "status": final_status.value,
                "sent": sent,
                "failed": failed,
                "skipped": skipped,
            },
        )
        return CampaignRunResult(
            campaign=final_campaign, sent=sent, failed=failed, skipped=skipped
        )

    async def _record_delivery(
        self,
        campaign_id: int,
        thread_id: str,
        status: DeliveryStatus,
        *,
        attempts: int,
        error: str | None,
    ) -> None:
        try:
            await self._repo.record_delivery(
                CampaignDelivery(
                    campaign_id=campaign_id,
                    thread_id=thread_id,
                    status=status,
                    attempts=attempts,
                    error=error,
                    sent_at=utcnow() if status == DeliveryStatus.SENT else None,
                )
            )
        except ConflictError:
            logger.info(
                "Delivery for campaign %s recipient already recorded; skipping duplicate",
                campaign_id,
            )

    async def process_due_campaigns(
        self, *, now: datetime | None = None, limit: int | None = None
    ) -> list[CampaignRunResult]:
        """Worker entry: claim due campaigns and run them without double-processing."""
        now = now or utcnow()
        batch = limit or self._settings.campaign_claim_batch_size
        due_ids = await self._repo.due_campaign_ids(now, batch)
        results: list[CampaignRunResult] = []
        for campaign_id in due_ids:
            try:
                results.append(await self.dispatch_campaign(campaign_id, now=now))
            except ConflictError:
                continue
            except Exception:
                logger.exception("Campaign %s processing failed", campaign_id)
        return results

    async def list_campaigns(self) -> list[Campaign]:
        return await self._repo.list_campaigns()

    async def get_campaign(self, campaign_id: int) -> Campaign | None:
        return await self._repo.get_campaign(int(campaign_id))

    async def list_deliveries(self, campaign_id: int) -> list[CampaignDelivery]:
        return await self._repo.list_deliveries(int(campaign_id))


__all__ = ["CampaignRunResult", "CampaignService"]
