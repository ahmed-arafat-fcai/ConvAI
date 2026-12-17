# ADR 0002 — Modular Monolith and Explicit Boundaries

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** 1

## Context

ConvAI runs several small processes (API/webhook, Telegram polling, admin bot, Streamlit UI, scheduler) over one PostgreSQL database. Original code mixes transport, SQL, business rules, and AI calls in the same modules and scripts. Splitting into microservices would multiply operational overhead for a small academy bot and would not fix the root causes (no boundaries or invariants).

## Decision

Keep a **modular monolith** under `convai/` with packages for domain, application services, AI, database, integrations, security, API, workers, observability, and configuration. Legacy root modules remain as thin compatibility facades. Boundary rules:

- Interfaces validate input and call services; they do not issue SQL.
- Services enforce state machines, authorization outcomes, idempotency, transactions; depend on repository/provider protocols.
- Domain is pure typed models/enums/transition tables.
- AI outputs are untrusted data until validated; AI never authorizes privileged actions.
- Persistence owns SQL/migrations; settings are injected, not read ad hoc.

## Consequences

- One deployable codebase with multiple entry points; simpler operations and debugging.
- Services testable with in-memory fakes; no network/DB required for unit tests.
- Compatibility facades cost some indirection but avoid breaking existing entry points/tools.
- Requires discipline/review to prevent new direct SQL/env/provider usage in interfaces. Ruff/mypy/CI and code review enforce.
