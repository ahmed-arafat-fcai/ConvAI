# ADR 0009 — Versioned API, Retained Streamlit Tools, and Lightweight Observability

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** 1

## Context

Only `/healthz` and a text-only webhook existed; UIs queried SQL directly and ran at import; no API versioning/auth/errors/tracing; no structured logging or metrics. Streamlit is already used for internal operator and BI tools and satisfies internal needs; rebuilding a SPA would add large scope without clear functional value. OpenTelemetry packages are installed but no collector/backend exists.

## Decision

- **API:** Keep FastAPI; add `/api/v1/*` routers (auth, HITL, campaigns, knowledge, conversations, receipts, analytics, health) with Pydantic request/response schemas, auth dependencies, permission checks, consistent error envelope `{error:{code,message,request_id,details?}}`, pagination/filtering, idempotency keys for mutating admin actions, OpenAPI docs, request IDs. Preserve legacy `/healthz` (exact response) and `/telegram/webhook` compatibility. Add `/readyz` (dependency readiness) and `/metrics` (in-process text metrics, optionally protected/internal).
- **UI:** Retain Streamlit for internal tools; refactor `app.py` and `dashboard_app.py` into functions behind `main()` with login/session gate (`convai.security.ui_auth`), role checks, service calls (no raw SQL mutations), parameterized read queries, loading/error/disabled states, fallback labels, and no DB access at import. No SPA.
- **Observability:** stdlib JSON logging with redaction + request correlation context; in-process counters/timers exposed via `/metrics`; audit table for privileged actions; LLM gateway usage/cost tracking; optional OTel-friendly structure documented, not required. Health/readiness endpoints separate liveness from dependency readiness.
- **CLI/DX:** `python -m convai.cli` for `config-check`, `migrate`, `campaign-worker`, `serve-api`; `pyproject.toml` ruff/mypy config; pre-commit hooks; extended CI.

## Consequences

- Clean contracts for future frontends/integrations without leaving current UI behind.
- UI operators get auth + better failure behavior while retaining RTL/dark theme and existing capabilities.
- `/metrics` is in-process/single-replica and not a full Prometheus/OTel backend; production should scrape via sidecar/collector later. Documented.
