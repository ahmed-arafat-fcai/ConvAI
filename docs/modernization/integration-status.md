# Integration Status

Status legend: **Implemented / Integrated / Tested locally (offline) / Verified with real infra / Blocked by owner config**.

| Component | Implemented | Integrated | Tested locally | Real infra verified | Blocked / notes |
|---|---:|---:|---:|---:|---|
| Domain models/state machines | Yes | Yes | Yes | N/A | — |
| Booking/receipt/placement/knowledge/HITL/campaign services | Yes | Yes | Yes | No | Real DB/provider flows not run |
| PostgreSQL migrations + runner CLI | Yes | Yes (CLI) | Partial (fake/static) | No | Blocked: no local PostgreSQL/Docker |
| psycopg repositories | Yes | Yes (composition/facades) | Partial (scripted) | No | Blocked: no local PostgreSQL |
| Telegram adapters (customer/admin) | Yes | Yes | Yes | No | Blocked: owner Telegram creds/network |
| LLM gateway + prompt registry | Yes | Partial | Yes | No | Live provider adapter wiring/creds pending |
| Retrieval + memory | Yes | Yes (retriever/graph path) | Yes | N/A | Deterministic local retrieval; no external embeddings |
| Auth sessions/password hashing/rate limit | Yes | Partial | Yes | No | Not enforced end-to-end on UI/API |
| Webhook FastAPI | Yes (legacy compatible) | Partial | Yes | No | Not migrated to full versioned DB-backed API |
| Polling worker | Legacy present | Partial | Limited | No | Needs full composition/DB integration |
| Streamlit console/dashboard | Present | Partial | Smoke/manual only | No | Auth/RBAC not fully enforced |
| Docker/Compose/CI | Yes | Configured | Static | No | Docker unavailable; CI not run on GitHub |

## Priority next integration fixes

1. Apply migrations on real PostgreSQL and run repository integration tests.
2. Add authenticated `/api/v1` endpoints and enforce auth/RBAC/rate limits in webhook/UI.
3. Migrate `run_polling.py`/`webhook/main.py` to composition-root services and DB persistence.
4. Wire live LLM provider adapter selection from settings (no secrets in code).
5. Runtime-validate Docker Compose stack.