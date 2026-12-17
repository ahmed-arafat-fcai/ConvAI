# Final Known Limitations

Date: 2026-12-17

| Issue | Severity | Impact | Why unresolved | Owner action / external infra |
|---|---|---|---|---|
| Real PostgreSQL migrations/repositories not validated on live DB | High | Schema/runtime SQL issues may appear in staging/production | No local PostgreSQL server/psql/Docker available | Provide PostgreSQL and run migration/repository integration checks |
| Docker Compose stack not runtime-validated | High | Container startup/orchestration issues may exist | Docker unavailable in environment | Run `docker compose up --build` on Docker-enabled machine |
| Auth/RBAC not enforced end-to-end on Streamlit/FastAPI | High | Admin surfaces/API may be insufficiently protected in current runtime wiring | Requires careful entrypoint/API refactor and UI auth flow integration | Engineering follow-up; owner provides admin credentials/secret |
| `webhook/main.py` and `run_polling.py` still legacy-oriented | High | Runtime paths not fully aligned with DB-backed composition/services | Risk of regression; needs deeper migration and integration tests | Engineering follow-up with staging validation |
| Live LLM provider adapters not wired in runtime composition | Medium | Real LLM calls require additional adapter wiring/config selection | No live credentials; avoid unverified provider behavior | Provide provider credentials and approve controlled smoke test |
| Streamlit UI not fully integrated with modern backend/auth | Medium | Operator workflows may bypass intended service/auth boundaries | Existing UI preserved to avoid breakage; full rewrite risky | Engineering follow-up |
| Performance after-modernization not improved in noisy benchmark | Medium | Possible regressions/variance in compile/compose/webhook timings | Single local noisy run; no profiling infra | Run repeatable profiling on stable staging host |
| RAG is lexical/hash-vector hybrid, not true semantic embeddings | Medium | Semantic recall limited for paraphrases | No embedding service/model configured; deterministic offline design chosen | Configure embedding provider if needed |
| Dependency/runtime security scans not executed | Medium | Unknown CVEs/runtime hardening gaps | No scanner/runtime deployment in this environment | Run pip-audit/container scan in CI/staging |
| Previously exposed credentials may exist outside repo | Critical (owner process) | Credential compromise risk | Historical exposure cannot be proven absent | Rotate Google/Telegram/DB/SMTP credentials in provider dashboards |
| License not selected | Medium | Public distribution rights unclear | Owner/legal decision required | Owner chooses license before public release |

## Closure note

No further modernization phase is planned in this execution. Remaining work is external validation or owner decisions listed above.