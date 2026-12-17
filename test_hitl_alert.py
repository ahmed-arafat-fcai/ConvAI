# =============================================================================
# MANUAL INTEGRATION SCRIPT - NOT FOR AUTOMATED TESTS OR CI
# Side effects: sends two Telegram messages to the configured admin chat.
# See docs/testing/test-strategy.md.
# =============================================================================
import asyncio
from hitl.notifier import send_simple_alert, send_action_request

async def main():
    print("جاري إرسال إشعار تجريبي...")
    
    # 1. اختبار إشعار بسيط (حجز جديد)
    await send_simple_alert("🔔 <b>تنبيه فوري:</b> عميل جديد بدأ إجراءات الحجز للغة الإنجليزية!")

    # 2. اختبار إشعار تفاعلي بأزرار (سؤال جديد يحتاج موافقة)
    await send_action_request(
        action_id=1,
        action_type="new_question",
        title="سؤال جديد خارج قاعدة المعرفة",
        details="سؤال العميل: هل لديكم دورات مسائية بعد الساعة 9 مساءً؟",
        proposed_response="نعم، نوفر مجموعات مسائية تبدأ من الساعة 9:30 مساءً لتناسب أوقات العمل."
    )
    print("تم الإرسال! راجع تيليجرام الآن.")

if __name__ == "__main__":
    asyncio.run(main())