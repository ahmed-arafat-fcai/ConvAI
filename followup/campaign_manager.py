"""followup/campaign_manager.py - compatibility facade over ``CampaignService``.

Campaign creation always goes through the mandatory HITL approval workflow:
``require_hitl=False`` is accepted for signature compatibility but ignored, and
campaigns always start in ``pending_approval`` with a linked HITL ticket.
Target leads are opted-in, non-test contacts only. The legacy
``POSTGRES_DB_URL`` / ``get_db_connection`` / ``save_campaign`` /
``get_target_leads`` / ``get_campaign_details`` exports are preserved.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any

from convai.compat import run_sync
from convai.composition import build_core_services
from convai.domain.enums import ConsentStatus, UserRole
from convai.security.rbac import Principal

POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL")
logger = logging.getLogger(__name__)
_ADMIN = Principal(username="legacy-campaign-admin", role=UserRole.ADMIN)


def get_db_connection():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for campaign operations")
    import psycopg

    return psycopg.connect(POSTGRES_DB_URL)


def _services():
    if not POSTGRES_DB_URL:
        raise RuntimeError("POSTGRES_DB_URL is required for campaign operations")
    return build_core_services(dsn=POSTGRES_DB_URL)


def save_campaign(
    campaign_data: dict,
    scheduled_at: datetime | None = None,
    require_hitl: bool = True,
) -> dict[str, Any]:
    """Create a pending-approval campaign plus its HITL approval ticket.

    ``require_hitl`` is retained for legacy callers but cannot bypass approval.
    """
    services = _services()
    campaign = run_sync(
        services.campaigns.create_campaign(
            dict(campaign_data or {}),
            principal=_ADMIN,
            scheduled_at=scheduled_at,
            require_hitl=require_hitl,
        )
    )
    return {
        "campaign_id": campaign.id,
        "action_id": campaign.approval_action_id,
        "status": campaign.status.value,
    }


async def _load_target_leads(target_segment: str) -> list[tuple[str, str]]:
    services = _services()
    segment = target_segment if target_segment and target_segment != "all" else None
    contacts = await services.campaign_repo.list_contacts(segment)
    return [
        (contact.thread_id, contact.name)
        for contact in contacts
        if contact.consent_status == ConsentStatus.OPTED_IN
        and not contact.is_test
        and not str(contact.thread_id).startswith("test_")
    ]


def get_target_leads(target_segment: str = "all") -> list[tuple[str, str]]:
    """Return consented, non-test contacts for the requested segment."""
    return run_sync(_load_target_leads(target_segment))


def get_campaign_details(campaign_id: int):
    """Return the legacy tuple shape for one campaign, or ``None``."""
    services = _services()
    campaign = run_sync(services.campaigns.get_campaign(int(campaign_id)))
    if campaign is None:
        return None
    return (
        campaign.id,
        campaign.campaign_name,
        campaign.target_segment,
        campaign.message_copy,
        campaign.status.value,
        campaign.sent_count,
        campaign.scheduled_at,
    )


__all__ = [
    "POSTGRES_DB_URL",
    "get_campaign_details",
    "get_db_connection",
    "get_target_leads",
    "save_campaign",
]
