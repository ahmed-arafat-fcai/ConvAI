"""Unit tests for the SOP section retriever."""
from __future__ import annotations

import core_engine.retriever as retriever


SAMPLE_SOP = """# Sample Academy SOP

## الأسعار والبرامج
كورس الإنجليزية العامة 1200 جنيه.

## المواعيد
المحاضرات أيام السبت والاثنين.

## الاعتراضات
لو العميل قال غالي، اشرح القيمة.
"""


def test_missing_sop_returns_empty_string(tmp_path, monkeypatch):
    monkeypatch.setattr(retriever, "SOP_FILE", tmp_path / "missing.md")
    assert retriever.get_relevant_knowledge("any question") == ""


def test_price_query_prioritises_price_section(tmp_path, monkeypatch):
    sop = tmp_path / "sop.md"
    sop.write_text(SAMPLE_SOP, encoding="utf-8")
    monkeypatch.setattr(retriever, "SOP_FILE", sop)

    result = retriever.get_relevant_knowledge("بكام سعر الكورس؟", max_sections=1)

    assert "الأسعار والبرامج" in result
    assert "المواعيد" not in result


def test_schedule_query_matches_schedule_section(tmp_path, monkeypatch):
    sop = tmp_path / "sop.md"
    sop.write_text(SAMPLE_SOP, encoding="utf-8")
    monkeypatch.setattr(retriever, "SOP_FILE", sop)

    result = retriever.get_relevant_knowledge("ايه المواعيد؟", max_sections=1)

    assert "المواعيد" in result
    assert "السبت" in result


def test_unmatched_query_falls_back_to_full_document(tmp_path, monkeypatch):
    sop = tmp_path / "sop.md"
    sop.write_text(SAMPLE_SOP, encoding="utf-8")
    monkeypatch.setattr(retriever, "SOP_FILE", sop)

    result = retriever.get_relevant_knowledge("zzz qqq")

    assert result == SAMPLE_SOP.strip()


def test_max_sections_limits_returned_sections(tmp_path, monkeypatch):
    sop = tmp_path / "sop.md"
    sop.write_text(SAMPLE_SOP, encoding="utf-8")
    monkeypatch.setattr(retriever, "SOP_FILE", sop)

    result = retriever.get_relevant_knowledge(
        "عايز أعرف الأسعار والمواعيد والاعتراضات", max_sections=2
    )

    assert len([block for block in result.split("\n\n## ")]) <= 2
