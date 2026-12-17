# ConvAI — Migration Strategy & Compatibility/Risk Assessment (Phase 1)

## 1. Strategy overview

Modernisation proceeds as an **incremental strangler-style refactor inside a modular monolith**, not a rewrite:

1. Add typed domain/settings/security/AI/persistence building blocks under `convai/`.
2. Move active ingress (`run_polling.py`, `webhook/main.py`), HITL, campaigns, analytics, and UIs onto those services.
3. Keep legacy modules as compatibility facades so existing entry points, tests, and operational knowledge are preserved.
4. Add SQL migrations that can bootstrap a clean database and upgrade a legacy database non-destructively.
5. Verify each phase offline with fakes and the network guard; clearly separate local verification from real-environment verification.

## 2. Backward compatibility commitments

| Surface | Commitment | Verification |
| --- | --- | --- |
| `.env`, local `academy_sop.txt` | Never modified/printed; local private data remains owner-controlled | Hash check before/after engagement; documented |
| Existing env variable names | Continue to work through facade/settings aliases (`GOOGLE_API_KEY`, `LLM_MODEL`, `LLM_TEMPERATURE`, Telegram keys, `POSTGRES_DB_URL`, `ESCROW_PAYMENT_NUMBER`, SMTP keys, etc.) | Settings/config tests |
| `config.py` attributes/functions | Preserve attributes and `llm_configured`, `missing_environment`, `validate_environment` (with stronger behavior only where safe) | Existing `test_config.py` |
| `graph.py` exports | Preserve `workflow`, `compose_reply`, `gatekeeper_interceptor`, `get_llm`, `get_relevant_knowledge`, `create_booking` patch seams | Existing `test_graph.py` + new tests |
| `core_engine.retriever` | Preserve `SOP_FILE`, `get_relevant_knowledge(query, max_sections=3)` semantics for matching/fallback/max sections | Existing `test_retriever.py` + new RAG tests |
| Booking code format | Preserve `MK-####` customer-facing format while adding collision retry | `test_booking_code.py` + new tests |
| Webhook legacy route/response | Keep `/healthz` exact response and `/telegram/webhook` response shapes (`processed`, `duplicate_skipped`, `session_reset`, `empty_text_or_chat`, 403 bad secret); add `/api/v1/*` alongside | Existing `test_webhook.py` (updated only for stronger security defaults if needed) |
| Receipt extraction API | Keep `verify_payment_receipt(image_bytes, thread_id, booking_id)` returning dict with status/message/data; **intentionally change** `verified` → `extracted_pending_verification` semantics and update tests/docs | New receipt tests; old tests asserting unsafe behavior updated deliberately |
| HITL/campaign/analytics module callables | Preserve commonly imported names where practical; route through services | New service tests + import checks |
| Legacy modules | Not deleted; labelled/dispositioned in docs; manual root scripts moved to `scripts/manual/` with warnings (no deletion) | Repository inventory/report |

### Intentional breaking behavior changes (safety fixes)

| Change | Old behavior | New behavior | Why |
| --- | --- | --- | --- |
| Receipt status | AI extraction saved as `'verified'`; polling marked deposit confirmed | Saved `'extracted_pending_verification'`; only provider/authorized manual verification becomes `'provider_verified'` | Financial truth |
| Production webhook without secret | Allowed if env missing | Production readiness/config validation fails; endpoint rejects | Prevent forged updates |
| Admin bot senders | Any chat handled | Only configured admin chat/user IDs; others ignored + audit/log | Prevent unauthorized approvals |
| Streamlit | Open access | Login required (fail closed if auth not configured) | Protect PII/actions |
| Campaign bypass | `require_hitl=False` allowed scheduled/ready | Approval mandatory; status checked at send/claim; consent required | Prevent unapproved/unconsented broadcasts |
| HITL resolve-before-send | Action committed resolved before dispatch, no update after send | Approval/dispatch states tracked (`approved_pending_dispatch` → `dispatched` / `dispatch_failed`), retryable | Avoid lost replies/false success |
| `pending_objections` schema | Writer/reader columns conflict | Migration adds compatible columns/views/contracts; services use canonical columns | Fix runtime query failures |
| Analytics fallback | Fabricated confident insights with no flag | Deterministic limited fallback explicitly flagged `is_fallback=True` and labelled in UI/email | Honest reporting |
| Migration of legacy receipt rows | `'verified'` counted as revenue | Relabelled `'legacy_unverified'` (no deletion, audit row per change, original status kept in audit payload) | Correct revenue truth without data loss |

## 3. Database migration strategy (no production execution)

### 3.1 Files and runner

- `convai/db/migrations/0001_baseline.sql`: creates `schema_migrations` and all tables/columns with full PK/FK/unique/check/index definitions for clean installations.
- `convai/db/migrations/0002_upgrade_legacy.sql`: idempotent, non-destructive upgrade for pre-existing inferred schema:
  - add missing columns with defaults (`IF NOT EXISTS`);
  - add constraints (`NOT VALID` where legacy data may not satisfy them; validate after cleanup) and indexes (`IF NOT EXISTS`);
  - create new `contacts`, `campaign_recipients`, `delivery_log`, `audit_log`, `llm_usage`, `conversations`, `messages` (or equivalent sessions) tables;
  - create compatibility views if useful;
  - relabel legacy receipt `'verified'` to `'legacy_unverified'` while writing an audit/backup row containing the original status (transactional);
  - align `pending_objections`/`follow_up_queue` columns.
- Runner (`convai/db/migrations.py`):
  - discovers `*.sql` sorted by version;
  - takes PostgreSQL advisory lock;
  - ensures `schema_migrations(version PK, checksum, applied_at, applied_by)` exists;
  - refuses modified applied migration checksum (drift detection);
  - applies each pending migration in a transaction and records checksum; supports `dry_run` listing and `--status`;
  - no automatic down migrations (SQL migrations are forward-only, paired with documented backup/restore/rollback strategy) except transaction rollback on failure.
- `convai.cli migrate --dry-run|--apply` requires explicit `--apply` and refuses production-looking DB unless `--allow-production` is also supplied by owner; normal worker/API startup never auto-migrates.

### 3.2 Local verification status

- `docker` and `psql` are unavailable in this workspace, so applying migrations to a real clean PostgreSQL instance is **blocked**.
- Offline verification includes: migration file checksum/discovery tests, fake-connection transactional runner tests (apply/skip/drift/failure rollback/order), static SQL review, and repository query tests with fakes. This limitation is recorded in the final report; no claim of live migration execution is made.
- CI/owner validation steps: start disposable PostgreSQL (`docker compose up -d db`), run `python -m convai.cli migrate --apply`, run integration tests (provided, skipped if no DB).

### 3.3 Rollback/backup strategy

- Before applying to any real database: logical backup (`pg_dump`) and verified restore point; apply in maintenance window; capture row counts/checksums.
- Forward-only migrations with additive defaults; destructive drops are not used in this modernization. Rollback for application deployment is image/version rollback compatible with additive schema; data rollback uses backup restore documented in runbook.
- Legacy receipt relabeling is audited (original value preserved in audit payload) and reversible via SQL if owner decides differently after review.

## 4. Compatibility and risk assessment

| Risk | Likelihood | Impact | Mitigation | Verification |
| --- | --- | --- | --- | --- |
| Existing tests depend on old unsafe behavior | High | Medium | Update only receipt status assertions/comments; keep other compat surfaces | Full suite each phase |
| Legacy schemas differ from inferred schema | Medium | High | Additive/`IF NOT EXISTS`/`NOT VALID` constraints, no drops; owner reviews actual `pg_dump`; integration tests need real DB | Blocked local runtime; documented |
| `config.py` reload/global tests break with Settings | Medium | Medium | Facade recomputes from settings/env on reload; keep defaults/aliases | Existing config tests |
| Graph node tests break with prompt/gateway changes | Medium | Medium | Keep monkeypatch seams and prompt content expectations (`SOP CONTENT`, escrow number) | Existing + new graph tests |
| Streamlit import executes UI in tests | Medium | Medium | Main guard, auth helper framework-neutral, avoid DB at import | Unit tests + `py_compile` |
| Provider SDK behavior differs when mocked | Medium | Medium | Gateway provider protocol; keep legacy `get_client` injection path or adapt tests with fake gateway | Gateway tests with fakes |
| Root manual scripts accidentally run | Medium | High (real side effects) | Move to `scripts/manual/`, keep pytest scope `tests/`, document | Repository test |
| New dependencies not installed | Low | Medium | Use only already-installed libraries; declare pins in requirements-dev/requirements to match environment; system ruff/mypy | `pip list` check, import smoke tests |
| Migration runner bug corrupts data | Low | High | Transactional, advisory lock, checksum, dry-run default, fake tests; never run production | Runner tests; owner staging run |
| Prompt injection via lead/SOP/customer | High attempts | High | Fence untrusted data, bounded inputs, output schema/state validation, no privileged AI actions | Prompt tests with malicious strings |
| Horizontal scaling with in-process dedupe/locks/rate limits | Medium in future | Medium | Document single-replica constraint; DB claim for campaigns; repository interfaces for durable dedupe/session; edge rate limiting in cloud | Architecture/report; no false claim of distributed readiness |
| Docker/Compose syntax/runtime drift | Medium | High | Static lint/review, healthchecks, non-root, explicit commands; report Docker build blocked locally | Static checks + honest report |
| Time/scope causes shallow work | Medium | High | Phase gates, tests per critical invariant, honest residual list | Progress/final report |

## 5. Phase gates

- **Phase 1 gate:** target architecture, matrix, ADRs, migration strategy and compatibility risks documented (this set).
- **Phase 2 gate:** core services boundaries, typed settings/domain, critical workflow tests (receipt pending, HITL escalation, campaign approval/consent), no real side effects.
- **Phase 3 gate:** schema/migrations/repositories documented and offline-verified; real PostgreSQL execution recorded as blocked.
- **Phase 4 gate:** gateway/prompts/RAG/memory/eval integrated with tests; retrieval evaluation measured.
- **Phase 5 gate:** authn/authz/edge/input/redaction security tests pass; production fail-closed checks.
- **Phase 6 gate:** baseline vs after benchmarks recorded; lifecycle/caching/worker improvements evidenced.
- **Phase 7 gate:** API v1 contracts + auth tested; UI auth/service boundaries implemented; lint/type/dev tooling works.
- **Phase 8 gate:** complete offline test/compile/lint/type verification, docs/deployment/CI artifacts, honest readiness decision with environment blockers/owner actions listed.
