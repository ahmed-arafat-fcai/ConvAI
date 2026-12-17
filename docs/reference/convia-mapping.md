# CONVIA Mapping — What to Reuse, Study, or Implement Differently

> **Audience:** CONVIA engineers and architects.
> **Purpose:** Translate the ConvAI repository into actionable reference material
> for CONVIA without assuming that any ConvAI code is automatically suitable for
> CONVIA's target architecture.
> **Basis:** ConvAI source code and the as-built documents in
> [`../architecture/`](../architecture/). CONVIA's own architecture decisions
> are only known here to the extent they are reflected in this repository
> (CONVIA-branded LangGraph/Gemini sales flow, PostgreSQL persistence, Telegram
> channel). Where CONVIA has made a different decision, treat the items below as
> options to evaluate, not prescriptions.

---

## 1. Reusable Concepts and Patterns

| Concept | Where it appears in ConvAI | Why it is useful | Caveats before reuse |
| --- | --- | --- | --- |
| Typed conversation state + node graph | `core_engine/state_schema.py`, `graph.py` | Separates state contract from model calls; makes the conversation flow inspectable and testable. | State vocabularies diverge between `Stage` literal, graph prompt, and polling (`completed`). Define one validated enum per domain. |
| LLM returns a strict JSON contract, code performs side effects | `graph.py:compose_reply` | Keeps booking creation, reply text, and stage transition deterministic after the model response; parsing fallback prevents crashes. | Validate the stage against an allow-list and validate updates before side effects; the current code trusts any stage string. |
| Keyword/section retrieval from a Markdown SOP | `core_engine/retriever.py` | Zero-infrastructure baseline retrieval with an explicit "no match → full document" fallback; easy to test. | Arabic keyword lists are hard-coded; a real knowledge base needs versioning, language coverage, and relevance evaluation. |
| Deterministic post-processing around the model | `graph.py` (booking code and deposit instructions appended when stage is `awaiting_deposit`) | Ensures transactional details come from code/config, not model invention. | The side effect (`create_booking`) must be idempotent and driven by an explicit transition, not just a model-chosen stage. |
| HITL ticket queue with multiple operator surfaces | `hitl_actions` table; `app.py`, `hitl/controller.py`, `hitl/cli_manager.py`, `hitl/dispatcher.py` | The "unknown question → ticket → human approval → knowledge capture" loop is a strong reusable concept for safe escalation. | ConvAI wires it only partially (see section 4). Authorization, idempotency, and a single service layer are missing. |
| Approval-gated campaign model | `followup/campaign_manager.py` (`pending_approval` + `hitl_actions` row) | Shows how outbound marketing can be gated by human approval before sending. | Approval status is not enforced by the sender, and the audience query ignores the requested segment. |
| SQL metrics separated from LLM narrative | `analytics/metrics_engine.py`, `analytics/analytics_agent.py` | Numeric KPIs come from SQL; the model only writes narrative insights. Good separation for executive reporting. | No scheduler runs it, fallback text is fabricated if Gemini fails, and SQL column assumptions are unverified. |
| Provider-agnostic Telegram adapter for webhook ingress | `webhook/main.py`, `integrations/telegram_client.py` | Minimal FastAPI webhook with `/healthz`, update dedupe, secret-header check, and an isolated sender module. | Secret is optional; dedupe/sessions are in-memory; state updates from the graph are mostly discarded. |
| Postgres-backed conversation checkpoints | `run_polling.py` (`AsyncPostgresSaver`) | Durable per-chat conversation state keyed by Telegram chat ID. | Pool and graph are compiled per message; `setup()` is never called; schema bootstrap is undocumented. |
| Config centralization with fail-fast validation | `config.py` (`validate_environment`, `missing_environment`) | Simple, explicit environment contract; easy to test. | Many modules read env vars at import time instead of going through `config.py`, and secrets live in `.env`. |
| Offline test guard | root `conftest.py`, `tests/unit/` | Demonstrates how to test LLM/Telegram/DB integrations without credentials or external calls. | Added during repository preparation; not an original ConvAI pattern, but a reusable testing practice. |

---

## 2. Existing Implementations Worth Studying

These modules are the best reading material in the repository. "Worth studying"
does **not** mean "copy into CONVIA unchanged".

| Module | What to study | Known caveats |
| --- | --- | --- |
| `graph.py` | Six-layer prompt structure, last-6-message window, SOP injection, JSON parsing with raw-text fallback, stage/lead merge, deterministic deposit instruction append. | Gatekeeper is a pass-through; prompt policies conflict with `knowledge_base/sop.md`; model output is trusted for stage. |
| `run_polling.py` | Per-chat serialization with `asyncio.Lock`, message routing by media type (photo → receipt, voice/audio → placement, text → graph). | Creates `AsyncConnectionPool` and compiles the graph inside every message; scheduler job is commented out; voice path hard-codes English and `VOICE-TEST`. |
| `core_engine/retriever.py` | Simple scoring by section header/keyword plus full-document fallback. | Hard-coded Arabic keyword rules; `##` split only. |
| `core_engine/receipt_verifier.py` | Multimodal extraction prompt, strict JSON, transaction-ID dedupe query, insert with status; lazy Gemini client. | Marks extracted receipts `verified` without any payment-provider check; does not validate amount, receiver, or booking ownership; no DB uniqueness constraint shown. |
| `core_engine/placement_agent.py` | Voice-note → CEFR-style JSON evaluation and persistence shape. | Hard-coded model and `VOICE-TEST` booking id; synchronous SDK call inside async function; fabricated fallback text is persisted when Gemini fails. |
| `webhook/main.py` | Minimal async ingress with `update_id` dedupe, secret header check, per-chat lock, session dict. | Operationally unwired; in-memory state; dedupe marked before processing succeeds; only partial state copied back from graph. |
| `hitl/cli_manager.py`, `hitl/notifier.py`, `hitl/dispatcher.py` | Ticket resolution helpers, knowledge-base insert + `academy_sop.txt` append, Telegram inline-button notification payload. | Three operator surfaces diverge; no auth; customer delivery uses whichever bot token is configured. |
| `followup/campaign_agent.py`, `campaign_manager.py`, `broadcast_sender.py` | Campaign proposal prompt, persistence with HITL ticket, rate-limited sender loop, template `{name}` substitution. | Sender does not check approval status; recipient selection ignores `target_segment`; no consent/opt-out filter; campaign placeholder thread id can leak into dispatch logic. |
| `analytics/metrics_engine.py`, `analytics_agent.py`, `email_reporter.py` | Multi-horizon (daily/weekly/monthly) metrics SQL, LLM narrative prompt, HTML email template with QuickChart image URLs. | Schema mismatch risk; unscheduled; HTML values are now escaped in the email template (Phase 3 fix), but the dashboard relies on the same data assumptions. |
| `core_engine/booking_manager.py` | Short booking code format (`MK-####`) and insert shape. | Random 4-digit code without collision handling; persistence failure raises a generic error. |
| `app.py` | Streamlit operator console reading/writing PostgreSQL directly for HITL, campaigns, and knowledge. | No authentication; business logic embedded in UI handlers. |
| `dashboard_app.py` | Streamlit executive dashboard with async data fetch and Plotly charts; HTML output now escaped (Phase 3 fix). | No authentication; `unsafe_allow_html` still depends on all interpolations staying escaped; queries depend on unverified schema. |

---

## 3. Legacy Implementations – Reference Only

See [`legacy-modules.md`](legacy-modules.md) for the full inventory and
dependency evidence. Summary:

| Module | Why reference-only |
| --- | --- |
| `core_engine/engine.py` | Superseded single-node sales agent ("Maya") with its own prices, persona, and deposit policy; imported by no runtime entry point. |
| `llm.py` | Standalone `get_llm()` factory; main graph defines its own `get_llm()`. No importers. |
| `core_engine/curator_agent.py` | Auto-appends learned rules to `knowledge_base/sop.md` at runtime; not called from ingress; mutating a curated SOP is a risky pattern. |
| `core_engine/objections_manager.py` | Writes `pending_objections` with columns that do not match dashboard/analytics readers; no importers. |
| `core_engine/follow_up_agent.py` | Gemini follow-up copywriter used only by the manual `test_followup.py` script. |
| `core_engine/follow_up_manager.py` | Thin compatibility facade over `followup.scheduler`; no importers. |
| `AsyncIOScheduler` in `run_polling.py` | Custom in-process scheduler class; never instantiated; the job registration that would use it is commented out. |
| `hitl/gatekeeper.py` | Escalation gatekeeper exists and is exported by `hitl/__init__.py`, but no customer ingress or graph node calls it. |
| Root `test_*.py` scripts | Manual integration scripts with real side effects; reference for manual checks only, never for CI. |

Also reference-only for CONVIA **policy content**: `knowledge_base/sop.md`
contains sample academy-specific pricing/schedule policy, and `graph.py` embeds
a different deposit policy. Neither should be copied as CONVIA business truth.

---

## 4. Incomplete or Unwired Components

| Component | Observed gap | Evidence |
| --- | --- | --- |
| HITL escalation in the customer flow | `gatekeeper_interceptor` only records the latest message and always routes to `compose_reply`; it never calls `hitl.gatekeeper.process_customer_query`. HITL exists only as DB tickets created manually or by campaign save. | `graph.py:gatekeeper_interceptor`, `route_after_gatekeeper`; `03-business-workflows.md` WF-04. |
| Receipt verification | Status `verified` means "model extracted fields and transaction id was not already in the table". No provider confirmation, no amount/receiver/booking-owner match, no fraud-signal handling. | `core_engine/receipt_verifier.py`; `03-business-workflows.md` WF-03. |
| Campaign approval and consent | UI can launch a `pending_approval` campaign; `send_campaign_broadcast` never checks status; `get_target_leads` ignores `target_segment` and selects from `hitl_actions` with no consent/opt-out data. | `app.py`, `followup/broadcast_sender.py`, `followup/campaign_manager.py`. |
| Voice assessment | Polling always passes target language `"الإنجليزية"` and `booking_id="VOICE-TEST"`; results are saved to `placement_evaluations` but not merged into the graph/checkpoint state. | `run_polling.py:230-245`; `core_engine/placement_agent.py`. |
| Admin bot authorization | `hitl/controller.py` handles callbacks/edits from any chat that can reach the admin bot token; there is no sender allow-list; `send_response_to_customer` sends customer replies through the admin bot application's bot. | `hitl/controller.py`. |
| Streamlit authentication | `app.py` and `dashboard_app.py` have no login/role checks; anyone who can reach the port can read/write operator actions. | `app.py`, `dashboard_app.py`; `06-technical-analysis.md` R-21. |
| Webhook secret and durability | `TELEGRAM_WEBHOOK_SECRET` is optional; in-memory `_seen`/`sessions`; graph output mostly discarded; not registered/deployed anywhere. | `webhook/main.py`; `06-technical-analysis.md`. |
| Database schema and migrations | No DDL/migration files; columns referenced by different modules disagree (e.g., `pending_objections`: `customer_query`/`proposed_reply` vs `objection_text`/`proposed_answer`); checkpointer tables assumed to exist. | `05-database-architecture.md`; source SQL. |
| Connection pool and graph compile lifecycle | `run_polling.py` opens a new `AsyncConnectionPool` and recompiles `workflow` for every incoming update inside the handler. | `run_polling.py:196-199`. |
| Checkpointer initialization | `AsyncPostgresSaver.setup()` is never called; checkpoint schema bootstrap is undocumented. | `run_polling.py`, `read_lead.py`. |
| Import-time client construction | `genai.Client` is created at import in `placement_agent.py` and `analytics_agent.py`; `telegram.Bot` in `followup/broadcast_sender.py`, `hitl/dispatcher.py`; `ChatGoogleGenerativeAI` in `curator_agent.py`/`engine.py`. Importing these packages requires valid-shaped env values and couples startup to config. | module top levels. |
| Logging and PII | Many `print()` calls include customer names, questions, and identifiers; `logger.exception` paths may include provider errors. No structured logging/redaction. | repository-wide; `06-technical-analysis.md` security review. |
| Follow-up queue and email scheduling | `follow_up_queue` is read by the dashboard but only written by the manual `test_followup.py`; `send_daily_executive_email` has no scheduled caller; polling scheduler job is commented out; compose/Procfile omit scheduler, webhook, admin listener. | `run_polling.py`, `test_followup.py`, `analytics/email_reporter.py`, compose/Procfile. |
| Policy consistency | Graph prompt: 25% deposit via Vodafone Cash/InstaPay; `knowledge_base/sop.md`: 50% deposit via card/bank; `engine.py`/`academy_sop.txt` add variants; stage vocabularies also diverge. | `03-business-workflows.md`, `06-technical-analysis.md` R-04. |
| `pending_objections` / analytics column contract | Writers and readers use different column names; live schema unverified. | `05-database-architecture.md` §2.8, §6. |

---

## 5. Missing Capabilities

| Capability | Why it matters | Current ConvAI state |
| --- | --- | --- |
| Payment/provider verification and reconciliation | Receipt images are not proof of settlement. | Missing; only model extraction + local duplicate check. |
| Consent, opt-out, suppression list, and audience definition | Outbound campaigns without consent are a legal/compliance and trust risk. | Missing; recipient query uses `hitl_actions` thread ids. |
| Authentication, authorization, RBAC, audit log | Operator UIs/admin bot can change state with no identity or role; no who-changed-what trail. | Missing; only token secrecy. |
| Database migrations, constraints, indexes | Reproducible deployment and data integrity (e.g., unique transaction id) require versioned schema. | Missing; raw SQL only. |
| Durable idempotency and distributed locking | Webhook retries / multiple workers need shared state. | In-memory dicts/sets and process-local locks only. |
| Structured logging, tracing, metrics, alerting | Needed to operate async bots and LLM costs. | Mostly `print()`; `/healthz` is static. |
| Secret management | `.env` files and baked-in credentials are hard to rotate and audit. | `.env` only; template now sanitized. |
| Input/output safety | Prompt injection and unsafe rendering are live risks. | No guardrails; email/dashboard escaping added in Phase 3; webhook validation minimal. |
| Schema/bootstrap automation for checkpoints | Polling state depends on LangGraph tables existing. | `setup()` never called; no migration assets. |
| Test coverage for UI, DB, and manual flows | Regression safety for operator surfaces and SQL. | 40 offline unit tests added; UI/SQL/integration uncovered. |
| Background job deployment | Campaigns and reports need a reliable runner. | Commented-out job, standalone loop only, absent from compose/Procfile. |
| Media validation (size/type/MIME) | Voice and photo paths download arbitrary sizes and assume MIME types. | Missing. |
| Localization/policy configuration | Hard-coded Arabic strings, language names, prices, and stage labels. | Hard-coded in prompts and modules. |

---

## 6. Lessons to Apply Differently in CONVIA

1. **Make deterministic gates authoritative.** Treat LLM output as an
   untrusted proposal: validate stage names against one enum and drive side
   effects from validated transitions with idempotency keys, not from a raw
   `stage` string in JSON.
2. **One policy source, versioned.** Do not repeat pricing, deposit rules, or
   stage labels in prompts, SOP files, and legacy agents. Keep policy in a
   single versioned store that prompts retrieve from.
3. **Separate "submitted" from "verified" for payments.** Never mark a
   receipt `verified` from OCR/extraction alone. Model states should be
   `submitted → provider_confirmed / rejected`, with amount, receiver, and
   ownership checks and a DB uniqueness constraint on provider reference ids.
4. **Model consent and audience as first-class data.** Campaign recipients
   should come from an explicit, auditable query honoring segment, opt-out,
   suppression, and rate limits — not distinct `thread_id`s from a HITL table.
5. **Enforce approval in the service layer.** A `pending_approval` status is
   meaningless unless every send path checks it and transitions are recorded.
6. **Authenticate and authorize at the boundary.** Put authentication/RBAC in
   front of Streamlit apps and admin-bot handlers, allow-list admin identities,
   and keep sender bots separate (do not send customer replies through the admin
   bot token).
7. **Build schema and migrations first.** Version SQL migrations, add unique
   constraints (e.g., `receipt_transactions.transaction_id`), align writer and
   reader column names, and explicitly bootstrap LangGraph checkpoint tables.
8. **Create long-lived resources once.** Open the DB pool and compile the graph
   at process startup (FastAPI lifespan / PTB post_init), inject clients, and
   never construct pools/clients at import time or per message.
9. **Design durable ingress.** Persist webhook dedupe and session state in a
   shared store, require the webhook secret in non-local environments, and copy
   the full graph result into state.
10. **Treat rendered content as untrusted.** Escape HTML at the edge (as done
    for the email template and dashboard interpolation in Phase 3) and keep
    model/database text out of raw HTML contexts.
11. **Log safely and observably.** Replace `print()` with structured logging,
    redact PII/identifiers, and add real readiness/liveness checks that test DB
    and model dependencies.
12. **Test with isolation by default.** Reuse the offline guard/dummy-env/fake
    client pattern from `conftest.py` and `tests/unit/` so CI never needs
    credentials or external services; add integration tests against a disposable
    database separately.
13. **Reuse ideas, not assumptions.** ConvAI's Egyptian-Arabic academy tone,
    Telegram-first UX, and Markaz-specific rules are context, not CONVIA
    requirements. Re-evaluate every pattern against CONVIA's own architecture
    decisions.
