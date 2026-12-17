"""Small compatibility helpers for legacy synchronous callers."""
from __future__ import annotations

import asyncio
import sys
from collections.abc import Coroutine
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

T = TypeVar("T")


def configure_event_loop_policy() -> None:
    """Use a psycopg-compatible event loop on Windows.

    psycopg 3 async connections cannot run on the default Windows
    ``ProactorEventLoop``. Production runs in Linux containers; this helper
    keeps local Windows scripts/CLI/tests working with the same async code.
    """
    if sys.platform != "win32":
        return
    selector_policy = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
    if selector_policy is None:
        return
    if not isinstance(asyncio.get_event_loop_policy(), selector_policy):
        asyncio.set_event_loop_policy(selector_policy())


def run_sync(coro: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine from synchronous code, even inside a running loop.

    Streamlit and CLI scripts are synchronous; some of them may be invoked
    from an async host (tests, notebooks). A dedicated worker thread avoids
    the "asyncio.run() cannot be called from a running event loop" pitfall.
    """
    configure_event_loop_policy()
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


__all__ = ["configure_event_loop_policy", "run_sync"]
