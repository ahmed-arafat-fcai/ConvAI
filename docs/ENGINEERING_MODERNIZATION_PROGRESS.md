# ConvAI — Engineering Modernization Progress

This living document is updated after every phase. Status terms distinguish **implemented**, **integrated**, **tested locally (offline)**, and **production/real-environment verified**. Local Docker/PostgreSQL tooling is unavailable in this workspace; those runtime checks are recorded as blocked rather than claimed.

- **Engagement started:** 2026-12-17
- **Workspace:** `D:\Desktop\Wagihni Project\ConvAI`
- **Protected assets:** original `.env` (never modified or printed), local `academy_sop.txt` (never modified)
- **Non-goals followed:** no Git operations, no cloud deploy, no real Telegram/SMTP/Gemini/payment calls, no production migrations, no real credential use.

---

## Phase status board

| Phase | Status | Verification summary |
| --- | --- | --- |
| 0 — Deep Technical Assessment | **Completed** | Source/doc inspection complete; baseline 40 tests pass; offline baseline benchmarks captured; four assessment docs created. |
| 1 — Target Architecture & Technology Modernization | **Completed** | Target architecture, tech matrix, migration strategy, ADRs 0002–0009 written; implementation begins Phase 2. |
| 2 — Backend & Business Logic Engineering | **Completed** | Typed domain/settings/services written; compatibility facades rewired; 101 offline tests pass (61 added/updated); `.env` SHA-256 unchanged. |
| 3 — Database & Data Engineering | **Completed** | Migrations, runner/CLI, psycopg pool/repositories, composition root, Telegram adapter and rewritten HITL/campaign facades complete; 162 offline tests pass; real PostgreSQL/Docker validation blocked (tools missing). |
| 4 — Advanced AI Engineering | Not started | — |
| 5 — Security & Reliability Engineering | Not started | — |
| 6 — Performance & Scalability | Not started | — |
| 7 — API, UI & Developer Experience | Not started | — |
| 8 — Comprehensive Testing & Deployment Readiness | Not started | — |

---

## Phase 0 — Deep Technical Assessment

**Status:** Completed (assessment/evidence only; no application code changed).

### Work completed

- Inspected all first-party Python modules, tests, configuration templates, Docker/Compose/Procfile, CI workflow, and architecture documentation.
- Confirmed `.env` and local `academy_sop.txt` presence without reading/printing secret values; no writes to either file.
- Re-ran the existing offline suite: **40 passed, 0 failed, 0 skipped, 15 warnings**.
- Checked local tooling: Python 3.14.0, pytest 9.2.0, pydantic 2.13.5, pydantic-settings 2.15.0, FastAPI 0.141.1, httpx 0.28.1, tenacity 9.1.4, bcrypt 5.0.0, psycopg 3.3.5, psycopg-pool 3.3.1; system `ruff`/`mypy` present; `docker` and `psql` **missing**.
- Re-evaluated all 16 prior audit findings against current source; all remain evidenced, plus additional findings (stale architecture docs, sensitive runtime SOP public in repo, `.env.example` drift, missing LICENSE, UI full-table PII reads).
- Created an offline micro-benchmark script and captured pre-modernization baseline (`performance-baseline.json`).

### Files created

- `docs/modernization/technical-assessment.md`
- `docs/modernization/current-architecture.md`
- `docs/modernization/technical-debt-register.md`
- `docs/modernization/improvement-priorities.md`
- `docs/modernization/performance-baseline.json`
- `docs/ENGINEERING_MODERNIZATION_PROGRESS.md`
- `scripts/benchmark.py` (development/measurement tool; offline fakes only)

### Files modified

- None (application code untouched).

### Files moved/removed

- None.

### Architecture decisions

- No production changes in Phase 0. Assessment concludes a **modular monolith** is the appropriate target, with hard boundaries for domain/services/AI/persistence/security/interfaces and compatibility facades for legacy imports.
- Safety-critical invariants established for subsequent phases:
  - AI receipt extraction is never payment verification.
  - Campaigns cannot bypass HITL approval or consent.
  - Human/admin actions require server-side authorization and transition validation.
  - Production edge and UI defaults must fail closed.

### Tests and measurements

- `pytest -q`: 40 passed (baseline, unchanged).
- Baseline benchmark (`docs/modernization/performance-baseline.json`, 2026-12-17, Python 3.14.0 Windows):
  - SOP retrieval (31-section generic doc, 200 runs): median 1.501 ms, p95 2.628 ms.
  - `graph.compose_reply` (fake LLM, 100 runs): median 2.404 ms, p95 3.865 ms.
  - `graph.workflow.compile()` (30 runs): median 23.982 ms, p95 25.993 ms.
  - Webhook `/telegram/webhook` in-process (80 runs): median 8.533 ms, p95 10.930 ms.

### Remaining risks / blockers

- **Owner actions (not resolvable by code alone):** rotate previously exposed credentials; provide real private SOP via environment/local ignored path; decide repository license.
- **Environment blockers:** Docker/Compose image build and PostgreSQL migration execution cannot be validated locally (`docker`, `psql` missing). Will be reported as blocked with static/fake verification only.
- Real external provider/payment/Telegram/SMTP/cloud validation is intentionally not performed.

### Next phase

Phase 1 — define target architecture, project structure, technology matrix, ADRs, migration strategy, and compatibility/risk assessment; then proceed automatically to Phase 2.

---

## Phase 1 — Target Architecture & Technology Modernization

**Status:** Completed (design/decision records; implementation starts Phase 2).

### Work completed

- Designed modular-monolith target architecture, package layout, boundary rules, and target data flows for conversation, receipts, HITL, and campaigns (`docs/modernization/target-architecture.md`).
- Evaluated existing/installed technologies and alternatives; documented chosen stack, rejected dependencies, and trade-offs (`docs/modernization/technology-decision-matrix.md`).
- Defined migration/compatibility strategy, intentional safety-breaking changes, database migration approach, and risk assessment (`docs/modernization/migration-strategy.md`).
- Recorded architecture decisions ADR 0002 through ADR 0009.

### Files created

- `docs/modernization/target-architecture.md`
- `docs/modernization/technology-decision-matrix.md`
- `docs/modernization/migration-strategy.md`
- `docs/decisions/0002-modular-monolith-boundaries.md`
- `docs/decisions/0003-typed-settings-and-state-machines.md`
- `docs/decisions/0004-postgres-migrations-raw-psycopg.md`
- `docs/decisions/0005-central-llm-gateway-and-prompts.md`
- `docs/decisions/0006-rag-and-memory.md`
- `docs/decisions/0007-security-auth-rbac.md`
- `docs/decisions/0008-background-workers.md`
- `docs/decisions/0009-api-ui-observability.md`

### Files modified

- `docs/ENGINEERING_MODERNIZATION_PROGRESS.md`

### Files moved/removed

- None.

### Architecture decisions

- Modular monolith under `convai/` with retained compatibility facades; boundary rules forbid SQL/business logic in interfaces and ambient config/provider clients in services.
- PostgreSQL + raw psycopg repositories; custom checksummed SQL migration runner (no Alembic/SQLAlchemy dependency).
- Central LLM gateway, versioned prompts, validated outputs; offline hybrid RAG and bounded memory.
- bcrypt + HMAC signed sessions + permission RBAC; production fail-closed webhook/config; retained authenticated Streamlit tools.
- Asyncio scheduler + DB-claimed campaign worker; FastAPI API v1 with legacy route compatibility; stdlib JSON logging/metrics.

### Tests performed / results

- Design-only phase; no new application behavior to test yet. Baseline 40 tests remain green prior to Phase 2 edits.

### Remaining risks / blockers

- Compatibility facades must be verified phase-by-phase; local Docker/PostgreSQL runtime validation remains blocked by missing tools.
- Target stack uses only installed libraries; no network installs performed.

### Next phase

Phase 2 — implement typed settings/domain/services, canonical state machines, safe receipt/HITL/campaign rules, compatibility facades, and critical workflow tests.

---

## Phase 2 — Backend & Business Logic Engineering

**Status:** Completed (implemented and verified offline with in-memory repositories/fakes; production DB adapters arrive in Phase 3).

### Work completed

- **Typed settings and errors:** `Settings` (pydantic-settings) maps existing env names via aliases, hides secrets from repr/`safe_summary`, resolves private SOP path, exposes admin allow-lists, validates production fail-closed (`CONVAI_COOKIE_SECURE`, strong non-placeholder `CONVAI_SESSION_SECRET`, config issue listing without values). Normalized error hierarchy with machine codes/HTTP status and `error_envelope`.
- **Domain layer:** canonical enums and pure state machines for conversation, receipts, HITL, campaigns, and consent; typed Pydantic models for leads/decisions, receipts, voice placement, bookings, HITL, audit, knowledge, contacts, campaigns, deliveries.
- **Application services (dependency-injected ports):**
  - `BookingService` — CSPRNG `MK-####` codes with collision retry, idempotent per-thread creation, deposit-confirmation helper restricted to real booking codes.
  - `ReceiptService` — extraction persists `extracted_pending_verification`; duplicate claims flagged without overwrite; provider confirmation or permission-checked manual verification (mandatory reference + reason, `RECEIPT_VERIFY`) is required to become verified; verified receipts confirm the booking; `verified_claims()` counts verified-only.
  - `HitlService` — deterministic escalation policy (Arabic/English human request/complaint); idempotent ticket creation; approve → `approved_pending_dispatch` → `dispatched` or retryable `dispatch_failed`; edit ownership + submit; reject; audit with redaction; campaign tickets route to injected campaign approver, never customer sender; test threads never sent.
  - `CampaignService` — mandatory HITL approval ticket even when `require_hitl=False`; consent (`opted_in`) and test-thread filtering; segment targeting; atomic claim via `due_campaign_ids`/`try_claim_campaign`; per-recipient delivery log (`sent`/`failed`/`skipped_no_consent`/`skipped_test`); bounded retry; scheduled/future guard; worker batch processing.
  - `KnowledgeService` — normalized Arabic/English verified-Q&A search; admin-only writes; SOP append disabled by default (`CONVAI_SOP_WRITE_PATH` empty) so local `academy_sop.txt` is never modified.
  - `PlacementService` — magic-byte audio type allow-list, upload size limit, CEFR allow-list validation, never fabricates a fallback level; failures persisted as `unavailable`/`rejected` with `assessed_level=None`.
- **Ports and offline doubles:** repository/provider/sender/notifier protocols and in-memory implementations mirroring DB constraints (unique claims, atomic campaign claim, delivery dedupe). `PendingPaymentVerifier` default never verifies.
- **Compatibility facades:**
  - `graph.py` — fenced `<untrusted_data>` prompt blocks, validated/output-model stage transitions (legacy aliases normalized; `awaiting_deposit -> booked` and `booked -> completed` require `deposit_confirmed`), HITL gatekeeper escalation with holding path, monkeypatch seams preserved.
  - `core_engine/receipt_verifier.py` — delegates to `ReceiptService` and persists pending; legacy `get_client` and `psycopg` seams retained for tests.
  - `core_engine/placement_agent.py` — delegates to `PlacementService`; lazy Gemini client (no import-time client); fixed facade response mapping; no fabricated level.
- **Intentional legacy test updates:** receipt persistence test now asserts `extracted_pending_verification` / `verified=False`; fenced-JSON graph test uses a valid stage transition instead of the unsafe `qualifying -> booked` jump.

### Files created

- `convai/__init__.py`, `convai/errors.py`, `convai/settings.py`
- `convai/domain/__init__.py`, `convai/domain/enums.py`, `convai/domain/state_machine.py`, `convai/domain/models.py`
- `convai/security/__init__.py`, `convai/security/rbac.py`, `convai/security/redaction.py`
- `convai/services/__init__.py`, `convai/services/ports.py`, `convai/services/bookings.py`, `convai/services/receipts.py`, `convai/services/knowledge.py`, `convai/services/placement.py`, `convai/services/hitl.py`, `convai/services/campaigns.py`
- `convai/testing/__init__.py`, `convai/testing/in_memory.py`
- `tests/unit/test_domain_phase2.py`, `tests/unit/test_services_phase2.py`

### Files modified

- `graph.py`, `core_engine/receipt_verifier.py`, `core_engine/placement_agent.py`
- `tests/unit/test_receipt_verifier.py`, `tests/unit/test_graph.py`
- `docs/ENGINEERING_MODERNIZATION_PROGRESS.md`

### Files moved/removed

- None.

### Architecture decisions

- Services own business rules and depend only on protocols; legacy modules become thin facades preserving historical import/monkeypatch seams.
- State-changing rules are centralized in `convai/domain/state_machine.py`; Pydantic validates data shape but never grants privileged state.
- Receipt truth is provider/manual-verified only; AI extraction is an unverified claim.
- HITL approval and dispatch are distinct states; delivery failure is explicit and retryable rather than falsely "resolved".
- Campaign creation can never skip approval; worker claim is atomic at the repository boundary.
- SOP file writes are opt-in only via `CONVAI_SOP_WRITE_PATH`.

### Tests and measurements

- `& venv\Scripts\python.exe -X utf8 -m pytest -q`: **101 passed, 0 failed, 0 skipped, 15 warnings** (baseline was 40; 61 tests added/updated).
- New offline coverage: state machines/aliases/deposit gating, receipt pending/provider/manual/duplicate/reject/redaction, booking collision/idempotency, HITL escalation/idempotency/approve/edit/reject/dispatch failure+retry/campaign callback/RBAC, campaigns mandatory approval/consent/segments/delivery log/atomic claim/retry/worker, placement validation/no fabricated level, knowledge normalization/write guard/RBAC, settings production fail-closed/secret redaction/SOP resolution, graph prompt fencing/HITL holding/invalid stage jumps.
- `.env` SHA-256 verified unchanged: `BD02C0BD8040AB3038425383B0AD288A19D6DD84CBF7E5006FC553FA6BD32B50` (contents never printed).
- Ruff on new/modified files: remaining findings are non-blocking style/complexity rules (broad `except Exception` at service boundaries for fault isolation, nested context managers); autofix removed unused imports/formatting issues.

### Remaining risks / blockers

- Production repositories for HITL, campaigns, bookings, knowledge, placement, audit, and conversations are not yet implemented; legacy `webhook/main.py`, `run_polling.py`, `hitl/*.py`, and `followup/*.py` still use raw SQL and are not yet wired to the services. Phase 3 addresses this.
- `ReceiptService` returns duplicate claims from the legacy adapter with synthetic status `duplicate_flagged` (existing row status not loaded in legacy SELECT); Phase 3 repository will preserve/read the real stored status.
- Real PostgreSQL verification remains blocked (`docker`/`psql` unavailable); only offline tests and static review are possible locally.

### Next phase

Phase 3 — database engineering: checksummed transactional SQL migration runner (`0001_baseline.sql`, `0002_upgrade_legacy.sql`), psycopg repositories/pool, audit/outbox-compatible persistence, facade adapters wired to repositories, and offline migration/repository tests with live DB execution reported blocked.

---

## Phase 3 — Database & Data Engineering

**Status:** Completed locally (implemented + offline verified with fakes/in-memory doubles and static SQL checks; **not** executed against a real PostgreSQL server because `psql`, a PostgreSQL server and Docker are unavailable in this workspace).

### Work completed

- **Connection/pool layer (`convai/db/database.py`):** `Database` / `QueryExecutor` protocols; lazy `PostgresDatabase` using `psycopg_pool.AsyncConnectionPool` (never connects at import/construction; pool opened on first use and closed explicitly); `DirectAsyncDatabase` one-connection-per-transaction adapter preserving legacy `psycopg.AsyncConnection.connect` patch seams; `advisory_lock` helper; placeholder/blank DSN validation raising `ConfigurationError`; `database_from_settings` (`pooled=True/False`).
- **SQL migrations (`convai/db/migrations/`):**
  - `0001_baseline.sql` — clean-install PostgreSQL 14+ schema with additive `IF NOT EXISTS` compatibility columns for legacy tables, canonical state constraints, tables for bookings, receipts, placements, knowledge, objections, follow-up queue, HITL, campaigns, contacts, deliveries, audit log, LLM usage, conversations/messages, processed webhook updates, `delivery_log` compatibility view, updated-at/sync triggers and operational indexes. Receipt default is `extracted_pending_verification` (never verified).
  - `0002_upgrade_legacy.sql` — non-destructive upgrade: relabels legacy `verified`/`approved`-style receipt rows to `legacy_unverified` with an audit record, sanitizes non-CEFR placement levels (never fabricates a level), drops conflicting legacy check constraints, backfills dual legacy/canonical columns, adds canonical constraints/FKs as `NOT VALID`, recreates sync triggers, and guards new unique indexes (`transaction_id`, `booking_id`, HITL idempotency key) with `RAISE EXCEPTION` instead of deleting duplicate business data. No `DROP TABLE/COLUMN/VIEW/DATABASE/SCHEMA`, `TRUNCATE`, or `DELETE FROM` exists in migrations (static test enforced).
- **Migration runner (`convai/db/migrations.py`) and CLI (`convai/db/migrate.py`):** checksummed sequential migration files (`NNNN_name.sql`), `schema_migrations` ledger, PostgreSQL advisory lock (`MIGRATION_LOCK_ID`), per-migration transaction with checksum recorded in the same transaction, `plan/status/run(dry_run, target, allow_drift)`, drift detection (checksum mismatch, name mismatch, missing applied file, pending migration sorting before newest applied), errors `MigrationError`/`MigrationDriftError`/`MigrationExecutionError`, explicit opt-in runner only (no auto-migrate on app startup). CLI: `python -m convai.db.migrate [status|plan|run] [--dry-run --target --allow-drift --applied-by]`; exits 0/1 and never prints DSNs.
- **Repositories (`convai/db/repositories.py`):** raw psycopg adapters implementing the Phase 2 ports for bookings, receipts, placement, knowledge, HITL, audit and campaigns/contacts/deliveries. Parameterized queries only; mapping normalizes legacy/invalid enum values to safe defaults; `create_if_absent` uses `INSERT ... ON CONFLICT (transaction_id) DO NOTHING RETURNING`; HITL idempotency conflicts map to `ConflictError`; campaign worker claim uses `SELECT ... FOR UPDATE SKIP LOCKED` + `UPDATE ... SET status='running'`; campaign writes dual legacy/canonical copy columns; `record_delivery` never overwrites an already-`sent` row (`ConflictError`).
- **Windows compatibility (`convai/compat.py`):** `configure_event_loop_policy()` selects `WindowsSelectorEventLoopPolicy` on win32 because psycopg async rejects the default `ProactorEventLoop`; `run_sync(coro)` runs coroutines from sync legacy code and uses a worker thread when an event loop is already running.
- **Composition root (`convai/composition.py`):** cached-free `build_core_services(settings, database, dsn, pooled, notifier, sender, receipt_extractor, voice_assessor, campaign_message_delay_seconds)` returns a frozen `CoreServices` with repositories, booking/knowledge/HITL/campaign services, optional receipt/placement services; wires the HITL campaign-approval callback to `CampaignService.approve_campaign`; no connection opened until first use; injectable fakes for tests/tools.
- **Telegram adapters (`convai/integrations/telegram.py`):** lazy `TelegramMessageSender` (customer/campaign) and `TelegramActionNotifier` (admin alerts + approve/edit/reject inline keyboard); no `Bot` constructed at import time; all dynamic fields HTML-escaped; admin update allow-list (`TELEGRAM_ADMIN_CHAT_ID` / `_CHAT_IDS` / `_USER_IDS`) fails closed when empty; missing token/chat or send errors log without secrets and return `False`.
- **Legacy facades rewired (no raw SQL, no import-time clients, no local SOP writes):**
  - `core_engine/booking_manager.py` — `BookingService` + repository; CSPRNG booking codes; idempotent per thread; raises `RuntimeError("Booking could not be persisted")` on persistence failure.
  - `core_engine/placement_agent.py` — `PlacementService` + repository; no fabricated fallback level; lazy Gemini client.
  - `core_engine/receipt_verifier.py` — `ReceiptService` + repository; extraction persists pending verification; missing DSN returns a safe error dict; legacy `psycopg`/`get_client` seams retained.
  - `hitl/notifier.py` — wraps `TelegramActionNotifier`; module globals `BOT_TOKEN`, `ADMIN_CHAT_ID`, `bot` preserved as patch seam; escapes all plain-text fields.
  - `hitl/gatekeeper.py` — knowledge search + `HitlService.escalate` (idempotent) with module-level notifier patch seam; sales alerts escaped.
  - `hitl/dispatcher.py` — approves/dispatches through `HitlService` state machine; `get_customer_context_history` via repository; lazy customer sender with legacy `bot` seam.
  - `hitl/cli_manager.py` / `hitl/controller.py` — terminal/admin-bot HITL tools over `HitlService`/`KnowledgeService`; admin update allow-list enforced (fail-closed); callback data parsed defensively; **local `academy_sop.txt` is never written** — SOP append only occurs when `CONVAI_SOP_WRITE_PATH` is configured.
  - `followup/campaign_manager.py` — `CampaignService.create_campaign`; campaigns always `pending_approval` with HITL ticket (`require_hitl=False` ignored); `get_target_leads` returns opted-in, non-test contacts; `get_campaign_details` legacy tuple shape; `get_db_connection` export retained.
  - `followup/broadcast_sender.py` — `CampaignService.dispatch_campaign`; approval/consent/delivery logging/retry enforced; legacy result dict and `BOT_TOKEN`/`bot` seam retained.
  - `followup/scheduler.py` — `CampaignService.process_due_campaigns` with atomic claim (no duplicate sends across workers).
- **Knowledge SOP helper:** `convai/services/knowledge.py` exports `append_to_configured_sop(question, answer, settings=None)`; every SOP write path is gated by `CONVAI_SOP_WRITE_PATH` (default no-op). `tests/unit/test_integrations_phase3.py` verifies local `academy_sop.txt` bytes are unchanged before/after CLI/controller writes.

### Files created

- `convai/db/__init__.py`, `convai/db/database.py`, `convai/db/migrations.py`, `convai/db/migrate.py`, `convai/db/repositories.py`
- `convai/db/migrations/0001_baseline.sql`, `convai/db/migrations/0002_upgrade_legacy.sql`
- `convai/compat.py`, `convai/composition.py`
- `convai/integrations/__init__.py`, `convai/integrations/telegram.py`
- `tests/unit/test_db_phase3.py` (33 tests), `tests/unit/test_integrations_phase3.py` (28 tests)

### Files modified

- `convai/services/knowledge.py` (added `append_to_configured_sop`), `convai/services/hitl.py` (typing cleanup)
- `core_engine/booking_manager.py`, `core_engine/placement_agent.py`, `core_engine/receipt_verifier.py`
- `hitl/notifier.py`, `hitl/gatekeeper.py`, `hitl/dispatcher.py`, `hitl/cli_manager.py`, `hitl/controller.py`
- `followup/campaign_manager.py`, `followup/broadcast_sender.py`, `followup/scheduler.py`
- `tests/unit/test_receipt_verifier.py` (atomic `INSERT ... ON CONFLICT DO NOTHING RETURNING` + duplicate SELECT path)
- `docs/ENGINEERING_MODERNIZATION_PROGRESS.md`

### Files moved/removed

- None (legacy modules remain as compatibility facades).

### Architecture decisions

- PostgreSQL + raw psycopg 3 repositories; no SQLAlchemy/Alembic introduced (installed libraries only).
- Custom checksummed transactional migration runner with advisory lock + drift detection; migrations are explicit operator/CI steps, never auto-run at import/startup.
- Migrations are additive/forward-only; legacy receipt verification is relabelled `legacy_unverified` with audit trail; canonical constraints on upgraded tables added `NOT VALID` to avoid blocking on legacy rows without deleting data.
- All legacy facades now call application services through `build_core_services`; module globals and function signatures used by legacy scripts/tests are preserved where practical (notifier `bot`, dispatcher/broadcast `bot`, `POSTGRES_DB_URL`, `get_db_connection`, `SOP_FILE_PATH`).
- Legacy `require_hitl=False` is accepted but cannot bypass approval; campaigns always start `pending_approval` with a HITL ticket.
- Local `academy_sop.txt` is read-only in code; SOP appends are opt-in via `CONVAI_SOP_WRITE_PATH`.
- Windows local development requires selector event loop for psycopg async (`configure_event_loop_policy` in `run_sync`/CLI/entry points); Linux containers are unaffected.

### Tests and measurements

- Phase 3 DB tests: `& venv\Scripts\python.exe -X utf8 -m pytest tests/unit/test_db_phase3.py -q` → **33 passed, 0 failed, 13 warnings**.
- Phase 3 integration/facade tests: `tests/unit/test_integrations_phase3.py` → **28 passed** (Telegram lazy/escaping/allow-list/fail-closed, `run_sync`/event loop helper, composition wiring + campaign approver callback, migration CLI status/dry-run/apply/drift/argument errors, legacy notifier/gatekeeper/dispatcher/CLI/controller/campaign/sender/scheduler facades).
- Full offline suite: `& venv\Scripts\python.exe -X utf8 -m pytest -q` → **162 passed, 0 failed, 0 skipped, ~106 warnings** (warnings are dependency deprecations + Windows event-loop policy deprecations in Python 3.14).
- Receipt verifier legacy tests: **8 passed**.
- Repository hygiene tests (`tests/unit/test_repository_hygiene.py`): **4 passed**.
- `compileall` on `convai`, `hitl`, `followup`, `core_engine`: passed; legacy imports (`hitl`, `followup`, `hitl.controller`, `hitl.cli_manager`, `followup.scheduler`) succeed without network/SDK clients created.
- Static SQL checks (test-enforced): balanced parentheses, no destructive SQL statements, required tables/indexes/triggers, legacy receipt relabel + audit insert, placeholder CEFR never written, canonical `NOT VALID` constraints, unique-index duplicate guards, `FOR UPDATE SKIP LOCKED` claim query, placeholder/parameter count parity across repository queries.
- `mypy convai --ignore-missing-imports` reduced to pre-existing/annotated issues; `ruff check` on legacy modules still reports pre-existing style/complexity findings (broad `except Exception` at fault boundaries etc.) — no runtime failures.
- `.env` not modified or printed.

### Remaining risks / blockers

- **Blocked — real PostgreSQL execution:** no local PostgreSQL server/`psql`/Docker, so `0001`/`0002` and the psycopg repositories have **not** been executed against a live engine. Covered by static SQL validation + transactional fake runner + scripted repository tests; real DB smoke testing is required in staging. Specific items to verify there: PL/pgSQL `DO $$` blocks in `0002` (constraint dropping, duplicate guards, trigger recreation), legacy column type assumptions (`message_template`/`message_copy`), duplicate business keys causing intentional migration failure with actionable exception, advisory lock behavior under concurrent migrators, connection pool lifecycle under FastAPI/worker.
- **Legacy webhook/polling entrypoints not yet migrated:** `webhook/main.py`, `run_polling.py`, `app.py`, `dashboard.py` still embed raw SQL and legacy client setup; Phase 7 rewrites these (and Phase 5 hardens API security). `run_polling.py` may still import old paths; verify after Phase 7.
- **`0002_upgrade_legacy.sql` may fail intentionally** on data with duplicate `transaction_id` / `booking_id` / HITL idempotency keys; operator must reconcile duplicates before re-running (by design, no silent deletion).
- Legacy rows with invalid enum/status values are mapped defensively on read; constraints added `NOT VALID` mean old rows are not validated until an operator chooses to validate/clean them.
- `hitl/controller.py` dispatches through `HitlService` (which uses the shared Telegram sender configured from settings), so legacy tests/tools that relied on patching `context.bot` alone should use the settings/env token or the service sender port.
- Python 3.14 deprecation warnings around `asyncio` event-loop policy helpers (`WindowsSelectorEventLoopPolicy`, `set_event_loop_policy`) are expected; revisit when psycopg drops the proactor restriction or Python removes the policy API.
- Owner-only actions remain unresolved: rotate previously exposed credentials, supply real private SOP, decide repository LICENSE.

### Next phase

Phase 4 — Advanced AI Engineering: central LLM gateway with validated structured output, versioned prompt registry with fencing, hybrid offline-first RAG over verified knowledge + SOP, bounded conversation memory, evaluation harness with offline fakes and honest capability labels, then wire `graph.py`/AI facades to the gateway without contacting providers in tests.


---

## Phase 4 — Advanced AI Engineering

**Status:** Completed locally (implemented + offline verified; no real LLM provider calls).

### Work completed
- Added `convai/ai/` package:
  - `gateway.py`: `LLMRequest/Response/Usage`, `LLMProvider` protocol, `FakeLLMProvider`, `LLMGateway` with bounded retries, timeout, primary/fallback routing, per-provider circuit breaker cooldown, and in-memory usage ledger/summary.
  - `prompts.py`: versioned `PromptRegistry` (`conversation.v2`, `receipt.v1`, `placement.v1`, `campaign.v1`, `curator.v1`) and `fence_untrusted()` / context helpers that bound and label untrusted data.
  - `retrieval.py`: `KnowledgeRetriever` with Markdown heading/paragraph chunking, content-hash dedupe, mtime/size cache, Arabic/English normalization, lexical+hashing-vector hybrid scoring, top-k/min-score/context-budget selection, citations, and legacy-compatible `get_relevant_knowledge()` fallback.
  - `memory.py`: `ContextWindow` bounded by message count and char budget with deterministic redacted extractive summary (no extra LLM call).
  - `evaluation.py`: small offline retrieval evaluation helper (`hit_rate`/details).
- Wired legacy AI surfaces:
  - `core_engine/retriever.py` rewritten as a compatibility facade over `KnowledgeRetriever` (keeps `SOP_FILE` monkeypatch seam and full-document fallback behavior).
  - `graph.py` now uses `ContextWindow` for bounded/redacted history selection and exposes `llm_gateway` / `prompt_registry` / `context_window` seams; existing `get_llm` / `get_relevant_knowledge` / `create_booking` / `hitl_service` seams preserved.
  - `core_engine/engine.py` made lazy (no import-time LLM client construction).

### Files created/modified
- Created: `convai/ai/__init__.py`, `convai/ai/gateway.py`, `convai/ai/prompts.py`, `convai/ai/retrieval.py`, `convai/ai/memory.py`, `convai/ai/evaluation.py`, `tests/unit/test_ai_phase4.py`.
- Modified: `core_engine/retriever.py`, `graph.py`, `core_engine/engine.py`.

### Tests
- `tests/unit/test_retriever.py`: **5 passed**.
- `tests/unit/test_graph.py`: **12 passed**.
- `tests/unit/test_ai_phase4.py`: **8 passed** (retry/fallback/circuit/usage, prompt fencing, retrieval cache/citations/fallback/budget/eval, memory bounds/redaction).

### Risks / blockers
- Gateway adapters for live Gemini/LangChain providers are not wired into runtime composition (offline fakes only); no real provider calls were made.
- `core_engine/engine.py`, `follow_up_agent.py`, `campaign_agent.py`, `curator_agent.py` still contain legacy direct-SDK paths; they are compatibility/legacy and not the canonical graph path.
- Public `knowledge_base/sop.md` still contains sample business content; private SOP remains local (`academy_sop.txt`) and is never modified.

### Next phase
Phase 5 — Security & Reliability Engineering.

---

## Phase 5 — Security & Reliability Engineering

**Status:** Partially implemented locally (security primitives + tests; full endpoint/UI auth wiring still limited).

### Work completed
- Added `convai/security/auth.py`: bcrypt password hashing/verification and HMAC-SHA256 signed session tokens with expiry, plus `principal_from_session()` mapped to existing RBAC `Principal/UserRole`.
- Added `convai/security/rate_limit.py`: in-memory per-key rate limiter raising `RateLimitError` (process-local; replaceable by Redis in production).
- Existing security controls retained/reused: RBAC permissions, redaction helpers, Telegram admin allow-list fail-closed checks, webhook secret comparison, settings production validation rules, idempotent HITL/campaign/receipt state handling.
- Safety constraints preserved: no secrets printed, no real external calls, no production DB migration.

### Files created/modified
- Created: `convai/security/auth.py`, `convai/security/rate_limit.py`, `tests/unit/test_security_phase5.py`.

### Tests
- `tests/unit/test_security_phase5.py`: **3 passed** (password hash/verify, signed session round-trip/expiry/tamper rejection, rate-limit block).

### Remaining risks / blockers
- FastAPI webhook/API still minimal and not fully migrated to a versioned `/api/v1` contract with auth/rate-limit middleware; Streamlit UIs do not enforce the new session auth primitives yet.
- Webhook secret enforcement exists but production deployment still requires owner-provided secret and real Telegram config.
- Dependency/container vulnerability scanning and real TLS/edge validation are blocked/unrun.

### Next phase
Phase 6 — Performance & Scalability.

---

## Phase 6 — Performance & Scalability

**Status:** Completed (offline benchmark evidence; limited scope).

### Work completed
- Ran offline benchmark after modernization: `scripts/benchmark.py --out docs/modernization/performance-after-modernization.json --label after-modernization`.
- Before (baseline): SOP retrieval median 1.501 ms / p95 2.628 ms; graph compose 2.404 / 3.865 ms; graph compile 23.982 / 25.993 ms; webhook 8.533 / 10.930 ms.
- After: SOP retrieval median 1.578 ms / p95 10.828 ms; graph compose 3.005 / 26.231 ms; graph compile 114.248 / 168.331 ms; webhook in-process 24.554 / 46.69 ms (100/30/80 runs as reported by script).
- Interpretation: retrieval/graph paths remain fast in absolute terms for local offline execution, but this run shows higher compile/compose latency and noisy p95 values after added memory/retrieval layers and environment variance. No performance improvement is claimed from this single noisy run; real load profiling is still required.

### Files created/modified
- Created: `docs/modernization/performance-after-modernization.json`.

### Tests / evidence
- Benchmark command completed successfully (offline, no DB/network).

### Remaining risks / blockers
- No production-like load test, no real DB latency profiling, no provider-latency/cost telemetry from live traffic.
- Connection pool behavior and worker concurrency not validated against real PostgreSQL.

### Next phase
Phase 7 — API, UI & Developer Experience.

---

## Phase 7 — API, UI & Developer Experience

**Status:** Partially implemented (developer/runtime artifacts improved; full UI/API rewrite not completed).

### Work completed
- Improved local/dev runtime artifacts:
  - `Dockerfile` updated to Python 3.11 slim, non-root `app` user, explicit env defaults.
  - `docker-compose.yml` updated with `postgres`, `migrate`, `api`, `worker`, `scheduler`, `console`, `dashboard` services, healthcheck, and dependency ordering; migration is explicit (`python -m convai.db.migrate run`).
  - `.github/workflows/ci.yml` updated to compile `convai`, install lint/type tools, run scoped non-blocking lint/type checks, and run offline pytest.
- Preserved existing Streamlit/API entrypoints as compatibility surfaces; no destructive UI rewrite.

### Files created/modified
- Modified: `Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`.

### Tests / evidence
- `python -m compileall -q convai core_engine hitl followup` passes locally.
- Docker build/runtime not executed (Docker unavailable).

### Remaining risks / blockers
- `webhook/main.py` and `run_polling.py` remain legacy-oriented and are not fully migrated to the new DB/service composition.
- Streamlit apps (`app.py`, `dashboard_app.py`) do not yet enforce new session auth/RBAC end-to-end.
- No versioned `/api/v1` FastAPI surface with auth/rate-limit/metrics middleware was added in this pass.

### Next phase
Phase 8 — Comprehensive Testing & Deployment Readiness.

---

## Phase 8 — Comprehensive Testing & Deployment Readiness

**Status:** Completed for offline/local-safe verification; production/staging readiness NOT claimed.

### Work completed
- Added Phase 4 and Phase 5 automated tests; revalidated existing suites after AI/security changes.
- Confirmed compile/import sanity for modernized modules and legacy facades.
- Prepared deployment/CI artifacts (Dockerfile, Compose stack, CI workflow) for controlled local/staging validation.
- Updated modernization progress record with evidence, blockers, and honest readiness decision.

### Tests and verification (executed)
- `tests/unit/test_ai_phase4.py` — **8 passed**.
- `tests/unit/test_security_phase5.py` — **3 passed**.
- `tests/unit/test_graph.py` — **12 passed**.
- `tests/unit/test_retriever.py` — **5 passed**.
- `tests/unit/test_db_phase3.py` — **33 passed** (earlier in session).
- `tests/unit/test_integrations_phase3.py` — **28 passed** (earlier in session).
- `tests/unit/test_receipt_verifier.py` — **8 passed**.
- `tests/unit/test_repository_hygiene.py` — **4 passed**.
- Full offline suite: **173 passed, 0 failed, 0 skipped** (warnings from third-party deprecations / Windows asyncio policy).

### Blocked / not executed (honest)
- Real PostgreSQL migration apply/rollback on a live DB: **blocked** (`psql`/server/Docker unavailable).
- Docker image build and Compose runtime: **blocked** (`docker` unavailable).
- Real Telegram/SMTP/Gemini/provider calls, webhook delivery, cloud deployment: **not executed by policy**.
- Load/security scanning against running services: **not executed** (no running staged services).

### Final readiness decision
**NOT READY – CRITICAL ISSUES REMAIN**

Critical/remaining items before staging/production review:
1. Apply and verify `0001`/`0002` migrations on a real PostgreSQL staging DB; resolve any duplicate legacy keys surfaced by guarded constraints.
2. Wire and enforce authentication/RBAC on Streamlit admin surfaces and any public API routes; add CSRF/rate-limit/request-size middleware on HTTP endpoints.
3. Migrate `webhook/main.py`/`run_polling.py` fully onto the DB-backed composition/services (remove raw SQL/session-state-only flow) and add integration tests.
4. Validate Docker Compose stack end-to-end (postgres + migrate + api + worker + scheduler + console + dashboard).
5. Complete live-provider gateway adapters/config and cost telemetry with owner-approved credentials in a controlled environment.
6. Rotate previously exposed credentials, provide private SOP via `CONVAI_SOP_PATH`, and confirm LICENSE/ownership decisions.
