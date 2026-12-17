"""llm.py - LLM Factory."""
from __future__ import annotations

import config
from langchain_google_genai import ChatGoogleGenerativeAI


def get_llm() -> ChatGoogleGenerativeAI:
    """إنشاء نسخة الموديل لاستخدامها داخل عُقد الـ Graph."""
    return ChatGoogleGenerativeAI(
        model=config.LLM_MODEL,
        temperature=config.LLM_TEMPERATURE,
        google_api_key=config.GOOGLE_API_KEY or None,
    )