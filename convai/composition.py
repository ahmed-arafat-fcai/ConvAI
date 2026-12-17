"""Composition root: builds database-backed services from validated settings.

Legacy facades, the API, workers and Streamlit call this module instead of
constructing clients or SQL connections at import time. Every dependency is
injectable so tests and alternative runtimes can supply in-memory adapters.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from convai.db.database import (
    Database,
    DirectAsyncDatabase,
    PostgresDatabase,
    database_from_settings,
)
from convai.db.repositories import (
    PostgresAuditRepository,
    PostgresBookingRepository,
    PostgresCampaignRepository,
    PostgresHitlRepository,
    PostgresKnowledgeRepository,
    PostgresPlacementRepository,
    PostgresReceiptRepository,
)
from convai.domain.models import HitlAction
from convai.errors import DomainValidationError
from convai.integrations.telegram import TelegramActionNotifier, TelegramMessageSender
from convai.security.rbac import Principal
from convai.services.bookings import BookingService
from convai.services.campaigns import CampaignService
from convai.services.hitl import HitlService
from convai.services.knowledge import KnowledgeService
from convai.services.placement import PlacementService
from convai.services.ports import (
    ActionNotifier,
    CampaignMessageSender,
    MessageSender,
    PendingPaymentVerifier,
    ReceiptExtractor,
    VoiceAssessor,
)
from convai.services.receipts import ReceiptService
from convai.settings import Settings, get_settings


@dataclass(frozen=True)
class CoreServices:
    database: Database
    audit_repo: PostgresAuditRepository
    booking_repo: PostgresBookingRepository
    receipt_repo: PostgresReceiptRepository
    placement_repo: PostgresPlacementRepository
    knowledge_repo: PostgresKnowledgeRepository
    hitl_repo: PostgresHitlRepository
    campaign_repo: PostgresCampaignRepository
    bookings: BookingService
    knowledge: KnowledgeService
    hitl: HitlService
    campaigns: CampaignService
    notifier: ActionNotifier
    sender: MessageSender
    receipts: ReceiptService | None = None
    placements: PlacementService | None = None


def default_notifier(settings: Settings) -> TelegramActionNotifier:
    return TelegramActionNotifier(
        settings.telegram_admin_bot_token,
        settings.telegram_admin_chat_id,
        admin_chat_ids=settings.telegram_admin_chat_ids,
        admin_user_ids=settings.telegram_admin_user_ids,
    )


def default_sender(settings: Settings) -> TelegramMessageSender:
    return TelegramMessageSender(settings.telegram_bot_token)


def build_core_services(
    *,
    settings: Settings | None = None,
    database: Database | None = None,
    dsn: str | None = None,
    pooled: bool = False,
    notifier: ActionNotifier | None = None,
    sender: MessageSender | CampaignMessageSender | None = None,
    receipt_extractor: ReceiptExtractor | None = None,
    voice_assessor: VoiceAssessor | None = None,
    campaign_message_delay_seconds: float | None = None,
) -> CoreServices:
    """Build all core services. No connection is opened until first use."""
    settings = settings or get_settings()
    if database is None:
        if pooled:
            database = database_from_settings(settings, pooled=True)
        else:
            database = DirectAsyncDatabase(dsn if dsn is not None else settings.postgres_db_url)
    resolved_notifier = notifier or default_notifier(settings)
    resolved_sender = sender or default_sender(settings)
    message_sender = cast(MessageSender, resolved_sender)
    campaign_sender = cast(CampaignMessageSender, resolved_sender)

    audit_repo = PostgresAuditRepository(database)
    booking_repo = PostgresBookingRepository(database)
    receipt_repo = PostgresReceiptRepository(database)
    placement_repo = PostgresPlacementRepository(database)
    knowledge_repo = PostgresKnowledgeRepository(database)
    hitl_repo = PostgresHitlRepository(database)
    campaign_repo = PostgresCampaignRepository(database)

    bookings = BookingService(booking_repo)
    knowledge = KnowledgeService(
        knowledge_repo, audit_repository=audit_repo, settings=settings
    )
    hitl = HitlService(
        hitl_repo,
        resolved_notifier,
        message_sender,
        knowledge=knowledge,
        audit_repository=audit_repo,
    )
    campaigns = CampaignService(
        campaign_repo,
        hitl,
        campaign_sender,
        audit_repository=audit_repo,
        settings=settings,
        message_delay_seconds=campaign_message_delay_seconds,
    )

    async def _approve_campaign_ticket(action: HitlAction, principal: Principal) -> None:
        campaign_id = (
            action.input_payload.get("campaign_id")
            if isinstance(action.input_payload, dict)
            else None
        )
        if campaign_id is None:
            raise DomainValidationError("Campaign approval ticket is missing campaign_id")
        await campaigns.approve_campaign(int(campaign_id), principal)

    hitl.set_campaign_approver(_approve_campaign_ticket)

    receipts = (
        ReceiptService(
            receipt_repo,
            receipt_extractor,
            payment_verifier=PendingPaymentVerifier(),
            bookings=bookings,
            audit_repository=audit_repo,
            settings=settings,
        )
        if receipt_extractor is not None
        else None
    )
    placements = (
        PlacementService(placement_repo, voice_assessor, settings=settings)
        if voice_assessor is not None
        else None
    )

    return CoreServices(
        database=database,
        audit_repo=audit_repo,
        booking_repo=booking_repo,
        receipt_repo=receipt_repo,
        placement_repo=placement_repo,
        knowledge_repo=knowledge_repo,
        hitl_repo=hitl_repo,
        campaign_repo=campaign_repo,
        bookings=bookings,
        knowledge=knowledge,
        hitl=hitl,
        campaigns=campaigns,
        notifier=resolved_notifier,
        sender=message_sender,
        receipts=receipts,
        placements=placements,
    )


def build_pooled_database(settings: Settings | None = None) -> PostgresDatabase:
    """Return the lazy pooled database used by API/worker/console processes."""
    return cast(
        PostgresDatabase, database_from_settings(settings or get_settings(), pooled=True)
    )


__all__ = [
    "CoreServices",
    "build_core_services",
    "build_pooled_database",
    "default_notifier",
    "default_sender",
]
