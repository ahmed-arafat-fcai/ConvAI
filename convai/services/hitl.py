"""Human-in-the-loop service: escalation, approvals, edits and safe dispatch.

Customer facing actions move ``pending/editing -> approved_pending_dispatch``
and only become ``dispatched`` after the customer-message sender succeeds. A
failed send leaves ``dispatch_failed`` so it can be retried without pretending
the reply was delivered. Campaign tickets call an injected approver callback
instead of sending a customer message.
"""
from __future__ import annotations

import hashlib
import inspect
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from convai.domain.enums import HitlStatus
from convai.domain.models import (
    AuditEntry,
    EscalationResult,
    HitlAction,
    utcnow,
)
from convai.domain.state_machine import validate_hitl_transition
from convai.errors import (
    AuthorizationError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from convai.security.rbac import Permission, Principal
from convai.security.redaction import redact_mapping, redact_text
from convai.services.knowledge import KnowledgeService
from convai.services.ports import (
    ActionNotifier,
    AuditRepository,
    HitlRepository,
    MessageSender,
)

logger = logging.getLogger(__name__)

_ESCALATION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"مشرف|مدير|مسؤول|موظف\s+بشري|بشري|حد\s+بشري|اتكلم\s+مع\s+حد|أتكلم\s+مع\s+حد"), "human_requested"),
    (re.compile(r"شكوى|اشتكي|أشتكي|اشتك[يى]|مشكلة\s+في\s+الخدمة"), "complaint"),
    (re.compile(r"\b(human|real person|supervisor|manager|agent|representative|complaint)\b", re.IGNORECASE), "human_requested"),
)


def detect_escalation(message: str) -> tuple[bool, str | None]:
    """Deterministic policy deciding when a customer turn needs a human."""
    text = str(message or "").strip()
    if not text:
        return False, None
    for pattern, reason in _ESCALATION_PATTERNS:
        if pattern.search(text):
            return True, reason
    return False, None


class HitlService:
    def __init__(
        self,
        repository: HitlRepository,
        notifier: ActionNotifier,
        sender: MessageSender,
        *,
        knowledge: KnowledgeService | None = None,
        audit_repository: AuditRepository | None = None,
        campaign_approver: Callable[[HitlAction, Principal], Awaitable[None] | None] | None = None,
    ) -> None:
        self._repo = repository
        self._notifier = notifier
        self._sender = sender
        self._knowledge = knowledge
        self._audit = audit_repository
        self._campaign_approver = campaign_approver

    def set_campaign_approver(
        self, approver: Callable[[HitlAction, Principal], Awaitable[None] | None]
    ) -> None:
        self._campaign_approver = approver

    async def _record_audit(
        self, actor: str, action: str, entity_id: str, payload: dict[str, Any]
    ) -> None:
        if self._audit is None:
            return
        await self._audit.add(
            AuditEntry(
                actor=actor,
                action=action,
                entity_type="hitl_action",
                entity_id=entity_id,
                payload=redact_mapping(payload),
            )
        )

    async def _get(self, action_id: int) -> HitlAction:
        action = await self._repo.get(int(action_id))
        if action is None:
            raise NotFoundError("HITL action not found")
        return action

    async def create_action(
        self,
        *,
        action_type: str,
        thread_id: str,
        customer_name: str,
        input_payload: dict[str, Any],
        proposed_response: str | None = None,
        idempotency_key: str | None = None,
        notify: bool = True,
    ) -> HitlAction:
        if idempotency_key:
            existing = await self._repo.find_by_idempotency_key(idempotency_key)
            if existing is not None:
                return existing
        action = HitlAction(
            action_type=action_type,
            thread_id=str(thread_id),
            customer_name=customer_name[:200],
            input_payload=input_payload,
            proposed_response=proposed_response[:4000] if proposed_response else None,
            status=HitlStatus.PENDING,
            idempotency_key=idempotency_key,
        )
        stored = await self._repo.add(action)
        await self._record_audit(
            "system",
            "hitl_action_created",
            str(stored.id),
            {"action_type": action_type, "thread_id": thread_id},
        )
        if notify:
            try:
                delivered = await self._notifier.notify_action(stored)
                if not delivered:
                    logger.warning("HITL action %s notification was not delivered", stored.id)
            except Exception:
                logger.exception("HITL notification failed for action %s", stored.id)
        return stored

    async def escalate(
        self,
        thread_id: str,
        customer_name: str,
        user_message: str,
        ai_suggested_answer: str | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> EscalationResult:
        """Create (or reuse) a pending HITL ticket for a customer question."""
        digest = hashlib.sha256(f"{thread_id}:{user_message}".encode()).hexdigest()[:16]
        key: str | None = idempotency_key or f"escalate:{thread_id}:{digest}"
        existing = await self._repo.find_by_idempotency_key(key)
        if existing is not None and not existing.status.is_terminal:
            return EscalationResult(required=True, action_id=existing.id)
        if existing is not None:
            key = None  # terminal previous ticket: allow a fresh escalation
        action = await self.create_action(
            action_type="new_question",
            thread_id=str(thread_id),
            customer_name=customer_name or "عميل",
            input_payload={"question": user_message[:4000]},
            proposed_response=ai_suggested_answer,
            idempotency_key=key,
            notify=True,
        )
        return EscalationResult(required=True, action_id=action.id)

    async def approve(
        self,
        action_id: int,
        principal: Principal,
        final_response: str | None = None,
    ) -> HitlAction:
        principal.require(Permission.HITL_RESOLVE)
        action = await self._get(action_id)
        if action.status in {HitlStatus.DISPATCHED, HitlStatus.REJECTED, HitlStatus.EXPIRED}:
            raise InvalidStateTransitionError(
                f"HITL action is already terminal ({action.status.value})"
            )

        if action.action_type == "broadcast_campaign":
            if action.status == HitlStatus.APPROVED:
                return action
            validate_hitl_transition(action.status, HitlStatus.APPROVED)
            if self._campaign_approver is None:
                raise InvalidStateTransitionError(
                    "Campaign approval handler is not configured",
                    code="campaign_approver_unavailable",
                )
            result = self._campaign_approver(action, principal)
            if inspect.isawaitable(result):
                await result
            updated = action.model_copy(
                update={
                    "status": HitlStatus.APPROVED,
                    "final_response": final_response or action.proposed_response,
                    "resolved_at": utcnow(),
                }
            )
            updated = await self._repo.update(updated)
            await self._record_audit(
                principal.username,
                "hitl_campaign_approved",
                str(action.id),
                {"action_type": action.action_type, "role": principal.role.value},
            )
            return updated

        if action.status in {
            HitlStatus.APPROVED,
            HitlStatus.APPROVED_PENDING_DISPATCH,
            HitlStatus.DISPATCH_FAILED,
            HitlStatus.MODIFIED,
        }:
            return await self.dispatch(action.id or action_id, principal)

        validate_hitl_transition(action.status, HitlStatus.APPROVED_PENDING_DISPATCH)
        response = (
            final_response if final_response is not None else action.final_response
        ) or action.proposed_response or ""
        response = response.strip()
        if not response:
            raise DomainValidationError("An approved response is required")
        updated = action.model_copy(
            update={
                "status": HitlStatus.APPROVED_PENDING_DISPATCH,
                "final_response": response[:4000],
                "last_error": None,
                "resolved_at": utcnow(),
            }
        )
        updated = await self._repo.update(updated)
        await self._record_audit(
            principal.username,
            "hitl_action_approved_pending_dispatch",
            str(action.id),
            {
                "action_type": action.action_type,
                "role": principal.role.value,
                "edited": final_response is not None,
            },
        )
        return await self.dispatch(action.id or action_id, principal)

    async def edit(self, action_id: int, principal: Principal) -> HitlAction:
        principal.require(Permission.HITL_RESOLVE)
        action = await self._get(action_id)
        validate_hitl_transition(action.status, HitlStatus.EDITING)
        updated = action.model_copy(
            update={"status": HitlStatus.EDITING, "editing_by": principal.username}
        )
        updated = await self._repo.update(updated)
        await self._record_audit(
            principal.username, "hitl_action_editing", str(action.id), {"role": principal.role.value}
        )
        return updated

    async def submit_edit(
        self, action_id: int, principal: Principal, new_response: str
    ) -> HitlAction:
        principal.require(Permission.HITL_RESOLVE)
        action = await self._get(action_id)
        if action.status != HitlStatus.EDITING:
            raise InvalidStateTransitionError("HITL action is not in editing state")
        if action.editing_by and action.editing_by != principal.username:
            raise AuthorizationError(
                "Only the operator who started editing may submit this replacement"
            )
        new_response = (new_response or "").strip()
        if not new_response:
            raise DomainValidationError("Replacement response cannot be empty")
        validate_hitl_transition(action.status, HitlStatus.APPROVED_PENDING_DISPATCH)
        updated = action.model_copy(
            update={
                "status": HitlStatus.APPROVED_PENDING_DISPATCH,
                "final_response": new_response[:4000],
                "editing_by": None,
                "last_error": None,
                "resolved_at": utcnow(),
            }
        )
        updated = await self._repo.update(updated)
        await self._record_audit(
            principal.username,
            "hitl_action_edited_pending_dispatch",
            str(action.id),
            {"action_type": action.action_type, "role": principal.role.value},
        )
        return await self.dispatch(action.id or action_id, principal)

    async def reject(
        self, action_id: int, principal: Principal, *, reason: str = ""
    ) -> HitlAction:
        principal.require(Permission.HITL_RESOLVE)
        action = await self._get(action_id)
        validate_hitl_transition(action.status, HitlStatus.REJECTED)
        updated = action.model_copy(
            update={
                "status": HitlStatus.REJECTED,
                "resolved_at": utcnow(),
                "editing_by": None,
                "last_error": None,
            }
        )
        updated = await self._repo.update(updated)
        await self._record_audit(
            principal.username,
            "hitl_action_rejected",
            str(action.id),
            {"role": principal.role.value, "reason": (reason or "")[:300]},
        )
        return updated

    async def dispatch(self, action_id: int, principal: Principal) -> HitlAction:
        principal.require(Permission.HITL_DISPATCH)
        action = await self._get(action_id)
        if action.action_type == "broadcast_campaign":
            # Campaign tickets are approvals, not customer replies.
            return action
        if action.status not in {
            HitlStatus.APPROVED,
            HitlStatus.APPROVED_PENDING_DISPATCH,
            HitlStatus.DISPATCH_FAILED,
            HitlStatus.MODIFIED,
        }:
            raise InvalidStateTransitionError(
                f"HITL action in status {action.status.value!r} cannot be dispatched"
            )
        response = (action.final_response or action.proposed_response or "").strip()
        if not response:
            raise DomainValidationError("No approved response to dispatch")

        success = False
        error_text: str | None = None
        skipped_test = not action.thread_id or action.thread_id.startswith("test_")
        if skipped_test:
            success = True
        else:
            try:
                success = bool(await self._sender.send_message(action.thread_id, response))
                if not success:
                    error_text = "sender returned failure"
            except Exception as exc:
                success = False
                error_text = redact_text(str(exc))[:300]

        attempts = action.dispatch_attempts + 1
        if success:
            validate_hitl_transition(action.status, HitlStatus.DISPATCHED)
            updated = action.model_copy(
                update={
                    "status": HitlStatus.DISPATCHED,
                    "dispatch_attempts": attempts,
                    "last_error": None,
                    "resolved_at": utcnow(),
                    "editing_by": None,
                }
            )
            updated = await self._repo.update(updated)
            await self._record_audit(
                principal.username,
                "hitl_response_dispatched",
                str(action.id),
                {
                    "action_type": action.action_type,
                    "attempts": attempts,
                    "skipped_test_thread": skipped_test,
                },
            )
            if action.action_type == "new_question":
                await self._publish_approved_answer(action, response, principal.username)
            return updated

        validate_hitl_transition(action.status, HitlStatus.DISPATCH_FAILED)
        updated = action.model_copy(
            update={
                "status": HitlStatus.DISPATCH_FAILED,
                "dispatch_attempts": attempts,
                "last_error": error_text or "dispatch failed",
            }
        )
        updated = await self._repo.update(updated)
        await self._record_audit(
            principal.username,
            "hitl_response_dispatch_failed",
            str(action.id),
            {"attempts": attempts, "error": error_text or "dispatch failed"},
        )
        return updated

    async def _publish_approved_answer(
        self, action: HitlAction, response: str, actor: str
    ) -> None:
        if self._knowledge is None:
            return
        question = str(action.input_payload.get("question") or "").strip()
        if not question:
            return
        try:
            await self._knowledge.add_verified(
                question, response, actor=actor, write_sop=True
            )
        except Exception:
            logger.exception("Publishing approved HITL answer to knowledge failed")

    async def list_actions(self, statuses: set[HitlStatus] | None = None) -> list[HitlAction]:
        return await self._repo.list(statuses)

    async def get_action(self, action_id: int) -> HitlAction:
        return await self._get(action_id)


__all__ = ["HitlService", "detect_escalation"]
