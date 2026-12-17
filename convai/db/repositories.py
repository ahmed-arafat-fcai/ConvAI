"""PostgreSQL repository adapters implementing ``convai.services.ports``.

All SQL is parameterized. Methods open a short transaction through the injected
:class:`~convai.db.database.Database` adapter, so repositories work with the
production pool, a direct legacy connection, or deterministic offline fakes.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from convai.db.database import Database
from convai.domain.enums import (
    CampaignStatus,
    ConsentStatus,
    DeliveryStatus,
    HitlStatus,
    ReceiptStatus,
)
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
    utcnow,
)
from convai.errors import ConflictError, NotFoundError

_CEFR = {"A1", "A2", "B1", "B2", "C1", "C2"}


def _sqlstate(exc: BaseException) -> str | None:
    state = getattr(exc, "sqlstate", None)
    if state:
        return str(state)
    diag = getattr(exc, "diag", None)
    state = getattr(diag, "sqlstate", None)
    return str(state) if state else None


def _is_unique_violation(exc: BaseException) -> bool:
    return _sqlstate(exc) == "23505"


def _json_value(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", "replace")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return default
    return value


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Bookings
# ---------------------------------------------------------------------------

_BOOKING_COLUMNS = (
    "booking_id, thread_id, customer_name, target_language, preferred_slot, "
    "status, payment_status, created_at"
)


class PostgresBookingRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _from_row(row: tuple[Any, ...]) -> BookingRecord:
        status = str(row[5] or "")
        if status not in {"pending_deposit", "confirmed", "cancelled"}:
            status = "pending_deposit"
        payment_status = str(row[6] or "")
        if payment_status not in {"pending_verification", "verified", "rejected"}:
            payment_status = "pending_verification"
        return BookingRecord(
            booking_id=str(row[0]),
            thread_id=str(row[1]),
            customer_name=str(row[2] or "عميل الأكاديمية"),
            target_language=str(row[3] or "غير محدد"),
            preferred_slot=str(row[4] or "غير محدد"),
            status=status,  # type: ignore[arg-type]
            payment_status=payment_status,  # type: ignore[arg-type]
            created_at=row[7] if isinstance(row[7], datetime) else utcnow(),
        )

    async def add(self, booking: BookingRecord) -> BookingRecord:
        try:
            async with self._db.transaction() as tx:
                row = await tx.fetchone(
                    f"INSERT INTO bookings (booking_id, thread_id, customer_name, "
                    f"target_language, preferred_slot, status, payment_status) "
                    f"VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {_BOOKING_COLUMNS};",
                    (
                        booking.booking_id,
                        booking.thread_id,
                        booking.customer_name,
                        booking.target_language,
                        booking.preferred_slot,
                        booking.status,
                        booking.payment_status,
                    ),
                )
        except Exception as exc:
            if _is_unique_violation(exc):
                raise ConflictError("Booking code already exists") from exc
            raise
        if row is None:  # pragma: no cover - INSERT RETURNING always returns
            raise ConflictError("Booking was not persisted")
        return self._from_row(row)

    async def update(self, booking: BookingRecord) -> BookingRecord:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"UPDATE bookings SET customer_name = %s, target_language = %s, "
                f"preferred_slot = %s, status = %s, payment_status = %s, "
                f"updated_at = NOW() WHERE booking_id = %s RETURNING {_BOOKING_COLUMNS};",
                (
                    booking.customer_name,
                    booking.target_language,
                    booking.preferred_slot,
                    booking.status,
                    booking.payment_status,
                    booking.booking_id,
                ),
            )
        if row is None:
            raise NotFoundError("Booking not found")
        return self._from_row(row)

    async def get(self, booking_id: str) -> BookingRecord | None:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"SELECT {_BOOKING_COLUMNS} FROM bookings WHERE booking_id = %s;",
                (booking_id,),
            )
        return self._from_row(row) if row else None

    async def get_by_thread(self, thread_id: str) -> BookingRecord | None:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"SELECT {_BOOKING_COLUMNS} FROM bookings WHERE thread_id = %s "
                f"ORDER BY created_at DESC, booking_id DESC LIMIT 1;",
                (thread_id,),
            )
        return self._from_row(row) if row else None


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

_RECEIPT_COLUMNS = (
    "transaction_id, booking_id, thread_id, amount, sender_account, receiver_account, "
    "payment_method, status, fraud_signals, verified_by, verification_reference, "
    "verification_reason, created_at, updated_at"
)


class PostgresReceiptRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _from_row(row: tuple[Any, ...]) -> ReceiptClaim:
        try:
            status = ReceiptStatus(str(row[7]))
        except ValueError:
            status = ReceiptStatus.LEGACY_UNVERIFIED
        return ReceiptClaim(
            transaction_id=str(row[0]),
            booking_id=str(row[1] or "N/A"),
            thread_id=str(row[2]),
            amount=_as_float(row[3]),
            sender_account=row[4],
            receiver_account=row[5],
            payment_method=row[6],
            status=status,
            fraud_signals=[
                str(item) for item in _json_value(row[8], []) if str(item).strip()
            ],
            verified_by=row[9],
            verification_reference=row[10],
            verification_reason=row[11],
            created_at=row[12] if isinstance(row[12], datetime) else utcnow(),
            updated_at=row[13] if isinstance(row[13], datetime) else utcnow(),
        )

    async def get(self, transaction_id: str) -> ReceiptClaim | None:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"SELECT {_RECEIPT_COLUMNS} FROM receipt_transactions "
                f"WHERE transaction_id = %s;",
                (transaction_id,),
            )
        return self._from_row(row) if row else None

    async def create_if_absent(self, claim: ReceiptClaim) -> tuple[ReceiptClaim, bool]:
        fraud = json.dumps(claim.fraud_signals, ensure_ascii=False)
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"INSERT INTO receipt_transactions (transaction_id, booking_id, thread_id, "
                f"amount, sender_account, receiver_account, payment_method, status, "
                f"fraud_signals) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb) "
                f"ON CONFLICT (transaction_id) DO NOTHING RETURNING {_RECEIPT_COLUMNS};",
                (
                    claim.transaction_id,
                    claim.booking_id,
                    claim.thread_id,
                    claim.amount,
                    claim.sender_account,
                    claim.receiver_account,
                    claim.payment_method,
                    claim.status.value,
                    fraud,
                ),
            )
            if row is not None:
                return self._from_row(row), True
            existing = await tx.fetchone(
                f"SELECT {_RECEIPT_COLUMNS} FROM receipt_transactions "
                f"WHERE transaction_id = %s;",
                (claim.transaction_id,),
            )
        if existing is None:  # pragma: no cover - defensive
            raise ConflictError("Receipt transaction id already exists")
        return self._from_row(existing), False

    async def update(self, claim: ReceiptClaim) -> ReceiptClaim:
        fraud = json.dumps(claim.fraud_signals, ensure_ascii=False)
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"UPDATE receipt_transactions SET status = %s, fraud_signals = %s::jsonb, "
                f"verified_by = %s, verification_reference = %s, verification_reason = %s, "
                f"updated_at = NOW() WHERE transaction_id = %s RETURNING {_RECEIPT_COLUMNS};",
                (
                    claim.status.value,
                    fraud,
                    claim.verified_by,
                    claim.verification_reference,
                    claim.verification_reason,
                    claim.transaction_id,
                ),
            )
        if row is None:
            raise NotFoundError("Receipt claim not found")
        return self._from_row(row)

    async def list_claims(self) -> list[ReceiptClaim]:
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT {_RECEIPT_COLUMNS} FROM receipt_transactions "
                f"ORDER BY created_at ASC, transaction_id ASC;"
            )
        return [self._from_row(row) for row in rows]


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------

_PLACEMENT_COLUMNS = (
    "thread_id, booking_id, target_language, status, assessed_level, transcription, "
    "strengths, areas_for_growth, feedback_summary, created_at"
)


class PostgresPlacementRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _from_row(row: tuple[Any, ...]) -> PlacementRecord:
        status = str(row[3] or "")
        if status not in {"evaluated", "unavailable", "rejected"}:
            status = "unavailable"
        level = str(row[4]) if row[4] is not None else None
        if level not in _CEFR:
            level = None
        if status == "evaluated" and level is None:
            status = "unavailable"
        return PlacementRecord(
            thread_id=str(row[0]),
            booking_id=str(row[1] or "N/A"),
            target_language=str(row[2] or "الإنجليزية"),
            status=status,  # type: ignore[arg-type]
            assessed_level=level,  # type: ignore[arg-type]
            transcription=str(row[5] or ""),
            strengths=str(row[6] or ""),
            areas_for_growth=str(row[7] or ""),
            feedback_summary=str(row[8] or ""),
            created_at=row[9] if isinstance(row[9], datetime) else utcnow(),
        )

    async def add(self, record: PlacementRecord) -> PlacementRecord:
        async with self._db.transaction() as tx:
            await tx.execute(
                "INSERT INTO placement_evaluations "
                "(thread_id, booking_id, target_language, status, assessed_level, "
                "transcription, strengths, areas_for_growth, feedback_summary) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);",
                (
                    record.thread_id,
                    record.booking_id,
                    record.target_language,
                    record.status,
                    record.assessed_level,
                    record.transcription,
                    record.strengths,
                    record.areas_for_growth,
                    record.feedback_summary,
                ),
            )
        return record

    async def list_for_thread(self, thread_id: str) -> list[PlacementRecord]:
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT {_PLACEMENT_COLUMNS} FROM placement_evaluations "
                f"WHERE thread_id = %s ORDER BY created_at ASC, id ASC;",
                (thread_id,),
            )
        return [self._from_row(row) for row in rows]


# ---------------------------------------------------------------------------
# Knowledge
# ---------------------------------------------------------------------------

_KNOWLEDGE_COLUMNS = "id, topic, question, approved_answer, source, created_at"


class PostgresKnowledgeRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _from_row(row: tuple[Any, ...]) -> KnowledgeEntry:
        return KnowledgeEntry(
            id=int(row[0]) if row[0] is not None else None,
            topic=str(row[1] or "general"),
            question=str(row[2] or ""),
            approved_answer=str(row[3] or ""),
            source=str(row[4] or "human_verified"),
            created_at=row[5] if isinstance(row[5], datetime) else utcnow(),
        )

    async def add(self, entry: KnowledgeEntry) -> KnowledgeEntry:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"INSERT INTO knowledge_base (topic, question, approved_answer, source) "
                f"VALUES (%s, %s, %s, %s) RETURNING {_KNOWLEDGE_COLUMNS};",
                (entry.topic, entry.question, entry.approved_answer, entry.source),
            )
        if row is None:  # pragma: no cover
            raise ConflictError("Knowledge entry was not persisted")
        return self._from_row(row)

    async def list_all(self) -> list[KnowledgeEntry]:
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT {_KNOWLEDGE_COLUMNS} FROM knowledge_base ORDER BY id ASC;"
            )
        return [self._from_row(row) for row in rows]


# ---------------------------------------------------------------------------
# HITL
# ---------------------------------------------------------------------------

_HITL_COLUMNS = (
    "id, action_type, thread_id, customer_name, input_payload, proposed_response, "
    "final_response, status, idempotency_key, editing_by, dispatch_attempts, "
    "last_error, created_at, resolved_at, updated_at"
)


class PostgresHitlRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _from_row(row: tuple[Any, ...]) -> HitlAction:
        try:
            status = HitlStatus(str(row[7] or "pending"))
        except ValueError:
            status = HitlStatus.PENDING
        payload = _json_value(row[4], {})
        if not isinstance(payload, dict):
            payload = {}
        return HitlAction(
            id=int(row[0]),
            action_type=str(row[1] or "new_question"),
            thread_id=str(row[2] or ""),
            customer_name=str(row[3] or ""),
            input_payload=payload,
            proposed_response=row[5],
            final_response=row[6],
            status=status,
            idempotency_key=row[8],
            editing_by=row[9],
            dispatch_attempts=_as_int(row[10], 0),
            last_error=row[11],
            created_at=row[12] if isinstance(row[12], datetime) else utcnow(),
            resolved_at=row[13] if isinstance(row[13], datetime) else None,
            updated_at=row[14] if isinstance(row[14], datetime) else utcnow(),
        )

    async def add(self, action: HitlAction) -> HitlAction:
        payload = json.dumps(action.input_payload, ensure_ascii=False, default=str)
        try:
            async with self._db.transaction() as tx:
                row = await tx.fetchone(
                    f"INSERT INTO hitl_actions (action_type, thread_id, customer_name, "
                    f"input_payload, proposed_response, final_response, status, "
                    f"idempotency_key, editing_by, dispatch_attempts, last_error, resolved_at) "
                    f"VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s) "
                    f"RETURNING {_HITL_COLUMNS};",
                    (
                        action.action_type,
                        action.thread_id,
                        action.customer_name,
                        payload,
                        action.proposed_response,
                        action.final_response,
                        action.status.value,
                        action.idempotency_key,
                        action.editing_by,
                        action.dispatch_attempts,
                        action.last_error,
                        action.resolved_at,
                    ),
                )
        except Exception as exc:
            if _is_unique_violation(exc):
                raise ConflictError(
                    "HITL idempotency key already exists",
                    details={"idempotency_key": action.idempotency_key},
                ) from exc
            raise
        if row is None:  # pragma: no cover
            raise ConflictError("HITL action was not persisted")
        return self._from_row(row)

    async def update(self, action: HitlAction) -> HitlAction:
        if action.id is None:
            raise NotFoundError("HITL action not found")
        payload = json.dumps(action.input_payload, ensure_ascii=False, default=str)
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"UPDATE hitl_actions SET action_type = %s, thread_id = %s, "
                f"customer_name = %s, input_payload = %s::jsonb, proposed_response = %s, "
                f"final_response = %s, status = %s, idempotency_key = %s, "
                f"editing_by = %s, dispatch_attempts = %s, last_error = %s, "
                f"resolved_at = %s, updated_at = NOW() WHERE id = %s "
                f"RETURNING {_HITL_COLUMNS};",
                (
                    action.action_type,
                    action.thread_id,
                    action.customer_name,
                    payload,
                    action.proposed_response,
                    action.final_response,
                    action.status.value,
                    action.idempotency_key,
                    action.editing_by,
                    action.dispatch_attempts,
                    action.last_error,
                    action.resolved_at,
                    action.id,
                ),
            )
        if row is None:
            raise NotFoundError("HITL action not found")
        return self._from_row(row)

    async def get(self, action_id: int) -> HitlAction | None:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"SELECT {_HITL_COLUMNS} FROM hitl_actions WHERE id = %s;",
                (int(action_id),),
            )
        return self._from_row(row) if row else None

    async def list(self, statuses: set[HitlStatus] | None = None) -> list[HitlAction]:
        async with self._db.transaction() as tx:
            if statuses:
                values = [status.value for status in statuses]
                rows = await tx.fetchall(
                    f"SELECT {_HITL_COLUMNS} FROM hitl_actions "
                    f"WHERE status = ANY(%s) ORDER BY id ASC;",
                    (values,),
                )
            else:
                rows = await tx.fetchall(
                    f"SELECT {_HITL_COLUMNS} FROM hitl_actions ORDER BY id ASC;"
                )
        return [self._from_row(row) for row in rows]

    async def find_by_idempotency_key(self, key: str) -> HitlAction | None:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"SELECT {_HITL_COLUMNS} FROM hitl_actions "
                f"WHERE idempotency_key = %s LIMIT 1;",
                (key,),
            )
        return self._from_row(row) if row else None


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

_AUDIT_COLUMNS = "id, actor, action, entity_type, entity_id, payload, created_at"


class PostgresAuditRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _from_row(row: tuple[Any, ...]) -> AuditEntry:
        payload = _json_value(row[5], {})
        if not isinstance(payload, dict):
            payload = {}
        return AuditEntry(
            id=int(row[0]),
            actor=str(row[1] or "system"),
            action=str(row[2]),
            entity_type=str(row[3]),
            entity_id=str(row[4]),
            payload=payload,
            created_at=row[6] if isinstance(row[6], datetime) else utcnow(),
        )

    async def add(self, entry: AuditEntry) -> AuditEntry:
        payload = json.dumps(entry.payload, ensure_ascii=False, default=str)
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"INSERT INTO audit_log (actor, action, entity_type, entity_id, payload) "
                f"VALUES (%s, %s, %s, %s, %s::jsonb) RETURNING {_AUDIT_COLUMNS};",
                (entry.actor, entry.action, entry.entity_type, entry.entity_id, payload),
            )
        if row is None:  # pragma: no cover
            raise ConflictError("Audit entry was not persisted")
        return self._from_row(row)

    async def list(self) -> list[AuditEntry]:
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT {_AUDIT_COLUMNS} FROM audit_log ORDER BY id ASC;"
            )
        return [self._from_row(row) for row in rows]


# ---------------------------------------------------------------------------
# Campaigns, contacts, deliveries
# ---------------------------------------------------------------------------

_CAMPAIGN_COLUMNS = (
    "id, campaign_name, target_segment, message_copy, call_to_action, status, "
    "approval_action_id, scheduled_at, sent_count, failed_count, skipped_count, "
    "created_by, approved_by, created_at, updated_at"
)
_CONTACT_COLUMNS = (
    "thread_id, name, consent_status, segment, is_test, created_at, updated_at"
)
_DELIVERY_COLUMNS = (
    "campaign_id, thread_id, status, attempts, error, sent_at, created_at, updated_at"
)


class PostgresCampaignRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _campaign_from_row(row: tuple[Any, ...]) -> Campaign:
        try:
            status = CampaignStatus(str(row[5] or "draft"))
        except ValueError:
            status = CampaignStatus.DRAFT
        return Campaign(
            id=int(row[0]),
            campaign_name=str(row[1] or ""),
            target_segment=str(row[2] or "all"),
            message_copy=str(row[3] or ""),
            call_to_action=str(row[4] or ""),
            status=status,
            approval_action_id=int(row[6]) if row[6] is not None else None,
            scheduled_at=row[7] if isinstance(row[7], datetime) else None,
            sent_count=_as_int(row[8], 0),
            failed_count=_as_int(row[9], 0),
            skipped_count=_as_int(row[10], 0),
            created_by=row[11],
            approved_by=row[12],
            created_at=row[13] if isinstance(row[13], datetime) else utcnow(),
            updated_at=row[14] if isinstance(row[14], datetime) else utcnow(),
        )

    @staticmethod
    def _contact_from_row(row: tuple[Any, ...]) -> Contact:
        try:
            consent = ConsentStatus(str(row[2] or "unknown"))
        except ValueError:
            consent = ConsentStatus.UNKNOWN
        return Contact(
            thread_id=str(row[0]),
            name=str(row[1] or "عميل"),
            consent_status=consent,
            segment=str(row[3] or "all"),
            is_test=bool(row[4]),
            created_at=row[5] if isinstance(row[5], datetime) else utcnow(),
            updated_at=row[6] if isinstance(row[6], datetime) else utcnow(),
        )

    @staticmethod
    def _delivery_from_row(row: tuple[Any, ...]) -> CampaignDelivery:
        try:
            status = DeliveryStatus(str(row[2] or "pending"))
        except ValueError:
            status = DeliveryStatus.PENDING
        return CampaignDelivery(
            campaign_id=int(row[0]),
            thread_id=str(row[1]),
            status=status,
            attempts=_as_int(row[3], 0),
            error=row[4],
            sent_at=row[5] if isinstance(row[5], datetime) else None,
            created_at=row[6] if isinstance(row[6], datetime) else utcnow(),
            updated_at=row[7] if isinstance(row[7], datetime) else utcnow(),
        )

    async def add_campaign(self, campaign: Campaign) -> Campaign:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"INSERT INTO broadcast_campaigns (campaign_name, target_segment, "
                f"message_copy, message_template, call_to_action, status, scheduled_at, "
                f"created_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                f"RETURNING {_CAMPAIGN_COLUMNS};",
                (
                    campaign.campaign_name,
                    campaign.target_segment,
                    campaign.message_copy,
                    campaign.message_copy,
                    campaign.call_to_action,
                    campaign.status.value,
                    campaign.scheduled_at,
                    campaign.created_by,
                ),
            )
        if row is None:  # pragma: no cover
            raise ConflictError("Campaign was not persisted")
        return self._campaign_from_row(row)

    async def update_campaign(self, campaign: Campaign) -> Campaign:
        if campaign.id is None:
            raise NotFoundError("Campaign not found")
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"UPDATE broadcast_campaigns SET campaign_name = %s, target_segment = %s, "
                f"message_copy = %s, message_template = %s, call_to_action = %s, "
                f"status = %s, approval_action_id = %s, scheduled_at = %s, "
                f"sent_count = %s, failed_count = %s, skipped_count = %s, "
                f"created_by = %s, approved_by = %s, updated_at = NOW() WHERE id = %s "
                f"RETURNING {_CAMPAIGN_COLUMNS};",
                (
                    campaign.campaign_name,
                    campaign.target_segment,
                    campaign.message_copy,
                    campaign.message_copy,
                    campaign.call_to_action,
                    campaign.status.value,
                    campaign.approval_action_id,
                    campaign.scheduled_at,
                    campaign.sent_count,
                    campaign.failed_count,
                    campaign.skipped_count,
                    campaign.created_by,
                    campaign.approved_by,
                    campaign.id,
                ),
            )
        if row is None:
            raise NotFoundError("Campaign not found")
        return self._campaign_from_row(row)

    async def get_campaign(self, campaign_id: int) -> Campaign | None:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"SELECT {_CAMPAIGN_COLUMNS} FROM broadcast_campaigns WHERE id = %s;",
                (int(campaign_id),),
            )
        return self._campaign_from_row(row) if row else None

    async def list_campaigns(self) -> list[Campaign]:
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT {_CAMPAIGN_COLUMNS} FROM broadcast_campaigns ORDER BY id ASC;"
            )
        return [self._campaign_from_row(row) for row in rows]

    async def due_campaign_ids(self, now: datetime, limit: int) -> list[int]:
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                "SELECT id FROM broadcast_campaigns "
                "WHERE status = 'ready' "
                "   OR (status = 'scheduled' AND (scheduled_at IS NULL OR scheduled_at <= %s)) "
                "   OR (status = 'approved' AND (scheduled_at IS NULL OR scheduled_at <= %s)) "
                "ORDER BY id ASC LIMIT %s;",
                (now, now, int(limit)),
            )
        return [int(row[0]) for row in rows]

    async def try_claim_campaign(self, campaign_id: int, now: datetime) -> Campaign | None:
        async with self._db.transaction() as tx:
            candidate = await tx.fetchone(
                "SELECT id FROM broadcast_campaigns "
                "WHERE id = %s AND ("
                "  status = 'ready' "
                "  OR (status = 'scheduled' AND (scheduled_at IS NULL OR scheduled_at <= %s)) "
                "  OR (status = 'approved' AND (scheduled_at IS NULL OR scheduled_at <= %s))"
                ") FOR UPDATE SKIP LOCKED;",
                (int(campaign_id), now, now),
            )
            if candidate is None:
                return None
            row = await tx.fetchone(
                f"UPDATE broadcast_campaigns SET status = 'running', updated_at = NOW() "
                f"WHERE id = %s RETURNING {_CAMPAIGN_COLUMNS};",
                (int(campaign_id),),
            )
        return self._campaign_from_row(row) if row else None

    async def upsert_contact(self, contact: Contact) -> Contact:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"INSERT INTO contacts (thread_id, name, consent_status, segment, is_test) "
                f"VALUES (%s, %s, %s, %s, %s) "
                f"ON CONFLICT (thread_id) DO UPDATE SET name = EXCLUDED.name, "
                f"consent_status = EXCLUDED.consent_status, segment = EXCLUDED.segment, "
                f"is_test = EXCLUDED.is_test, updated_at = NOW() "
                f"RETURNING {_CONTACT_COLUMNS};",
                (
                    contact.thread_id,
                    contact.name,
                    contact.consent_status.value,
                    contact.segment,
                    contact.is_test,
                ),
            )
        if row is None:  # pragma: no cover
            raise ConflictError("Contact was not persisted")
        return self._contact_from_row(row)

    async def get_contact(self, thread_id: str) -> Contact | None:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"SELECT {_CONTACT_COLUMNS} FROM contacts WHERE thread_id = %s;",
                (thread_id,),
            )
        return self._contact_from_row(row) if row else None

    async def list_contacts(self, segment: str | None = None) -> list[Contact]:
        async with self._db.transaction() as tx:
            if segment and segment != "all":
                rows = await tx.fetchall(
                    f"SELECT {_CONTACT_COLUMNS} FROM contacts WHERE segment = %s "
                    f"ORDER BY thread_id ASC;",
                    (segment,),
                )
            else:
                rows = await tx.fetchall(
                    f"SELECT {_CONTACT_COLUMNS} FROM contacts ORDER BY thread_id ASC;"
                )
        return [self._contact_from_row(row) for row in rows]

    async def record_delivery(self, delivery: CampaignDelivery) -> CampaignDelivery:
        async with self._db.transaction() as tx:
            row = await tx.fetchone(
                f"INSERT INTO campaign_deliveries (campaign_id, thread_id, status, "
                f"attempts, error, sent_at) VALUES (%s, %s, %s, %s, %s, %s) "
                f"ON CONFLICT (campaign_id, thread_id) DO UPDATE SET "
                f"status = EXCLUDED.status, attempts = EXCLUDED.attempts, "
                f"error = EXCLUDED.error, sent_at = EXCLUDED.sent_at, updated_at = NOW() "
                f"WHERE campaign_deliveries.status <> 'sent' "
                f"RETURNING {_DELIVERY_COLUMNS};",
                (
                    delivery.campaign_id,
                    delivery.thread_id,
                    delivery.status.value,
                    delivery.attempts,
                    delivery.error,
                    delivery.sent_at,
                ),
            )
        if row is None:
            raise ConflictError("Delivery for this recipient was already recorded as sent")
        return self._delivery_from_row(row)

    async def list_deliveries(self, campaign_id: int) -> list[CampaignDelivery]:
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT {_DELIVERY_COLUMNS} FROM campaign_deliveries "
                f"WHERE campaign_id = %s ORDER BY thread_id ASC;",
                (int(campaign_id),),
            )
        return [self._delivery_from_row(row) for row in rows]


__all__ = [
    "PostgresAuditRepository",
    "PostgresBookingRepository",
    "PostgresCampaignRepository",
    "PostgresHitlRepository",
    "PostgresKnowledgeRepository",
    "PostgresPlacementRepository",
    "PostgresReceiptRepository",
]
