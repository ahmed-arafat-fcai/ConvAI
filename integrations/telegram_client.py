"""integrations/telegram_client.py - Async HTTP client for Telegram Bot API."""
from __future__ import annotations

import httpx
import config

TELEGRAM_API_BASE = "https://api.telegram.org"


async def send_message(chat_id: str | int, text: str) -> bool:
    """إرسال رسالة نصية إلى مستخدم تيليجرام عبر استدعاء غير متزامن."""
    token = config.TELEGRAM_BOT_TOKEN
    if not token:
        print(f"[Telegram Mock] Chat {chat_id}: {text}")
        return False

    url = f"{TELEGRAM_API_BASE}/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            response = await client.post(url, json=payload)
            return response.status_code == 200
        except Exception as err:
            print(f"[Telegram Client Error] {err}")
            return False