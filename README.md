# ConvAI

> **Status (2026-12-17, final closure):** ConvAI has been modernized in-repo (modular `convai/` core, DB migrations/repositories, AI gateway/RAG/memory foundations, security primitives, tests, Docker/CI artifacts), but it is **not production-ready**. Real PostgreSQL/Docker/live-provider validation and end-to-end auth/API/UI enforcement remain required. Final status: `PARTIALLY COMPLETED – EXTERNAL OR TECHNICAL BLOCKERS REMAIN`. See [`docs/FINAL_COMPLETION_REPORT.md`](docs/FINAL_COMPLETION_REPORT.md), [`docs/PRODUCT_MATURITY_ASSESSMENT.md`](docs/PRODUCT_MATURITY_ASSESSMENT.md), [`docs/FINAL_TEST_RESULTS.md`](docs/FINAL_TEST_RESULTS.md), and [`docs/FINAL_KNOWN_LIMITATIONS.md`](docs/FINAL_KNOWN_LIMITATIONS.md).

> **Reference note:** The project also serves as a technical reference for CONVIA. Reuse patterns selectively; do not copy legacy/runtime gaps as-is. See [`docs/reference/convia-mapping.md`](docs/reference/convia-mapping.md).

ConvAI was originally built as a Telegram-first lead-engagement and operations
platform for a language academy. It combines a Telegram sales assistant backed
by Gemini and LangGraph with PostgreSQL persistence, Streamlit operator
screens, human-in-the-loop (HITL) review utilities, campaign tools, voice-note
placement assessment, payment-receipt extraction, and executive analytics.

The original intent was to qualify prospective students, answer course
questions from academy guidance, create booking records, assess voice notes,
process submitted payment-receipt images, and support staff with review and
campaign workflows. **These capabilities are at very different levels of
integration** — this README and the architecture docs separate wired code from
unwired, legacy, and missing functionality.

---

## Status at a Glance

| Area | Repository status |
| --- | --- |
| Telegram polling bot (`run_polling.py`) | **Wired entry point** for text, voice/audio, and photo updates. Requires live Telegram, Gemini, and PostgreSQL configuration. Creates a DB pool and compiles the graph per message. |
| Text sales conversation (`graph.py`) | **Wired** through polling: SOP retrieval + Gemini JSON reply + deterministic booking code/deposit instruction on `awaiting_deposit`. Prompt policy conflicts with `knowledge_base/sop.md`. |
| HITL escalation | **Unwired from customer flow.** Review UI, admin bot, notifier, dispatcher, and DB helpers exist, but `gatekeeper_interceptor` is a pass-through and never calls `hitl.gatekeeper.process_customer_query`. |
| Receipt-image processing (`core_engine/receipt_verifier.py`) | **Wired** to polling photos: model extraction + transaction-id duplicate lookup + insert. It is **not** payment-provider verification and marks rows `verified` from extraction alone. |
| Voice-note assessment (`core_engine/placement_agent.py`) | **Wired** to polling voice/audio: Gemini evaluation + insert into `placement_evaluations`. Hard-codes English and `VOICE-TEST`; results are not merged into graph state. |
| Campaigns (`followup/*`, `app.py`) | Proposal, persistence, sending, and a standalone scheduler exist. Approval is not enforced by the sender; recipient selection ignores segment/consent; scheduler job in polling is commented out; not in Compose/Procfile. |
| Webhook (`webhook/main.py`) | Implemented text-only FastAPI adapter with `/healthz`; in-memory sessions/dedupe; secret optional; not registered or deployed anywhere. |
| Executive dashboard & email report (`dashboard_app.py`, `analytics/*`) | Code exists and queries PostgreSQL; schema compatibility unverified; email job unscheduled; HTML escaping added during preparation. |
| Automated tests | **40 offline unit tests** under `tests/unit/` (no credentials or external calls). Legacy root `test_*.py` files remain manual side-effecting scripts. |
| Legacy/unused modules | Preserved, not deleted; catalogued in [`docs/reference/legacy-modules.md`](docs/reference/legacy-modules.md). |

---

## Key Capabilities

- **Telegram conversation workflow:** langgraph state machine with SOP section
  retrieval, Gemini structured JSON output, lead/stage updates, fallback reply
  when JSON parsing fails, and booking creation (`MK-####`) when the model
  selects `awaiting_deposit`.
- **Media handling in polling:** photos go to receipt extraction/dedupe; voice
  or audio notes go to a Gemini placement assessment and database insert.
- **Operator console (`app.py`):** Streamlit screens for pending HITL actions,
  campaign proposal/save/send, and knowledge-base search/addition.
- **Campaign tooling (`followup/`):** Gemini campaign proposal using
  `academy_sop.txt` context, campaign persistence with a HITL ticket, broadcast
  sender, and a DB-polling scheduler.
- **Analytics (`analytics/`):** multi-horizon metrics SQL, Gemini executive
  narrative, and an HTML email report with QuickChart image links.
- **Diagnostics and tests:** `read_lead.py` checkpoint inspector (uses
  `LEAD_THREAD_ID`), plus the offline pytest suite and CI workflow added during
  repository preparation.

---

## High-Level Architecture

```mermaid
flowchart TD
    TG[Telegram Bot API] --> Poll[run_polling.py]
    Poll -->|text| Graph[graph.py LangGraph workflow]
    Graph --> Gate[gatekeeper_interceptor - pass-through]
    Gate --> Reply[compose_reply]
    Reply --> RAG[knowledge_base/sop.md retriever]
    Reply --> Gemini[Gemini via LangChain]
    Reply -->|awaiting_deposit| Booking[bookings table]
    Poll -->|voice or audio| Voice[core_engine/placement_agent.py]
    Voice --> GeminiSDK[Gemini SDK]
    Voice --> PlacementDB[placement_evaluations table]
    Poll -->|photo| Receipt[core_engine/receipt_verifier.py]
    Receipt --> ReceiptDB[receipt_transactions table]
    Poll --> Checkpoint[LangGraph PostgreSQL checkpointer]
    Webhook[webhook/main.py FastAPI] --> Graph
    Webhook --> Sessions[In-memory sessions and dedupe]
    App[app.py Streamlit control center] --> DB[(PostgreSQL)]
    App --> Campaign[followup campaign modules]
    Campaign --> TelegramSend[Telegram Bot API]
    Admin[hitl/controller.py admin bot] --> DB
    Admin --> TelegramSend
    Dashboard[dashboard_app.py] --> DB
    Dashboard --> Metrics[analytics/metrics_engine.py]
    Email[analytics/email_reporter.py] --> Metrics
    Email --> Analyst[analytics/analytics_agent.py]
    Email --> SMTP[SMTP and QuickChart URLs]
    Metrics --> DB
```

**Actual flow notes**

- The graph has two nodes: `gatekeeper_interceptor` (records the latest user
  message and always routes on) and `compose_reply`. HITL escalation is not
  part of the customer path.
- `run_polling.py` serializes updates per chat with an in-process lock and
  compiles the graph with `AsyncPostgresSaver` inside the handler.
- `hitl/gatekeeper.py` and the legacy `core_engine/engine.py` (persona "Maya")
  exist but are not reachable from customer ingress. See
  [`docs/reference/legacy-modules.md`](docs/reference/legacy-modules.md).
- There are three policy sources that do not agree: the prompt in `graph.py`
  (25% deposit, Vodafone Cash/InstaPay), `knowledge_base/sop.md` (50% deposit,
  card/bank), and `academy_sop.txt` (mutable store used by campaign/HITL
  helpers).

Detailed as-built documentation (diagrams, sequence flows, tables, risks) is in
[`docs/architecture/`](docs/architecture/01-system-overview.md).

---

## Technology Stack

- **Language/runtime:** Python 3.11 container target (`Dockerfile`); CI targets
  Python 3.11; local verification used Python 3.14.0 (not a general
  compatibility claim).
- **Conversation:** LangGraph 1.2.11, LangChain Core 1.6.2, LangChain Google
  GenAI 4.4.0.
- **Gemini SDK:** `google-genai` 2.22.0 for voice, receipt, campaign, and
  analytics requests.
- **Telegram:** `python-telegram-bot[job-queue]` 22.8; HTTPX 0.28.1 sender for
  the webhook.
- **Database:** psycopg 3.3.5, psycopg-pool 3.3.1, `langgraph-checkpoint-postgres`
  3.1.2.
- **Web/UI:** Streamlit 1.63.0, FastAPI 0.141.1, Uvicorn 0.52.4, pandas 3.0.5,
  plotly 7.0.0.
- **Config/dev:** python-dotenv 1.2.3, `typing_extensions` 4.16.0,
  `nest_asyncio` 1.6.0, pytest 9.2.0 (dev-only).
- All runtime pins are in [`requirements.txt`](requirements.txt); development
  tooling is in [`requirements-dev.txt`](requirements-dev.txt). No lockfile,
  database schema, or migration files exist.

---

## Repository Structure

```text
.
|-- README.md / SECURITY.md / CONTRIBUTING.md      # No LICENSE (ownership unconfirmed)
|-- .env.example            # Placeholders only (sanitized)
|-- .gitignore / .dockerignore
|-- requirements.txt / requirements-dev.txt
|-- Dockerfile / docker-compose.yml / Procfile
|-- pytest.ini / conftest.py                       # Offline test guard
|-- app.py                  # Streamlit operator console (HITL, campaigns, knowledge)
|-- dashboard_app.py        # Streamlit executive dashboard
|-- run_polling.py          # Telegram polling worker (text, voice, photo)
|-- graph.py                # LangGraph conversation workflow + Gemini reply
|-- config.py               # Environment loading/validation
|-- llm.py                  # Legacy unused LLM factory
|-- read_lead.py            # Checkpoint diagnostic (uses LEAD_THREAD_ID)
|-- core_engine/            # State schema, retriever, booking, placement, receipt, legacy modules
|-- hitl/                   # Gatekeeper (unwired), notifier, dispatcher, admin bot, CLI
|-- followup/               # Campaign proposal, manager, broadcast sender, scheduler
|-- analytics/              # Metrics engine, Gemini insights, HTML email reporter
|-- integrations/           # Telegram HTTP sender for webhook
|-- webhook/                # Optional FastAPI Telegram webhook
|-- knowledge_base/
|   |-- sop.md              # SOP read by the main graph
|   `-- academy_sop.example.txt  # Template for the gitignored runtime store
|-- docs/
|   |-- README.md           # Documentation index
|   |-- architecture/       # 01-06 as-built docs + assets/*.png
|   |-- reference/          # CONVIA mapping, legacy modules, lessons learned
|   |-- development/        # Setup guide
|   |-- testing/            # Test strategy
|   |-- operations/         # Runbook and Docker review notes
|   |-- decisions/          # ADR 0001 scope and non-goals
|   `-- REPOSITORY_PREPARATION_PROGRESS.md
|-- tests/unit/             # Safe offline unit tests
|-- .github/workflows/ci.yml
|-- test_*.py               # MANUAL side-effecting scripts (not automated tests)
|-- academy_sop.txt         # Local runtime-mutated policy store (gitignored)
`-- venv/                   # Local virtual environment (gitignored)
```

---

## Installation Prerequisites

- **Python 3.11** (matches the Docker image and CI).
- A virtual environment tool (`venv`).
- For live components only: a provisioned PostgreSQL database, Telegram bot
  credentials, a Gemini API key, and (optionally) SMTP settings. **None of these
  are needed to run the automated tests.**
- Optional: Docker / Docker Compose (for the two-service Compose file).

---

## Environment Configuration

Copy [`.env.example`](.env.example) to `.env` in the repository root and replace
placeholders locally. `.env` is gitignored and excluded from Docker builds.
`.env.example` contains **placeholders only** and preserves every variable name.

| Variable | Required by | Purpose |
| --- | --- | --- |
| `GOOGLE_API_KEY` | `validate_environment()`, Gemini workflows | Google Gemini API key. |
| `POSTGRES_DB_URL` | `validate_environment()`, DB modules | PostgreSQL connection string. |
| `TELEGRAM_BOT_TOKEN` | `validate_environment()`, polling, webhook sender, broadcast, dispatcher | Customer bot token. |
| `TELEGRAM_ADMIN_BOT_TOKEN` | Admin listener/notifier | Admin bot token. |
| `TELEGRAM_ADMIN_CHAT_ID` | Notifier | Admin chat id for HITL alerts. |
| `TELEGRAM_WEBHOOK_SECRET` | Optional webhook header check | If unset, webhook accepts requests without the secret header. |
| `LLM_MODEL` | Graph/LLM factory | Default `gemini-3.6-flash`. |
| `LLM_TEMPERATURE` | `config.py` / `llm.py` | Parsed at import; `graph.py` hard-codes `0.25`. |
| `GEMINI_ANALYTICS_MODEL` | `analytics/analytics_agent.py` | Optional; default `gemini-3.6-flash`. |
| `ESCROW_PAYMENT_NUMBER` | `config.py` → `graph.py` | Deposit destination shown to customers; defaults to `PAYMENT_NUMBER_NOT_CONFIGURED` if unset. |
| `LEAD_THREAD_ID` | `read_lead.py` | Telegram chat id to inspect in checkpoint state. |
| `SMTP_SERVER`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EXECUTIVE_EMAIL_RECIPIENT` | `analytics/email_reporter.py` | Optional. If incomplete, the reporter writes `executive_report_preview.html` instead of sending. |

> **Credential warning:** the old `.env.example` previously contained
> credential-like values identical to a local `.env`. It has been replaced with
> placeholders, but the owner must rotate any credentials that were exposed in
> old copies (Gemini key, both Telegram bot tokens, PostgreSQL password, SMTP
> password). Do not copy values from old examples. See [`SECURITY.md`](SECURITY.md).

`config.py` loads `.env` from the project directory; several modules also call
`load_dotenv()` and capture settings at import time, so configure the
environment before starting a process.

---

## Safe Local Setup

```powershell
# Windows PowerShell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

```bash
# macOS / Linux
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

For running components only, `pip install -r requirements.txt` is sufficient.
Copy `.env.example` to `.env` **only** when you intend to run a live component,
and never commit `.env`. See [`docs/development/setup.md`](docs/development/setup.md)
for the full guide.

---

## Testing

The repository includes a safe, offline pytest suite:

```bash
pytest -q
```

**Last verified result:** 40 passed, 0 failed, 0 skipped (local Python 3.14.0
venv). The suite:

- is scoped to `tests/` by `pytest.ini`, so the legacy root `test_*.py` scripts
  are never collected;
- uses `conftest.py` to inject dummy environment values and disable
  `python-dotenv` (the real `.env` is never loaded);
- blocks outbound TCP connections to non-loopback hosts, with a self-test;
- fakes Gemini, Telegram, and PostgreSQL boundaries.

CI (`.github/workflows/ci.yml`) runs on Python 3.11 with
`requirements-dev.txt`, byte-compiles application modules, and runs `pytest -q`
without secrets. The workflow was validated locally but has not yet run on
GitHub.

### Manual scripts — do not run in CI or against production

The root `test_*.py` files are **manual integration scripts**, not automated
tests. They have real side effects:

| Script | Side effects |
| --- | --- |
| `test_campaign_agent.py` | Calls the paid Gemini API. |
| `test_email_dispatch.py` | Reads PostgreSQL metrics, calls Gemini, sends a real SMTP email (or writes a local HTML preview). |
| `test_followup.py` | Reads a booking, calls Gemini, sends a real Telegram message to a customer, inserts into `follow_up_queue`. |
| `test_full_hitl_flow.py` | Inserts a pending `hitl_actions` row and notifies the admin bot. |
| `test_hitl_alert.py` | Sends Telegram messages to the configured admin chat. |

Only run them deliberately with isolated test credentials/data and explicit
authorization. Full details: [`docs/testing/test-strategy.md`](docs/testing/test-strategy.md).

---

## Running Components Locally

Each process is started separately after configuring `.env`. Live runs contact
Telegram, Gemini, and PostgreSQL and may write data.

| Component | Command | Notes |
| --- | --- | --- |
| Operator control center | `streamlit run app.py` | No authentication. Default port 8501. |
| Executive dashboard | `streamlit run dashboard_app.py` | No authentication. Schema compatibility unverified. |
| Polling worker | `python run_polling.py` | Main customer path; needs `validate_environment()` keys and checkpoint tables. |
| Webhook API | `uvicorn webhook.main:app --host 0.0.0.0 --port 8000` | Text only; `/healthz` static; not registered with Telegram. |
| Admin bot listener | `python -m hitl.controller` | Operator callbacks/text; authorization gaps. |
| Campaign scheduler | `python -m followup.scheduler` | Sends real broadcasts; approval not enforced. |
| Checkpoint inspector | `python read_lead.py` | Read-only; requires `LEAD_THREAD_ID`. |
| Docker Compose | `docker compose up --build` | Starts only `web` (`app.py`) and `worker` (`run_polling.py`); no PostgreSQL service. |

Operational details and failure modes: [`docs/operations/runbook.md`](docs/operations/runbook.md).

---

## Documentation

Start at [`docs/README.md`](docs/README.md). Highlights:

- [`docs/architecture/01-system-overview.md`](docs/architecture/01-system-overview.md) — system overview, layers, ingress paths, reference diagrams.
- [`docs/architecture/02-component-architecture.md`](docs/architecture/02-component-architecture.md) — components, dependencies, contracts, wiring matrix.
- [`docs/architecture/03-business-workflows.md`](docs/architecture/03-business-workflows.md) — implemented and disconnected workflows.
- [`docs/architecture/04-sequence-diagrams.md`](docs/architecture/04-sequence-diagrams.md) — actual implementation sequences.
- [`docs/architecture/05-database-architecture.md`](docs/architecture/05-database-architecture.md) — inferred tables, persistence, missing migrations.
- [`docs/architecture/06-technical-analysis.md`](docs/architecture/06-technical-analysis.md) — strengths, risks, security review, implemented-vs-missing matrix.
- [`docs/reference/convia-mapping.md`](docs/reference/convia-mapping.md) — reusable concepts, worth-studying code, legacy-only, incomplete/unwired, missing capabilities, lessons to apply differently in CONVIA.
- [`docs/reference/legacy-modules.md`](docs/reference/legacy-modules.md) — unused/legacy modules and manual scripts.
- [`docs/reference/lessons-learned.md`](docs/reference/lessons-learned.md) — engineering lessons.
- [`docs/development/setup.md`](docs/development/setup.md) — install, configure, run safe tests.
- [`docs/testing/test-strategy.md`](docs/testing/test-strategy.md) — test coverage and limitations.
- [`docs/operations/runbook.md`](docs/operations/runbook.md) — operations and Docker notes.
- [`docs/REPOSITORY_PREPARATION_PROGRESS.md`](docs/REPOSITORY_PREPARATION_PROGRESS.md) — preparation log.

---

## Known Limitations and Security Warnings

1. **Not production-ready.** This is a reference repository; many features are
   incomplete, unwired, or unverified against real services.
2. **Receipt "verified" is not payment verification.** `receipt_verifier.py`
   extracts fields with Gemini and inserts `verified` after checking for a
   duplicate transaction id; it does not confirm settlement with a provider or
   check amount, receiver, or booking ownership.
3. **HITL escalation is disconnected.** Customer ingress never calls the HITL
   gatekeeper; unknown questions are not automatically ticketed.
4. **Campaign safety gaps.** Sender does not enforce approval status; recipient
   query ignores segment and has no consent/opt-out filter.
5. **Authorization gaps.** Streamlit apps have no authentication; the admin bot
   has no sender allow-list and sends customer replies with the admin bot token.
6. **Webhook durability/security.** Sessions and update dedupe are in-memory;
   `TELEGRAM_WEBHOOK_SECRET` is optional; graph return values are only partially
   copied into webhook state.
7. **Policy conflicts.** Prompt (25% deposit, Vodafone Cash/InstaPay) disagrees
   with `knowledge_base/sop.md` (50% deposit, card/bank) and stage vocabularies
   diverge (`state_schema`, prompt, polling `completed`).
8. **Database limitations.** No migrations/DDL, inferred schema, column
   mismatches (e.g., `pending_objections`), no checkpoint `.setup()` call, no
   unique-constraint evidence for transaction ids.
9. **Lifecycle/resource issues.** Polling constructs a DB pool and compiles the
   graph per message; several modules create Gemini/Telegram clients at import
   time; `print()` logging can expose PII.
10. **Unsafe-by-default surfaces fixed only partially.** HTML interpolation in
    the email template and dashboard was escaped during preparation; other
    stored/model content should still be treated as untrusted, and no guardrails
    exist against prompt injection.
11. **Voice assessment limitations.** Hard-coded target language
    (`"الإنجليزية"`), hard-coded `VOICE-TEST` booking id, synchronous SDK call in
    async code, fabricated fallback persisted on Gemini failure.
12. **Deployment gaps.** Docker runs as root without `CMD`/`HEALTHCHECK`;
    Compose/Procfile exclude dashboard, webhook, admin listener, scheduler, and
    database service; email report has no scheduled caller.
13. **Credentials previously exposed.** Rotate credentials that appeared in the
    old `.env.example` (see [`SECURITY.md`](SECURITY.md)).

---

## Legacy and Reference-Only Notice

- Preserved legacy/unused modules (`llm.py`, `core_engine/engine.py`,
  `core_engine/curator_agent.py`, `core_engine/objections_manager.py`,
  `core_engine/follow_up_agent.py`, `core_engine/follow_up_manager.py`,
  `hitl/gatekeeper.py`, the unused `AsyncIOScheduler` in `run_polling.py`) are
  **reference-only**. They were not deleted during preparation.
- Root `test_*.py` files are manual scripts, not tests.
- `knowledge_base/sop.md` contains sample academy policy; do not treat it as
  CONVIA business truth.
- `academy_sop.txt` is a local runtime-mutated store, gitignored and excluded
  from Docker; a sanitized template is
  [`knowledge_base/academy_sop.example.txt`](knowledge_base/academy_sop.example.txt).

See [`docs/reference/convia-mapping.md`](docs/reference/convia-mapping.md) for
guidance on reusing concepts without copying assumptions.

---

## License

No `LICENSE` file is included. Project ownership and licensing have **not** been
confirmed; this is a release blocker for public GitHub publication. Until the
owner confirms ownership and selects a license, treat the repository as
all-rights-reserved reference material.
