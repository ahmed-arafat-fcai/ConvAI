"""Offline micro-benchmarks for ConvAI.

Runs entirely against in-process fakes, temporary SOP documents, and dummy
environment values. It never reads the local ``.env``, opens a database
connection, or makes an outbound network request.

Usage:
    python scripts/benchmark.py --out docs/modernization/performance-baseline.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Dummy environment so importing application modules cannot pick up real values.
os.environ.update(
    {
        "GOOGLE_API_KEY": "benchmark-dummy",
        "LLM_MODEL": "gemini-3.6-flash",
        "LLM_TEMPERATURE": "0.25",
        "POSTGRES_DB_URL": "postgresql://benchmark@127.0.0.1:1/convai_benchmark",
        "TELEGRAM_BOT_TOKEN": "",
        "TELEGRAM_ADMIN_BOT_TOKEN": "",
        "TELEGRAM_ADMIN_CHAT_ID": "",
        "TELEGRAM_WEBHOOK_SECRET": "",
        "ESCROW_PAYMENT_NUMBER": "BENCHMARK-PAYMENT-PLACEHOLDER",
        "SMTP_SERVER": "",
        "SMTP_PORT": "587",
        "SMTP_USER": "",
        "SMTP_PASSWORD": "",
        "EXECUTIVE_EMAIL_RECIPIENT": "",
        "CONVAI_ENVIRONMENT": "test",
    }
)

try:  # Prevent dotenv from loading the real local .env during the benchmark.
    import dotenv

    dotenv.load_dotenv = lambda *args, **kwargs: False  # type: ignore[assignment]
    import dotenv.main as _dotenv_main

    _dotenv_main.load_dotenv = lambda *args, **kwargs: False  # type: ignore[assignment]
except Exception:  # pragma: no cover
    pass


GENERIC_SOP = "# Generic Benchmark Handbook\n\n" + "\n\n".join(
    f"## Section {i} Topic {i % 7}\n"
    f"This generic section covers service policy number {i}, scheduling, "
    f"pricing guidance, and common customer questions about topic {i % 7}."
    for i in range(1, 31)
)


def _summarise(samples: list[float]) -> dict:
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, int(len(ordered) * 0.95))
    return {
        "runs": len(samples),
        "median_ms": round(statistics.median(samples), 3),
        "mean_ms": round(statistics.fmean(samples), 3),
        "p95_ms": round(ordered[idx], 3),
        "min_ms": round(ordered[0], 3),
        "max_ms": round(ordered[-1], 3),
    }


class FakeLLM:
    def __init__(self, content: str):
        self.content = content

    async def ainvoke(self, messages):  # noqa: ANN001, ARG002
        return SimpleNamespace(content=self.content)


def benchmark_retrieval(tmp_dir: Path, runs: int = 200) -> dict:
    import core_engine.retriever as retriever

    sop = tmp_dir / "benchmark_sop.md"
    sop.write_text(GENERIC_SOP, encoding="utf-8")
    previous = retriever.SOP_FILE
    retriever.SOP_FILE = sop
    queries = [
        "What is the pricing guidance for topic 3?",
        "How does scheduling work for section 10?",
        "Tell me about policy number 21",
        "What are the common customer questions for topic 5?",
    ]
    samples: list[float] = []
    try:
        for i in range(runs):
            start = time.perf_counter()
            retriever.get_relevant_knowledge(queries[i % len(queries)], max_sections=3)
            samples.append((time.perf_counter() - start) * 1000)
    finally:
        retriever.SOP_FILE = previous
    return _summarise(samples)


def benchmark_graph_compose(runs: int = 100) -> dict:
    from langchain_core.messages import HumanMessage

    import config
    import graph

    payload = json.dumps(
        {"lead_updates": {"name": "Benchmark"}, "stage": "qualifying", "reply": "مرحبا"}
    )
    previous_llm = graph.get_llm
    previous_retrieval = graph.get_relevant_knowledge
    previous_booking = graph.create_booking

    async def fake_booking(thread_id, lead):  # noqa: ANN001, ARG001
        return "MK-0000"

    graph.get_llm = lambda: FakeLLM(payload)
    graph.get_relevant_knowledge = lambda query, *a, **k: "GENERIC SOP"  # noqa: ANN001, ARG005
    graph.create_booking = fake_booking
    state = {
        "messages": [HumanMessage(content="hello")],
        "telegram_id": "benchmark-thread",
        "lead": {"name": "Ali"},
        "stage": "qualifying",
        "booking_confirmed": False,
        "deposit_confirmed": False,
        "last_booking_id": None,
    }
    samples: list[float] = []
    try:
        for _ in range(runs):
            start = time.perf_counter()
            result = asyncio.run(graph.compose_reply(dict(state)))
            samples.append((time.perf_counter() - start) * 1000)
            if not result.get("final_reply"):
                raise AssertionError("compose_reply returned no reply")
    finally:
        graph.get_llm = previous_llm
        graph.get_relevant_knowledge = previous_retrieval
        graph.create_booking = previous_booking
    # Keep config import meaningful for compatibility with older benchmark snapshots.
    _ = config.LLM_MODEL
    return _summarise(samples)


def benchmark_graph_compile(runs: int = 30) -> dict:
    import graph

    compiled = graph.workflow.compile()
    samples: list[float] = []
    for _ in range(runs):
        start = time.perf_counter()
        graph.workflow.compile()
        samples.append((time.perf_counter() - start) * 1000)
    assert compiled is not None
    return _summarise(samples)


def benchmark_webhook(runs: int = 80) -> dict:
    from fastapi.testclient import TestClient

    import webhook.main as web

    class FakeWorkflow:
        async def ainvoke(self, state):  # noqa: ANN001, ARG002
            return {"final_reply": "مرحبا", "stage": "qualifying"}

    async def fake_send_message(chat_id, text):  # noqa: ANN001, ARG002
        return True

    previous_workflow = web.workflow
    previous_send = web.send_message
    web.workflow = FakeWorkflow()
    web.send_message = fake_send_message
    web.config.TELEGRAM_WEBHOOK_SECRET = ""
    web._seen.clear()
    web._chat_locks.clear()
    web.sessions.clear()
    samples: list[float] = []
    try:
        client = TestClient(web.app)
        for i in range(runs):
            payload = {
                "update_id": 10_000 + i,
                "message": {
                    "text": "hello there",
                    "chat": {"id": 900_000 + i},
                    "from": {"first_name": "Bench"},
                },
            }
            start = time.perf_counter()
            response = client.post("/telegram/webhook", json=payload)
            samples.append((time.perf_counter() - start) * 1000)
            if response.status_code != 200:
                raise AssertionError(f"webhook returned {response.status_code}")
    finally:
        web.workflow = previous_workflow
        web.send_message = previous_send
        web._seen.clear()
        web._chat_locks.clear()
        web.sessions.clear()
    return _summarise(samples)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--label", default="current")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="convai-bench-") as raw_tmp:
        tmp_dir = Path(raw_tmp)
        results = {
            "label": args.label,
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "benchmarks": {
                "sop_retrieval": benchmark_retrieval(tmp_dir),
                "graph_compose_reply": benchmark_graph_compose(),
                "graph_compile": benchmark_graph_compile(),
                "webhook_in_process": benchmark_webhook(),
            },
        }

    rendered = json.dumps(results, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
