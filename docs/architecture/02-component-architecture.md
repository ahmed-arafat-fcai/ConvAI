# 02 — Component Architecture

> Companion to `01-system-overview.md`. Every component listed here exists in the repository. "Wired" means reachable from a runtime entry point; "Unwired" means defined but never called.

---

## 1. Component inventory

### 1.1 Entry points / executables

| Process | File | Launch command | Concurrency model | Wired resources |
| --- | --- | --- | --- | --- |
| Polling worker | `run_polling.py` | `python run_polling.py` | `asyncio` + `python-telegram-bot` with `concurrent_updates(True)`, per-chat `asyncio.Lock`, per-update DB pool | Telegram (polling), PostgreSQL, Gemini |
| Webhook API | `webhook/main.py` | `uvicorn webhook.main:app` | ASGI event loop, module-level mutable caches | Telegram (HTTP), Gemini, no DB |
| Operator console | `app.py` | `streamlit run app.py` | Streamlit script rerun per interaction; `ThreadPoolExecutor` for async services | PostgreSQL, Telegram (broadcast/dispatch), Gemini |
| BI dashboard | `dashboard_app.py` | `streamlit run dashboard_app.py` | Streamlit + pandas in-process; manual event-loop handling | PostgreSQL, Gemini |
| Admin bot listener | `hitl/controller.py` | `python -m hitl.controller` | `python-telegram-bot` polling, `TypeHandler(Update)` catch-all | Telegram (admin bot + customer sends), PostgreSQL |
| Campaign scheduler | `followup/scheduler.py` | `python -m followup.scheduler` | `asyncio` loop, 30 s interval | PostgreSQL, Telegram |
| Executive email job | `analytics/email_reporter.py` | invoked by `test_email_dispatch.py` or manually | `asyncio` | PostgreSQL, Gemini, SMTP, QuickChart |
| Diagnostic | `read_lead.py` | `python read_lead.py` | asyncio | PostgreSQL (checkpoint read) |
| Terminal HITL | `hitl/cli_manager.py` | `python -m hitl.cli_manager` | blocking `input()` | PostgreSQL, local file |

### 1.2 Core packages

| Package / file | Responsibility | Primary collaborators |
| --- | --- | --- |
| `graph.py` | LangGraph topology, prompt construction, Gemini call, JSON parsing, booking trigger | `core_engine.state_schema`, `core_engine.retriever`, `core_engine.booking_manager`, `langchain-google-genai` |
| `core_engine/state_schema.py` | `AgentState` TypedDict and `LeadProfile` | LangGraph, `graph.py`, `webhook/main.py` |
| `core_engine/retriever.py` | Read `knowledge_base/sop.md`, split on `##`, keyword-score sections | filesystem |
| `core_engine/booking_manager.py` | Generate `MK-####` code, insert `bookings` | `psycopg` async |
| `core_engine/placement_agent.py` | Gemini voice assessment + insert `placement_evaluations` | `google-genai`, `psycopg` async |
| `core_engine/receipt_verifier.py` | Gemini vision extraction, duplicate lookup, insert `receipt_transactions` | `google-genai` (thread offload), `psycopg` async |
| `core_engine/engine.py` | Legacy sales agent with independent policy prompt | `langchain-google-genai` (unwired) |
| `core_engine/curator_agent.py` | Generate SOP rule, append to `sop.md`, insert `pending_objections` | Gemini, filesystem, `psycopg` (unwired) |
| `core_engine/objections_manager.py` | Insert unresolved query into `pending_objections` | `psycopg` (unwired) |
| `core_engine/follow_up_agent.py` | Generate personalised follow-up copy | `google-genai` (only used by `test_followup.py`) |
| `core_engine/follow_up_manager.py` | Compatibility facade over campaign scheduler | `followup.scheduler` (unwired) |
| `hitl/gatekeeper.py` | Approved-answer lookup; create `hitl_actions`; notify admin | `hitl.notifier`, PostgreSQL (unwired by ingress) |
| `hitl/notifier.py` | Send admin alert / interactive approval card | admin Telegram bot |
| `hitl/controller.py` | Admin callback handling, editing state machine, KB + SOP writes, customer reply | PostgreSQL, admin bot, customer bot, filesystem |
| `hitl/dispatcher.py` | Send approved reply to customer; read prior context | customer bot, PostgreSQL |
| `hitl/cli_manager.py` | Terminal review of pending actions | PostgreSQL, filesystem |
| `hitl/__init__.py` | Public re-exports | all of the above |
| `followup/campaign_agent.py` | Gemini campaign proposal from `academy_sop.txt` | `google-genai`, filesystem |
| `followup/campaign_manager.py` | Persist campaign + approval ticket; recipient query | PostgreSQL |
| `followup/broadcast_sender.py` | Personalise and send campaign; update counters | Telegram customer bot, PostgreSQL |
| `followup/scheduler.py` | Find `scheduled` due / `ready` campaigns and run them | PostgreSQL, `broadcast_sender` |
| `followup/__init__.py` | Public re-exports | all of the above |
| `analytics/metrics_engine.py` | Multi-horizon SQL metrics | PostgreSQL |
| `analytics/analytics_agent.py` | Gemini strategic analysis (3 attempts) | `google-genai` |
| `analytics/email_reporter.py` | QuickChart URLs, HTML template, SMTP send/preview | `metrics_engine`, `analytics_agent`, SMTP |
| `integrations/telegram_client.py` | `httpx` sendMessage adapter | Telegram Bot API |
| `config.py` | `.env` loading, required-key validation | `python-dotenv` |
| `llm.py` | Configurable LangChain LLM factory | `langchain-google-genai` (unwired) |

---

## 2. Dependency graph

```mermaid
flowchart TD
    RUN["run_polling.py"]
    WH["webhook/main.py"]
    APP["app.py"]
    DASH["dashboard_app.py"]
    CTRL["hitl/controller.py"]
    SCHED["followup/scheduler.py"]
    MAIL["analytics/email_reporter.py"]
    CLI["hitl/cli_manager.py"]

    GRAPH["graph.py"]
    STATE["core_engine/state_schema.py"]
    RET["core_engine/retriever.py"]
    BOOK["core_engine/booking_manager.py"]
    PLACE["core_engine/placement_agent.py"]
    REC["core_engine/receipt_verifier.py"]
    ENG["core_engine/engine.py"]
    CUR["core_engine/curator_agent.py"]
    OBJ["core_engine/objections_manager.py"]
    FUA["core_engine/follow_up_agent.py"]
    FUM["core_engine/follow_up_manager.py"]

    GATE["hitl/gatekeeper.py"]
    NOTE["hitl/notifier.py"]
    DISP["hitl/dispatcher.py"]
    HCTRL["hitl/controller.py"]
    CLIM["hitl/cli_manager.py"]

    CAG["followup/campaign_agent.py"]
    CMG["followup/campaign_manager.py"]
    BS["followup/broadcast_sender.py"]
    FSCH["followup/scheduler.py"]

    MET["analytics/metrics_engine.py"]
    AAG["analytics/analytics_agent.py"]
    REP["analytics/email_reporter.py"]

    TGC["integrations/telegram_client.py"]
    CFG["config.py"]
    LLMF["llm.py"]
    SOP[("knowledge_base/sop.md")]
    ASOP[("academy_sop.txt")]

    RUN --> GRAPH
    RUN --> PLACE
    RUN --> REC
    RUN --> CFG
    RUN -.->|"imported, job disabled"| FSCH
    RUN --> STATE

    WH --> GRAPH
    WH --> TGC
    WH --> CFG
    WH --> STATE

    GRAPH --> STATE
    GRAPH --> RET
    GRAPH --> BOOK
    RET --> SOP

    APP --> BS
    APP --> CAG
    APP --> CMG
    APP --> CLIM
    APP --> DISP

    DASH --> MET
    DASH --> AAG

    CTRL --> NOTE
    CTRL --> ASOP
    GATE --> NOTE
    GATE -.->|"imported only by package init"| DISP

    SCHED --> CMG
    SCHED --> BS
    BS --> CMG
    BS --> TGC

    CAG --> ASOP
    CMG -.->|"creates approval rows"| GATE

    MAIL --> MET
    MAIL --> AAG

    DISP --> TGC
    NOTE --> TGC
    BS --> TGC

    FUM --> FSCH
    FUA -.->|"used only by test script"| MAIL

    ENG -.->|"unwired"| STATE
    CUR -.->|"unwired"| SOP
    OBJ -.->|"unwired"| STATE
    LLMF -.->|"unwired"| CFG
```

**Explanation.** Solid arrows are import/use relationships found in source. Dashed arrows are imports or behaviours that exist but are not exercised by a production entry point. Note the two policy files (`knowledge_base/sop.md` for the conversation graph, `academy_sop.txt` for campaigns and human approvals) — they are not synchronised.

---

## 3. Module contracts

### 3.1 `graph.py` — conversation orchestration

| Item | Detail |
| --- | --- |
| Graph nodes | `gatekeeper_interceptor`, `compose_reply` |
| Edges | entry → gatekeeper → compose_reply → `END` |
| Unused function | `route_after_gatekeeper()` always returns `"compose_reply"`; not registered as a conditional edge |
| Input state | `messages`, `lead`, `stage`, `booking_confirmed`, `deposit_confirmed`, `telegram_id`, `last_booking_id` (all optional except messages) |
| Output state delta | `messages` (+1 `AIMessage`), `lead`, `stage`, `final_reply`, `booking_confirmed`, `deposit_confirmed`, `last_booking_id` |
| LLM | `ChatGoogleGenerativeAI(model=LLM_MODEL or gemini-3.6-flash, temperature=0.25)` — module-level singleton |
| Prompt layers | identity/persona, KPIs, funnel stages, scenario protocols, SOP context + lead JSON + stage + escrow number, strict JSON output schema |
| Context window | last 6 messages only |
| Retrieval | `get_relevant_knowledge(last_user_text)` — max 3 sections, full document fallback |
| Side effect | `create_booking(thread_id, lead)` when `stage == "awaiting_deposit"` and `booking_confirmed` is false |
| Failure mode | JSON parse failure → reply becomes raw text, stage unchanged, no booking |

**Contract note:** the prompt enumerates stages `qualifying | assessing | negotiating | awaiting_deposit | booked`, while `state_schema.Stage` enumerates `new | qualifying | answering | objection | booking | booked | escalated`. Neither is enforced at runtime; `run_polling` also writes `completed`.

### 3.2 `core_engine/*`

| Module | Function signature | Reads | Writes | Used by |
| --- | --- | --- | --- | --- |
| `retriever.py` | `get_relevant_knowledge(query, max_sections=3) -> str` | `knowledge_base/sop.md` | — | `graph.py` |
| `booking_manager.py` | `create_booking(thread_id: str, lead: dict) -> str` | — | `bookings` | `graph.py` |
| `placement_agent.py` | `evaluate_voice_test(audio_bytes, target_language="الإنجليزية") -> dict` | — | — | `run_polling.py` |
| | `save_evaluation_result(thread_id, target_language, result, booking_id="N/A") -> None` | — | `placement_evaluations` | `run_polling.py` |
| `receipt_verifier.py` | `verify_payment_receipt(image_bytes, thread_id, booking_id="N/A") -> dict` | `receipt_transactions` | `receipt_transactions` | `run_polling.py` |
| `engine.py` | `sales_agent_node(state) -> dict` | — | — | none |
| `curator_agent.py` | `learn_and_update_sop(thread_id, query_text, resolved_answer) -> str` | `sop.md` | `sop.md`, `pending_objections` | none |
| `objections_manager.py` | `save_pending_objection(thread_id, query_text, proposed_reply)` | — | `pending_objections` | none |
| `follow_up_agent.py` | `generate_tailored_follow_up(profile, campaign_type, extra_context) -> str` | — | — | `test_followup.py` |
| `follow_up_manager.py` | `scan_and_schedule_follow_ups(bot, send_now)` | — | — | none |

**Adapter detail — receipt verifier:** the Gemini SDK call is wrapped in `asyncio.to_thread`, so it does not block the event loop (unlike `placement_agent`). The DB sequence is `SELECT` then `INSERT` on an autocommit connection; there is no transaction spanning check + insert and no confirmed unique constraint (see `05`).

### 3.3 `hitl/*`

| Module | Public functions | Side effects | Called by |
| --- | --- | --- | --- |
| `gatekeeper.py` | `search_verified_knowledge(question)`; `process_customer_query(thread_id, customer_name, user_message, ai_suggested_answer=None)`; `notify_sales_conversion(name, course, phone)` | SELECT `knowledge_base`; INSERT `hitl_actions`; admin Telegram message | only `hitl/__init__.py` re-export |
| `notifier.py` | `send_simple_alert(text)`; `send_action_request(action_id, action_type, title, details, proposed_response)` | Admin Telegram message with `approve_/edit_/reject_` callback data | `gatekeeper`, `controller`, tests, `__init__` |
| `dispatcher.py` | `dispatch_approved_response(action_id, final_response) -> bool`; `get_customer_context_history(thread_id, limit=5)` | SELECT + customer Telegram send | `app.py`, `__init__` |
| `controller.py` | Telegram handlers; `save_to_knowledge_base`; `append_to_sop_file`; `update_action_resolved`; `set_action_editing_state`; `get_active_editing_action`; `send_response_to_customer` | UPDATE `hitl_actions`; INSERT `knowledge_base`; append `academy_sop.txt`; send customer/admin messages | `python -m hitl.controller` |
| `cli_manager.py` | `list_pending_actions`; `resolve_action`; `save_to_knowledge_base`; `append_to_sop_file`; `main_cli` | Same as controller, terminal-driven | `app.py` (KB helpers), `python -m hitl.cli_manager` |

**Interface inconsistency:** `controller.py` and `cli_manager.py` duplicate `save_to_knowledge_base` and `append_to_sop_file` instead of sharing one module. `controller.py` sends customer replies with the **admin bot token**, `dispatcher.py` with the **customer bot token**. `app.py` marks an action `approved` before dispatch; if dispatch fails, the action is already terminal.

### 3.4 `followup/*`

| Module | Functions | Reads | Writes | Called by |
| --- | --- | --- | --- | --- |
| `campaign_agent.py` | `load_sop_guidelines()`; `generate_campaign_proposal(idea, audience_hint)` | `academy_sop.txt` | — | `app.py`, test |
| `campaign_manager.py` | `save_campaign(data, scheduled_at=None, require_hitl=True)`; `get_target_leads(segment)`; `get_campaign_details(id)`; `get_db_connection()` | `hitl_actions`, `broadcast_campaigns` | `broadcast_campaigns`, `hitl_actions` | `app.py`, `broadcast_sender`, `scheduler` |
| `broadcast_sender.py` | `send_campaign_broadcast(id, delay=0.1)` | `broadcast_campaigns`, `hitl_actions` | `broadcast_campaigns` | `app.py`, `scheduler` |
| `scheduler.py` | `check_and_run_due_campaigns()`; `start_scheduler_loop(interval=60)` | `broadcast_campaigns` | via sender | `__main__`, `run_polling` (disabled), `follow_up_manager` |

**Audience contract:** `get_target_leads(target_segment)` accepts a segment but the SQL ignores it and selects distinct `thread_id`s from `hitl_actions` (excluding `test_*`, `campaign_*`, `admin_broadcast`). This makes `hitl_actions` the de-facto contact directory.

### 3.5 `analytics/*`

| Module | Functions | Reads | Writes | Called by |
| --- | --- | --- | --- | --- |
| `metrics_engine.py` | `fetch_executive_metrics() -> dict` | `receipt_transactions`, `bookings`, `placement_evaluations`, `pending_objections` | — | `email_reporter`, `dashboard_app` |
| `analytics_agent.py` | `generate_executive_insights(data) -> dict` | — | — | `email_reporter`, `dashboard_app` |
| `email_reporter.py` | `generate_chart_url(config)`; `build_html_template(metrics, insights)`; `send_daily_executive_email()` | — | SMTP or `executive_report_preview.html` | test script / manual |

### 3.6 `integrations/telegram_client.py`

Single adapter used only by the webhook: `send_message(chat_id, text) -> bool`. Uses `httpx.AsyncClient(timeout=15)` against `https://api.telegram.org/bot<token>/sendMessage`. Missing token → prints a mock line and returns `False`. It does **not** raise on non-200; it returns `False`.

---

## 4. Interfaces and adapters

| Boundary | Adapter | Contract style | Notes |
| --- | --- | --- | --- |
| Telegram ingress | `python-telegram-bot` handlers | Event callback `(Update, Context)` | Long polling; no webhook registration code |
| Telegram ingress (HTTP) | FastAPI + Pydantic `TelegramUpdate` | `update_id`, `message` dict only | Partial Telegram schema; text only |
| Telegram egress | PTB `Bot.send_message` | native coroutine | Used by polling, admin bot, broadcast, dispatcher |
| Telegram egress (HTTP) | `integrations.telegram_client.send_message` | `(chat_id, text) -> bool` | Only webhook |
| LLM (graph) | LangChain `ChatGoogleGenerativeAI.ainvoke` | message list → `AIMessage` | JSON-in-text contract |
| LLM (media/copy) | `google-genai` `generate_content` | prompt/parts → `response.text` JSON | Manual `json.loads`, per-module fallbacks |
| Database | `psycopg` | raw SQL strings, autocommit or explicit commit | No repository/ORM layer |
| Checkpointing | `AsyncPostgresSaver` | LangGraph `checkpointer` protocol | Requires pool; tables created by library |
| Human approval | Telegram inline keyboards | `callback_data = "{approve|edit|reject}_{action_id}"` | Parsed with `split("_", 1)` |
| Human review (web) | Streamlit widgets + pandas | direct SQL | `@st.cache_data(ttl=15)` |
| Notifications | Admin bot | HTML `parse_mode` | Requires `TELEGRAM_ADMIN_BOT_TOKEN`, `TELEGRAM_ADMIN_CHAT_ID` |

### 4.1 State contracts

`AgentState` (TypedDict) fields actually read/written:

- Read by graph: `messages`, `lead`, `stage`, `booking_confirmed`, `deposit_confirmed`, `telegram_id`, `last_booking_id`.
- Written by graph: `messages`, `lead`, `stage`, `final_reply`, `booking_confirmed`, `deposit_confirmed`, `last_booking_id`.
- Declared but never populated by the graph: `risk_flags`, `rag_context`, `receipt_data`, `is_waiting_for_human`, `pending_action_id`, `latest_user_query`, `suggested_ai_response`, `verified_knowledge_answer`, `mode`, `test_history`, `test_question_count`.
- The webhook initialises a subset (including `rag_context`, `risk_flags`) and then only copies back `messages`, `stage`, `final_reply` — it discards `lead`, booking flags, and booking ID returned by the graph.

### 4.2 Configuration contract

`config.py` loads `.env` from the project directory and exposes:

| Variable | Required by `validate_environment()` | Consumers |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | ✅ | polling, dispatcher, broadcast, telegram_client |
| `GOOGLE_API_KEY` | ✅ | graph, all Gemini modules, analytics |
| `POSTGRES_DB_URL` | ✅ (unless `require_database=False`) | every DB module |
| `TELEGRAM_ADMIN_BOT_TOKEN` | ✖ | notifier, controller |
| `TELEGRAM_ADMIN_CHAT_ID` | ✖ | notifier |
| `TELEGRAM_WEBHOOK_SECRET` | ✖ | webhook |
| `ESCROW_PAYMENT_NUMBER` | ✖ (defaults to `PAYMENT_NUMBER_NOT_CONFIGURED`) | graph prompt and deposit reply |
| `LEAD_THREAD_ID` | ✖ | `read_lead.py` diagnostic utility (required by that script) |
| `LLM_MODEL` | ✖ | graph, legacy engine |
| `LLM_TEMPERATURE` | ✖ | `llm.py` only (graph hard-codes 0.25) |
| `GEMINI_ANALYTICS_MODEL` | ✖ | analytics agent |
| `SMTP_SERVER/PORT/USER/PASSWORD`, `EXECUTIVE_EMAIL_RECIPIENT` | ✖ | email reporter |

Modules other than `config.py` also call `load_dotenv()` and capture values at import time, so environment changes after import are ignored.

---

## 5. Communication mechanisms

| Mechanism | Where | Semantics |
| --- | --- | --- |
| In-process function calls | All library code | Synchronous Python calls; async functions awaited |
| LangGraph state channel | `graph.py` ↔ checkpoint store | Durable snapshot per `thread_id` (Telegram chat ID) |
| PostgreSQL polling | `followup/scheduler.py` | Every 30 s (standalone `__main__`) or 60 s (loop helper); no `LISTEN/NOTIFY` |
| DB-mediated handoff | `campaign_manager` → `hitl_actions` → operator UI | Approval ticket pattern; no event emission |
| In-memory dedupe/locks | `webhook/main.py` | Process-local, lost on restart |
| `asyncio.Lock` per chat | `run_polling.py` | Process-local; not shared across replicas |
| Telegram callback data | `notifier` → `controller` | `action_id` encoded in button payload |
| Streamlit cache | `app.py` (15 s), `dashboard_app.py` (30 s) | UI-level read cache; `.clear()` used only in HITL tab |
| Thread offload | `asyncio.to_thread` | Used in `receipt_verifier`, `gatekeeper`; **not** in `placement_agent` |

---

## 6. Wiring matrix

| Component | Polling | Webhook | Streamlit app | Dashboard | Admin bot | Scheduler | Email | CLI |
| --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| `graph.py` | ✅ | ✅ (no checkpointer) | — | — | — | — | — | — |
| `retriever` | ✅ via graph | ✅ via graph | — | — | — | — | — | — |
| `booking_manager` | ✅ via graph | ✅ via graph | — | — | — | — | — | — |
| `placement_agent` | ✅ | — | — | — | — | — | — | — |
| `receipt_verifier` | ✅ | — | — | — | — | — | — | — |
| `hitl.gatekeeper` | — | — | — | — | — | — | — | — |
| `hitl.notifier` | — | — | — | — | ✅ | — | — | — |
| `hitl.dispatcher` | — | — | ✅ | — | — | — | — | — |
| `hitl.controller` | — | — | — | — | ✅ | — | — | — |
| `hitl.cli_manager` | — | — | ✅ (helpers) | — | — | — | — | ✅ |
| `campaign_agent` | — | — | ✅ | — | — | — | — | — |
| `campaign_manager` | — | — | ✅ | — | — | ✅ | — | — |
| `broadcast_sender` | — | — | ✅ | — | — | ✅ | — | — |
| `scheduler` | 🟡 imported, job disabled | — | — | — | — | ✅ | — | — |
| `metrics_engine` | — | — | — | ✅ | — | — | ✅ | — |
| `analytics_agent` | — | — | — | ✅ | — | — | ✅ | — |
| `email_reporter` | — | — | — | — | — | — | ✅ | — |
| `core_engine.engine` | — | — | — | — | — | — | — | — |
| `curator_agent` | — | — | — | — | — | — | — | — |
| `objections_manager` | — | — | — | — | — | — | — | — |
| `follow_up_agent` | — | — | — | — | — | — | — | — |
| `llm.py` | — | — | — | — | — | — | — | — |

---

## 7. Component-level observations

1. **Two conversation implementations coexist.** `graph.py` (Karim persona, deposit funnel, 25% down-payment) and `core_engine/engine.py` (Maya persona, placement-test funnel, EGP price list). Only `graph.py` is wired; the legacy prompt remains as a divergent policy source.
2. **Three SOP artefacts coexist.** `knowledge_base/sop.md` (graph retrieval), `academy_sop.txt` (campaign/HITL append target), and the prompt text embedded in `graph.py` (deposit/payment facts). They state different deposit percentages and payment methods.
3. **The graph's "gatekeeper" is a stub.** It copies the latest `HumanMessage` into state and explicitly resets `is_waiting_for_human` and `pending_action_id` to falsy values. No HITL call is made.
4. **UI code is also business logic.** `app.py` updates `hitl_actions` directly and decides success/failure ordering; `dashboard_app.py` performs the entire metric computation in pandas.
5. **Admin and customer Telegram identities are split**, but the controller replies to customers with the admin bot, while the dispatcher uses the customer bot. Delivery behaviour may differ (e.g., if the customer has only ever spoken to the customer bot).
6. **No component owns schema creation or migration.** Every SQL string is an implicit contract; there is no shared schema module.
