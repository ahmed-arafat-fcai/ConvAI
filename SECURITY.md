# Security Policy

ConvAI is a **technical reference repository**, not a production service. It
still contains legacy security weaknesses that are documented rather than fixed
(see `docs/architecture/06-technical-analysis.md` and the "Known Limitations"
section of `README.md`). Please keep that in mind when reporting or triaging
issues.

---

## Credential Exposure and Required Owner Rotation

The original `.env.example` contained credential-like values, and source/docs
contained a hard-coded payment number and Telegram chat id. During repository
preparation:

- `.env.example` was rewritten to contain **placeholders only** (variable names
  preserved; `ESCROW_PAYMENT_NUMBER` and `LEAD_THREAD_ID` added).
- The hard-coded payment number was moved to the `ESCROW_PAYMENT_NUMBER`
  environment variable; the hard-coded chat id in `read_lead.py` was moved to
  `LEAD_THREAD_ID`.
- The payment number and chat id were replaced with placeholders in architecture
  docs.
- `.gitignore` excludes `.env`, other `.env.*` files, virtualenvs, caches,
  runtime data, logs, local databases, and generated reports.
- `.dockerignore` excludes `.env`, virtualenvs, caches, docs/tests, and runtime
  data from the Docker build context.

**Owner action required:** because the old `.env.example` held credential-like
values that matched a local `.env`, the project owner must rotate the affected
credentials manually through the provider dashboards:

1. Google Gemini API key (Google AI Studio).
2. Customer Telegram bot token (BotFather).
3. Admin Telegram bot token (BotFather).
4. PostgreSQL password / connection string (database provider).
5. SMTP password / app password (mail provider).

Do not paste credential values into this repository, issues, or pull requests.
The original `.env` was **not modified** during preparation and is not part of
the publishable repository.

The repository preparation screens files by credential shape only; it cannot
prove that a credential was never copied elsewhere (old clones, caches, chat
logs). Treat any credential that ever existed in a shared copy as exposed.

---

## Reporting a Vulnerability

- Report security issues **privately** to the repository owner/maintainer
  through the channel the owner provides for the CONVIA team (for example
  GitHub private vulnerability reporting once enabled).
- Do **not** open a public issue containing secrets, personal data, live chat
  ids, payment numbers, or reproduction steps that could harm a deployed
  instance.
- Include: affected file/component, a description of impact, and the minimal
  conditions required to reproduce. Redact all credential values and personal
  data.
- This is a reference repository without a security team or SLA; reports are
  handled on a best-effort basis by the owner.

---

## Handling Secrets in Contributions

- Never commit `.env`, `.streamlit/secrets.toml`, keys, tokens, passwords,
  connection strings with credentials, real payment numbers, or customer chat
  ids.
- Use `.env.example` placeholders and synthetic test values only.
- Tests must not call Telegram, Gemini, SMTP, or PostgreSQL. The root
  `conftest.py` blocks outbound network access and injects dummy credentials;
  keep that behavior intact when adding tests.
- If a secret is committed accidentally, notify the owner immediately so the
  credential can be rotated — removing it in a later commit is not sufficient.

---

## Known Security Limitations (Reference-Only Code)

These are properties of the legacy design, documented here so nobody mistakes
the repository for a hardened application:

- No authentication/authorization on Streamlit operator screens; admin bot has
  no sender allow-list and sends customer replies using the admin bot token.
- Receipt verification marks extracted images `verified` without payment-provider
  confirmation or amount/receiver/owner validation.
- Campaign sender does not enforce approval status; recipient selection has no
  consent/opt-out filtering.
- HITL gatekeeper is not connected to customer ingress.
- Webhook secret is optional, update dedupe and sessions are in-memory, and the
  graph result is only partially copied back into state.
- Database schema/migrations are absent; some writers and readers disagree on
  column names.
- Import-time client construction, per-message DB pools/graph compilation, and
  `print()`-based logging that can include customer PII.
- No prompt-injection guardrails; stored/model content should be treated as
  untrusted even where HTML escaping was added.

If you need a hardened system for CONVIA, follow the guidance in
`docs/reference/convia-mapping.md` rather than deploying this code directly.
