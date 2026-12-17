"""read_lead.py - Read one checkpointed lead state from PostgreSQL.

Diagnostic utility. It only reads LangGraph checkpoint state; it does not send
messages or modify application tables.

The Telegram chat id is intentionally not hard-coded: pass it through the
LEAD_THREAD_ID environment variable (or .env).
"""
import asyncio
import os
from dotenv import load_dotenv
from psycopg_pool import AsyncConnectionPool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

import config
from graph import workflow

load_dotenv()
POSTGRES_DB_URL = os.getenv("POSTGRES_DB_URL", "")


async def main():
    chat_id = os.getenv("LEAD_THREAD_ID", "").strip()
    if not chat_id:
        print("LEAD_THREAD_ID is not set. Provide the Telegram chat id to inspect.")
        return

    async with AsyncConnectionPool(conninfo=POSTGRES_DB_URL, kwargs={"autocommit": True}) as pool:
        checkpointer = AsyncPostgresSaver(pool)
        app = workflow.compile(checkpointer=checkpointer)

        # Retrieve the latest persisted state for this thread.
        state = await app.aget_state({"configurable": {"thread_id": chat_id}})

        print("\n" + "=" * 50)
        print("Checkpoint state read from PostgreSQL:")
        print("=" * 50)
        print("Lead profile:", state.values.get("lead"))
        print("Stage:", state.values.get("stage"))
        print("Stored messages:", len(state.values.get("messages", [])))
        print("=" * 50)


if __name__ == "__main__":
    import sys
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
