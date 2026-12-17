"""Offline-capable hybrid knowledge retrieval.

Design goals (Phase 4 / ADR 0006):
- no external embedding service or vector DB;
- deterministic lexical + hashing-vector scoring;
- chunk metadata/citations and context budget;
- cache keyed by file path + mtime/size so SOP is not re-read on every call;
- public API supports modern retrieval while legacy wrapper keeps old behavior.
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_WORD_RE = re.compile(r"[\w\u0600-\u06FF]+", re.UNICODE)
_AR_DIACRITICS = re.compile(r"[\u0617-\u061A\u064B-\u0652]")


def _normalize(text: str) -> str:
    text = _AR_DIACRITICS.sub("", str(text or "").lower())
    text = (
        text.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
        .replace("ؤ", "و")
        .replace("ئ", "ي")
    )
    text = re.sub(r"[^\w\u0600-\u06FF\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> list[str]:
    return [t for t in _WORD_RE.findall(_normalize(text)) if len(t) > 1]


def _hash_vector(tokens: list[str], dims: int = 128) -> list[float]:
    vec = [0.0] * dims
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dims
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    source: str
    section: str
    content: str
    content_hash: str
    tokens: tuple[str, ...]
    vector: tuple[float, ...]


@dataclass(frozen=True)
class RetrievalMatch:
    chunk: KnowledgeChunk
    score: float

    @property
    def citation(self) -> dict[str, str]:
        return {
            "chunk_id": self.chunk.chunk_id,
            "source": self.chunk.source,
            "section": self.chunk.section,
        }


@dataclass
class RetrievalResult:
    query: str
    matches: list[RetrievalMatch] = field(default_factory=list)
    context: str = ""
    used_fallback: bool = False

    @property
    def citations(self) -> list[dict[str, str]]:
        return [m.citation for m in self.matches]


class KnowledgeRetriever:
    def __init__(self, source_path: str | Path, *, max_chars: int = 6000) -> None:
        self.source_path = Path(source_path)
        self.max_chars = max_chars
        self._cache_key: tuple[Any, ...] | None = None
        self._chunks: list[KnowledgeChunk] = []
        self._idf: dict[str, float] = {}

    def _file_key(self) -> tuple[Any, ...] | None:
        if not self.source_path.exists():
            return None
            # unreachable
        stat = self.source_path.stat()
        return (str(self.source_path), stat.st_mtime_ns, stat.st_size)

    def _load(self) -> None:
        key = self._file_key()
        if key is not None and key == self._cache_key:
            return
        if key is None:
            self._cache_key = None
            self._chunks = []
            self._idf = {}
            return
        content = self.source_path.read_text(encoding="utf-8")
        self._chunks = self._chunk(content, source=str(self.source_path))
        self._idf = self._build_idf(self._chunks)
        self._cache_key = key

    def _chunk(self, content: str, *, source: str) -> list[KnowledgeChunk]:
        sections = re.split(r"\n(?=##\s)", content)
        chunks: list[KnowledgeChunk] = []
        seen_hashes: set[str] = set()
        for idx, section in enumerate(sections, start=1):
            text = section.strip()
            if not text:
                continue
            lines = text.splitlines()
            heading = lines[0].lstrip("#").strip() if lines else f"section-{idx}"
            body = "\n".join(lines[1:]).strip() if len(lines) > 1 else text
            # Split large sections by paragraph.
            parts = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()] or [text]
            for part_idx, part in enumerate(parts, start=1):
                chunk_text = part if part.startswith("##") else f"## {heading}\n{part}"
                content_hash = hashlib.sha256(_normalize(chunk_text).encode("utf-8")).hexdigest()
                if content_hash in seen_hashes:
                    continue
                seen_hashes.add(content_hash)
                tokens = _tokens(chunk_text)
                chunks.append(
                    KnowledgeChunk(
                        chunk_id=f"{idx}.{part_idx}",
                        source=source,
                        section=heading,
                        content=chunk_text,
                        content_hash=content_hash,
                        tokens=tuple(tokens),
                        vector=tuple(_hash_vector(tokens)),
                    )
                )
        return chunks

    @staticmethod
    def _build_idf(chunks: list[KnowledgeChunk]) -> dict[str, float]:
        df: dict[str, int] = {}
        for chunk in chunks:
            for token in set(chunk.tokens):
                df[token] = df.get(token, 0) + 1
        n = max(1, len(chunks))
        return {token: math.log((n + 1) / (count + 1)) + 1.0 for token, count in df.items()}

    def _score(self, query_tokens: list[str], query_vec: list[float], chunk: KnowledgeChunk) -> float:
        if not query_tokens:
            return 0.0
        token_set = set(chunk.tokens)
        overlap = sum(self._idf.get(t, 0.0) for t in query_tokens if t in token_set)
        coverage = len([t for t in query_tokens if t in token_set]) / max(1, len(set(query_tokens)))
        cosine = _cosine(query_vec, list(chunk.vector))
        phrase_bonus = 0.15 if _normalize(" ".join(query_tokens[:3])) and _normalize(" ".join(query_tokens[:3])) in _normalize(chunk.content) else 0.0
        # Small domain boosts preserved for Arabic sales SOP compatibility.
        q = " ".join(query_tokens)
        header = _normalize(chunk.section)
        boost = 0.0
        if any(w in q for w in ["سعر", "اسعار", "كام", "بكام", "خصم", "تكلفه", "فلوس"]):
            if "اسعار" in header or "برامج" in header:
                boost += 0.8
        if any(w in q for w in ["ميعاد", "مواعيد", "وقت", "ايام"]):
            if "مواعيد" in header:
                boost += 0.8
        if any(w in q for w in ["حجز", "مستوى", "اختبار", "امتحان"]):
            if "حجز" in header or "اختبار" in header or "تحديد" in header:
                boost += 0.6
        return overlap + (coverage * 1.5) + (max(0.0, cosine) * 1.2) + phrase_bonus + boost

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 3,
        min_score: float = 0.35,
        max_chars: int | None = None,
        fallback_to_full_document: bool = False,
    ) -> RetrievalResult:
        self._load()
        if not self._chunks:
            return RetrievalResult(query=query, matches=[], context="", used_fallback=False)
        q_tokens = _tokens(query)
        q_vec = _hash_vector(q_tokens)
        scored = [
            RetrievalMatch(chunk=chunk, score=self._score(q_tokens, q_vec, chunk))
            for chunk in self._chunks
        ]
        scored.sort(key=lambda item: item.score, reverse=True)
        selected = [item for item in scored if item.score >= min_score][: max(0, top_k)]

        budget = self.max_chars if max_chars is None else max_chars
        used_fallback = False
        if not selected and fallback_to_full_document:
            # Legacy-compatible fallback: return full document, bounded.
            full = self.source_path.read_text(encoding="utf-8").strip()
            return RetrievalResult(query=query, matches=[], context=full[:budget], used_fallback=True)

        parts: list[str] = []
        total = 0
        kept: list[RetrievalMatch] = []
        for match in selected:
            snippet = match.chunk.content.strip()
            header = f"[source: {match.chunk.source} | section: {match.chunk.section} | chunk: {match.chunk.chunk_id}]"
            block = f"{header}\n{snippet}"
            if total + len(block) > budget and kept:
                break
            parts.append(block)
            kept.append(match)
            total += len(block)
        return RetrievalResult(query=query, matches=kept, context="\n\n".join(parts), used_fallback=used_fallback)

    def get_relevant_knowledge(self, query: str, max_sections: int = 3) -> str:
        """Legacy-compatible API used by existing code/tests."""
        result = self.retrieve(
            query,
            top_k=max_sections,
            min_score=0.35,
            fallback_to_full_document=True,
        )
        if result.used_fallback:
            return result.context
        # Legacy callers expected plain section text without citation headers.
        return "\n\n".join(match.chunk.content for match in result.matches).strip()
