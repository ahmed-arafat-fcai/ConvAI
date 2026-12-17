# Test Strategy and Current Coverage

ConvAI's verification approach during repository preparation was intentionally
narrow: **safe, offline, deterministic checks** that do not contact Telegram,
Gemini, SMTP, or PostgreSQL and do not require real credentials. Legacy behavior
was preserved rather than refactored.

---

## 1. Test categories

| Category | Location | Runs in CI | External effects | Purpose |
| --- | --- | --- | --- | --- |
| Unit tests (automated) | `tests/unit/` | ✅ | None — network blocked, clients faked | Verify config, retriever, graph reply logic, receipt verifier states, webhook handlers, email escaping, booking code format, repository hygiene, offline guard. |
| Integration tests (automated) | — | — | — | **Not present.** Database/Telegram/Gemini integration is unverified by automated tests. |
| Manual integration scripts | root `test_*.py` | ❌ (excluded by `pytest.ini`) | Real Gemini/Telegram/SMTP/PostgreSQL side effects | Ad-hoc operational checks only; see section 5. |
| Manual UI/operations checks | — | — | Requires running services | `app.py`, `dashboard_app.py`, admin bot, polling worker, scheduler were not executed during preparation. |

---

## 2. How to run

```bash
# from repository root, with dependencies installed (requirements-dev.txt)
pytest -q
```

Other useful commands:

```bash
# List collected tests (should only be tests/unit/*)
pytest --collect-only -q

# Byte-compile application modules
python -m compileall -q core_engine analytics integrations webhook hitl followup config.py graph.py llm.py app.py dashboard_app.py run_polling.py read_lead.py
```

---

## 3. Safety mechanisms

| Mechanism | File | Effect |
| --- | --- | --- |
| Scoped test discovery | `pytest.ini` | `testpaths = tests`; `norecursedirs` excludes virtualenvs, docs, caches. Root `test_*.py` scripts are not collected. |
| Dummy environment | `conftest.py` | Sets placeholder values for every credential-like variable; Telegram dummy tokens are assembled at runtime (no token-shaped literal is stored). |
| `.env` isolation | `conftest.py` | Replaces `dotenv.load_dotenv` with a no-op before application imports, so the real local `.env` is never loaded. |
| Offline guard | `conftest.py` | Wraps `socket.socket.connect` / `connect_ex`; raises `RuntimeError` for non-loopback `AF_INET`/`AF_INET6` targets. Loopback stays open for asyncio's Windows socket-pair emulation. |
| Guard self-test | `tests/unit/test_network_guard.py` | Proves an external TCP connect is blocked. |
| Credential-shape scan | `tests/unit/test_repository_hygiene.py` | Scans publishable files (excluding `.env`, venvs, caches, binaries) for Google key, Telegram token, Egyptian payment number, and known chat-id shapes; asserts ignore rules and placeholder-only `.env.example`. |

---

## 4. Automated test inventory

| File | Scope | Notes |
| --- | --- | --- |
| `tests/unit/test_config.py` | `missing_environment`, `validate_environment` (database required optional), `llm_configured`, `ESCROW_PAYMENT_NUMBER` default/override | Config module is reloaded carefully and restored. |
| `tests/unit/test_retriever.py` | Missing SOP file → `""`; price/schedule scoring; full-document fallback; `max_sections` limit | Uses a temporary SOP file via monkeypatch. |
| `tests/unit/test_graph.py` | `compose_reply` lead/stage merge, `awaiting_deposit` creates booking once and appends code + configured escrow number, no rebook when `booking_confirmed`, invalid JSON fallback, fenced JSON parsing; `gatekeeper_interceptor` latest user query | Fake LLM, fake retriever, fake booking writer; no network/DB. |
| `tests/unit/test_receipt_verifier.py` | Invalid receipt → `rejected`; missing transaction id → `rejected`; missing DB URL → `error`; Gemini exception / malformed JSON → `error`; duplicate → `fraud_detected` (select only); new transaction → `verified` + insert params; DB failure → `error` | Gemini client and psycopg async connection are faked. |
| `tests/unit/test_email_template.py` | Dynamic values are HTML-escaped in `build_html_template`; metrics and chart links render | Covers the Phase 3 escaping fix. |
| `tests/unit/test_webhook.py` | `/healthz`; text message processed and reply sent; duplicate `update_id` skipped; `/start` resets session; empty text ignored; webhook secret enforced when set | Uses FastAPI `TestClient`; workflow and `send_message` faked. |
| `tests/unit/test_booking_code.py` | `MK-\d{4}` format and variation | Pure unit test. |
| `tests/unit/test_repository_hygiene.py` | Credential-pattern scan, `.gitignore`/`.dockerignore` assertions, `.env.example` placeholder checks | Reports file/line locations only, never matched values. |
| `tests/unit/test_network_guard.py` | Offline guard blocks external TCP connect | Safety self-test. |

**Last verified result:** `pytest -q` → **40 passed, 0 failed, 0 skipped**
(local Python 3.14.0 venv; 15 third-party deprecation warnings).

### CI workflow

`.github/workflows/ci.yml` runs on push to `main` and on pull requests:

1. Python 3.11 (`setup-python`), `pip install -r requirements-dev.txt`.
2. `python -m compileall -q` over application packages/entry modules.
3. `pytest -q` with no secrets configured.

The workflow has not been executed on GitHub yet; its steps were validated
locally.

---

## 5. Manual scripts (not automated, not run)

| Script | What it does | Why excluded |
| --- | --- | --- |
| `test_campaign_agent.py` | Calls Gemini to generate a campaign proposal. | Real paid API call; function named `test_agent` was previously collectable. |
| `test_email_dispatch.py` | Fetches metrics, calls Gemini, sends SMTP email or writes `executive_report_preview.html`. | Real external calls and file output. |
| `test_followup.py` | Reads latest booking, calls Gemini, sends real Telegram message, inserts into `follow_up_queue`. | Mutates DB and messages a real customer. |
| `test_full_hitl_flow.py` | Inserts pending `hitl_actions` row and notifies admin bot. | Mutates DB and sends Telegram messages. |
| `test_hitl_alert.py` | Sends test Telegram alerts to admin chat. | Sends real Telegram messages. |

Each script has a warning banner at the top. Only run them with isolated test
credentials/data and explicit authorization.

---

## 6. Known gaps and limitations

- **No automated tests exist for:** `app.py`, `dashboard_app.py`
  (importing starts Streamlit), `core_engine/placement_agent.py`,
  `core_engine/booking_manager.py` persistence path, `hitl/*` (including
  gatekeeper/controller/dispatcher/notifier/cli), `followup/*`,
  `analytics/metrics_engine.py` SQL, `analytics/analytics_agent.py`,
  `run_polling.py`, `read_lead.py`.
- **Dashboard escaping fix** was verified by `py_compile`/`compileall` and code
  review only, because `dashboard_app.py` executes Streamlit UI code at import.
- **Database fakes mirror the SQL shape in source**, not a live schema. No
  integration test validates that tables/columns exist or that SQL is valid on
  PostgreSQL.
- **No live verification** of Telegram, Gemini, SMTP, webhook registration,
  Docker image build, or GitHub Actions execution was performed.
- **Stage/policy conflicts**, unwired HITL gatekeeper, receipt verification
  semantics, campaign approval/consent gaps, auth gaps, and other architecture
  issues are documented rather than fixed by design (see
  `../decisions/0001-scope-and-non-goals.md`).
- Tests run on Python 3.14.0 locally; CI is pinned to 3.11 but has not yet run
  there.
