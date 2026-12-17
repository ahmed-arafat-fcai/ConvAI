"""
hitl module package
نقطة الوصول الموحدة لمنظومة التدخل البشري
"""
from hitl.notifier import send_simple_alert, send_action_request
from hitl.gatekeeper import process_customer_query, notify_sales_conversion, search_verified_knowledge
from hitl.dispatcher import dispatch_approved_response, get_customer_context_history

__all__ = [
    "send_simple_alert",
    "send_action_request",
    "process_customer_query",
    "notify_sales_conversion",
    "search_verified_knowledge",
    "dispatch_approved_response",
    "get_customer_context_history",
]