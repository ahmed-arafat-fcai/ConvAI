# ConvAI — Deep Technical Assessment (Phase 0)

- **Assessment date:** 2026-12-17
- **Scope:** Entire repository at `D:\Desktop\Wagihni Project\ConvAI` (source, configuration templates, tests, documentation, deployment files).
- **Method:** Static inspection of every first-party Python module, tests, configuration, Docker/CI files, and architecture documents; execution of the existing offline test suite; baseline micro-benchmarks (`performance-baseline.json`). No production database, Telegram API, Gemini API, SMTP server, or cloud account was contacted. Local `.env` and local `academy_sop.txt` were not modified or printed.
- **Baseline verification:** `40 passed, 0 failed, 0 skipped, 15 warnings` (`venv\Scripts\python.exe -m pytest -q`). Docker (`docker`) and PostgreSQL client (`psql`) are unavailable in this environment; database and container checks are therefore static or fake-backed during this engagement.

---

## 1. Executive assessment

ConvAI is a working single-tenant conversational sales assistant for a language academy. Its core capabilities exist: Telegram ingestion (polling and webhook), a two-node LangGraph sales graph, PostgreSQL checkpointing, a receipt-image extractor, a voice level evaluator, a HITL callback bot and CLI, campaign management, and two Streamlit operator surfaces. The prior repository-preparation work genuinely improved hygiene: `.env` is ignored, tests are offline-guarded, webhook deduplication exists, and basic SQL parameters are used.

However, the application is **not yet a reliable or secure production system**. The most serious findings are not cosmetic:

1. **False financial truth:** `receipt_verifier.py` persists an AI image extraction as `status='verified'` and the polling handler advances the conversation to `completed`/`deposit_confirmed=True` without any payment-provider confirmation. Revenue dashboards sum that same unverified status.
2. **Unwired safety controls:** the gatekeeper node is a pass-through; human escalation is not connected to customer ingress; campaign execution bypasses approval state; broadcasts ignore segment and consent; admin bot handlers do not check whether the sender is an authorised administrator.
3. **Unsafe configuration defaults:** webhook authentication is optional unless a secret is set; Streamlit interfaces have no authentication; production safety depends on memory of environment variables rather than validated settings.
4. **Operational fragility:** polling opens a new connection pool and compiles the graph for every message; async paths call synchronous database drivers; several clients are created at import time; a scheduler is written but disabled; no migration artifacts exist.
5. **Unreliable metrics and inconsistent state:** three incompatible stage vocabularies exist; `pending_objections` has conflicting writer/reader columns; legacy PDF/README claims and architecture docs describe components that are not wired; `sop.md` carries concrete business policy while local runtime `academy_sop.txt` is excluded from Docker.

The architecture should be modernised as a **modular monolith** with explicit domain, application-service, AI, persistence, integration, security, and interface boundaries. A distributed microservice split is not justified at this size.

---

## 2. Backend assessment

### 2.1 Module boundaries and responsibilities

| Area | Modules | Observed responsibility | Assessment |
| --- | --- | --- | --- |
| Ingress | `run_polling.py`, `webhook/main.py` | Receive Telegram updates, route text/photo/voice, persist state, send replies | Business, transport, persistence, and AI orchestration are mixed in handlers. Two ingress implementations have different state models (Postgres checkpoint vs process memory). |
| Conversation | `graph.py`, `core_engine/state_schema.py`, `core_engine/engine.py`, `llm.py` | LangGraph sales flow, prompt, stage updates, booking creation | `graph.py` is the real flow; `engine.py` and `llm.py` are parallel/legacy implementations. Prompt text is inline in Python. `state_schema.py` uses `Literal` stages that differ from the prompt and handlers. |
| Domain helpers | `core_engine/booking_manager.py`, `receipt_verifier.py`, `placement_agent.py`, `retriever.py` | Booking, receipt, voice evaluation, SOP lookup | Each owns its SQL, env loading, and provider client. There is no service/repository boundary. |
| HITL | `hitl/gatekeeper.py`, `controller.py`, `notifier.py`, `dispatcher.py`, `cli_manager.py` | Create approval tickets, notify admins, resolve, dispatch, update KB/SOP | Workflow is split across four independent resolution implementations with inconsistent status handling and no transition guard or authorization. |
| Campaigns | `followup/campaign_manager.py`, `broadcast_sender.py`, `scheduler.py`, `campaign_agent.py` | Draft campaigns, request approval, send broadcasts, run due jobs | Import-time `Bot`, approval ticket is never linked to execution, no consent/opt-out, no per-recipient result table, scheduler disabled in main process. |
| Analytics | `analytics/metrics_engine.py`, `analytics_agent.py`, `email_reporter.py`, `dashboard_app.py` | Aggregate metrics, LLM insight, HTML email, dashboard | Unverified receipts counted as revenue; 8 sequential queries; import-time Gemini client; fallback insight fabricates confident business commentary; `dashboard_app.py` executes DB reads at import. |
| UI | `app.py`, `dashboard_app.py` | Operator HITL/campaign/KB console and BI dashboard | No authentication; direct SQL in UI; UI calls dangerous services directly; sidebar says "live DB" without readiness state. |
| Integrations | `integrations/telegram_client.py` | Async Telegram send | Reasonable small adapter, but creates a new HTTP client per call, prints to stdout on error/mock, and reads module-level global config. |

**Root cause:** the project grew feature-by-feature with scripts as the primary composition root. There is no application container, no shared domain vocabulary, and no rule that transport code may not own business logic.

### 2.2 Configuration and secrets

- `config.py` reads environment variables at import time and autoloads `.env`. It is a module of globals, not typed settings. Several modules bypass it and call `os.getenv` themselves (`placement_agent.py`, `campaign_agent.py`, `metrics_engine.py`, `email_reporter.py`, `app.py`, `dashboard_app.py`, `controller.py`, and others).
- `validate_environment()` only checks three keys (`TELEGRAM_BOT_TOKEN`, `GOOGLE_API_KEY`, `POSTGRES_DB_URL`). It does not validate webhook secret, admin bot token/chat, escrow identifier, session credentials, URLs, or enum values.
- `.env.example` is missing optional keys used in code (`GEMINI_ANALYTICS_MODEL` and new security/runtime variables to be introduced).
- Existing `.env` lacks `ESCROW_PAYMENT_NUMBER`, `LEAD_THREAD_ID`, `LLM_TEMPERATURE`, `TELEGRAM_WEBHOOK_SECRET`; the app silently falls back to placeholder escrow value and an unauthenticated webhook.

**Root cause:** configuration is treated as ambient process state rather than an explicit validated dependency.

### 2.3 Async/sync consistency and resource lifecycle

- `run_polling.py::handle_incoming_update` creates `AsyncConnectionPool` and calls `workflow.compile(checkpointer=...)` for **every message**, then closes the pool. This defeats pooling and checkpoint reuse and adds tens of milliseconds plus connection churn per turn.
- `placement_agent.evaluate_voice_test` is `async` but calls synchronous `client.models.generate_content`, blocking the event loop. It also constructs a Gemini client at import.
- `analytics_agent` constructs a Gemini client at import and sleeps synchronously inside retries with bare `print`.
- HITL, campaign, dispatcher, and controller modules use synchronous `psycopg.connect` inside async functions or via `asyncio.to_thread`, with no pool, statement timeouts, or transaction boundaries beyond `autocommit`.
- `hitl/notifier.py`, `hitl/dispatcher.py`, `followup/broadcast_sender.py` create `telegram.Bot` instances at import time.
- `core_engine/engine.py`, `core_engine/curator_agent.py`, and `llm.py` create LangChain model objects at import time.

**Root cause:** no application lifespan ownership for pools, clients, or compiled graphs; no rule against import-time side effects.

### 2.4 Error handling, idempotency, and state

- Webhook deduplication/`sessions`/`_chat_locks` are process-local, unbounded in principle, and lost on restart. Dedupe is only checked before processing; no idempotency key is persisted.
- `webhook/main.py` uses a busy-wait `while chat_id in _chat_locks: await asyncio.sleep(0.3)` and stores whole `AgentState` dicts in memory. A crash loses conversation history; concurrent replicas diverge.
- Polling relies on LangGraph checkpoints, so it and the webhook have different durability and state semantics.
- Errors are frequently swallowed with `print` (placement persistence, HITL knowledge writes, email send, analytics, campaign errors) and user-facing messages sometimes leak low-level cause or fabricate success.
- Booking codes use `random.choices` over 4 digits with no uniqueness retry. Receipt dedupe uses `SELECT` then `INSERT` without relying on a unique constraint. HITL status updates are last-write-wins with no transition checks.

**Root cause:** no explicit workflow/state machine layer, no transaction/idempotency conventions, and no persistence contract for dedupe or jobs.

---

## 3. AI assessment

### 3.1 LangGraph orchestration

- State graph has two nodes: `gatekeeper_interceptor` → `compose_reply` → `END`.
- `gatekeeper_interceptor` only records the latest human message and always returns `is_waiting_for_human=False`; `route_after_gatekeeper` is dead code and not registered as a conditional edge. HITL is not connected.
- `compose_reply` does retrieval, builds a six-layer prompt, calls the LLM, strips code fences, parses JSON, updates lead/stage, may create a booking, and appends payment instructions. It is a single high-responsibility node.
- No checkpointer is passed by the webhook path; polling compiles a new graph with a checkpointer per message.
- No typed structured-output validation; invalid JSON silently falls back to raw model text as the customer reply while keeping prior stage.

### 3.2 Prompt design and model routing

- Prompt is an inline Python f-string with customer-controlled `lead` values (JSON-serialised) inserted into the system prompt. This is a prompt-injection surface: model-proposed lead updates can inject instructions, and retrieved SOP text is inserted without treating it as untrusted.
- Prompt stage list (`qualifying | assessing | negotiating | awaiting_deposit | booked`) disagrees with `state_schema.Stage` (`new | qualifying | answering | objection | booking | booked | escalated`) and polling writes `completed`.
- Model name is hard-coded in several modules (`gemini-3.6-flash`) and configurable in others (`config.LLM_MODEL`, `GEMINI_ANALYTICS_MODEL`), with no central routing by task, no fallback provider, no unified timeout/retry, and no token/cost tracking.
- `core_engine/engine.py` (Maya persona), `llm.py`, and `curator_agent.py` duplicate or conflict with the active Karim prompt in `graph.py`.

### 3.3 Retrieval / RAG and memory

- Retriever splits on `##` headings and uses Arabic keyword boosts plus word overlap. Works for a small SOP; no embeddings, no chunking metadata, no dedupe/freshness, no source attribution, no evaluation dataset, and re-reads/re-parses the file per call.
- Unmatched queries return the **entire SOP**, increasing prompt size and injecting irrelevant policy.
- `retriever.SOP_FILE` points at `knowledge_base/sop.md`, which currently contains concrete business policy; `academy_sop.txt` is used by HITL/campaign modules instead. Two divergent knowledge sources exist, and the DB `knowledge_base` table is never read by the conversation graph.
- Memory is limited to last six messages in the prompt and checkpointed full state. No summarisation, PII minimisation, retention policy, context-token budgeting, or cross-channel consistency.

### 3.4 Specialised AI tasks

| Task | Implementation | Main gaps |
| --- | --- | --- |
| Receipt extraction | Gemini image → JSON → insert `'verified'` | Extraction treated as payment confirmation; no provider port; fraud signals not persisted; images typed always `image/jpeg`; duplicate race; no amount/receiver validation against booking. |
| Voice evaluation | Sync Gemini audio call, hard-coded `audio/ogg` and English | No MIME detection, no language from lead, fabricated encouraging fallback inserted into DB as valid level, blocking call in async path, booking id `VOICE-TEST`. |
| Campaign copy | Sync Gemini JSON generation | Import-time client not used; prompt includes private `academy_sop.txt`; fallback uses raw response text; no structured validation of segment; bypassable approval. |
| Analytics insight | Sync Gemini with 3 retries | Import-time client; fallback invents business claims; 3 sequential sync calls in async function; metrics include unverified revenue. |
| Follow-up copy | Sync Gemini via `to_thread`? (actually direct sync in async) | Sync SDK call in async function; weak fallback; no opt-out check. |
| Curator | LLM writes directly to `sop.md` | Unwired autonomous policy modification; no approval; could inject knowledge. |

### 3.5 AI evaluation

There is no evaluation dataset, rubric, structured-output validity suite, retrieval relevance test beyond three section-selection tests, escalation evaluation, cost/token/latency tracking, or prompt regression testing. Existing tests only cover graph JSON parsing/booking and receipt extraction branches with fakes.

**Root cause:** AI calls are embedded in feature modules rather than routed through a gateway with versioned prompts, validated outputs, and measurable evaluation.

---

## 4. Database assessment

There is **no SQL schema, migration runner, or DDL file** in the repository. All schema knowledge comes from SQL strings. The prior database architecture document already documented inferred tables and missing constraints; this assessment confirms those gaps and adds lifecycle findings.

### 4.1 Observed schema contracts

- `bookings(booking_id, thread_id, customer_name, target_language, preferred_slot)` — dashboard also expects `status` and `created_at`; no status is ever written.
- `receipt_transactions(transaction_id, booking_id, thread_id, amount, sender_account, receiver_account, payment_method, status)` — `status='verified'` inserted for AI extraction; dashboard/metrics filter on it.
- `placement_evaluations(id implied, thread_id, booking_id, target_language, assessed_level, strengths, areas_for_growth, feedback_summary, created_at implied)` — fallback rows persisted.
- `hitl_actions(id, action_type, thread_id, customer_name, input_payload, proposed_response, final_response, status, resolved_at, created_at implied)` — used as both approval queue and customer contact directory; campaign uses synthetic `thread_id='campaign_broadcast'`.
- `knowledge_base(id implied, topic, question, approved_answer, source)` — only HITL/UI read/write; not connected to graph.
- `broadcast_campaigns(id, campaign_name, target_segment, message_template, scheduled_at, status, sent_count)` — no approval columns, no failed count, no timestamps.
- `follow_up_queue(thread_id, campaign_type, lead_name, target_language, generated_message, status, created_at)` — no production writer.
- `pending_objections` — writers use `customer_query/proposed_reply/status`; metrics/dashboard read `objection_text/frequency/proposed_answer`; both sides cannot be satisfied by the observed writer schema.
- LangGraph checkpoint tables are library-managed and not bootstrapped or documented; live conversation state exists only there for polling.

### 4.2 Transactions, constraints, indexes, pools

- Only `save_campaign` uses one transaction across two writes. Booking/placement/receipt/metrics use one-shot autocommit connections; HITL updates use explicit commits on raw sync connections.
- No evidence of primary keys beyond assumed `booking_id`/`transaction_id`, no foreign keys, no unique constraints, no `CHECK` constraints, no indexes on FK/time/status columns.
- Duplicate receipt check and booking code generation are race-prone. No optimistic locking/claiming for HITL resolution or campaign execution.
- Non-pooled connections in most modules; per-message pool creation in polling; no configured statement timeout or pool sizing.
- Metrics executes eight aggregate queries sequentially with overlapping scans; dashboard loads five whole tables with `SELECT *` into pandas on every cache miss.
- PII (Telegram IDs, names, phone/account numbers extracted from receipts) is stored in plaintext with no retention, minimisation, or classification. Receipt extraction can store sender/receiver account numbers and full model-extracted data is not separated into a minimal verified record.

**Root cause:** schema evolved ad hoc through SQL strings; no migration ownership, no repository layer, no data-lifecycle policy.

---

## 5. Security assessment

| Control area | Finding | Severity |
| --- | --- | --- |
| Authentication | No authentication on Streamlit control center or dashboard. Admin bot handlers accept updates from any chat/user. Admin API/CLI rely on possession of bot token/DB URL. | Critical/High |
| Authorization | No role model. Any handler can approve/reject/edit HITL actions and trigger broadcasts. Campaign approval can be bypassed with `require_hitl=False`. | Critical |
| Payment integrity | AI extraction is stored/displayed as `verified`; no provider confirmation, amount/recipient validation, or manual four-eyes step. | Critical |
| Webhook | Secret check is optional; compared with `!=` rather than constant-time; all other routes unauthenticated; no body-size limit, rate limit, or CORS policy. | High |
| Secrets/config | Ambient env vars; no validation that webhook secret/admin credentials exist in production; local `.env` is missing several keys (owner action needed); prior exposed credentials still require owner rotation. | High |
| Input validation | Pydantic only wraps webhook `update_id`/`message` as loose dicts. HITL callback data is split without validation; CLI/UI inputs unbounded; campaign copy/segment unvalidated. | High |
| Injection | SQL uses parameters (good), but dynamic `ILIKE` patterns accept `%`/`_` and are unescaped; HTML in admin alerts composes customer text into `parse_mode="HTML"` without escaping; email template correctly escapes model text but chart URLs call an external image service. Prompt injection surfaces exist via lead JSON, retrieval, and inbound text. | High/Medium |
| XSS/CSRF | Dashboard/operator HTML mostly escapes dynamic values, but UI has no auth/CSRF model because it is not session-protected; Streamlit widgets act as the operator boundary. API CORS unspecified. | Medium |
| Sessions | Webhook sessions are process-local dicts with no expiry/limits; no admin session concept exists. | Medium |
| File uploads | Telegram image bytes go straight to Gemini with fixed `image/jpeg`; no size/type validation. Voice bytes fixed `audio/ogg`; no size/MIME validation. | High |
| Logging/PII | Many `print` calls output names, thread IDs, level results, campaign counts, and raw exception text; no structured logging, redaction, request correlation, or audit log. | High |
| Dependency vulnerabilities | Dependencies are pinned; no automated audit exists locally/CI. `python-jose`, `passlib`, etc. are not used; new code should stay on installed, current libraries (pydantic 2.13, FastAPI 0.141, psycopg 3.3, bcrypt 5, tenacity 9). `pip-audit` is unavailable offline; CI should add an audit step. | Medium |
| AI security | System prompt interpolates untrusted lead data; retrieved SOP is not fenced; tool/agent permissions are implicit; `curator_agent` can rewrite policy without approval; model output can set `stage` arbitrarily. | High |
| Admin notifications | HTML mode with unescaped customer names/questions; action callbacks trust `action_id` without checking admin identity or action state. | High |
| Data retention | No retention or deletion mechanism; PII and unverified receipt data retained indefinitely. | Medium |

**Root cause:** security was treated as a deployment concern (keep tokens in env) rather than an application property with server-side identity, policy enforcement, validation, and audit.

---

## 6. Performance and scalability assessment

### 6.1 Observed expensive/blocking operations

1. Per-message `AsyncConnectionPool` creation + `AsyncPostgresSaver` + `workflow.compile` in polling (pool/connection churn; ~24 ms compile baseline alone plus TLS/handshake cost to remote DB).
2. Synchronous `psycopg.connect` and synchronous provider SDK calls inside async handlers, blocking the event loop during network waits.
3. Retrieval reads and regex-splits SOP file on every turn; fallback returns whole document, inflating prompt tokens.
4. Webhook sends replies with a fresh `httpx.AsyncClient` per Telegram call and busy-waits on a process-local lock; no connection reuse.
5. Analytics executes eight sequential SQL queries and the dashboard loads five full tables with `SELECT *`.
6. Notifier/dispatcher/campaign sender create/use unmanaged clients; no batching or retry/backoff; campaign send sleeps between each message even when bot is absent.
7. No caching of compiled graph, retrieval index, or metrics; no background queue for post-response work (persistence, notifications, campaign delivery).

### 6.2 Baseline measurements (offline, in-process fakes)

From `docs/modernization/performance-baseline.json` (Python 3.14.0, Windows 10):

| Benchmark | Runs | Median | p95 |
| --- | --- | --- | --- |
| SOP retrieval (31-section generic doc) | 200 | 1.501 ms | 2.628 ms |
| `graph.compose_reply` (fake LLM, monkeypatched retrieval) | 100 | 2.404 ms | 3.865 ms |
| `graph.workflow.compile()` | 30 | 23.982 ms | 25.993 ms |
| Webhook `/telegram/webhook` in-process (fake workflow/send) | 80 | 8.533 ms | 10.930 ms |

These do not measure external provider/DB latency; they establish local CPU/IO overhead and will be compared after modernisation. Real DB/LLM latency is dominated by network and is outside offline measurement. Actual per-message DB pool + compile overhead is structurally worse than these figures and must be removed.

### 6.3 Scalability constraints

- Webhook state, dedupe, locks, and rate-limiting are single-process only.
- Polling uses one bot process with a shared `USER_LOCKS` map and creates resources per update.
- Campaign scheduler disabled in polling `main`; `followup/scheduler.py` is a bare infinite loop with no claim/lock, so multiple workers would double-send.
- No worker separation, graceful shutdown hooks, health/readiness checks, or backpressure.
- LangGraph checkpoints provide persistence but require pool ownership and schema bootstrap.

**Root cause:** no explicit lifecycle/state ownership; synchronous scripts embedded in async services.

---

## 7. UI and API assessment

### 7.1 API

- Only `/healthz` and `/telegram/webhook`. No versioned API, request/response schemas beyond loose dicts, consistent error envelope, auth endpoints, admin/operator endpoints, pagination/filtering, or OpenAPI documentation of domain contracts.
- `/healthz` reports healthy regardless of DB/provider configuration. No readiness or liveness distinction.
- Webhook ignores photos/voice/non-text messages silently (returns `empty_text_or_chat`), while polling handles them, so channels are behaviourally inconsistent.
- No request tracing, rate limits, size limits, or security headers.

### 7.2 Streamlit interfaces

- `app.py` mixes rendering, SQL, HITL resolution, dispatch, campaign execution, KB writes, and file append in one module. It has no auth, no error envelope, and direct DB access.
- `dashboard_app.py` executes queries at module import (top-level script); switching tabs reruns queries subject to 30 s cache. It imports `nest_asyncio` inside a nested function even though listing shows it is not declared in `requirements.txt` (available transitively in venv). It claims "production-ready" while lacking auth and while metrics count unverified receipts.
- HITL approval from UI marks the action resolved before dispatch; if dispatch fails, the action is already committed as resolved, preventing clean retry and risking duplicate/lost sends. Controller has similar issue (marks resolved, then sends).
- Campaign UI offers "إطلاق الحملة المعتمدة" for any saved id without verifying approval status; service also fails to enforce it.
- Accessibility: RTL/dark theme and readable cards are present, but no loading/disabled states, auth session expiry, or error correlation.
- Retaining Streamlit for internal operator/BI tools is technically appropriate for this project size. It should be hardened, authenticated, and moved behind service functions rather than direct SQL.

**Root cause:** UI was built as an operator script over the same raw tables, not as a client of an application boundary.

---

## 8. Testing, documentation, and deployment assessment

### 8.1 Tests

- 40 offline tests exist and pass. They cover config helpers, booking code format, retriever section selection, graph parsing/booking, receipt verifier branches, webhook dedupe/secret/text flow, email escaping, network guard, and repository hygiene.
- Test isolation is strong: dummy env, dotenv disabled, non-loopback sockets blocked, pytest scoped to `tests/`.
- Gaps: no tests for polling handler, HITL flow/auth, campaign approval/consent, placement, analytics metrics SQL, database constraints/migrations/repositories, rate limiting/input limits, auth/session/RBAC, prompt injection defenses, retrieval evaluation, LLM fallback/timeouts, idempotency/concurrency, failure recovery, load/concurrency, UI auth helpers, or Docker/CI config semantics.
- Existing receipt tests encode the unsafe `'verified'` status and must be changed with the implementation (tests were asserting the defect, not the requirement).

### 8.2 Documentation drift

- `docs/architecture/01-system-overview.md` and `docs/architecture/06-technical-analysis.md` include stale claims about which components are wired, model naming, and data flow; `docs/architecture/05-database-architecture.md` is accurate about missing DDL and must be superseded by a migration-backed schema document.
- Root manual test scripts (`test_*.py`) are side-effecting and excluded from pytest; they still exist and are easy to run accidentally.
- `knowledge_base/sop.md` (runtime policy with concrete business details) is included in Docker while local `academy_sop.txt` is excluded; documentation/README should not claim these are equivalent.

### 8.3 CI, Docker, and deployment

- CI file exists (`.github/workflows/ci.yml`) — needs re-review/update for lint/type/test/compile/security checks; local Docker/psql unavailable, so build/migration verification will be reported as blocked rather than claimed.
- Dockerfile is single-stage, runs as root, has no healthcheck, no pinned slim digest, no explicit non-root user, and copies the full context (mitigated partly by `.dockerignore`). Python base 3.11 differs from local 3.14.
- `docker-compose.yml` has only `web` (Streamlit only) and `worker` (polling); no API service, no PostgreSQL service, no migrations job, no healthchecks, no persistent volume, no graceful stop configuration, and mounts `.env` wholesale.
- `Procfile` exposes only Streamlit and polling; webhook API is not a deployable entry in the manifest.
- Cloud deployment guidance/operations is partial; no migration job, backup/restore runbook tied to schema, secret-manager guidance, or rollback procedure for schema changes.

**Root cause:** deployment artifacts were early scaffolding and were not maintained alongside code; environment constraints (no Docker/Postgres locally) were not made explicit in verification.

---

## 9. Re-evaluation of previously identified issues

| # | Previous finding | Current evidence | Status |
| --- | --- | --- | --- |
| 1 | Gatekeeper/customer processing gaps | `gatekeeper_interceptor` is pass-through; `route_after_gatekeeper` unused | Confirmed |
| 2 | HITL escalation not connected to ingress | Polling/webhook never call gatekeeper/process_customer_query; `is_waiting_for_human` always false | Confirmed |
| 3 | Receipt reported verified without provider | `status='verified'`, polling sets `deposit_confirmed=True`, metrics sum `verified` | Confirmed (Critical) |
| 4 | Campaign approval/consent gaps | `require_hitl=False` bypass, sender ignores status, no opt-out/consent, `get_target_leads` ignores segment | Confirmed (Critical) |
| 5 | Voice assessment limitations | Sync call, fixed MIME/language, fabricated fallback saved, `VOICE-TEST` booking id, import-time client | Confirmed |
| 6 | Admin bot authorization gaps | `controller.py` has no sender allow-list; callbacks accept any chat | Confirmed (Critical) |
| 7 | Streamlit no auth | `app.py`/`dashboard_app.py` render without login | Confirmed (Critical) |
| 8 | Optional webhook secret | Check only if `config.TELEGRAM_WEBHOOK_SECRET` truthy; `!=` comparison | Confirmed |
| 9 | DB schema/migration limitations | No DDL/migrations; inferred schema only | Confirmed |
| 10 | Pool/graph compile lifecycle | New pool + compile per message in polling | Confirmed |
| 11 | Import-time clients | placement, analytics, notifier, dispatcher, broadcast_sender, engine, curator | Confirmed |
| 12 | Logging/PII | Many prints with thread IDs/names/results; no structured redaction | Confirmed |
| 13 | Unsafe/inconsistent policy | Escrow placeholder fallback; SOP split; AI prompt includes business rules inline | Confirmed |
| 14 | Inconsistent stages/state | Three vocabularies; unvalidated LLM stage; dashboard booking status never written | Confirmed |
| 15 | Legacy/unused modules | `engine.py`, `llm.py`, `curator_agent.py`, `follow_up_agent.py` (unwired), manual root test scripts | Confirmed (retain with documented disposition) |
| 16 | Limited critical coverage | 40 tests, gaps listed above | Confirmed |
| 17 | Stale architecture docs | Contradict current code paths/model/config | Confirmed additional |
| 18 | Sensitive runtime SOP in repo | `knowledge_base/sop.md` contains concrete business policy; `academy_sop.txt` excluded from Docker | Confirmed additional |
| 19 | Missing license / env template drift | `.env.example` lacks `GEMINI_ANALYTICS_MODEL`; no LICENSE file; rotation pending | Confirmed additional |
| 20 | Dashboard/PII and full-table loads | `SELECT *` five tables; no auth; `quickchart.io` external chart image URL | Confirmed additional |

---

## 10. Assessment conclusion and constraints for modernisation

ConvAI has valuable functional assets and a useful offline test harness, but its current safety-critical flows are not trustworthy: payment status, human approvals, campaign release, admin actions, and operator UIs need server-side enforcement and persistence-backed state. Modernisation must proceed as a modular monolith with:

- typed, validated settings with production fail-closed checks;
- domain state machines for conversation, HITL, receipts, and campaigns;
- explicit service and repository boundaries with injected dependencies;
- a central LLM gateway with versioned prompts, timeouts/retries/fallbacks, usage tracking, and fakes for tests;
- improved RAG with source attribution and evaluated retrieval;
- fail-closed authentication/RBAC for admin UI, bot callbacks, and APIs;
- schema migrations, constraints, indexes, pool lifecycle, and idempotency;
- worker-safe campaign processing with approval and consent enforcement;
- structured, redacted logging, health/readiness, and measured performance;
- honest reports that distinguish implemented/integrated/tested locally from production-verified, and record Docker/PostgreSQL runtime checks as blocked in this environment.

**Exit gate:** Current architecture, technical debt, and priorities are documented in the four Phase 0 deliverables. Large-scale implementation may begin at Phase 1.
