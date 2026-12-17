# ConvAI — Current Architecture (as-is, Phase 0)

This document captures the observed runtime architecture **before** modernisation. It is a point-in-time baseline; the target architecture is defined in Phase 1 ADRs and `docs/architecture/` updates.

## 1. Context and containers

```mermaid
flowchart LR
    Customer[Telegram customer] -->|updates| Polling[run_polling.py<br/>python-telegram-bot polling]
    Customer -->|webhook| Webhook[webhook/main.py<br/>FastAPI]
    Admin[Telegram admin] -->|callbacks/text| AdminBot[hitl/controller.py<br/>admin bot polling]
    Admin --> Operator[Streamlit app.py<br/>HITL / Campaigns / KB]
    Admin --> Dashboard[dashboard_app.py<br/>BI dashboard]

    Polling --> Graph[graph.py<br/>LangGraph StateGraph]
    Webhook --> Graph
    Polling --> Receipt[receipt_verifier.py]
    Polling --> Placement[placement_agent.py]
    Polling --> Scheduler[followup/scheduler.py<br/>disabled in main]
    Graph --> Retriever[retriever.py]
    Graph --> Booking[booking_manager.py]
    Graph --> LLM[ChatGoogleGenerativeAI]
    Receipt --> Gemini[Google GenAI SDK]
    Placement --> Gemini
    AdminBot --> DB[(PostgreSQL / Neon)]
    Operator --> DB
    Dashboard --> DB
    Polling --> CP[(LangGraph checkpoints)]
    Webhook --> Memory[(in-process sessions)]
    Scheduler --> Campaigns[followup/campaign_manager.py<br/>broadcast_sender.py]
    Campaigns --> DB
    Campaigns --> TelegramAPI[Telegram Bot API]
    Graph --> DB
    Analytics[analytics/*] --> DB
    Analytics --> Gemini
    Email[email_reporter.py] --> SMTP
    Operator --> TelegramAPI
```

## 2. Ingestion and conversation flow (as-is)

### 2.1 Polling path (`run_polling.py`)

1. `ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).concurrent_updates(True)` registers `handle_incoming_update` for text/voice/audio/photo.
2. Per message, acquires an in-process `USER_LOCKS[chat_id]` asyncio lock.
3. Creates a **new** `AsyncConnectionPool` and `AsyncPostgresSaver`, compiles `workflow` with that checkpointer.
4. Routes by message type:
   - **Photo:** downloads largest photo, reads `last_booking_id` from checkpoint, calls `verify_payment_receipt`, shows success and sets `deposit_confirmed=True`, `stage="completed"` if extraction returned `"verified"`, otherwise sends returned message.
   - **Voice/audio:** downloads bytes, calls `evaluate_voice_test(bytes, "الإنجليزية")`, persists result with `booking_id="VOICE-TEST"`, replies with `reply_to_user` (including fabricated fallback on error).
   - **Text:** invokes compiled graph with `{telegram_id, messages:[HumanMessage]}`, replies with `final_reply`.
5. On any exception, logs and sends a generic retry message.
6. `main()` validates only three env keys and starts polling. Campaign scheduler job registration is commented out.

### 2.2 Webhook path (`webhook/main.py`)

- FastAPI app with module-level `_seen` TTL dedupe map, `_chat_locks` set (busy-wait), and `sessions: dict[str, AgentState]` in process memory.
- `GET /healthz` returns `{"status":"healthy","service":"webhook_layer"}` unconditionally.
- `POST /telegram/webhook`:
  - optional secret check (`if config.TELEGRAM_WEBHOOK_SECRET and header != secret` → 403);
  - duplicate `update_id` → `{ok: True, status: duplicate_skipped}`;
  - text only; missing text/chat → `{ok: True, status: empty_text_or_chat}`;
  - `/start` or `/new` resets in-memory session and sends welcome via `integrations.telegram_client.send_message`;
  - else acquires in-process lock, appends `HumanMessage` to session, calls `workflow.ainvoke(state)` (no checkpointer), appends `AIMessage`, saves `stage`, sends reply.
- No dependency injection/container; config/graph are module globals monkeypatched in tests.

### 2.3 Conversation graph (`graph.py`)

```mermaid
stateDiagram-v2
    [*] --> gatekeeper_interceptor
    gatekeeper_interceptor --> compose_reply
    compose_reply --> [*]
```

- State type `AgentState` (`core_engine/state_schema.py`) is a `TypedDict` with messages, telegram_id, lead dict, stage string, risk/rag fields, booking/deposit flags, HITL fields, and placement fields.
- `gatekeeper_interceptor` only finds latest `HumanMessage`; returns `latest_user_query`, `is_waiting_for_human=False`, `pending_action_id=None`.
- `compose_reply`:
  - reads messages/lead/stage/flags, finds latest user text, calls `get_relevant_knowledge(last_user_text)`;
  - builds inline six-layer Egyptian-Arabic sales prompt (Karim persona, funnel, escrow number, dynamic SOP, lead JSON, current stage, JSON output schema);
  - uses last 6 messages plus system prompt, calls `await get_llm().ainvoke(...)`;
  - strips Markdown fences and parses JSON; on failure uses raw content as reply and keeps stage;
  - merges truthy `lead_updates`;
  - if `stage == "awaiting_deposit"` and `not booking_confirmed`, calls `await create_booking(thread_id, lead)`, sets confirmed flag, appends booking code + 25% deposit instructions and escrow number;
  - returns messages, lead, stage, final_reply, flags, booking id.
- No HITL path, validation of stage/lead fields, prompt-injection fencing, output schema validation, or graph-level error fallback.

## 3. HITL subsystem (as-is)

- `hitl/gatekeeper.py`:
  - `search_verified_knowledge(question)` queries `knowledge_base` with `LIKE` patterns for direct/contained question match.
  - `process_customer_query` auto-answers if found; otherwise inserts `hitl_actions(action_type='new_question', status='pending', payload={question})` and calls `send_action_request`; returns pending reply. **Not called by polling, webhook, or graph.**
- `hitl/notifier.py`: creates `telegram.Bot` at import; sends HTML alert/action buttons (`approve_/edit_/reject_<id>`) to `TELEGRAM_ADMIN_CHAT_ID`.
- `hitl/controller.py`: admin bot polling with no sender authorization check.
  - `approve_*`: sets action `approved` (resolved_at), for `new_question` writes KB + appends `academy_sop.txt`, sends response to customer thread via `context.bot`.
  - `reject_*`: sets `rejected`.
  - `edit_*`: sets `editing`; next text message from **any** chat is treated as replacement, marks `modified`, writes KB/SOP, sends to customer.
  - Uses synchronous psycopg in async handlers; HTML text interpolation of customer text.
- `hitl/dispatcher.py`: import-time customer `Bot`; `dispatch_approved_response` reads action, sends to thread, returns bool but **does not update action status** (docstring claims `dispatched`). `get_customer_context_history` reads approved/modified actions.
- `hitl/cli_manager.py`: sync terminal UI that lists pending/editing, resolves actions, writes KB and appends `academy_sop.txt`; no dispatch to customer; no auth beyond terminal access.
- Status vocabulary observed: `pending → editing → approved|modified|rejected`; `dispatched` documented only. Multiple independent writers; no DB transition enforcement.

## 4. Follow-up and campaign subsystem (as-is)

- `followup/campaign_manager.py`:
  - `save_campaign(data, scheduled_at=None, require_hitl=True)`: inserts `broadcast_campaigns` with status `pending_approval` **or** `scheduled`/`ready` if `require_hitl=False`; if approval required, inserts `hitl_actions(action_type='broadcast_campaign', thread_id='campaign_broadcast', payload={campaign_id, target_segment, call_to_action})` in same transaction.
  - `get_target_leads(segment)` ignores segment; selects distinct `thread_id, customer_name` from `hitl_actions` excluding `test_%`, `campaign_%`, `admin_broadcast`; no consent/opt-out.
  - `get_campaign_details(id)`.
- `followup/broadcast_sender.py`: creates `telegram.Bot` at import; `send_campaign_broadcast` reads campaign, gets leads, **unconditionally** sets `running`, loops replacing `{name}`, skips nothing except missing/test IDs (counts them sent), calls `bot.send_message` if bot exists, sleeps between messages, sets `completed` with `sent_count` (failed_count not persisted). Does not require approved status; does not check HITL ticket.
- `followup/scheduler.py`: `check_and_run_due_campaigns` fetches `scheduled` due or `ready` campaigns (sync DB in `to_thread`), calls sender sequentially; `start_scheduler_loop` infinite loop. Not invoked by polling main; standalone only.
- `followup/campaign_agent.py`: sync Gemini call at request time using `academy_sop.txt` plus idea/hint; returns parsed JSON or raw text fallback. No validation.
- `followup/__init__.py` re-exports all, which triggers `broadcast_sender` import-time Bot construction.

## 5. Core helpers (as-is)

- `core_engine/booking_manager.py`: 4-digit `MK-####` using `random.choices`; async insert with autocommit; raises `RuntimeError` on failure; no status/price/created_at written.
- `core_engine/receipt_verifier.py`: lazy module-global Gemini client; `verify_payment_receipt` calls Gemini via `asyncio.to_thread` with image/jpeg and JSON prompt; rejects missing validity/transaction id; requires DB URL; checks duplicate by SELECT; inserts `status='verified'`; returns `{status:'verified', data}`. No provider verification, amount/receiver checks, fraud-signal persistence, or transaction contention protection.
- `core_engine/placement_agent.py`: import-time Gemini client; `evaluate_voice_test` blocking sync SDK call with hard-coded `audio/ogg` and target language; returns model JSON or fabricated fallback; `save_evaluation_result` sync? uses async psycopg insert, prints, swallows errors; `booking_id` default `N/A`.
- `core_engine/retriever.py`: `SOP_FILE` points `knowledge_base/sop.md`; regex splits on heading; Arabic keyword boosts + word overlap; fallback whole content; reads file every call.
- `core_engine/engine.py`, `core_engine/curator_agent.py`, `core_engine/follow_up_agent.py`, `llm.py`: parallel/legacy AI components; import-time clients in some; duplicate/inconsistent prompt rules; not referenced by active graph/ingress (engine/curator/follow_up_agent) or only factory unused (`llm.py`).
- `integrations/telegram_client.py`: `send_message` uses module `config.TELEGRAM_BOT_TOKEN`; mock print when token absent; new `httpx.AsyncClient` per call; returns bool; prints error.

## 6. Analytics and operator UI (as-is)

- `analytics/metrics_engine.py`: async autocommit connection; 8 sequential queries computing daily/weekly/monthly revenue/growth/bookings/deposits/conversion/languages/CEFR/objections/voice weaknesses. Filters receipts `status='verified'`. Reads `pending_objections.objection_text/frequency` conflicting with writer schema.
- `analytics/analytics_agent.py`: import-time Gemini client and module model env; three sync attempts with `asyncio.sleep` on error; fallback returns plausible-sounding fabricated analytics (not labelled as fallback).
- `analytics/email_reporter.py`: builds HTML with escaped insight fields but chart image URLs generated for `quickchart.io`; sends via SMTP if configured, else writes `executive_report_preview.html` in CWD. `smtplib` synchronous in async function.
- `app.py`: Streamlit script running at import; cached pandas `pending_actions`; direct SQL resolve function; dispatches resolved response then writes KB+local file; campaign draft generation/save/launch; knowledge search/add. No login.
- `dashboard_app.py`: Streamlit script; top-level DB read of five `SELECT *` tables (one optionally wrapped); pandas/plotly charts; inline HTML with `html.escape` for dynamic text; AI insights button uses nested `run_async_task`/`nest_asyncio`; no login; comments/strings claim "production-ready".

## 7. Configuration and dependencies (as-is)

- `config.py` autoloads repo `.env` on import; exposes strings `GOOGLE_API_KEY`, `LLM_MODEL`, `LLM_TEMPERATURE`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `POSTGRES_DB_URL`, `TELEGRAM_ADMIN_BOT_TOKEN`, `TELEGRAM_ADMIN_CHAT_ID`, `ESCROW_PAYMENT_NUMBER` (placeholder default), and helper `llm_configured`, `missing_environment`, `validate_environment`.
- Runtime dependencies pinned in `requirements.txt`: FastAPI, Google GenAI, LangChain Core/Google, LangGraph + Postgres checkpointer, pandas, plotly, psycopg[binary], psycopg-pool, python-dotenv, python-telegram-bot[job-queue], Streamlit, uvicorn, httpx, typing_extensions, nest_asyncio. Installed but undeclared in requirements: pydantic, pydantic-settings, tenacity, bcrypt (available in local venv); analytics_agent/email_reporter depend on nest_asyncio transitively. Dev requirements only pytest.
- No `pyproject.toml`/ruff/mypy config; no pre-commit; manual root scripts excluded by pytest.ini.

## 8. Data stores and schema (as-is)

- **PostgreSQL/Neon** tables inferred from SQL: `bookings`, `receipt_transactions`, `placement_evaluations`, `hitl_actions`, `knowledge_base`, `broadcast_campaigns`, `follow_up_queue`, `pending_objections`, plus LangGraph checkpoint tables. No migration files or DDL in repo. See `technical-assessment.md` §4 and existing `docs/architecture/05-database-architecture.md` for detailed inferred columns.
- **Filesystem:** `knowledge_base/sop.md` read by retriever; `academy_sop.txt` appended by HITL/CLI and read by campaign agent; no `academy_sop.txt` in Docker context; local non-publishable SOPs.
- **Process memory:** webhook `sessions`, `_seen`, `_chat_locks`; polling `USER_LOCKS`; analytics caches in Streamlit.

## 9. Deployment (as-is)

- `Dockerfile`: single-stage `python:3.11-slim`, root, copies all, pip install requirements, no CMD/HEALTHCHECK.
- `docker-compose.yml`: `web` runs Streamlit on 8501; `worker` runs polling; both `env_file: .env`; no DB service, migrations, API, volumes, healthchecks, or resource limits.
- `Procfile`: Streamlit + polling.
- CI: `.github/workflows/ci.yml` exists; will be reviewed/extended during modernisation.
- No cloud infrastructure code; docs discuss deployment goals but not a verified procedure.

## 10. Key structural causes

1. **No composition root/lifecycle:** pools, clients, graphs, pools recreated or imported at module load; env read everywhere.
2. **No domain layer/state machines:** stage/status vocabularies drift; invalid transitions and false payment state are possible.
3. **No service/repository boundary:** SQL and business rules live in routes, UIs, bots, and scripts, so controls can be bypassed.
4. **No security boundary:** identity/authorization only implicitly via bot token possession or network exposure; UIs/APIs open by default.
5. **No migration ownership:** schema is implicit; constraints/indexes/retention absent.
6. **No AI gateway/evaluation:** providers/prompts/models are duplicated, blocking, unvalidated, and unmeasured.
7. **Docs/deployment drift:** stale claims and duplicated manual scripts obscure actual runtime behaviour.

These causes drive the priorities in `improvement-priorities.md` and the target design in Phase 1.
