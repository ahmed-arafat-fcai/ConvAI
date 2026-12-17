"""followup/scheduler.py - due-campaign worker over ``CampaignService``.

``check_and_run_due_campaigns`` asks the campaign service to claim and run due
campaigns; the atomic claim in the repository prevents duplicate sends across
scheduler instances.
"""
from __future__ import annotations

import asyncio
import logging

from convai.compat import configure_event_loop_policy
from convai.composition import build_core_services
from convai.settings import get_settings

logger = logging.getLogger(__name__)


async def check_and_run_due_campaigns():
    """Claim and run due/ready campaigns; returns the run results."""
    services = build_core_services(settings=get_settings())
    results = await services.campaigns.process_due_campaigns()
    for result in results:
        logger.info(
            "Campaign %s finished with status %s (sent=%s, failed=%s, skipped=%s)",
            result.campaign.id,
            result.campaign.status.value,
            result.sent,
            result.failed,
            result.skipped,
        )
    return results


async def start_scheduler_loop(interval_seconds: int = 60):
    """Periodic scheduler loop (default: every 60 seconds)."""
    logger.info("Campaign scheduler started; interval=%s seconds", interval_seconds)
    while True:
        try:
            await check_and_run_due_campaigns()
        except Exception:
            logger.exception("Campaign scheduler iteration failed")
        await asyncio.sleep(interval_seconds)


if __name__ == "__main__":  # pragma: no cover
    configure_event_loop_policy()
    asyncio.run(start_scheduler_loop(interval_seconds=30))
