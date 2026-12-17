"""
followup package
نقطة الوصول الموحدة لمنظومة المتابعة الذكية والحملات التسويقية
"""
from followup.campaign_agent import generate_campaign_proposal
from followup.campaign_manager import (
    save_campaign,
    get_target_leads,
    get_campaign_details,
    get_db_connection
)
from followup.broadcast_sender import send_campaign_broadcast
from followup.scheduler import start_scheduler_loop, check_and_run_due_campaigns

__all__ = [
    "generate_campaign_proposal",
    "save_campaign",
    "get_target_leads",
    "get_campaign_details",
    "get_db_connection",
    "send_campaign_broadcast",
    "start_scheduler_loop",
    "check_and_run_due_campaigns",
]