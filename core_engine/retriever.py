"""core_engine/retriever.py - Compatibility facade over the modern knowledge retriever.

The legacy ``get_relevant_knowledge(query, max_sections=3)`` API is preserved for
existing callers/tests. Retrieval is now cached and scored by
``convai.ai.retrieval.KnowledgeRetriever``; unmatched legacy queries still fall
back to the full SOP document for backward compatibility.
"""
from __future__ import annotations

from pathlib import Path

from convai.ai.retrieval import KnowledgeRetriever

# البحث عن الملف سواء كان في المجلد الرئيسي أو داخل مجلد فرعي
BASE_DIR = Path(__file__).resolve().parent.parent
SOP_FILE = BASE_DIR / "knowledge_base" / "sop.md"

if not SOP_FILE.exists():
    # محاولة بديلة إذا كان الملف في مكان مجاور
    alt_file = BASE_DIR / "sop.md"
    if alt_file.exists():
        SOP_FILE = alt_file


def _retriever_for(path: Path) -> KnowledgeRetriever:
    # Small cache per path value; tests monkeypatch SOP_FILE so we key by path.
    cache = getattr(get_relevant_knowledge, "_cache", None)
    if cache is None:
        cache = {}
        setattr(get_relevant_knowledge, "_cache", cache)
    key = str(path)
    retriever = cache.get(key)
    if retriever is None:
        retriever = KnowledgeRetriever(path)
        cache[key] = retriever
    return retriever


def get_relevant_knowledge(query: str, max_sections: int = 3) -> str:
    """Return the most relevant SOP sections for ``query``.

    Legacy behavior: when no section scores above threshold, return the full SOP
    document (bounded by file content) so callers still receive context.
    """
    retriever = _retriever_for(SOP_FILE)
    return retriever.get_relevant_knowledge(query, max_sections=max_sections)
