"""run_polling.py - Scalable, Highly-Available Telegram Ingestion Engine."""
import asyncio
import logging
import os
import sys
from collections import defaultdict
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import ApplicationBuilder, ContextTypes, MessageHandler, filters
from psycopg_pool import AsyncConnectionPool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langchain_core.messages import HumanMessage, AIMessage

import config
from graph import workflow
from core_engine.placement_agent import evaluate_voice_test, save_evaluation_result
from core_engine.receipt_verifier import verify_payment_receipt
from followup.scheduler import check_and_run_due_campaigns

logger = logging.getLogger(__name__)


class AsyncIOScheduler:
    """A lightweight asyncio-based replacement for the APScheduler scheduler.

    It supports the calls used throughout this application: add_job(), start(),
    pause_job(), resume_job(), modify_job(), remove_job(), shutdown(), and a
    minimal query API for jobs.
    """

    def __init__(self):
        self._jobs = {}
        self._tasks = {}
        self._running = False
        self._loop = None

    def _calculate_interval(self, trigger=None, **kwargs):
        if trigger != "interval":
            # Fallback for non-interval scheduling: schedule every 60 seconds.
            return max(1, int(kwargs.get("seconds", 60)))

        total_seconds = (
            int(kwargs.get("weeks", 0)) * 7 * 24 * 60 * 60
            + int(kwargs.get("days", 0)) * 24 * 60 * 60
            + int(kwargs.get("hours", 0)) * 60 * 60
            + int(kwargs.get("minutes", 0)) * 60
            + int(kwargs.get("seconds", 0))
        )
        return max(1, total_seconds)

    def _schedule_job(self, job):
        if self._loop is None:
            self._loop = asyncio.get_running_loop()

        existing = self._tasks.pop(job["id"], None)
        if existing is not None:
            existing.cancel()

        self._tasks[job["id"]] = self._loop.create_task(self._job_runner(job))

    async def _job_runner(self, job):
        while self._running and not job["paused"]:
            try:
                await asyncio.sleep(job["interval_seconds"])
                if not self._running or job["paused"]:
                    break

                result = job["func"](*job["args"], **job["kwargs"])
                if asyncio.iscoroutine(result):
                    await result
            except asyncio.CancelledError:
                break
            except Exception as exc:  # pragma: no cover - operational safety
                print(f"⚠️ Scheduler job failed [{job['id']}]: {exc}")

    def add_job(self, func, trigger=None, *args, **kwargs):
        job_id = kwargs.pop("id", len(self._jobs) + 1)
        job_args = list(args) + list(kwargs.pop("args", []))
        job_kwargs = dict(kwargs)
        interval_seconds = self._calculate_interval(trigger, **job_kwargs)

        job = {
            "id": job_id,
            "func": func,
            "trigger": trigger,
            "args": job_args,
            "kwargs": job_kwargs,
            "interval_seconds": interval_seconds,
            "paused": False,
        }
        self._jobs[job_id] = job

        if self._running and self._loop is not None:
            self._schedule_job(job)
        return job

    def modify_job(self, job_id, **changes):
        job = self._jobs.get(job_id)
        if job is None:
            return None

        if "trigger" in changes or any(key in changes for key in ("weeks", "days", "hours", "minutes", "seconds")):
            trigger = changes.get("trigger", job.get("trigger"))
            job["trigger"] = trigger
            job["interval_seconds"] = self._calculate_interval(
                trigger,
                weeks=changes.get("weeks", job.get("weeks", 0)),
                days=changes.get("days", job.get("days", 0)),
                hours=changes.get("hours", job.get("hours", 0)),
                minutes=changes.get("minutes", job.get("minutes", 0)),
                seconds=changes.get("seconds", job.get("seconds", 0)),
            )

        for key, value in changes.items():
            if key not in {"trigger", "weeks", "days", "hours", "minutes", "seconds"}:
                job[key] = value

        if self._running and not job["paused"]:
            self._schedule_job(job)
        return job

    def remove_job(self, job_id):
        task = self._tasks.pop(job_id, None)
        if task is not None:
            task.cancel()
        return self._jobs.pop(job_id, None)

    def get_jobs(self):
        return list(self._jobs.values())

    def get_job(self, job_id):
        return self._jobs.get(job_id)

    def pause_job(self, job_id):
        job = self._jobs.get(job_id)
        if job is None:
            return None

        job["paused"] = True
        task = self._tasks.pop(job_id, None)
        if task is not None:
            task.cancel()
        return job

    def resume_job(self, job_id):
        job = self._jobs.get(job_id)
        if job is None:
            return None

        job["paused"] = False
        if self._running and self._loop is not None:
            self._schedule_job(job)
        return job

    def start(self):
        if self._running:
            return self

        self._running = True
        self._loop = asyncio.get_running_loop()
        for job in self._jobs.values():
            if not job["paused"]:
                self._schedule_job(job)
        return self

    def shutdown(self, wait=True):
        self._running = False
        for task in list(self._tasks.values()):
            task.cancel()
        self._tasks.clear()
        return True


load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")

# قفل التزامن لكل عميل لمنع تداخل الرسائل المتتالية
USER_LOCKS = defaultdict(asyncio.Lock)


#async def _run_campaign_scheduler(context: ContextTypes.DEFAULT_TYPE) -> None:
    #await check_and_run_due_campaigns()


async def handle_incoming_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if not message or not update.effective_chat:
        return

    chat_id = str(update.effective_chat.id)

    async with USER_LOCKS[chat_id]:
        try:
            async with AsyncConnectionPool(conninfo=POSTGRES_DB_URL, kwargs={"autocommit": True}) as pool:
                checkpointer = AsyncPostgresSaver(pool)
                app = workflow.compile(checkpointer=checkpointer)
                thread_config = {"configurable": {"thread_id": chat_id}}

                # 1. سيناريو استلام إيصال الدفع (Photo)
                if message.photo:
                    await message.reply_text("🔍 جاري التحقق من صحة إيصال التحويل آلياً ومطابقة بيانات العملية...")
                    photo_file = await message.photo[-1].get_file()
                    image_bytes = await photo_file.download_as_bytearray()

                    # قراءة حالة الحجز السابقة من الـ State
                    current_state = await app.aget_state(thread_config)
                    last_booking_id = (current_state.values.get("last_booking_id") if current_state else "N/A")

                    verification = await verify_payment_receipt(bytes(image_bytes), chat_id, last_booking_id)

                    if verification["status"] == "verified":
                        tx_data = verification.get("data", {})
                        reply = (
                            f"✅ **تم التحقق من نجاح التحويل واعتماد الإيصال بنجاح!**\n"
                            f"💳 رقم العملية: `{tx_data.get('transaction_id')}`\n"
                            f"💰 المبلغ: {tx_data.get('amount')} ج.م\n"
                            f"🏷️ كود الحجز المؤكد: `{last_booking_id}`\n\n"
                            "تم تثبيت موعدك في السيستم، وفريق المتابعة هيتواصل معاك بتفاصيل الجلسة. بالتوفيق يا بطل! 🚀"
                        )
                        # تحديث حالة الـ State في Postgres
                        await app.aupdate_state(thread_config, {"deposit_confirmed": True, "stage": "completed"})
                    else:
                        reply = verification["message"]

                    await message.reply_text(reply)
                    return

                # 2. سيناريو اختبار تحديد المستوى الصوتي (Voice Note / Audio)
                voice_obj = message.voice or message.audio
                if voice_obj:
                    await message.reply_text("🎧 جاري الاستماع للتسجيل وتحليل مستواك اللغوي، لحظات معايا...")
                    voice_file = await context.bot.get_file(voice_obj.file_id)
                    audio_bytes = await voice_file.download_as_bytearray()

                    eval_result = await evaluate_voice_test(bytes(audio_bytes), target_language="الإنجليزية")
                    await save_evaluation_result(
                        thread_id=chat_id,
                        target_language="الإنجليزية",
                        result=eval_result,
                        booking_id="VOICE-TEST"
                    )
                    await message.reply_text(eval_result.get("reply_to_user", "تم استلام الفويس وتقييمه بنجاح!"))
                    return

                # 3. سيناريو الرسائل النصية العادية
                text = message.text
                if not text:
                    return

                input_state = {
                    "telegram_id": chat_id,
                    "messages": [HumanMessage(content=text)],
                }

                output = await app.ainvoke(input_state, config=thread_config)
                reply = output.get("final_reply", "أهلاً بك! كيف يمكنني مساعدتك؟")
                await message.reply_text(reply)

        except Exception as err:
            logger.exception("Critical error in chat %s", chat_id)
            await message.reply_text("عذراً، حدث ضغط بسيط في النظام، أنا معاك وجاهز أرد عليك، ممكن تعيد رسالتك الأخيرة؟")


def main():
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    config.validate_environment()
    logger.info("Starting Telegram polling service")
    application = (
        ApplicationBuilder()
        .token(TELEGRAM_BOT_TOKEN)
        .concurrent_updates(True)  # تشغيل معالجة متزامنة لعشرات العملاء في نفس اللحظة
        .build()
    )
    application.add_handler(
        MessageHandler(
            filters.TEXT | filters.VOICE | filters.AUDIO | filters.PHOTO,
            handle_incoming_update
        )
    )
    #application.job_queue.run_repeating(
     #   _run_campaign_scheduler,
      #  interval=1800,
       # first=10,
        #name="campaign-scheduler",
    #)

    application.run_polling(drop_pending_updates=False)


if __name__ == "__main__":
    main()