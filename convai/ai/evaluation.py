"""Small offline evaluation helpers for retrieval/prompt safety checks."""
from __future__ import annotations

from dataclasses import dataclass

from convai.ai.retrieval import KnowledgeRetriever


@dataclass(frozen=True)
class RetrievalCase:
    query: str
    expected_section: str


def evaluate_retrieval(
    retriever: KnowledgeRetriever, cases: list[RetrievalCase], *, top_k: int = 3
) -> dict[str, object]:
    hits = 0
    details = []
    for case in cases:
        result = retriever.retrieve(case.query, top_k=top_k, fallback_to_full_document=False)
        sections = [m.chunk.section for m in result.matches]
        matched = any(case.expected_section.lower() in s.lower() for s in sections)
        hits += 1 if matched else 0
        details.append({"query": case.query, "expected": case.expected_section, "matched": matched, "sections": sections})
    total = len(cases) or 1
    return {"total": len(cases), "hits": hits, "hit_rate": hits / total, "details": details}
