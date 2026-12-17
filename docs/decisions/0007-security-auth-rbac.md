# ADR 0007 — Authentication, RBAC, and Edge Security

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** 1

## Context

Webhook auth was optional and non-constant-time; Streamlit apps had no login; admin bot callbacks accepted any chat; no RBAC; no rate/size limits; no CORS policy; PII was printed widely. Installed libraries include `bcrypt` 5 and stdlib; no JWT/passlib libraries are installed and no network installs are allowed.

## Decision

1. **Passwords:** bcrypt hashes (`convai.security.auth`), verified with constant-time library check. Production settings provide hash env vars; a dev-only plaintext env fallback is explicitly rejected in production.
2. **Sessions:** stdlib HMAC-SHA256 signed tokens containing username/role/session id/issued/expiry, verified with `hmac.compare_digest`; short TTL configurable; optional in-memory revocation list; API accepts bearer token or HttpOnly SameSite cookie; UI stores session in Streamlit session state and clears on logout/expiry. CSRF mitigated for cookie-auth mutating endpoints via custom header requirement/double-submit token; bearer API clients unaffected.
3. **RBAC:** roles `admin`, `operator`, `viewer` and explicit permissions:
   - `viewer`: read dashboard/analytics/conversations/knowledge.
   - `operator`: viewer + resolve HITL actions (approve/edit/reject) and dispatch approved responses.
   - `admin`: operator + launch/approve campaigns, verify receipts manually, write knowledge/SOP, manage configuration/diagnostics.
   Authorization is enforced in FastAPI dependencies and re-checked in services (defense in depth); UI hiding is never the control.
4. **Telegram admin bot:** allow-list from `TELEGRAM_ADMIN_CHAT_IDS`/`TELEGRAM_ADMIN_CHAT_ID`/`TELEGRAM_ADMIN_USER_IDS`; unauthorized updates ignored and logged without executing DB/service actions; callback data validated; customer text HTML-escaped.
5. **Webhook/API edge:** production requires `TELEGRAM_WEBHOOK_SECRET` (non-empty, non-placeholder); compare with `hmac.compare_digest`; body-size limit, request validation, per-client/route async rate limiter, security headers, configurable CORS allow-list (default none), request IDs, consistent error envelope with no internal details, `/readyz` dependency checks.
6. **Logging:** JSON structured logs with redaction filter (tokens, API keys, DB URLs/passwords, phone-like strings, chat IDs/emails configurable); audit log table for sensitive actions; no raw sensitive prints in new/active paths.
7. **AI security:** untrusted inputs fenced in prompts; outputs validated; restricted actions (payment verification, approvals, campaign release) cannot be executed by AI output alone; tools/permissions are explicit service calls.

## Consequences

- No new dependencies for JWT/passlib; custom token format is small and covered by tests (tamper, expiry, wrong secret, role escalation).
- In-process rate limiter/revocation is single-replica; multi-replica deployments need edge/shared limiter and session revocation store — documented in ops/cloud docs.
- Owner must configure admin password hashes, session secret, webhook secret, and rotate previously exposed credentials before staging.
