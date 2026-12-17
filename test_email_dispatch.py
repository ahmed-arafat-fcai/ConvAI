# =============================================================================
# MANUAL INTEGRATION SCRIPT - NOT FOR AUTOMATED TESTS OR CI
# Side effects: reads PostgreSQL metrics, calls the paid Gemini API, then sends a
# real SMTP email (or writes executive_report_preview.html when SMTP is unset).
# See docs/testing/test-strategy.md.
# =============================================================================
"""test_email_dispatch.py - Quick Dispatcher Test for Executive Email Report."""
import asyncio
import sys
from analytics.email_reporter import send_daily_executive_email

if __name__ == "__main__":
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    print("🚀 بدء استخراج المقاييس وتوليد تقرير الذكاء الاصطناعي والإرسال...")
    asyncio.run(send_daily_executive_email())