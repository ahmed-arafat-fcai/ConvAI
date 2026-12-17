# =============================================================================
# MANUAL INTEGRATION SCRIPT - NOT FOR AUTOMATED TESTS OR CI
# Side effects: reads the latest booking from PostgreSQL, calls the paid Gemini
# API, sends a real Telegram message to that customer, and inserts a row into
# follow_up_queue. Never run against production data without authorization.
# See docs/testing/test-strategy.md.
# =============================================================================
"""test_followup.py - Quick Test for Follow-up Engine & Direct Telegram Dispatch."""
import sys  # تأكد من استيراد sys في أعلى الملف
import asyncio
import os
import psycopg
from dotenv import load_dotenv
from telegram import Bot
from core_engine.follow_up_agent import generate_tailored_follow_up

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")


async def run_test():
    if not TELEGRAM_BOT_TOKEN:
        print("❌ TELEGRAM_BOT_TOKEN غير موجود في ملف .env")
        return

    # 1. جلب آخر عميل قام بالتواصل من جدول bookings لاختبار المتابعة عليه
    target_thread_id = None
    customer_name = "يا بطل"
    target_lang = "الإنجليزية"
    booking_id = "MK-TEST"

    if POSTGRES_DB_URL:
        try:
            async with await psycopg.AsyncConnection.connect(POSTGRES_DB_URL, autocommit=True) as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT thread_id, customer_name, target_language, booking_id FROM bookings ORDER BY created_at DESC LIMIT 1;"
                    )
                    row = await cur.fetchone()
                    if row:
                        target_thread_id, customer_name, target_lang, booking_id = row
        except Exception as e:
            print(f"⚠️ تنبيه أثناء قراءة الداتابيز: {e}")

    if not target_thread_id:
        print("⚠️ لم يتم العثور على حجز سابق في الداتابيز، يرجى كتابة الـ Chat ID الخاص بك يدوياً للتجربة.")
        return

    print(f"🎯 جاري اختبار المتابعة للعميل: {customer_name} (ID: {target_thread_id})")

    # 2. اختبار سيناريو تذكير بالديبوزيت (Pending Deposit Recovery)
    profile = {
        "name": customer_name,
        "target_language": target_lang,
        "booking_id": booking_id
    }
    
    print("⏳ جاري صياغة رسالة المتابعة المخصصة عبر Gemini...")
    follow_up_msg = await generate_tailored_follow_up(
        customer_profile=profile,
        campaign_type="pending_deposit",
        extra_context=f"تذكير ودي بتأكيد الحجز برقم {booking_id} قبل اكتمال العدد"
    )

    print("\n--- [نص الرسالة المولد من الـ AI] ---")
    print(follow_up_msg)
    print("------------------------------------\n")

    # 3. إرسال الرسالة فعلياً لحساب التيليجرام
    bot = Bot(token=TELEGRAM_BOT_TOKEN)
    try:
        print("🚀 جاري إرسال الرسالة إلى تيليجرام...")
        await bot.send_message(chat_id=int(target_thread_id), text=follow_up_msg)
        print("✅ وصلت الرسالة لحساب التيليجرام بنجاح!")
    except Exception as e:
        print(f"❌ خطأ أثناء الإرسال عبر التيليجرام: {e}")
        return

    # 4. تسجيل المتابعة في جدول follow_up_queue
    if POSTGRES_DB_URL:
        try:
            async with await psycopg.AsyncConnection.connect(POSTGRES_DB_URL, autocommit=True) as conn:
                async with conn.cursor() as cur:
                    insert_q = """
                    INSERT INTO follow_up_queue (thread_id, campaign_type, lead_name, target_language, generated_message, status)
                    VALUES (%s, 'pending_deposit', %s, %s, %s, 'sent');
                    """
                    await cur.execute(insert_q, (str(target_thread_id), customer_name, target_lang, follow_up_msg))
                    print("💾 تم حفظ سجل المتابعة في جدول follow_up_queue بنجاح.")
        except Exception as e:
            print(f"⚠️ خطأ أثناء الحفظ في الداتابيز: {e}")


if __name__ == "__main__":
    # حل مشكلة EventLoop في ويندوز مع psycopg async
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        
    asyncio.run(run_test())