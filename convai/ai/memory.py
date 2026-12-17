"""Bounded conversation memory helpers.

No LLM call is used. Older turns are compacted into a deterministic extractive
summary and PII is redacted before it is placed into prompts.
"""
from __future__ import annotations

from dataclasses import dataclass

from convai.security.redaction import redact_text


@dataclass(frozen=True)
class MemoryMessage:
    role: str
    content: str


class ContextWindow:
    def __init__(self, *, max_messages: int = 8, max_chars: int = 2400, summary_chars: int = 800) -> None:
        self.max_messages = max(1, max_messages)
        self.max_chars = max(200, max_chars)
        self.summary_chars = max(120, summary_chars)

    def build(self, messages: list[MemoryMessage]) -> dict[str, object]:
        cleaned = [MemoryMessage(m.role, redact_text(str(m.content or "")).strip()) for m in messages if str(m.content or "").strip()]
        recent = cleaned[-self.max_messages :]
        older = cleaned[: max(0, len(cleaned) - len(recent))]

        # Enforce char budget on recent messages (keep newest).
        selected: list[MemoryMessage] = []
        total = 0
        for msg in reversed(recent):
            if total + len(msg.content) > self.max_chars and selected:
                break
            selected.append(msg)
            total += len(msg.content)
        selected.reverse()

        summary = self._summarize(older)
        return {"summary": summary, "messages": selected}

    def _summarize(self, messages: list[MemoryMessage]) -> str:
        if not messages:
            return ""
        lines: list[str] = []
        for msg in messages[-8:]:
            prefix = "عميل" if msg.role in {"human", "user"} else "مساعد"
            text = " ".join(msg.content.split())
            if len(text) > 160:
                text = text[:157] + "..."
            lines.append(f"- {prefix}: {text}")
        summary = "\n".join(lines)
        return summary[: self.summary_chars]
