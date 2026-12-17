# Final Test Results

Date: 2026-12-17  
Environment: Windows local workspace, Python 3.14.0 venv (`venv\Scripts\python.exe`), offline/no external services.

## Commands executed

```powershell
& venv\Scripts\python.exe -X utf8 -m pytest tests/unit/test_ai_phase4.py -q --tb=short
& venv\Scripts\python.exe -X utf8 -m pytest tests/unit/test_security_phase5.py -q --tb=short
& venv\Scripts\python.exe -X utf8 -m pytest tests/unit/test_graph.py -q --tb=short
& venv\Scripts\python.exe -X utf8 -m pytest tests/unit/test_retriever.py -q --tb=short
& venv\Scripts\python.exe -X utf8 -m pytest tests/unit/test_repository_hygiene.py -q --tb=short
& venv\Scripts\python.exe -X utf8 -m pytest -q --tb=no
& venv\Scripts\python.exe -X utf8 -m compileall -q convai core_engine hitl followup webhook graph.py llm.py config.py
& venv\Scripts\python.exe -X utf8 scripts/benchmark.py --out docs/modernization/performance-after-modernization.json --label after-modernization
```

## Results

| Suite | Passed | Failed | Skipped | Notes |
|---|---:|---:|---:|---|
| `tests/unit/test_ai_phase4.py` | 8 | 0 | 0 | Gateway retry/fallback/circuit/usage, prompt fencing, retrieval, memory |
| `tests/unit/test_security_phase5.py` | 3 | 0 | 0 | Password hash/verify, signed session expiry/tamper, rate limit |
| `tests/unit/test_graph.py` | 12 | 0 | 0 | Graph/HITL/retrieval seams preserved |
| `tests/unit/test_retriever.py` | 5 | 0 | 0 | Legacy retriever compatibility |
| `tests/unit/test_repository_hygiene.py` | 4 | 0 | 0 | Secret-shape scan, ignore rules, env example placeholders |
| Full suite (`pytest -q --tb=no`) | 173 | 0 | 0 | 106 warnings |

## Warnings

- 106 warnings total in full run; primarily third-party deprecations (`langsmith`, `google.genai`, `starlette`/anyio testclient) and Python 3.14 Windows asyncio policy deprecations emitted by psycopg-compat code path.
- No test failures.

## Integration / security / performance evidence

- Integration (offline): DB phase 3 and integration phase 3 suites passed (33 + 28) as part of full suite; HITL/campaign/receipt workflows covered by fakes.
- Security tests: auth/rate-limit primitives pass; hygiene/secret-shape checks pass; Telegram allow-list behavior covered in integration tests.
- Performance: offline benchmark completed; results recorded in `docs/modernization/performance-after-modernization.json` (no improvement claimed).

## Not executed / blocked

- Real PostgreSQL migration apply/rollback and live repository tests (no local PostgreSQL/Docker).
- Docker build/Compose runtime (Docker unavailable).
- Live LLM/Telegram/SMTP/webhook external integration tests (no credentials/external side effects by policy).
- Load/stress/security runtime scans against deployed services.