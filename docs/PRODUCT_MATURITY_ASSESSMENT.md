# Product Maturity Assessment

Date: 2026-12-17

Evidence-based assessment. No real external infrastructure validation was performed.

| Stage | Status | Evidence | Remaining Gaps |
|---|---|---|---|
| Prototype | PARTIALLY PASSED | Repo has coherent modular structure (`convai/`), compatibility entry points, `.env.example`, Docker/CI artifacts, migration CLI, and offline test suite passing (173 passed). Compile sanity passes for main modules. | `webhook/main.py`/`run_polling.py`/Streamlit still legacy-oriented; Docker runtime not verified; real local app+DB startup not verified end-to-end. |
| POC | PARTIALLY PASSED | Core concepts integrated in code and offline tests: LLM gateway with retry/fallback/circuit/usage (fake providers), versioned prompt fencing, hybrid local retrieval with citations/budget/cache, bounded redacted memory, state-machine business services, HITL/campaign/receipt workflows, DB migrations/repositories. | No real LLM provider runtime validation; no real PostgreSQL migration/repository runtime validation; no real Telegram/webhook delivery validation. |
| MVP | NOT PASSED | Some critical workflows exist and are offline-tested (HITL, campaign approval/consent, receipt pending-verification, booking transitions). | Auth/RBAC not enforced end-to-end on Streamlit/FastAPI; API not versioned/fully service-backed; polling/webhook not fully migrated to DB-backed composition; UI workflows not fully verified against live backend; real infra validation missing. |
| Production | NOT VERIFIED | Production-minded artifacts exist (settings validation, migrations, Dockerfile/Compose, CI, redaction/RBAC primitives, health endpoint). | No real PostgreSQL/Docker/runtime/load/security validation; no live provider integration; no enforced end-to-end auth/rate-limit/CSRF; no observability/backup runtime proof; secrets rotation/licensing are owner actions. |

## Final maturity status

`PARTIALLY COMPLETED – EXTERNAL OR TECHNICAL BLOCKERS REMAIN`