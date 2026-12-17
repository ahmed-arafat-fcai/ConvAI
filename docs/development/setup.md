# Development Setup

This guide explains how to configure, install, and safely run the **reference**
ConvAI codebase. Nothing here requires contacting Telegram, Gemini, SMTP, or a
production database unless you deliberately launch a live component.

> **Reference-only notice:** ConvAI is a technical reference. Running live
> processes requires credentials, an externally provisioned PostgreSQL schema,
> and explicit authorization. Prefer running the offline test suite.

---

## 1. Supported and verified Python versions

| Context | Version | Status |
| --- | --- | --- |
| `Dockerfile` base image | Python 3.11 (`python:3.11-slim`) | Declared container target. |
| `.github/workflows/ci.yml` | Python 3.11 | Configured for CI (workflow has not yet run on GitHub). |
| Local verification machine | Python 3.14.0 (existing `venv/`) | Used to run `py_compile`, `compileall`, and `pytest` during repository preparation. |
| Other versions | — | Not verified. Do not claim compatibility without testing. |

Dependency pins are in `requirements.txt`; development/test tooling is in
`requirements-dev.txt`. No lockfile is present.

---

## 2. Environment configuration

Copy `.env.example` to `.env` in the repository root and replace placeholders.
`.env` is gitignored and dockerignored; never commit it or paste real values
into issues/docs. `config.py` loads `.env` from the project directory, and
several modules also call `load_dotenv()` and read environment variables at
import time — configure everything **before** starting a process.

| Variable | Required by | Purpose |
| --- | --- | --- |
| `GOOGLE_API_KEY` | `config.validate_environment()`; Gemini workflows | Google Gemini API key. |
| `POSTGRES_DB_URL` | `config.validate_environment()`; DB modules | PostgreSQL connection string. |
| `TELEGRAM_BOT_TOKEN` | `config.validate_environment()`; polling, webhook sender, broadcast, dispatcher | Customer-facing bot token. |
| `TELEGRAM_ADMIN_BOT_TOKEN` | Admin listener/notifier | Admin bot token. |
| `TELEGRAM_ADMIN_CHAT_ID` | Notifier | Admin chat id for HITL alerts. |
| `TELEGRAM_WEBHOOK_SECRET` | Optional webhook header check | If unset, no secret header is required by `webhook/main.py` — do not rely on this in production. |
| `LLM_MODEL` | Graph/LLM factory | Model name, default `gemini-3.6-flash`. |
| `LLM_TEMPERATURE` | `llm.py` and `config.py` | Parsed at import; `graph.py` hard-codes `0.25`. |
| `GEMINI_ANALYTICS_MODEL` | `analytics/analytics_agent.py` | Optional, default `gemini-3.6-flash`. |
| `ESCROW_PAYMENT_NUMBER` | `config.py` → `graph.py` | Official deposit destination shown to customers; defaults to `PAYMENT_NUMBER_NOT_CONFIGURED`. New in repository preparation (previously hard-coded). |
| `LEAD_THREAD_ID` | `read_lead.py` | Telegram chat id to inspect in checkpoint state. New in repository preparation (previously hard-coded). |
| `SMTP_SERVER`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EXECUTIVE_EMAIL_RECIPIENT` | `analytics/email_reporter.py` | Optional email report settings. If user/password/recipient are incomplete, the reporter writes `executive_report_preview.html` instead of sending. |

`.env.example` contains placeholders only. See [`../../SECURITY.md`](../../SECURITY.md)
regarding credentials that were previously exposed in the old example file.

---

## 3. Install dependencies

Use an isolated virtual environment. Python 3.11 matches the container/CI target.

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

**macOS / Linux**

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

- To run the application only: `pip install -r requirements.txt`.
- `requirements-dev.txt` adds `pytest==9.2.0` for the offline test suite.
- Local virtual environments are excluded by `.gitignore` and `.dockerignore`.

---

## 4. Run safe automated tests

From the repository root, with the virtual environment active:

```bash
pytest -q
```

What makes this safe:

- `pytest.ini` sets `testpaths = tests`, so root `test_*.py` manual scripts are
  **not** collected.
- Root `conftest.py` injects dummy environment values, disables
  `python-dotenv` (so your real `.env` is never read), and blocks outbound TCP
  connections to non-loopback hosts.
- Tests replace Gemini, Telegram, and psycopg with local fakes.

Expected result during preparation: **40 passed, 0 failed, 0 skipped** (Python
3.14.0 local venv). See [`../testing/test-strategy.md`](../testing/test-strategy.md)
for coverage and limitations.

You can also compile-check modules without running them:

```bash
python -m compileall -q core_engine analytics integrations webhook hitl followup config.py graph.py llm.py app.py dashboard_app.py run_polling.py read_lead.py
```

---

## 5. Running local components (only when intentionally configured)

These commands start real services or UIs. Do not run them with production
credentials unless that is the explicit task and you have authorization.

| Component | Command | Requires | Notes |
| --- | --- | --- | --- |
| Operator control center (HITL, campaigns, knowledge) | `streamlit run app.py` | `POSTGRES_DB_URL`; DB tables | No authentication. Default port 8501. Writes to `hitl_actions`, `broadcast_campaigns`, `knowledge_base`, `academy_sop.txt`. |
| Executive dashboard | `streamlit run dashboard_app.py` | `POSTGRES_DB_URL`; analytics tables/columns | No authentication. Some SQL columns are unverified against actual schema. |
| Telegram polling worker | `python run_polling.py` | `TELEGRAM_BOT_TOKEN`, `GOOGLE_API_KEY`, `POSTGRES_DB_URL`, `ESCROW_PAYMENT_NUMBER` | Contacts Telegram/Gemini/PostgreSQL. Checkpoint tables must exist (`.setup()` is not called). Sending/creating real records has side effects. |
| Webhook API | `uvicorn webhook.main:app --host 127.0.0.1 --port 8000` | Config for graph; webhook secret recommended | `/healthz` is static; not registered with Telegram anywhere. In-memory sessions/dedupe. |
| Admin bot listener | `python -m hitl.controller` | `TELEGRAM_ADMIN_BOT_TOKEN`, `POSTGRES_DB_URL` | Contacts Telegram; handles operator callbacks/text. Has authorization gaps. |
| Campaign scheduler | `python -m followup.scheduler` | `POSTGRES_DB_URL`, `TELEGRAM_BOT_TOKEN` | Loop runs every 30 s; can send real Telegram broadcasts. Approval enforcement is incomplete. |
| Checkpoint inspector | `python read_lead.py` | `POSTGRES_DB_URL`, `LEAD_THREAD_ID` | Read-only query of checkpointed state; exits with a message if `LEAD_THREAD_ID` is unset. |

Docker Compose (`docker compose up --build`) starts only `web` (`app.py`
Streamlit) and `worker` (`run_polling.py`). It reads `.env` at runtime via
`env_file`, does not start PostgreSQL, and excludes `.env` from the build
context (see `../operations/runbook.md`).

---

## 6. Scripts that must NOT be run without isolation and authorization

The repository-root files below are manual integration scripts, not tests:

| Script | External side effects |
| --- | --- |
| `test_campaign_agent.py` | Paid Gemini API call. |
| `test_email_dispatch.py` | PostgreSQL read + paid Gemini + real SMTP email (or local HTML preview). |
| `test_followup.py` | PostgreSQL read, paid Gemini, real Telegram message to a customer, `follow_up_queue` insert. |
| `test_full_hitl_flow.py` | Inserts a `hitl_actions` row and sends Telegram admin notifications. |
| `test_hitl_alert.py` | Sends Telegram admin notifications. |

Do not execute `pytest test_campaign_agent.py` or similar: that bypasses the
intended discovery scope and tries to run the live function (the root
`conftest.py` offline guard will block network calls, but the script should not
be targeted at all).

---

## 7. Operational limitations to keep in mind

- No SQL migrations or schema bootstrap exist; table/column definitions are
  inferred from queries in code (`../architecture/05-database-architecture.md`).
- No background scheduler, admin listener, webhook, dashboard, or email job is
  declared in `Procfile`/`docker-compose.yml`.
- `knowledge_base/sop.md` is the only SOP file used by the main graph;
  `academy_sop.txt` is a separate runtime-mutated store used by campaign/HITL
  helpers (a sanitized template is at `knowledge_base/academy_sop.example.txt`).
- Many modules create clients at import time; invalid or missing environment
  values can make imports fail.
