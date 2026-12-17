# ConvAI — Target Architecture (Phase 1)

- **Status:** Accepted design baseline for Phases 2–8.
- **Style:** Modular monolith with one deployable codebase and independently runnable processes (API, Telegram polling worker, campaign worker, optional scheduler, Streamlit tools) sharing PostgreSQL.
- **Principle:** Simple deterministic services first; LLM agents only where probabilistic language work adds measurable value. No microservices, no additional agent framework, no vector database service.

## 1. Target context and containers

```mermaid
flowchart TB
    subgraph Channels
        TG[Telegram customer]
        ADMIN[Telegram admin]
        OPS[Operator browser]
        SYSTEM[CI / monitoring]
    end

    subgraph Interfaces
        API[FastAPI application<br/>webhook + API v1<br/>auth, validation, rate limits]
        POLL[Polling worker<br/>run_polling.py]
        ADMINBOT[Admin bot controller<br/>authorized chats only]
        UI1[Streamlit app.py<br/>operator console + login]
        UI2[Streamlit dashboard_app.py<br/>BI + login]
        CLI[convai CLI<br/>config check / migrate / worker]
    end

    subgraph Application Services
        CONV[ConversationService]
        HITL[HITLService]
        RECEIPT[ReceiptService]
        BOOK[BookingService]
        PLACE[PlacementService]
        CAMP[CampaignService]
        KNOW[KnowledgeService]
        ANALYTICS[AnalyticsService]
    end

    subgraph Domain
        DOMAIN[Enums, state machines,<br/>Pydantic models, errors]
    end

    subgraph AI
        GRAPH[LangGraph orchestration<br/>gatekeeper → route → compose / human_wait]
        GW[LLM Gateway<br/>profiles, routing, fallback,<br/>timeouts, retries, usage]
        PROMPTS[Versioned Prompt Registry<br/>structured output validation]
        RAG[Knowledge Retriever<br/>chunking, cached hybrid index]
        MEM[Context / Memory manager]
        EVAL[AI evaluation harness]
        PROVIDERS[Google GenAI / LangChain adapters<br/>Fake providers for tests]
    end

    subgraph Infrastructure
        REPO[Repositories + Unit of Work<br/>psycopg async pool, transactions]
        MIG[Migration runner + SQL migrations]
        SEC[Security: bcrypt, signed sessions,<br/>RBAC, rate limiter, redaction]
        OBS[Structured JSON logging,<br/>metrics, audit, tracing IDs]
        JOBS[Worker-safe scheduler,<br/>campaign worker]
        INT[Telegram / SMTP / payment ports]
    end

    DB[(PostgreSQL<br/>schema_migrations, legacy+new tables,<br/>LangGraph checkpoints)]
    EXT[External providers via ports]

    TG --> API & POLL
    ADMIN --> ADMINBOT & UI1
    OPS --> UI1 & UI2
    SYSTEM --> API
    API --> CONV & HITL & CAMP & ANALYTICS & KNOW
    POLL --> CONV
    ADMINBOT --> HITL
    UI1 --> HITL & CAMP & KNOW
    UI2 --> ANALYTICS
    CLI --> MIG & JOBS
    CONV --> GRAPH & RECEIPT & PLACE & BOOK
    GRAPH --> GW & RAG & MEM
    RECEIPT --> GW & RECEIPT
    PLACE --> GW
    CAMP --> GW
    ANALYTICS --> GW
    GW --> PROVIDERS
    HITL & RECEIPT & BOOK & CAMP & KNOW & ANALYTICS --> REPO
    REPO --> DB
    MIG --> DB
    JOBS --> CAMP
    CAMP --> INT
    INT --> EXT
    SEC -.-> API & UI1 & UI2 & ADMINBOT
    OBS -.-> API & POLL & ADMINBOT & JOBS & SERVICES
    EVAL -.-> GW & GRAPH & RAG
```

## 2. Target project structure

New first-party code lives under `convai/`; existing root modules remain as thin, tested compatibility facades so current entry points/imports keep working during migration.

```text
convai/
  __init__.py
  settings.py              # pydantic-settings Settings, production validation, cached settings
  container.py             # composition root: settings, pool/repos, gateway, services, compiled graph
  errors.py                # normalized error hierarchy + API error envelope helpers
  cli.py                   # config-check, migrate, serve-api, campaign-worker (no real side effects by default)
  domain/
    enums.py               # ConversationStage, ReceiptStatus, HitlStatus, CampaignStatus, Role, ConsentStatus
    state_machine.py       # transition tables + validate_transition()
    models.py              # Pydantic request/result/domain models (lead, receipt, HITL, campaign, analytics)
  ai/
    contracts.py           # LLMRequest/Response/Usage, Provider protocol, task profiles
    gateway.py             # LLMGateway: routing, fallback, timeout, retry, circuit health, usage ledger
    providers.py           # GoogleGenAIClientProvider, LangChainChatProvider, callable/fake provider
    prompts.py             # PromptRegistry with versions + safe formatting + untrusted data fencing
    orchestration.py       # graph factory (root graph.py wraps/uses it), escalation policy
    retrieval.py           # ingestion, chunking, tokenization, hybrid index, citations, cache
    memory.py              # context budget, trim, deterministic summary, PII redaction
    evaluation.py          # deterministic eval datasets + metrics + report
  db/
    database.py            # async pool/pool-like protocol, transaction context, health check
    repositories.py        # repositories for conversations, bookings, receipts, placement, HITL, campaigns, KB, audit, usage
    migrations.py          # SQL file discovery, checksum, schema_migrations, transactional apply/rollback
    migrations/
      0001_baseline.sql
      0002_upgrade_legacy.sql
  services/
    conversation.py        # ingress orchestration, dedupe/idempotency, channel routing, persistence contract
    receipts.py            # extraction -> pending claim -> provider/manual verification workflow
    placement.py           # voice assessment, validated result, persistence status
    bookings.py            # collision-safe booking creation/status
    hitl.py                # escalation, approve/edit/reject/dispatch/retry, audit
    campaigns.py           # draft/approval/schedule/claim/consent-aware delivery
    knowledge.py           # verified KB + private SOP updates (no unapproved mutation)
    analytics.py           # verified-only metrics, labelled AI insights
  integrations/
    telegram.py            # customer/admin notifier ports + HTTP sender (lazy, pooled, retries)
    smtp.py                # email sender port (to_thread wrapper)
    payments.py            # PaymentVerificationPort + unconfigured/manual/adapters
  security/
    auth.py                # bcrypt password hashing, HMAC signed sessions, expiry
    rbac.py                # Role, Permission, authorize / require_permission
    rate_limit.py          # async token bucket/sliding window limiter
    middleware.py          # request id, size limits, security headers, CORS, error envelope
    redaction.py           # secret/PII redaction for logs/audit
    ui_auth.py             # Streamlit-compatible login/session helper (framework-neutral core)
  observability/
    logging.py             # JSON formatter + redaction filter + request context
    metrics.py             # in-process counters/timers + /metrics text
  api/
    app.py                 # create_app factory / router composition if needed
    deps.py                # FastAPI dependencies: container, auth principal, permissions
    routes/
      auth.py, health.py, hitl.py, campaigns.py, knowledge.py,
      conversations.py, receipts.py, analytics.py
  workers/
    scheduler.py           # cancellable async scheduler with timeout/logging
    campaign_worker.py     # claim/run due campaigns safely
  evaluation/              # deterministic JSON datasets/fixtures for retrieval/conversation eval
  tests? -> tests/         # pytest suites organized under tests/ (unit, integration, api, db, ai, security, e2e, load)

db/ or convai/db/migrations/ # versioned SQL migrations (single source of truth)
scripts/
  benchmark.py             # offline before/after benchmark harness (already added)
  manual/                  # legacy side-effecting manual scripts quarantined + documented
```

### Compatibility facades (retained, not duplicated logic)

| Legacy module | Disposition | Target delegation |
| --- | --- | --- |
| `config.py` | Retain module-level attributes and existing helper functions for tests/tools | Loads values from `convai.settings`/env facade; new code uses `Settings`. |
| `graph.py` | Retain module-level `workflow`, `compose_reply`, `gatekeeper_interceptor`, `get_llm`, `get_relevant_knowledge`, `create_booking` monkeypatch surfaces | Delegates prompt/gateway/domain/retrieval/HITL; state transitions validated; tests preserved/updated. |
| `core_engine/receipt_verifier.py` | Retain `verify_payment_receipt`/`get_client` compatibility | Delegates to shared extraction + new pending-state semantics; no `'verified'` claim. |
| `core_engine/placement_agent.py` | Retain API names | Async gateway, MIME/type/size checks, no import-time client, no fabricated valid level. |
| `core_engine/retriever.py` | Retain `SOP_FILE`/`get_relevant_knowledge` | Wraps new `KnowledgeRetriever`; tests for fallback/section selection continue. |
| `core_engine/booking_manager.py` | Retain `generate_booking_code`/`create_booking` | BookingService/repository semantics; collision handling. |
| `core_engine/state_schema.py` | Retain `AgentState`/`LeadProfile` names | Stage docs/types aligned; runtime validation via domain models. |
| `hitl/*` | Retain modules/entry points | Service/repository/authorization/escaping; controller admin allow-list; dispatcher status update. |
| `followup/*` | Retain modules/entry points | Service/campaign state machine; sender enforces approval/consent; no import-time Bot. |
| `analytics/*` | Retain HTML template + helper APIs | Service-backed verified metrics + gateway insights with fallback flag; SMTP wrapper. |
| `webhook/main.py` | Retain `app`, `sessions`, `_seen`, `_chat_locks`, route compatibility for existing tests | Middleware/security/API v1; session/dedupe repository adapters. |
| `run_polling.py` | Retain entry script | Uses `AppContainer` lifecycle; no per-message pool/compile; routes media to services. |
| `app.py`, `dashboard_app.py` | Retain Streamlit entry points | Auth gate + service calls + main guard. |
| `core_engine/engine.py`, `llm.py`, `curator_agent.py`, `follow_up_agent.py` | Retain with explicit legacy labels; not on active path | No import-time side effects where feasible; documented; no autonomous SOP writes. |
| root manual `test_*.py` | Move to `scripts/manual/` with warnings; never collected by pytest | Documented disposition, no deletion. |

## 3. Boundary rules

1. **Transport/adapters** (FastAPI routes, Telegram handlers, Streamlit, CLI) validate input and call application services. They do not issue SQL or implement business rules.
2. **Application services** enforce authorization outcomes (where a principal is involved), state machines, idempotency, and transaction boundaries. They depend on repository/provider protocols, not concrete psycopg/Telegram/GenAI clients.
3. **Domain** is pure: enums, transition tables, typed models, validation, errors. No I/O.
4. **AI** is a set of infrastructure-backed services behind contracts: gateway, prompts, retrieval, memory, orchestration. AI outputs are untrusted data until validated; AI never authorizes an action or sets a privileged state directly.
5. **Persistence** owns SQL, constraints, transactions, migrations. Services never construct ad-hoc connections.
6. **Configuration** is a validated `Settings` object created once per process (injectable in tests); no `os.getenv`/import-time clients in new code.
7. **Observability** is cross-cutting via context-aware structured logging/redaction and counters. No PII/secrets in logs.
8. **External side effects** happen only through explicit ports (Telegram sender, email sender, payment provider, LLM provider) so tests can substitute fakes and the offline socket guard remains effective.

## 4. Target data flow: inbound customer text

```mermaid
sequenceDiagram
    participant TG as Telegram / API
    participant CS as ConversationService
    participant RL as RateLimiter / Dedupe
    participant SEC as Security/Validation
    participant GR as Compiled LangGraph
    participant GK as Gatekeeper node
    participant HITL as HITLService
    participant CR as Compose node
    participant RAG as KnowledgeRetriever (cached)
    participant GW as LLMGateway
    participant BS as BookingService
    participant CP as Checkpointer/Repository
    participant TGAPI as Telegram sender port

    TG->>SEC: update + secret/signature
    SEC->>RL: check limits + validate payload
    RL->>CS: allowed
    CS->>CP: idempotency check / load state
    CS->>GR: ainvoke(state, config thread_id)
    GR->>GK: inspect latest message
    alt explicit escalation trigger or pending HITL
        GK->>HITL: create/reuse action + notify admin port
        GK-->>GR: is_waiting_for_human=true, action id
        GR->>CR: waiting reply (no booking, no limited action)
        CR-->>CS: safe holding message
    else normal turn
        GK-->>GR: proceed
        GR->>CR: compose
        CR->>RAG: retrieve top-k with citations
        CR->>GW: structured conversation completion
        GW-->>CR: validated text+usage or normalized error
        CR->>CR: validate stage transition/lead fields
        opt awaiting_deposit transition
            CR->>BS: create booking idempotently
        end
        CR-->>CS: reply + state updates
    end
    CS->>CP: persist state/messages/usage
    CS->>TGAPI: send reply (retry/timeout policy)
```

## 5. Target data flow: receipt claim

1. Validate media (size, bytes, detected MIME; allow image/jpeg/png/webp only).
2. `LLMGateway` vision extraction (prompt versioned) returns candidate fields; never trusted as payment truth.
3. `ReceiptService` validates extraction and persists/updates a claim with status `extracted_pending_verification` and dedupe key `transaction_id` guarded by DB unique constraint (`INSERT ... ON CONFLICT`).
4. Optional `PaymentVerificationPort.confirm(claim)`:
   - real provider adapter only if configured and authorized (none shipped/enabled by default);
   - otherwise returns pending.
5. Only a verified provider result **or** an explicit authorized manual verification action (RBAC `receipts:verify`, reason/reference required, audit logged) transitions to `provider_verified`.
6. Only then may the conversation mark `deposit_confirmed=True` and booking `payment_status='verified'`. Duplicate claims are flagged, not credited.
7. Metrics count `provider_verified` only. Legacy `'verified'` extraction rows are moved to `legacy_unverified` by migration with audit rows; not deleted.

## 6. Target data flow: campaigns

```text
Draft (approved? no) → pending_approval (HITL ticket mandatory)
  → approve (authorized admin, transition guard) → approved
  → schedule/ready (optional scheduled_at) → scheduled | ready
  → worker claim (FOR UPDATE SKIP LOCKED, single winner) → running
  → per-recipient: consent must be opted_in + not suppressed; delivery log row
      sent | failed | skipped_no_consent | skipped_test
  → completed | completed_with_errors | failed (retryable attempts recorded)
  → cancel allowed before running/from scheduled/ready only by authorized admin
```

- Public `save_campaign(..., require_hitl=False)` is no longer a bypass: service always creates approval ticket and ignores/rejects bypass flag with documented compatibility behavior.
- Launch endpoints/UI require approved status and permission; sender re-checks status and consent at execution time.

## 7. Target data flow: HITL

```text
Customer turn → escalation policy trigger
  → HITLService.create_action (idempotency key) status=pending
  → notify admin port (HTML-escaped, authorized chat id only)
  → conversation returns holding message (is_waiting_for_human)
Admin (authorized chat / authenticated API / UI with permission)
  → approve (uses proposed response or supplied edit) status=approved_pending_dispatch
  → dispatch via Telegram port:
       success → dispatched (audit)
       failure → dispatch_failed (retryable; action remains resolved-for-review but not falsely sent)
  → edit → status=editing only by authorized admin; next edit from same authorized admin/id; bounded expiry
  → reject → rejected
  → KB write for approved new_question happens after approval (KnowledgeService), never from unapproved model output
All transitions validated, stale/unauthorized callbacks rejected, audit rows written.
```

## 8. Target configuration and dependency injection

- `convai.settings.Settings(BaseSettings)` with aliases matching existing env names plus new names; `get_settings()` cached per process; `AppContainer(settings, ...)` is the composition root. FastAPI `app.state.container`/dependency overrides; services constructors accept protocols/fakes in tests.
- Production validation (`environment=production`) requires: `TELEGRAM_WEBHOOK_SECRET`, UI/API session secret, admin credentials/hash, DB URL, at least one LLM provider key, non-placeholder escrow number for customer-facing deployments. Development/test allow dummy values but warnings/readiness flags reflect configuration state.
- `.env` remains owner-managed; `.env.example` only placeholders and documents every key.

## 9. Target deployment topology

```text
PostgreSQL (managed or compose service) ← migration job (one-shot, checksummed, non-destructive)
  ├─ api        : uvicorn webhook.main:app (webhook + API v1 + health/ready/metrics)
  ├─ worker     : python run_polling.py (Telegram long polling; AppContainer lifecycle)
  ├─ scheduler  : python -m convai.cli campaign-worker (due campaigns; claim-safe)
  ├─ admin-bot  : python -m hitl.controller (optional; authorized admin chats)
  ├─ console    : streamlit run app.py (authenticated internal console)
  └─ dashboard  : streamlit run dashboard_app.py (authenticated BI)
```

Cloud (container platform/PaaS + managed Postgres) is documented in Phase 8 without deploying. Local/dev uses same layout with optional compose; SQLite is not substituted because SQL/constraints/checkpointing are PostgreSQL-specific.

## 10. Technology decisions (summary; full matrix in `technology-decision-matrix.md`)

- **Python 3.11+ runtime compatibility** (Docker/CI 3.11, local venv 3.14); use features supported on both (no 3.14-only syntax).
- **FastAPI + Pydantic 2/pydantic-settings** stay: already installed, typed, good OpenAPI/testing.
- **PostgreSQL + psycopg 3 async + psycopg-pool** stay. **No SQLAlchemy/Alembic**: not installed, no network installs permitted, raw SQL already dominant and manageable; custom checksummed migration runner over SQL files with tests and documented limitation. Revisit Alembic if ecosystem complexity grows.
- **LangGraph** stays for the single conversation workflow; no additional agent framework; deterministic services for gatekeeper/validation/routing.
- **LLM access:** new `LLMGateway` wraps existing installed Google GenAI SDK / LangChain chat client via adapters; provider protocol allows fakes and future providers without hardcoding.
- **Security:** stdlib `hmac`/`secrets` signed sessions + `bcrypt` password hashing (installed); no new JWT library.
- **Background jobs:** in-process asyncio scheduler + PostgreSQL claim/locking for campaign worker; no Redis/Celery at current scale.
- **Observability:** stdlib JSON logging + in-process metrics; OTel-compatible structure; no external collector required.
- **UI:** retain Streamlit for internal operator/BI tools behind auth; no SPA rewrite justified for internal tools.
- **Testing:** pytest offline suite extended; no new test framework required; use asyncio.run/anyio already present. CI adds ruff/mypy/pip-audit on system/CI-installed tooling; local venv currently uses system ruff/mypy.

## 11. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Compatibility breakage of existing imports/tests | Facades + run full existing suite each phase; intentionally update only tests encoding unsafe behavior (receipt verified). |
| Migration unsafe on existing DB | Baseline idempotent; upgrade uses IF NOT EXISTS/NOT VALID constraints initially, relabels legacy receipt rows without deletion, transaction + checksum; never run against production here. |
| No local Docker/Postgres | Fake-backed migration/repository tests + static SQL review; clearly report runtime checks blocked; CI/compose provided for owner validation. |
| Prompt/provider behavior changes | Version prompts, structured validation, fakes for deterministic tests, honest fallback flags; no live calls. |
| Scope/time complexity | Modular slices per phase; prioritize critical paths with tests; document any unimplemented residual rather than claiming completion. |
| Owner-only actions (credential rotation, private SOP, license) | Explicit owner action list in final report; no secrets modified. |
