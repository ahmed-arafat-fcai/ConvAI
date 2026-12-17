# 06 — Technical Analysis

> This document explains every diagram, defines terminology, records assumptions and unknowns, and lists architectural weaknesses with evidence and mitigations. It reflects **static analysis of the repository only**; no process was started and no external service was contacted.

---

## 1. Diagram explanations

### 1.1 `01-system-overview.md`

| Diagram | What it shows | How to read it | Key takeaway |
| --- | --- | --- | --- |
| **System context** (flowchart LR) | Actors, seven runnable processes, shared library code, and five external services. | Solid bidirectional arrows are interactive channels; plain arrows are outbound dependencies. | Customer surface is Telegram only; operators use three different UIs; all processes share one database. |
| **Logical layers** (L1–L5) | Channel ingress, orchestration services, domain/state, integration adapters, external providers. | Read top→bottom as request flow. | Layering is conventional, not enforced: UI code issues SQL directly and orchestration imports helpers directly. |
| **Runtime topology** | What Docker Compose starts versus what must be launched manually. | Boxes inside "docker-compose" are automated; boxes in "Manual" are not in `docker-compose.yml` or `Procfile`. | Only `app.py` and `run_polling.py` are deployment-managed; webhook, admin bot, scheduler, dashboard, and email are operational afterthoughts. |
| **Condensed data flow** | Text, voice, and photo handling side by side. | Three independent lanes converging on PostgreSQL and Gemini. | Voice and receipt paths bypass conversation state; only receipts write back a flag. |

### 1.2 `02-component-architecture.md`

| Diagram | What it shows | How to read it | Key takeaway |
| --- | --- | --- | --- |
| **Dependency graph** | Import/use edges between entry points and modules. | Solid = used on a runtime path; dashed = imported but not exercised, or unwired. | Several modules (`engine`, `curator_agent`, `objections_manager`, `llm`, `follow_up_manager`) are dead relative to production. Two SOP files feed different subsystems. |

### 1.3 `03-business-workflows.md`

| Diagram | Workflow | Key decision shown | What is missing |
| --- | --- | --- | --- |
| WF-01 flowchart | Text qualification → booking | `stage == awaiting_deposit` and `booking_confirmed` gate the DB insert | No slot allocation, no staff confirmation, no escalation |
| WF-02 flowchart | Voice assessment | Parse success vs fallback | No state merge, fixed language/booking reference |
| WF-03 flowchart | Receipt verification | Validity → DB configured → duplicate → insert | No provider check, amount/recipient/ownership validation, fraud-signal evaluation |
| WF-04 two flowcharts | Designed HITL vs actual | Knowledge hit → auto-answer; miss → ticket | The designed path is never called by ingress |
| WF-05 tables | Three approval surfaces | Approve/edit/reject semantics | No enforcement of ordering, no dispatch status, global editing state |
| WF-06 flowchart | Campaign lifecycle | `require_hitl` sets status; sender ignores status | Approval is a record, not a gate; segment ignored |
| WF-07 steps | Reporting | SMTP complete vs preview file | No schedule, no escaping |
| Cross-cutting failure flowchart | Error handling | Generic apology / log | No retry, dead-letter, rollback, or alerting |

### 1.4 `04-sequence-diagrams.md`

| Sequence | Focus | Notable message(s) | Architectural insight |
| --- | --- | --- | --- |
| SQ-01 | Polling text happy path | `workflow.compile` **inside** handler; `create_booking` insert | State is durable, but per-request graph compilation and pool creation are wasteful |
| SQ-02 | JSON failure | `json.loads` fallback | Raw model output reaches customers; booking suppressed |
| SQ-03 | Voice | Synchronous `generate_content` | Blocks the shared event loop; results never reach the graph |
| SQ-04 | Receipt | `to_thread` + SELECT/INSERT | Non-blocking extraction, but non-atomic duplicate check |
| SQ-05 | Webhook | In-memory dedupe/session/locks | No durability; marks seen before processing |
| SQ-06 | Designed HITL | `process_customer_query` | Never invoked |
| SQ-07 | Streamlit approval | `UPDATE` then `dispatch` | Approve before delivery; failure leaves terminal state |
| SQ-08 | Admin-bot edit | Global `editing` lookup | Any admin text can resolve the latest ticket; admin bot sends to customer |
| SQ-09 | Campaign | No status check in `send_campaign_broadcast` | Approval bypass; `hitl_actions` used as mailing list |
| SQ-10 | Scheduler | `ready`/`scheduled` only | Default `pending_approval` campaigns never scheduled |
| SQ-11 | Reporting | Metrics → Gemini → SMTP/QuickChart | Manual, unescaped HTML |
| SQ-12 | Checkpoint reader | Hard-coded chat ID | Diagnostic only |

### 1.5 `05-database-architecture.md`

| Diagram | What it shows | How to read it | Key takeaway |
| --- | --- | --- | --- |
| **ER diagram** | Eight inferred tables plus logical relationships. | `||--o{` means one-to-many *by convention*; no FK exists. | `hitl_actions` is an accidental hub; `bookings` has no status/price; JSON links are not queryable. |
| **HITL state diagram** | Observed statuses and transitions. | `dispatched` is drawn but marked NOT IMPLEMENTED. | Delivery outcome is not represented in the state machine. |

---

## 2. Glossary

| Term | Definition in this project |
| --- | --- |
| **AgentState** | `TypedDict` describing the LangGraph conversation state (messages, lead, stage, flags, booking IDs, HITL placeholders, test fields). |
| **AsyncPostgresSaver** | LangGraph checkpointer that persists graph state to PostgreSQL, keyed by `thread_id`. |
| **Booking code** | `MK-` + four random digits generated by `generate_booking_code()`; used as the customer-facing reservation reference. |
| **CEFR** | Common European Framework of Reference for Languages; the voice prompt asks Gemini to classify A1–C1. |
| **Checkpoint** | Durable snapshot of `AgentState` per Telegram chat, stored in library-managed tables. |
| **Compose reply** | The single LLM node in the graph that produces the customer answer and stage transition. |
| **Deposit / down-payment** | The prepayment requested by the graph prompt: 25% of the course price to `<ESCROW_PAYMENT_NUMBER>` (Vodafone Cash / InstaPay). Contradicted by `sop.md` (50% deposit, card/bank). |
| **`fraud_detected`** | Receipt verifier result when the extracted `transaction_id` already exists in `receipt_transactions`. |
| **Gatekeeper** | Two different things: `graph.gatekeeper_interceptor` (no-op state recorder) and `hitl.gatekeeper.process_customer_query` (real escalation logic, never called). |
| **HITL** | Human-in-the-loop: operator review of AI-proposed answers or campaign copy. |
| **`hitl_actions`** | Review queue table; also acts as the broadcast recipient directory. |
| **LangGraph** | Graph orchestration library used to model the conversation as nodes/edges with checkpointed state. |
| **Lead** | A prospective student; represented as a free-form dict, not a table. |
| **`pending_approval`** | Campaign status created by default; no code transitions it to a sendable status. |
| **`pending_objections`** | Table intended for unresolved questions/objections; writers and readers disagree on columns. |
| **Placement test / voice test** | Asynchronous voice-note assessment producing a CEFR level and Arabic feedback. |
| **Polling worker** | `run_polling.py`; the primary Telegram ingress using long polling. |
| **Prompt injection** | Risk that customer text instructs the model to ignore its system prompt/SOP; no explicit defence in code. |
| **QuickChart** | External service that renders chart images from URL-encoded Chart.js configs for email. |
| **Receipt verification** | Here: Gemini image extraction + transaction-ID dedupe; *not* financial settlement. |
| **Segment** | Campaign audience label (`all`, `unbooked`, `cold_leads`); currently ignored by the recipient query. |
| **SOP** | Standard operating procedure. Two files: `knowledge_base/sop.md` (graph RAG) and `academy_sop.txt` (campaign/approval append target). |
| **Streamlit** | Python UI framework used for the operator console and BI dashboard. |
| **`thread_id`** | Telegram chat ID used as the LangGraph thread key and the customer identifier across tables. |
| **Webhook** | FastAPI alternative ingress, text-only, with in-memory state; not registered or deployed by the repo. |

---

## 3. Assumptions and unknowns

### 3.1 Assumptions made in this documentation

1. SQL strings accurately reflect the live schema; column names are treated as exact.
2. `created_at` columns have database defaults, since no insert supplies them (except note: none do).
3. `hitl_actions.id`, `knowledge_base.id`, and `broadcast_campaigns.id` are auto-incrementing keys because inserts use `RETURNING id`.
4. `input_payload` accepts both `jsonb` and text; the UI defensively handles both.
5. The Telegram chat ID is the only stable customer identity available to the system.
6. Gemini model IDs are valid in the target environment; no model catalogue was verified.
7. `venv/` contents are environment artefacts, not application code. The ChromaDB SQL files found there are not part of ConvAI.

### 3.2 Unknowns (cannot be resolved from the repository)

| # | Unknown | Why it matters | How to resolve |
| --- | --- | --- | --- |
| U-01 | Actual PostgreSQL schema, types, constraints, indexes | Many queries may fail or silently miscount | Dump schema (`pg_dump --schema-only`) |
| U-02 | Whether `UNIQUE(transaction_id)` / `UNIQUE(booking_id)` exist | Duplicate payment/booking risk | Inspect constraints |
| U-03 | LangGraph checkpoint table names/bootstrap | First-run failure or data loss on migration | Inspect DB; document `AsyncPostgresSaver.setup()` |
| U-04 | Whether `bookings.status` is populated externally | Dashboard funnel chart may be empty | Query distinct values |
| U-05 | Real `pending_objections` columns | Analytics query may error | Inspect table |
| U-06 | Deployment environment (Neon vs other), region, backups, connection limits | Reliability/latency | Platform configuration |
| U-07 | Whether Telegram webhook is registered anywhere | Webhook may be dead code | `getWebhookInfo` / ops config |
| U-08 | Whether the admin listener and scheduler run in production | HITL and campaigns may be inert | Process manager / uptime data |
| U-09 | Whether credentials previously stored in `.env.example` are still valid | Potential secret exposure if not rotated | Owner rotation through provider dashboards + secret scanning |
| U-10 | Model behaviour, latency, cost, quota | Operational cost and timeout risk | Load test with quota monitoring |
| U-11 | Whether customers consented to marketing messages | Legal/compliance exposure | Consent records (none in schema) |
| U-12 | Data retention and PII handling policy | Compliance exposure | Policy review |
| U-13 | Whether `nest_asyncio` is installed in runtime | Dashboard AI tab can crash | `pip freeze` in deployed image |
| U-14 | Why `APScheduler` is pinned but replaced by a custom class | Dead dependency / confusion | Dependency review |

---

## 4. Architectural weaknesses and risks

Severity: **C**ritical, **H**igh, **M**edium, **L**ow. "Wired" indicates whether the risk affects the normal runtime path today.

| ID | Severity | Risk | Evidence | Impact | Wired |
| --- | --- | --- | --- | --- | --- |
| R-01 | **C** | HITL escalation disconnected from ingress | `graph.py` gatekeeper sets `is_waiting_for_human=False`; `process_customer_query` only re-exported | Unknown/risky questions answered by LLM with no human review; policy and legal exposure | ✅ |
| R-02 | **C** | Receipt "verification" is extraction, not payment verification | `receipt_verifier.py`: no provider call, no amount/receiver/ownership check; inserts `verified` | Fraudulent or misdirected receipts can unlock bookings; revenue metrics overstated | ✅ |
| R-03 | **C** | Campaign approval is not enforced | `send_campaign_broadcast` ignores `status`; UI launches any saved ID; `get_target_leads` ignores segment/consent | Unapproved or non-compliant broadcasts to real users | ✅ |
| R-04 | **H** | Policy sources conflict | Graph prompt: 25% deposit to `<ESCROW_PAYMENT_NUMBER>`; `sop.md`: 50% deposit, card/bank; `engine.py` and `academy_sop.txt` add more variants | Customers receive contradictory commitments; disputes | ✅ |
| R-05 | **H** | No schema/migrations/contract tests | No `.sql` files; columns differ across modules (`pending_objections`) | Runtime failures, wrong metrics, unsafe deploys | ✅ |
| R-06 | **H** | Non-atomic receipt dedupe | `SELECT` then `INSERT` on autocommit; constraint unverified | Same transaction credited twice under concurrency | ✅ |
| R-07 | **H** | Approval committed before delivery | `app.resolve_action` updates `approved`, then dispatch; failure not rolled back | Lost customer replies with no retry queue | ✅ |
| R-08 | **H** | Webhook state in memory | `_seen`, `sessions`, `_chat_locks` module globals; `_seen` marked before processing | Lost messages/sessions on restart; duplicates or gaps across workers | 🟡 |
| R-09 | **H** | Global "editing" state in admin bot | `get_active_editing_action()` selects latest `editing` row regardless of operator/action; `TypeHandler(Update)` catches all text | Wrong answer sent to a customer; cross-ticket corruption | ✅ |
| R-10 | **H** | Broadcast audience includes unconsented users | Recipients = distinct `thread_id` in `hitl_actions`; no opt-out column/filter | Regulatory (anti-spam) exposure; account restrictions | ✅ |
| R-11 | **H** | Unescaped model/DB text in HTML | `dashboard_app` `unsafe_allow_html=True` with `areas_for_growth`/objections; `email_reporter` f-string with insights | Stored XSS in operator browser; email content injection | ✅ |
| R-12 | **M** | Per-request pool + graph compilation | `run_polling.handle_incoming_update` creates `AsyncConnectionPool` and compiles graph each update | Connection churn, latency, pool exhaustion under load | ✅ |
| R-13 | **M** | Blocking Gemini call in async voice path | `placement_agent.evaluate_voice_test` calls SDK synchronously | Event-loop stalls, delayed replies for all chats | ✅ |
| R-14 | **M** | No idempotency for polling updates | No update-ID dedupe in `run_polling.py` | Duplicate replies/booking attempts on Telegram retries | ✅ |
| R-15 | **M** | Voice results isolated and fixed | Hard-coded `الإنجليزية`, `VOICE-TEST`; no state merge | Personalisation impossible; analytics misattributed | ✅ |
| R-16 | **M** | Stage vocabulary drift | Three different stage sets; `completed` written but not declared | Analytics/state logic cannot rely on stage | ✅ |
| R-17 | **M** | Booking codes collide | 4 random digits (~10k space), no retry/unique guarantee | Duplicate booking references | ✅ |
| R-18 | **M** | Campaign send not resumable | `running` status with no checkpoint; no per-recipient rows | Stuck campaigns; unknown who received messages | ✅ |
| R-19 | **M** | Scheduler undeployed; default campaigns unschedulable | Job commented out; compose/Procfile omit scheduler; `pending_approval` never selected | Campaigns only run via manual UI click | ✅ |
| R-20 | **M** | Manual-only test scripts with real side effects | `test_followup.py` sends Telegram and inserts; tests hit live DB/Gemini | Accidental production mutation; no regression safety | ✅ |
| R-21 | **M** | No authentication/authorization | Streamlit apps and CLI have no login; admin bot relies on token secrecy | Any network user of port 8501 can approve/send campaigns | ✅ |
| R-22 | **M** | Credential-like values were previously present in `.env.example` | The template has been replaced with placeholders (not reproduced here). The owner must still rotate any credential that was shared in the old template — see `SECURITY.md`. | Secret leakage if old copies are redistributed | ✅ (sanitized; rotation is an owner action) |
| R-23 | **M** | Prompt injection / policy bypass | Customer text concatenated into message history; system prompt only instructs the model | Discounts, policy disclosure, unsafe commitments | ✅ |
| R-24 | **M** | Email report unscheduled and unverified | No job registration; `test_email_dispatch.py` manual; SMTP path untested | Executives may receive nothing | 🟡 |
| R-25 | **L** | Duplicated KB/SOP helpers | `controller.py` and `cli_manager.py` copy functions | Divergent behaviour over time | ✅ |
| R-26 | **L** | Dead modules and dead dependency | `engine`, `curator_agent`, `objections_manager`, `llm.py`; `APScheduler` pinned but unused | Maintenance confusion; larger attack surface | — |
| R-27 | **L** | `follow_up_queue` has no production writer | Only `test_followup.py` inserts | Dashboard section is effectively dead | ✅ |
| R-28 | **L** | Logging uses `print` widely | Multiple modules | No structured logs, correlation IDs, or alerting | ✅ |
| R-29 | **L** | Hard-coded chat ID | `read_lead.py` | Accidental data access in another environment | ✅ |
| R-30 | **L** | Deprecated `datetime.utcnow()` usage | `metrics_engine`, `dashboard_app` | Timezone ambiguity in reports | ✅ |

### 4.1 Security review summary

| Area | Finding |
| --- | --- |
| Authentication | None on Streamlit, CLI, or admin bot beyond token possession. |
| Authorization | No role model; any operator can approve, edit, reject, launch campaigns. |
| Input validation | Telegram text is inserted into LLM context verbatim; webhook Pydantic model is minimal. |
| Output handling | Model and DB text rendered as raw HTML in dashboard and email. |
| Secrets | `.env`-based; `.env.example` contains placeholders only; no secret manager. Credentials that were previously stored in the template must be rotated by the owner. |
| PII | Names, chat IDs, phone-like sender/receiver, and payment references stored unencrypted. |
| Prompt safety | System prompt forbids disclosure and out-of-policy answers, but there is no guardrail, output validation, or human gate. |
| Transport | Telegram/HTTPS and SMTP STARTTLS; database TLS depends on the connection string. |

---

## 5. Recommendations (ordered by risk reduction)

1. **Connect or remove HITL.** Call `process_customer_query` from the graph gatekeeper (or delete the claim), and introduce a confidence/risk rule. Define an SLA for pending actions.
2. **Replace receipt "verification" with a claim workflow.** Store receipts as `pending_review`, require operator approval or provider reconciliation, validate amount/receiver/booking ownership, and store `fraud_signals`. Add `UNIQUE(transaction_id)` and insert-on-conflict handling.
3. **Enforce campaign approval in the service layer.** Require `status IN ('ready','scheduled')` in `send_campaign_broadcast`, add `approved_by/approved_at`, store per-recipient delivery rows, add consent/opt-out and segment SQL.
4. **Introduce a schema contract.** Add versioned migrations, constraints, indexes, and a smoke test that runs every query against a disposable database.
5. **Unify policy.** Choose one authoritative SOP consumed by graph, campaigns, and HITL; delete or archive the duplicates. Align deposit percentage and payment destination.
6. **Harden ingress.** Add update-ID dedupe to polling, durable dedupe/session storage to the webhook, per-chat locks that work across replicas, and retries/timeouts around Gemini and Telegram.
7. **Fix state semantics.** Define one stage enum; validate model stage against it; persist `lead` and booking results from the webhook; merge voice results into `AgentState` and use the real booking code.
8. **Secure operator surfaces.** Add authentication/RBAC, escape all rendered HTML, and audit operator actions.
9. **Improve operability.** Structured logging with correlation IDs, health/readiness checks that verify DB and Gemini, metrics, alerting, graceful shutdown, and deployment definitions for every process that is meant to run.
10. **Build a test harness.** Mock Telegram, Gemini, SMTP, and PostgreSQL; convert the manual `test_*.py` scripts into isolated automated tests; add CI with secret scanning and dependency review.

---

## 6. Implemented vs missing — consolidated matrix

| Capability | Implemented | Wired | Notes |
| --- | :-: | :-: | --- |
| Telegram long polling for text/voice/audio/photo | ✅ | ✅ | `run_polling.py` |
| Telegram webhook (text only) | ✅ | 🟡 | Code exists; no registration/deployment |
| SOP keyword retrieval | ✅ | ✅ | Not embedding-based |
| Structured sales reply via Gemini | ✅ | ✅ | Prompt-driven JSON contract |
| Lead profile persistence | 🟡 | ✅ | Only inside LangGraph checkpoints |
| Booking row creation | ✅ | ✅ | No slot/price/status |
| Deposit receipt extraction | ✅ | ✅ | Not verification |
| Receipt duplicate detection | ✅ | ✅ | Race-prone; constraint unknown |
| Voice CEFR assessment | ✅ | ✅ | Fixed language/reference, blocking call |
| Voice-to-conversation state merge | 🔴 | — | Absent |
| Human escalation on unknown question | 🔴 | — | Gatekeeper is a stub |
| HITL review UI (web) | ✅ | ✅ | Direct SQL; no auth |
| HITL review (admin bot) | ✅ | 🟡 | Separate process, global editing state |
| HITL review (terminal) | ✅ | ✅ | No customer dispatch |
| Approved answer knowledge capture | ✅ | ✅ | Two divergent stores (`knowledge_base` + `academy_sop.txt`) |
| Campaign proposal generation | ✅ | ✅ | Gemini + `academy_sop.txt` |
| Campaign persistence | ✅ | ✅ | Creates approval ticket |
| Campaign approval enforcement | 🔴 | — | Sender ignores status |
| Campaign recipient segmentation | 🔴 | — | Parameter ignored |
| Campaign scheduling | ✅ | 🟡 | Scheduler exists, not deployed |
| Campaign delivery audit | 🔴 | — | Only aggregate `sent_count` |
| Multi-horizon metrics | ✅ | ✅ | Column contracts unverified |
| AI executive insights | ✅ | ✅ | 3 retries + fallback |
| Executive email | ✅ | 🟡 | Manual, unscheduled |
| BI dashboard | ✅ | 🟡 | Runtime compatibility unverified |
| Automated tests | 🔴 | — | Manual side-effecting scripts only |
| Schema migrations | 🔴 | — | None |
| Auth/RBAC | 🔴 | — | None |
| Observability | 🔴 | — | Logging/print only |

---

## 7. Evidence index

| Claim area | Primary evidence files |
| --- | --- |
| Graph topology and prompt | `graph.py` |
| Graph state shape | `core_engine/state_schema.py` |
| Polling routing and per-chat locks | `run_polling.py` |
| Webhook behaviour and in-memory caches | `webhook/main.py`, `integrations/telegram_client.py` |
| Retrieval algorithm | `core_engine/retriever.py`, `knowledge_base/sop.md` |
| Booking insert | `core_engine/booking_manager.py` |
| Voice pipeline | `core_engine/placement_agent.py`, `run_polling.py` |
| Receipt pipeline | `core_engine/receipt_verifier.py`, `run_polling.py` |
| HITL queue and notifications | `hitl/gatekeeper.py`, `hitl/notifier.py` |
| HITL operator surfaces | `app.py`, `hitl/controller.py`, `hitl/cli_manager.py`, `hitl/dispatcher.py` |
| Campaign lifecycle | `followup/campaign_agent.py`, `followup/campaign_manager.py`, `followup/broadcast_sender.py`, `followup/scheduler.py`, `app.py` |
| Analytics and reporting | `analytics/metrics_engine.py`, `analytics/analytics_agent.py`, `analytics/email_reporter.py`, `dashboard_app.py` |
| Configuration contract | `config.py`, `.env.example` (keys only; values not reproduced) |
| Deployment scope | `Dockerfile`, `docker-compose.yml`, `Procfile` |
| Legacy/unwired code | `core_engine/engine.py`, `core_engine/curator_agent.py`, `core_engine/objections_manager.py`, `core_engine/follow_up_agent.py`, `core_engine/follow_up_manager.py`, `llm.py` |
| Manual test side effects | `test_*.py` |
| Policy divergence | `knowledge_base/sop.md`, `academy_sop.txt`, prompt in `graph.py` |

---

## 8. Documentation limitations

- No runtime execution, database inspection, or external API call was performed.
- Column types and SQL behaviour are inferred from Python string literals.
- Arabic-language business copy and UI labels were read but are not reproduced in full.
- `.env.example` values were enumerated by key only and deliberately not copied into these documents.
- Diagram granularity is at module/function level; line-level control flow is covered in the workflow and sequence sections rather than repeated here.
