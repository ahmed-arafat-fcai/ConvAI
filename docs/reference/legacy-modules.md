# Legacy and Apparently Unused Modules

> **Rule honoured:** no legacy or apparently unused module was deleted during
> repository preparation. This page records why each one should be treated as
> **reference-only** until the owner explicitly decides otherwise.
> **Method:** static import search across all application and test `.py` files
> (package `__init__` re-exports counted separately) plus inspection of runtime
> entry points (`run_polling.py`, `webhook/main.py`, `app.py`,
> `dashboard_app.py`).

---

## 1. Completely unimported modules

| Module | Original responsibility | Dependencies | Wiring evidence | Why reference-only |
| --- | --- | --- | --- | --- |
| `llm.py` | Standalone `get_llm()` factory returning `ChatGoogleGenerativeAI` from `config.py` values. | `config`, `langchain_google_genai` | No module imports `llm`. `graph.py` defines its own `get_llm()` with hard-coded temperature `0.25` and reads `LLM_MODEL` directly. | Demonstrates a cleaner config-driven factory, but is not used; editing it does not affect the live graph. Keep as a refactoring reference. |
| `core_engine/engine.py` | Legacy single-node sales agent (`sales_agent_node`) with persona "Maya", its own price list, deposit rules, and stage vocabulary. | `langchain_core`, `langchain_google_genai`, `core_engine.state_schema` | No module imports `core_engine.engine`. | Superseded by `graph.py`; constructs an LLM at import; its business facts conflict with both `graph.py` and `knowledge_base/sop.md`. Do not use its policy content. |
| `core_engine/curator_agent.py` | "Autonomous" knowledge updater: asks Gemini to write a new Markdown rule and appends it to `knowledge_base/sop.md`; also inserts into `pending_objections`. | `psycopg`, `langchain_google_genai`, `langchain_core` | No module imports it. | Import-time LLM client; mutates the curated SOP file at runtime (the source of the two runtime-appended lines removed from `sop.md` during preparation). Risky pattern; study only as a cautionary example. |
| `core_engine/objections_manager.py` | Persists unresolved customer questions into `pending_objections` with status `pending`. | `psycopg` | No module imports it. | Uses `customer_query` / `proposed_reply` columns that do not match dashboard/analytics expectations (`objection_text`, `proposed_answer`); unverified schema. |
| `core_engine/follow_up_manager.py` | Compatibility facade exposing `scan_and_schedule_follow_ups()` which calls `followup.scheduler.check_and_run_due_campaigns()`. | `followup.scheduler` | No module imports it. | Superseded by `followup/scheduler.py`; kept as a thin compatibility reference. |
| `hitl/gatekeeper.py` | Gatekeeper: search `knowledge_base` for an approved answer, otherwise create a `hitl_actions` ticket and notify the admin. | `psycopg`, `hitl.notifier` | Imported/re-exported by `hitl/__init__.py`; **not called by any runtime entry point or graph node**. (Note: importing `hitl` package also executes `hitl.gatekeeper`, `hitl.notifier`, and `hitl.dispatcher`.) | The intended escalation flow is complete-looking but disconnected from customer ingress. `graph.gatekeeper_interceptor` is a pass-through. Treat as a design reference for wiring a real gatekeeper. |

### Scheduler class inside `run_polling.py`

`run_polling.py` defines a custom `AsyncIOScheduler` (lines 23–171) supporting
`add_job`, `start`, `pause_job`, `resume_job`, `modify_job`, `remove_job`, etc.
No code instantiates it: the job-queue registration that would schedule
`check_and_run_due_campaigns` is commented out (lines 183–184 and 284–289).
It is reference-only; the active scheduler path is the standalone
`followup/scheduler.py` loop, which is not deployed by `Procfile` or
`docker-compose.yml`.

---

## 2. Imported only by manual scripts or package re-exports

| Module | Imported by | Status |
| --- | --- | --- |
| `core_engine/follow_up_agent.py` | `test_followup.py` only | Manual-script-only Gemini follow-up copywriter with lazy client. Not on any application runtime path. |
| `analytics/email_reporter.py` | `test_email_dispatch.py` only (calls are not wired to a scheduler) | Executive email/report generator. `analytics/__init__` does not exist; importing the module also imports `analytics_agent` (import-time Gemini client). |
| `hitl/controller.py` | Not imported; run as `python -m hitl.controller` | Standalone admin-bot listener; not deployed in `Procfile`/compose. Operational surface with authorization gaps — see `convia-mapping.md` §4. |
| `hitl/cli_manager.py` | `app.py` (for `append_to_sop_file`, `save_to_knowledge_base`), plus standalone CLI | Operator console plus terminal utility; functions are live through `app.py`. |
| `hitl/dispatcher.py` | `app.py`, `hitl/__init__.py` | Dispatch helper; constructs `telegram.Bot` at import if token is set. |
| `followup/scheduler.py` | `run_polling.py` (import only; job commented out), `core_engine/follow_up_manager.py`, `followup/__init__.py`; standalone `python -m followup.scheduler` | Live only when run standalone. |

---

## 3. Manual integration scripts at repository root

These files are named `test_*.py` but are **not** automated tests. They are
manual scripts with real external side effects. They were given warning
banners in Phase 1 and are excluded from pytest discovery by `pytest.ini`
(`testpaths = tests`).

| Script | Side effects | Required isolation before running |
| --- | --- | --- |
| `test_campaign_agent.py` | Calls the paid Gemini API to generate a marketing campaign proposal. | Test API key/quota; no production data. |
| `test_email_dispatch.py` | Reads PostgreSQL metrics, calls paid Gemini, then sends a real SMTP email or writes `executive_report_preview.html`. | Isolated database + test SMTP inbox or unset SMTP to write a local preview only. |
| `test_followup.py` | Reads the latest booking from PostgreSQL, calls paid Gemini, sends a real Telegram message to that customer, and may insert into `follow_up_queue`. | Test DB and test customer chat only; never production. |
| `test_full_hitl_flow.py` | Inserts a pending row into `hitl_actions` and sends Telegram notifications with inline buttons to the configured admin chat. | Test DB and test admin bot/chat. |
| `test_hitl_alert.py` | Sends two Telegram messages to the configured admin chat. | Test admin bot/chat. |

> Never run any of these scripts against production credentials or data without
> explicit authorization. They were not executed during repository preparation.

---

## 4. Modules that remain live (not legacy)

For contrast, these modules are reachable from a runtime entry point and were
not classified as legacy:

- Entry points: `run_polling.py`, `graph.py`, `webhook/main.py`, `app.py`, `dashboard_app.py`, `read_lead.py`.
- Core: `config.py`, `core_engine/state_schema.py`, `core_engine/retriever.py`, `core_engine/booking_manager.py`, `core_engine/receipt_verifier.py`, `core_engine/placement_agent.py`.
- Support: `integrations/telegram_client.py`, `hitl/cli_manager.py`, `hitl/dispatcher.py`, `hitl/notifier.py`, `followup/campaign_agent.py`, `followup/campaign_manager.py`, `followup/broadcast_sender.py`, `analytics/metrics_engine.py`, `analytics/analytics_agent.py`.

Some of these are wired only into unwired entry points (for example
`followup/broadcast_sender.py` is reachable from `app.py` but approval checks
are missing). Wiring status is documented per component in
[`../architecture/02-component-architecture.md`](../architecture/02-component-architecture.md)
and [`../architecture/06-technical-analysis.md`](../architecture/06-technical-analysis.md).
