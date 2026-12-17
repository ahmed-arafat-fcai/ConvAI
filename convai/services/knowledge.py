"""Knowledge service: verified Q&A lookup and owner-controlled SOP updates.

The local private ``academy_sop.txt`` is never written unless the owner
explicitly configures ``CONVAI_SOP_WRITE_PATH``. By default writes are disabled.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from pydantic import BaseModel

from convai.domain.models import AuditEntry, KnowledgeEntry, KnowledgeSearchResult
from convai.errors import DomainValidationError
from convai.security.rbac import Permission, Principal
from convai.services.ports import AuditRepository, KnowledgeRepository
from convai.settings import Settings, get_settings

logger = logging.getLogger(__name__)

_DIACRITICS = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u0640]")
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE = re.compile(r"\s+")


def normalize_question(text: str) -> str:
    """Normalize Arabic/English text for deterministic matching."""
    normalized = _DIACRITICS.sub("", str(text or "").lower())
    normalized = (
        normalized.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
    )
    normalized = _NON_WORD.sub(" ", normalized)
    return _WHITESPACE.sub(" ", normalized).strip()


class KnowledgeWriteResult(BaseModel):
    entry: KnowledgeEntry | None = None
    created: bool = False
    sop_written: bool = False


def append_to_configured_sop(
    question: str, approved_answer: str, *, settings: Settings | None = None
) -> bool:
    """Append to ``CONVAI_SOP_WRITE_PATH`` only; never to the local private SOP.

    Used by legacy facades and the knowledge service so every write path shares
    one guard: when no write path is configured this is a logged no-op.
    """
    configured = (settings or get_settings()).sop_write_path
    target_path = str(configured).strip() if configured else ""
    if not target_path:
        logger.info("SOP write skipped: CONVAI_SOP_WRITE_PATH is not configured")
        return False
    target = Path(target_path).expanduser()
    entry = (
        "\n\n### سؤال معتمد جديد (تحديث المشرف):\n"
        f"- **السؤال:** {question}\n"
        f"- **الإجابة المعتمدة:** {approved_answer}\n"
    )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(entry)
        return True
    except OSError:
        logger.exception("Unable to append approved knowledge to configured SOP path")
        return False


class KnowledgeService:
    def __init__(
        self,
        repository: KnowledgeRepository,
        *,
        sop_write_path: str | Path | None = None,
        audit_repository: AuditRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository
        self._audit = audit_repository
        settings = settings or get_settings()
        configured = sop_write_path if sop_write_path is not None else settings.sop_write_path
        self._sop_write_path = str(configured).strip() if configured else ""

    @property
    def sop_write_path(self) -> str:
        return self._sop_write_path

    async def search_verified(self, question: str) -> KnowledgeSearchResult:
        normalized_query = normalize_question(question)
        if len(normalized_query) < 2:
            return KnowledgeSearchResult()
        entries = await self._repo.list_all()
        best: KnowledgeSearchResult | None = None
        for entry in reversed(entries):
            candidate = normalize_question(entry.question)
            if not candidate:
                continue
            score = 0.0
            exact = candidate == normalized_query
            if exact:
                score = 1.0
            elif len(candidate) >= 4 and candidate in normalized_query:
                score = 0.75 + min(0.2, len(candidate) / max(len(normalized_query), 1) * 0.2)
            elif len(normalized_query) >= 4 and normalized_query in candidate:
                score = 0.6 + min(0.2, len(normalized_query) / max(len(candidate), 1) * 0.2)
            if score >= 0.55 and (best is None or score > best.score):
                best = KnowledgeSearchResult(entry=entry, score=round(score, 3), exact=exact)
        return best or KnowledgeSearchResult()

    async def get_verified_answer(self, question: str) -> str | None:
        result = await self.search_verified(question)
        return result.entry.approved_answer if result.entry else None

    async def add_verified(
        self,
        question: str,
        approved_answer: str,
        *,
        topic: str = "general",
        principal: Principal | None = None,
        write_sop: bool = True,
        actor: str | None = None,
    ) -> KnowledgeWriteResult:
        if principal is not None:
            principal.require(Permission.KNOWLEDGE_WRITE)
        question = (question or "").strip()
        approved_answer = (approved_answer or "").strip()
        if not question or not approved_answer:
            raise DomainValidationError("Question and approved answer are required")
        if len(question) > 1000 or len(approved_answer) > 4000:
            raise DomainValidationError("Knowledge entry exceeds the maximum allowed length")

        existing = await self.search_verified(question)
        if (
            existing.entry is not None
            and existing.exact
            and existing.entry.approved_answer.strip() == approved_answer
        ):
            return KnowledgeWriteResult(entry=existing.entry, created=False, sop_written=False)

        entry = await self._repo.add(
            KnowledgeEntry(
                topic=(topic or "general")[:100],
                question=question,
                approved_answer=approved_answer,
                source="human_verified",
            )
        )
        sop_written = self.append_to_sop(question, approved_answer) if write_sop else False
        if self._audit is not None:
            await self._audit.add(
                AuditEntry(
                    actor=actor or (principal.username if principal else "system"),
                    action="knowledge_added",
                    entity_type="knowledge_base",
                    entity_id=str(entry.id),
                    payload={
                        "topic": entry.topic,
                        "sop_written": sop_written,
                        "question_length": len(question),
                    },
                )
            )
        return KnowledgeWriteResult(entry=entry, created=True, sop_written=sop_written)

    def append_to_sop(self, question: str, approved_answer: str) -> bool:
        """Append an approved entry only to an explicitly configured write path.

        When ``CONVAI_SOP_WRITE_PATH`` is unset (the default) this is a no-op so
        the local protected ``academy_sop.txt`` and public sample SOP are never
        mutated implicitly.
        """
        if not self._sop_write_path:
            logger.info("SOP write skipped: CONVAI_SOP_WRITE_PATH is not configured")
            return False
        target = Path(self._sop_write_path).expanduser()
        entry = (
            "\n\n### سؤال معتمد جديد (تحديث المشرف):\n"
            f"- **السؤال:** {question}\n"
            f"- **الإجابة المعتمدة:** {approved_answer}\n"
        )
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                handle.write(entry)
            return True
        except OSError:
            logger.exception("Unable to append approved knowledge to configured SOP path")
            return False

    async def list_verified(self) -> list[KnowledgeEntry]:
        return await self._repo.list_all()


__all__ = [
    "KnowledgeService",
    "KnowledgeWriteResult",
    "append_to_configured_sop",
    "normalize_question",
]
