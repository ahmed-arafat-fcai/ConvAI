# 01 — System Architecture Overview

> **Project:** ConvAI — Telegram-first language-academy lead engagement and operations platform
> **Document type:** As-built architecture (reverse-engineered from source)
> **Scope:** Everything reachable from `.py` files, `requirements.txt`, `Dockerfile`, `docker-compose.yml`, `Procfile`, `knowledge_base/sop.md`, and `academy_sop.txt`
> **Source of truth:** Code in this repository. No external service, database, or deployment was executed or inspected during this analysis.

---

## 1. Purpose and reading guide

This document describes the **actual** architecture implemented in the repository, not an intended design. It separates three states that the codebase mixes:

| Legend | Meaning |
| --- | --- |
| **✅ Wired** | Code is reachable from a documented runtime entry point and executes on the normal path. |
| **🟡 Unwired** | Code is complete and callable but no runtime entry point calls it. |
| **🔴 Missing** | Behaviour is implied by names, prompts, or README claims but no implementation exists. |

Files: `01` system context/layers/data flow · `02` modules/dependencies/interfaces · `03` business workflows · `04` sequence diagrams · `05` database architecture · `06` technical analysis (diagram explanations, glossary, assumptions, risks).

### Reference diagrams

The original architecture images are preserved under [`assets/`](assets/):

- [System architecture overview](assets/convai-system-architecture-overview.png)
- [Architecture flowchart](assets/convai-architecture-flowchart.png)

> **Note on `academy_sop.txt`:** the file at the project root is a *runtime data
> store* that human-approved answers are appended to. It is gitignored and
> excluded from Docker images. A structural template is provided at
> [`knowledge_base/academy_sop.example.txt`](../../knowledge_base/academy_sop.example.txt).

---

## 2. System context

ConvAI is a **single-repository Python monolith** composed of several independently launched processes that share one PostgreSQL database and two external SaaS providers (Telegram, Google Gemini). There is no internal service mesh, message broker, or shared application server.

```mermaid
flowchart LR
    subgraph Actors["Human actors"]
        C["Prospective student<br/>(Telegram user)"]
        A["Academy operator /<br/>sales admin"]
        E["Executive /<br/>management"]
    end

    subgraph ConvAI["ConvAI codebase (this repository)"]
        P1["Polling worker<br/>run_polling.py"]
        P2["Webhook API<br/>webhook/main.py"]
        P3["HITL control center<br/>app.py (Streamlit)"]
        P4["BI dashboard<br/>dashboard_app.py (Streamlit)"]
        P5["Admin bot listener<br/>hitl/controller.py"]
        P6["Campaign scheduler<br/>followup/scheduler.py"]
        P7["Email reporter<br/>analytics/email_reporter.py"]
        LIB["Shared library code<br/>graph.py · core_engine/ · hitl/<br/>followup/ · analytics/ · integrations/"]
    end

    subgraph Ext["External services"]
        TG["Telegram Bot API"]
        GM["Google Gemini API<br/>(google-genai + LangChain)"]
        PG[("PostgreSQL<br/>Neon-compatible")]
        SMTP["SMTP server"]
        QC["QuickChart<br/>(chart image URLs)"]
    end

    C <-->|"messages, voice notes,<br/>receipt photos"| TG
    TG <-->|"long polling / webhook"| P1
    TG -->|"HTTPS webhook"| P2
    TG <-->|"admin commands,<br/>inline buttons"| P5
    TG -->|"broadcast / replies"| LIB

    A --> P3
    A --> P5
    E --> P4
    E --> P7

    P1 --> LIB
    P2 --> LIB
    P3 --> LIB
    P4 --> LIB
    P5 --> LIB
    P6 --> LIB
    P7 --> LIB

    LIB --> GM
    LIB --> PG
    P1 --> PG
    P4 --> PG
    P3 --> PG
    P5 --> PG
    P6 --> PG
    P7 --> PG
    P7 --> SMTP
    P7 --> QC
```

**Explanation.** The Telegram bot is the only customer-facing surface. Five operator/back-office processes read and write the same database. All Gemini calls originate in shared library code, either through `langchain-google-genai` (conversation graph) or the `google-genai` SDK (vision, voice, campaigns, analytics). PostgreSQL is the single system of record and also stores LangGraph checkpoints.

**Important:** only `web` (`app.py`) and `worker` (`run_polling.py`) are declared in `docker-compose.yml` and `Procfile`. The webhook, admin listener, scheduler, and email reporter are **not** in the deployment manifest.

---

## 3. Logical layers

```mermaid
flowchart TB
    subgraph L1["L1 — Channel & ingress"]
        TGIN["Telegram updates<br/>text · voice · audio · photo"]
        HTTPIN["HTTP webhook<br/>POST /telegram/webhook"]
        HUMANIN["Operator input<br/>Streamlit · terminal · admin bot"]
    end

    subgraph L2["L2 — Orchestration & application services"]
        GRAPH["LangGraph conversation graph<br/>gatekeeper_interceptor → compose_reply"]
        CONV["Sales conversation service<br/>(prompt + structured JSON)"]
        VOICE["Voice assessment service<br/>placement_agent.py"]
        RECEIPT["Receipt extraction service<br/>receipt_verifier.py"]
        HITL["HITL service<br/>gatekeeper · dispatcher · notifier"]
        CAMP["Campaign service<br/>proposal · persistence · broadcast · scheduler"]
        ANALYTICS["Analytics service<br/>metrics · AI insights · email"]
    end

    subgraph L3["L3 — Domain & state"]
        STATE["AgentState (LangGraph)<br/>lead · stage · flags · booking id"]
        CHECKPOINT[("LangGraph checkpoint tables")]
        BOOK["Booking manager"]
        KB["Knowledge retrieval<br/>keyword SOP sections"]
    end

    subgraph L4["L4 — Integration adapters"]
        PTB["python-telegram-bot<br/>(polling)"]
        TGHTTP["httpx Telegram client<br/>integrations/telegram_client.py"]
        LC["LangChain Google GenAI"]
        GSDK["google-genai SDK"]
        PSY["psycopg 3 / psycopg_pool"]
        SMTPA["smtplib"]
    end

    subgraph L5["L5 — Data & external providers"]
        DB[("PostgreSQL")]
        GEM["Gemini models"]
        TELE["Telegram Bot API"]
        MAIL["SMTP"]
    end

    TGIN --> PTB
    HTTPIN --> TGHTTP
    HUMANIN --> GRAPH
    PTB --> GRAPH
    GRAPH --> CONV
    CONV --> KB
    CONV --> BOOK
    GRAPH --> STATE
    STATE --> CHECKPOINT
    PTB --> VOICE
    PTB --> RECEIPT
    VOICE --> GSDK
    RECEIPT --> GSDK
    CONV --> LC
    CAMP --> GSDK
    ANALYTICS --> GSDK
    HITL --> PTB
    CAMP --> PTB
    DISPATCH["Approved reply dispatch"] --> PTB

    BOOK --> PSY
    VOICE --> PSY
    RECEIPT --> PSY
    HITL --> PSY
    CAMP --> PSY
    ANALYTICS --> PSY
    CHECKPOINT --> PSY
    PSY --> DB
    LC --> GEM
    GSDK --> GEM
    PTB --> TELE
    TGHTTP --> TELE
    SMTPA --> MAIL
```

**Explanation.** The layering exists only by convention; there is no dependency-injection container or interface abstraction. `graph.py` imports `core_engine` helpers directly; `core_engine` imports `followup` in one facade; `app.py` imports both `hitl` and `followup`. The Streamlit UIs bypass service layers and issue SQL directly (`app.py`, `dashboard_app.py`).

---

## 4. Runtime topology

```mermaid
flowchart TB
    subgraph Docker["docker-compose.yml (implemented)"]
        WEB["web container<br/>streamlit run app.py<br/>port 8501"]
        WORKER["worker container<br/>python run_polling.py<br/>restart: unless-stopped"]
    end

    subgraph Manual["Manually launched (documented, not in compose/Procfile)"]
        WH["uvicorn webhook.main:app"]
        ADM["python -m hitl.controller"]
        SCH["python -m followup.scheduler"]
        DASH["streamlit run dashboard_app.py"]
        MAILJOB["analytics.email_reporter<br/>(test/manual only)"]
        CLI["python -m hitl.cli_manager"]
    end

    DB[("External PostgreSQL")]
    TG["Telegram"]
    GM["Gemini"]
    SMTP["SMTP"]

    WEB --> DB
    WORKER --> DB
    WH --> DB
    ADM --> DB
    SCH --> DB
    DASH --> DB
    CLI --> DB
    MAILJOB --> DB

    WORKER <--> TG
    WH <--> TG
    ADM <--> TG
    SCH --> TG
    WEB --> TG
    WORKER --> GM
    WH --> GM
    ADM --> GM
    SCH --> GM
    DASH --> GM
    MAILJOB --> GM
    MAILJOB --> SMTP
```

**Explanation.** Each process opens its own database connections; there is no connection broker. `run_polling.py` even constructs a fresh `AsyncConnectionPool` and compiles a fresh `StateGraph` **inside every incoming update handler**, which is functionally correct but architecturally wasteful (see `06-technical-analysis.md`, risk R-12).

---

## 5. Ingress paths

### 5.1 Telegram long polling (`run_polling.py`) — ✅ Wired

- Starts `python-telegram-bot` `Application` with `concurrent_updates(True)`.
- Registers one `MessageHandler` for `TEXT | VOICE | AUDIO | PHOTO`.
- Per-chat `asyncio.Lock` (`defaultdict(asyncio.Lock)`) serialises one customer's updates.
- Routing order inside the handler:
  1. `message.photo` → receipt verification.
  2. `message.voice` or `message.audio` → voice assessment.
  3. any other `message.text` → conversation graph.
- Compiles `workflow` with `AsyncPostgresSaver` bound to a per-update connection pool, `thread_id = chat_id`.
- The campaign scheduler job registration is **commented out**.

### 5.2 Webhook (`webhook/main.py`) — 🟡 Unwired operationally

- `GET /healthz` → static `{"status": "healthy", "service": "webhook_layer"}`; performs no dependency checks.
- `POST /telegram/webhook` → optional `X-Telegram-Bot-Api-Secret-Token` check against `TELEGRAM_WEBHOOK_SECRET`.
- In-memory `_seen` dict (1-hour TTL) for update deduplication; update ID recorded **before** processing.
- In-memory `sessions` dict as conversation state; in-memory `_chat_locks` set with an `asyncio.sleep(0.3)` spin-wait.
- Text only; no voice, photo, or checkpoint persistence.

### 5.3 Operator ingress — ✅ Wired

- `app.py` Streamlit tabs: HITL console, campaign hub, knowledge base.
- `hitl/controller.py` admin Telegram bot: inline callbacks + free-text "editing" capture.
- `hitl/cli_manager.py` terminal menu.

---

## 6. End-to-end data flow (condensed)

```mermaid
flowchart LR
    U["Prospect<br/>Telegram"] -->|"text"| POLL["run_polling.py"]
    POLL -->|"HumanMessage + chat_id"| GATE["gatekeeper_interceptor<br/>(records query only)"]
    GATE --> COMPOSE["compose_reply"]
    COMPOSE -->|"last user text"| RET["retriever.get_relevant_knowledge"]
    RET -->|"≤3 SOP sections or full file"| COMPOSE
    COMPOSE -->|"6-layer prompt + 6 messages"| GEM["Gemini"]
    GEM -->|"JSON: lead_updates, stage, reply"| COMPOSE
    COMPOSE -->|"stage == awaiting_deposit<br/>and not booking_confirmed"| BOOK["create_booking()"]
    BOOK -->|"INSERT"| B[(bookings)]
    COMPOSE -->|"final_reply + booking code"| POLL
    POLL -->|"sendMessage"| U
    COMPOSE -->|"state snapshot"| CKPT[("LangGraph<br/>checkpoints")]

    U -->|"voice note"| POLL
    POLL -->|"audio/ogg bytes"| VA["evaluate_voice_test"]
    VA -->|"JSON assessment"| POLL
    POLL -->|"INSERT"| PE[(placement_evaluations)]
    POLL -->|"feedback text"| U

    U -->|"receipt photo"| POLL
    POLL -->|"image bytes + booking_id"| RV["verify_payment_receipt"]
    RV -->|"structured extraction"| GEM
    RV -->|"SELECT / INSERT"| RT[(receipt_transactions)]
    RV -->|"verified / rejected / fraud_detected"| POLL
    POLL -->|"confirmation or error"| U
    POLL -->|"deposit_confirmed = true"| CKPT
```

**Explanation.** There are three independent customer flows that do not share state: conversation/booking (LangGraph + checkpoints), voice assessment (direct SDK + table insert), and receipt verification (direct SDK + table insert, then a checkpoint update). Only the receipt path writes back `deposit_confirmed`/`stage`; the voice path never feeds the conversation graph, despite the sales prompt instructing the model to "simulate" voice evaluation.

---

## 7. External integrations (all observed in code)

| Integration | Direction | Protocol / client | Used by | Purpose | Status |
| --- | --- | --- | --- | --- | --- |
| Telegram Bot API — customer bot | bidirectional | `python-telegram-bot` 22.8 long polling | `run_polling.py`, `hitl/dispatcher.py`, `followup/broadcast_sender.py` | Receive text/voice/photo; send replies and broadcasts | ✅ Wired |
| Telegram Bot API — customer bot | outbound | `httpx` POST `sendMessage` | `webhook/main.py` via `integrations/telegram_client.py` | Webhook reply delivery | 🟡 Process not deployed |
| Telegram Bot API — admin bot | bidirectional | `python-telegram-bot` | `hitl/notifier.py`, `hitl/controller.py` | Approval notifications with inline buttons; operator commands | ✅ Wired if admin listener runs |
| Google Gemini — conversation | outbound | `langchain-google-genai` `ChatGoogleGenerativeAI` | `graph.py`, `core_engine/engine.py` (legacy), `core_engine/curator_agent.py` (unwired) | Structured JSON sales replies, SOP learning | ✅ Wired (graph) |
| Google Gemini — SDK | outbound | `google-genai` `client.models.generate_content` | `placement_agent.py`, `receipt_verifier.py`, `campaign_agent.py`, `analytics_agent.py`, `follow_up_agent.py` | Voice/vision extraction, campaign copy, executive insight | ✅ Wired except follow-up agent |
| PostgreSQL | bidirectional | `psycopg` 3.3.5, `psycopg_pool` | All processes | System of record + LangGraph checkpoints | ✅ Wired (database provisioning external) |
| SMTP | outbound | `smtplib` STARTTLS | `analytics/email_reporter.py` | Executive HTML report email | 🟡 No scheduled job |
| QuickChart | outbound (image URL) | HTTPS URL embedded in HTML | `analytics/email_reporter.py` | Chart images in email | 🟡 Email only |

**Not present:** payment-provider APIs, WhatsApp/Instagram channels, queue/broker, object storage for media, authentication provider, observability/APM, CRM.

---

## 8. Data stores

| Store | Owner (write) | Readers | Notes |
| --- | --- | --- | --- |
| `bookings` | `core_engine/booking_manager.py` | `metrics_engine`, `dashboard_app`, `test_followup` | One row per `awaiting_deposit` transition; no slot/teacher/status write in code. |
| `receipt_transactions` | `core_engine/receipt_verifier.py` | `metrics_engine`, `dashboard_app` | Inserted with `status='verified'` immediately after extraction + duplicate lookup. |
| `placement_evaluations` | `core_engine/placement_agent.py` | `metrics_engine`, `dashboard_app` | Voice results; `booking_id` hard-coded `VOICE-TEST`. |
| `hitl_actions` | `hitl/gatekeeper.py`, `followup/campaign_manager.py`, tests | `app.py`, `cli_manager`, `controller`, `dispatcher`, `campaign_manager` | Human-review queue and de-facto recipient directory. |
| `knowledge_base` | `hitl/cli_manager.py`, `hitl/controller.py` | `hitl/gatekeeper.py`, `app.py` | Approved Q&A; only used by unwired gatekeeper + operator search. |
| `broadcast_campaigns` | `followup/campaign_manager.py`, `followup/broadcast_sender.py` | `broadcast_sender`, `scheduler`, `campaign_manager` | Campaign definition and run status/counters. |
| `follow_up_queue` | `test_followup.py` only | `dashboard_app.py` | Dashboard reads it; no production writer exists. |
| `pending_objections` | `core_engine/objections_manager.py`, `core_engine/curator_agent.py` (both unwired) | `metrics_engine`, `dashboard_app` | Column expectations differ between writer and readers. |
| LangGraph checkpoint tables | `AsyncPostgresSaver` (library-managed) | `run_polling.py`, `read_lead.py` | Created/owned by the library; bootstrap procedure not in repo. |

Full column-level reconstruction is in `05-database-architecture.md`.

---

## 9. Technology stack (from `requirements.txt` / `Dockerfile`)

| Area | Technology | Version |
| --- | --- | --- |
| Language / base image | Python | 3.11 (`python:3.11-slim`) |
| Conversation orchestration | LangGraph + `langgraph-checkpoint-postgres` | 1.2.11 / 3.1.2 |
| LLM client (graph) | `langchain-core`, `langchain-google-genai` | 1.6.2 / 4.4.0 |
| LLM client (media/analytics) | `google-genai` | 2.22.0 |
| Telegram | `python-telegram-bot[job-queue]` | 22.8 |
| HTTP | `httpx`, `fastapi`, `uvicorn` | 0.28.1 / 0.141.1 / 0.52.4 |
| Database | `psycopg[binary]`, `psycopg-pool` | 3.3.5 / 3.3.1 |
| UI | `streamlit`, `pandas`, `plotly` | 1.63.0 / 3.0.5 / 7.0.0 |
| Scheduling | `APScheduler` | 3.11.3 (declared, not used; custom scheduler used instead) |
| Config | `python-dotenv` | 1.2.3 |

No lockfile, migration tool, test runner, linter, or CI configuration exists.

---

## 10. Implemented vs missing — system level

| Capability | Status | Evidence / gap |
| --- | --- | --- |
| Telegram text sales conversation | ✅ Implemented and wired | `run_polling.py` → `graph.py` |
| SOP-grounded retrieval | ✅ Implemented (keyword scoring, not embeddings) | `core_engine/retriever.py` |
| Booking record creation | ✅ Implemented | `create_booking` insert on `awaiting_deposit` |
| Slot/teacher confirmation | 🔴 Missing | No slot allocation or confirmation logic; `preferred_slot` is free text from the model |
| Voice assessment | ✅ Implemented, isolated | Direct Gemini call, table insert, no graph-state merge |
| Receipt extraction + duplicate check | ✅ Implemented | No payment-provider verification, amount/recipient validation, or booking ownership check |
| Human escalation on unknown questions | 🔴 Not connected | `hitl.gatekeeper.process_customer_query` is never called; graph gatekeeper is a no-op |
| Human review UI/notifications | ✅ Implemented (manual) | Streamlit, admin bot, terminal, dispatcher |
| Campaign proposal + persistence | ✅ Implemented | `campaign_agent`, `campaign_manager` |
| Campaign approval enforcement | 🔴 Missing | Sender does not check status; `ready` is unreachable from `save_campaign(require_hitl=True)` |
| Campaign scheduling | 🟡 Implemented, undeployed | Scheduler exists; polling job commented out; not in compose/Procfile |
| Executive dashboard | 🟡 Implemented, unverified | Queries assumed columns; `nest_asyncio` not pinned |
| Email report | 🟡 Implemented, unscheduled | SMTP or local preview file |
| Payments verification | 🔴 Missing | Model extraction only |
| Auth / RBAC on operator surfaces | 🔴 Missing | Streamlit and admin bot rely on deployment-level secrecy |
| Automated tests / migrations / CI | 🔴 Missing | Only manual side-effecting scripts |
| Observability, retries, rate limiting | 🔴 Mostly missing | Ad-hoc `print`/`logging`; 3 retries only in analytics agent |

---

## 11. Architectural style assessment

- **Pattern:** modular monolith, process-per-concern, shared database.
- **Strengths:** simple deployment for two core processes; clear folder separation by business capability; LangGraph gives durable per-chat state; all external boundaries are isolated in small modules.
- **Structural weaknesses:** no service layer between UI and SQL; no schema contract; duplicated telemetry/config code; multiple policy sources; write paths that bypass workflow state; no durable idempotency outside LangGraph checkpoints.

Detailed risk register: `06-technical-analysis.md` §4.
