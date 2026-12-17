# Operations Runbook (Reference)

> ConvAI is a technical reference, not a production-ready service. This runbook
> documents how the existing entry points behave, what they require, and where
> operational gaps remain. Do not point these processes at production data
> without owner authorization and an isolated environment.

---

## 1. Entry points and required configuration

| Process | Command | Required / relevant env | External services touched |
| --- | --- | --- | --- |
| Operator control center | `streamlit run app.py --server.address 0.0.0.0 --server.port 8501` | `POSTGRES_DB_URL`; `TELEGRAM_BOT_TOKEN` for dispatch; `GOOGLE_API_KEY` for campaign proposals | PostgreSQL, Telegram (dispatch), Gemini (proposal); appends `academy_sop.txt` |
| Executive dashboard | `streamlit run dashboard_app.py` | `POSTGRES_DB_URL`; `GOOGLE_API_KEY` for advisor insights | PostgreSQL, Gemini |
| Telegram polling worker | `python run_polling.py` | `TELEGRAM_BOT_TOKEN`, `GOOGLE_API_KEY`, `POSTGRES_DB_URL`, `ESCROW_PAYMENT_NUMBER`; admin/SMTP not required by this process | Telegram, Gemini, PostgreSQL (application + checkpoint tables) |
| Webhook API | `uvicorn webhook.main:app --host 0.0.0.0 --port 8000` | `TELEGRAM_WEBHOOK_SECRET` (recommended), `TELEGRAM_BOT_TOKEN`, `GOOGLE_API_KEY`, `POSTGRES_DB_URL` (for receipt/booking paths), `ESCROW_PAYMENT_NUMBER` | Telegram send API, Gemini; no DB write of session state (in-memory) |
| Admin bot listener | `python -m hitl.controller` | `TELEGRAM_ADMIN_BOT_TOKEN`, `POSTGRES_DB_URL` | Telegram, PostgreSQL, appends `academy_sop.txt` |
| Campaign scheduler | `python -m followup.scheduler` | `POSTGRES_DB_URL`, `TELEGRAM_BOT_TOKEN` | PostgreSQL, Telegram broadcasts |
| Checkpoint inspector | `python read_lead.py` | `POSTGRES_DB_URL`, `LEAD_THREAD_ID` | PostgreSQL (read-only) |

`config.validate_environment()` is called only by `run_polling.main()`; other
processes fail later at the point of use if configuration is missing. Modules
capture environment values at import time, so configure the environment before
startup.

---

## 2. Pre-flight checklist

1. `.env` exists locally (copied from `.env.example`, placeholders replaced).
   Confirm `.env` is not tracked/published and that `ESCROW_PAYMENT_NUMBER` and
   `LEAD_THREAD_ID` are intentionally set or left unset.
2. PostgreSQL is externally provisioned. Verify all tables/columns used by the
   processes you start (`../architecture/05-database-architecture.md`). There are
   no migration files in this repository.
3. Verify LangGraph checkpoint tables exist before starting `run_polling.py` or
   `read_lead.py`; the code creates `AsyncPostgresSaver(pool)` but never calls
   `.setup()`.
4. Confirm which processes you actually intend to run. Compose/Procfile start
   only `app.py` and `run_polling.py`; webhook, dashboard, admin listener,
   scheduler, and email reporting require separate launches.
5. Confirm `TELEGRAM_WEBHOOK_SECRET` is set if using the webhook behind a public
   endpoint; otherwise `POST /telegram/webhook` accepts requests without a
   secret header.
6. For campaigns/HITL SOP features, provide `academy_sop.txt` at the runtime
   working directory; it is excluded from Docker images and git.

---

## 3. Health checks and smoke tests

| Check | Method | Reality |
| --- | --- | --- |
| Webhook liveness | `GET http://<host>:8000/healthz` | Returns `{"status":"healthy","service":"webhook_layer"}`. Static: does **not** check DB, Gemini, or Telegram. |
| Control center / dashboard | Request HTTP port 8501 (or dashboard port) | Streamlit responds if running; no health endpoint; UI queries may fail on schema mismatch. |
| Polling worker | Process logs / Telegram test message | No health endpoint. Startup requires `validate_environment()` to pass and Telegram polling to connect. |
| Database connectivity | Run a read-only query externally | Repository does not ship a health script; `read_lead.py` performs a checkpoint read when `LEAD_THREAD_ID` is set. |
| Offline code health | `pytest -q` and `python -m compileall ...` | Safe; no external services. |

---

## 4. Common failure modes

| Symptom | Likely cause | What to check / do |
| --- | --- | --- |
| `RuntimeError: Missing required environment variables: ...` on polling start | Missing `TELEGRAM_BOT_TOKEN`, `GOOGLE_API_KEY`, or `POSTGRES_DB_URL`. | Set variables in `.env` (never commit values). |
| Import-time errors in `placement_agent`, `analytics_agent`, `followup`, `hitl` | Invalid-shaped or missing tokens/keys captured during import. | Provide valid-format config; be aware modules construct clients at import. |
| Polling latency / connection exhaustion | A new `AsyncConnectionPool` and compiled graph are created per incoming update. | Known limitation; mitigate by limiting load/restarting; do not treat as scalable. |
| Checkpoint table missing (`relation ... does not exist`) | `AsyncPostgresSaver.setup()` was never called and no migrations exist. | Provision checkpoint schema externally or run appropriate LangGraph setup out-of-band before production-like use. |
| Gemini failure in polling | Quota/key/network error. | Polling handler catches exception and replies with a generic retry message; logs via `logger.exception`. |
| Gemini failure in voice assessment | API/parse error. | `placement_agent` returns a fabricated encouraging fallback and polling persists it with hard-coded `"الإنجليزية"` / `VOICE-TEST`. Treat stored rows accordingly. |
| Receipt returns `error` | Gemini analysis failed, DB URL missing, or persistence failed. | Check logs; verifier returns an Arabic error message to the customer. |
| Receipt marked `verified` but payment is disputed | `verified` reflects extraction+dedupe only, not provider settlement. | Manual reconciliation required; see risk R-03 in `06-technical-analysis.md`. |
| Booking persistence fails | DB unreachable or schema mismatch. | `create_booking` raises `RuntimeError("Booking could not be persisted")`; polling sends generic error reply. |
| Webhook 403 `Bad secret token` | `TELEGRAM_WEBHOOK_SECRET` set and header missing/mismatched. | Send `X-Telegram-Bot-Api-Secret-Token` matching configured secret. |
| Webhook duplicate update returns `duplicate_skipped` | Same `update_id` seen in current process memory. | Expected; state is lost on restart. |
| Two polling workers conflict (Telegram `Conflict`/409) | Only one long-polling consumer per bot token is allowed. | Run a single polling process (Compose `worker` is one). |
| Campaign sent without approval / wrong audience | Sender does not enforce approval status; `get_target_leads` ignores segment and consent. | Do not run scheduler/broadcast until fixed in CONVIA; manual review only. |
| Email report not arriving | No scheduler invokes `send_daily_executive_email`; SMTP incomplete → writes `executive_report_preview.html`. | Run manually only with authorization, or inspect local preview in isolated environment. |
| Streamlit action fails with SQL column error | Schema drift (`pending_objections`, `follow_up_queue`, others). | Validate live schema; see `05-database-architecture.md`. |

---

## 5. Deployment gaps

- **Dockerfile:** `python:3.11-slim`; runs as **root**; no `CMD` or
  `HEALTHCHECK`; `COPY . .` is now bounded by `.dockerignore`, which excludes
  `.env`, virtualenvs, caches, docs, tests, and runtime data (while keeping
  `knowledge_base/sop.md`).
- **docker-compose.yml:** two services only — `web` (`streamlit run app.py`) and
  `worker` (`python run_polling.py`, `restart: unless-stopped`). Uses
  `env_file: .env` at runtime (so `.env` must exist on the host). No PostgreSQL
  service. No dashboard, webhook, admin listener, scheduler, or email job.
- **Procfile:** `web` (Streamlit control center) and `worker` (polling) only.
- **Runtime policy store:** `academy_sop.txt` is excluded from images; campaign
  and HITL helpers that append/read it need the file mounted or created at
  runtime. `knowledge_base/sop.md` is baked into the image and read by the
  graph.
- **Streamlit control center exposes port 8501** without authentication; do not
  expose publicly.
- **No migration or schema bootstrap step** in any deployment definition.

---

## 6. Docker security review notes

| Item | Status |
| --- | --- |
| `.env` / secret files in build context | Excluded by `.dockerignore`. Compose injects env at runtime via `env_file`, not at build time. |
| Virtualenvs, caches, docs, tests in image | Excluded by `.dockerignore`. |
| `knowledge_base/sop.md` in image | Explicitly kept (`!knowledge_base/sop.md` after `*.md` ignore). |
| `academy_sop.txt` in image | Excluded (runtime data); provision externally. |
| Root user | Still root; not changed to avoid breaking runtime writes without broader container redesign. |
| `CMD` / `HEALTHCHECK` | Missing; Compose overrides command per service. |
| Recommended future changes (not done) | Non-root user with writable data volume, explicit `CMD`/`HEALTHCHECK`, required webhook secret, database service/migrations, image scanning. |

---

## 7. Safe shutdown / incident notes

- Stop polling workers before rotating `TELEGRAM_BOT_TOKEN` to avoid duplicate
  consumers.
- Never run the root `test_*.py` scripts against production data to "check"
  an incident; they send real messages, emails, and insert rows.
- Credential rotation is manual through provider dashboards (Google AI Studio,
  BotFather, database host, SMTP host) — see [`../../SECURITY.md`](../../SECURITY.md).
- Preserve `academy_sop.txt` and `knowledge_base/sop.md` before any test that
  may append to them.
