# Deployment Readiness

## Status

**Not ready for production.** Suitable for owner-reviewed local/staging preparation after external infrastructure validation.

## Local prerequisites

- Python 3.11+ (3.11 recommended to match Docker/CI)
- PostgreSQL 14+ (local or container)
- Project dependencies from `requirements-dev.txt`
- `.env` created from `.env.example` (never commit `.env`)

## Local setup

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

## Database

```bash
python -m convai.db.migrate status
python -m convai.db.migrate plan
python -m convai.db.migrate run
```

Migrations are explicit and non-destructive; they are never auto-run at app startup.

## Run

```bash
python run_polling.py
streamlit run app.py
streamlit run dashboard_app.py
uvicorn webhook.main:app --host 0.0.0.0 --port 8000
```

## Docker (config prepared; runtime not validated here)

```bash
docker compose up --build
```

Services: postgres, migrate, api, worker, scheduler, console, dashboard.

## Cloud readiness checklist (owner/infrastructure required)

- Managed PostgreSQL with backups, TLS, least-privilege user.
- Secret manager for LLM/Telegram/SMTP/session/admin credentials.
- HTTPS ingress/load balancer; webhook secret configured.
- Container registry/image scanning; pinned base image updates.
- Log/metric/alert sink (no PII/secrets in logs).
- Migration job/runbook and rollback/restore procedure.
- Rate limits/WAF/CORS policy for public endpoints.

## Blockers

- Real PostgreSQL migration/runtime validation not executed (no local DB/Docker here).
- Docker Compose runtime not executed (Docker unavailable).
- Real LLM/Telegram/SMTP integrations not executed (no credentials/external side effects by policy).