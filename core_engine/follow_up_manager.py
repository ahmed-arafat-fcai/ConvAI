"""Compatibility facade for the unified campaign scheduler."""
from __future__ import annotations

from followup.scheduler import check_and_run_due_campaigns


async def scan_and_schedule_follow_ups(_bot=None, _send_now: bool = True) -> None:
    """Run due follow-up campaigns without importing this module recursively."""
    await check_and_run_due_campaigns()
