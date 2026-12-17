# Repository Preparation Progress

Tracks the work performed to prepare ConvAI for GitHub publication as a
technical reference for the CONVIA team.

**Rules honoured throughout:** no application rebuild, no architecture
redesign, no business-logic rewrite, no external service calls, no Git
initialization, no deletion of legacy modules. The original `.env` is never
modified.

---

## Phase 0 — Security Containment and Secret Protection

**Status:** COMPLETED

### Tasks completed

- Inspected every publishable file for credential-shaped values using masked
  pattern matching. Values were never printed.
- Rebuilt `.env.example` with placeholders only, preserving every existing
  variable name and adding `ESCROW_PAYMENT_NUMBER` and `LEAD_THREAD_ID`.
- Left `.env` untouched (SHA-256 verified identical before and after).
- Removed the hard-coded escrow/payment number from `graph.py`; it is now read
  from `ESCROW_PAYMENT_NUMBER` through `config.py`.
- Removed the hard-coded Telegram chat id from `read_lead.py`; it now comes from
  `LEAD_THREAD_ID`.
- Replaced the payment number and chat id in `docs/architecture/03`, `04`, `06`
  with `<ESCROW_PAYMENT_NUMBER>` / `<TELEGRAM_CHAT_ID>` placeholders.
- Expanded `.gitignore` (secrets, venvs, caches, runtime data, logs, local DBs,
  IDE files, generated reports).
- Added `.dockerignore` so `.env`, virtualenvs, caches, docs, tests and runtime
  data cannot enter the Docker build context, while keeping
  `knowledge_base/sop.md` (runtime data) in it.

### Files created

- `.dockerignore`

### Files modified

- `.env.example`
- `.gitignore`
- `config.py`
- `graph.py`
- `read_lead.py`
- `docs/architecture/03-business-workflows.md`
- `docs/architecture/04-sequence-diagrams.md`
- `docs/architecture/06-technical-analysis.md`

### Verification performed

| Check | Result |
| --- | --- |
| `.env` SHA-256 unchanged | PASS |
| `.env.example` contains placeholders only | PASS |
| No value in `.env.example` equals a secret in `.env` | PASS (only non-secret `SMTP_PORT`, `LLM_MODEL` match) |
| Google API key pattern across publishable files | 0 matches |
| Telegram bot token pattern across publishable files | 0 matches (placeholder no longer token-shaped) |
| PostgreSQL URL with embedded password | 1 match — placeholder in `.env.example` only |
| Escrow/payment phone number | 0 matches |
| Hard-coded Telegram chat id | 0 matches |
| `.gitignore` covers secrets, venvs, caches, runtime data | PASS |
| `.dockerignore` excludes `.env` and venv, keeps `knowledge_base/sop.md` | PASS |

### Remaining issues

- **Owner action required:** the credentials that were previously present in
  `.env.example` (Gemini key, both Telegram bot tokens, PostgreSQL password,
  SMTP password) must be rotated manually in the provider dashboards. Rotation
  was intentionally not attempted here.
- `.env` still exists locally by design (gitignored, excluded from Docker).
- The Dockerfile still runs as root; changing this would break runtime writes to
  `academy_sop.txt`, so it is documented instead of changed.

---

## Phase 1 — Content Sanitization and Repository Safety

**Status:** COMPLETED

### Tasks completed

- Removed the two runtime-appended lines from `knowledge_base/sop.md` (auto-learned
  entries added by `core_engine/curator_agent.learn_and_update_sop`); the curated
  SOP content is preserved.
- Left the original `academy_sop.txt` untouched (runtime-mutated policy store) and
  gitignored it. Added `knowledge_base/academy_sop.example.txt` as a sanitized
  structural template.
- Moved the two architecture diagrams from `New/` to `docs/architecture/assets/`
  with descriptive filenames; SHA-256 verified identical after the move.
  `New/` was removed because it was empty after the move.
- Referenced both diagrams from `docs/architecture/01-system-overview.md` and
  added a note about the `academy_sop.txt` runtime store.
- Updated `docs/architecture/06-technical-analysis.md` entries that described
  `.env.example` exposure in the present tense so they reflect the sanitized
  state and the remaining owner rotation action.
- Added a "MANUAL INTEGRATION SCRIPT" banner to each `test_*.py` script stating
  its external side effects and that it is excluded from CI.
- Confirmed no generated report (`executive_report_preview.html`) exists in the
  workspace; `.gitignore` excludes it and other generated artifacts.
- Re-scanned publishable files (excluding `.env`, `venv/`, `__pycache__`):
  0 matches for Google key shape, Telegram token shape, payment phone number,
  and Telegram chat id.

### Files created

- `knowledge_base/academy_sop.example.txt`
- `docs/architecture/assets/convai-architecture-flowchart.png` (moved)
- `docs/architecture/assets/convai-system-architecture-overview.png` (moved)

### Files modified

- `knowledge_base/sop.md`
- `docs/architecture/01-system-overview.md`
- `docs/architecture/06-technical-analysis.md`
- `test_campaign_agent.py`
- `test_email_dispatch.py`
- `test_followup.py`
- `test_full_hitl_flow.py`
- `test_hitl_alert.py`

### Files moved / removed

- `New/ConvAI Architecture Flowchart.png` → `docs/architecture/assets/convai-architecture-flowchart.png`
- `New/ConvAI System Architecture Overview.png` → `docs/architecture/assets/convai-system-architecture-overview.png`
- `New/` directory removed (empty after move)
- No source module was deleted.

### Verification performed

| Check | Result |
| --- | --- |
| `py_compile` on all modified Python files | PASS |
| Sensitive identifier scan across publishable files | PASS (0 matches) |
| Diagram hashes unchanged after move | PASS |
| Asset and template paths referenced from docs exist | PASS |
| Original `academy_sop.txt` not modified | PASS |

### Remaining issues

- `knowledge_base/sop.md` still contains sample academy policy (prices, deposit
  terms) as a demonstration knowledge base. It is generic sample content, but the
  owner should confirm it may be published.
- The manual `test_*.py` scripts remain side-effecting by design; they are
  documented, not rewritten.

---

## Phase 2 — Repository Structure and Configuration

**Status:** COMPLETED (LICENSE intentionally not created — owner decision)

### Tasks completed

- Reviewed the full tree and confirmed package boundaries already follow the
  intended layout (`core_engine/`, `hitl/`, `followup/`, `analytics/`,
  `integrations/`, `knowledge_base/`, `webhook/`, `docs/`).
- Kept root-level runtime entry modules in place (`app.py`, `dashboard_app.py`,
  `graph.py`, `run_polling.py`, `read_lead.py`, `config.py`, `llm.py`) because
  moving them would break imports, `Procfile`, and Docker commands.
- Added `tests/` and `.github/workflows/` directories without moving source.
- Reviewed `requirements.txt` against actual imports:
  - Added `typing_extensions==4.16.0` (imported by
    `core_engine/state_schema.py`).
  - Added `nest_asyncio==1.6.0` (imported by `dashboard_app.py`).
  - Removed the standalone `APScheduler==3.11.3` pin: no module imports
    `apscheduler`; the installed version remains supplied transitively by
    `python-telegram-bot[job-queue]`.
  - Preserved every other version pin unchanged.
- Created `requirements-dev.txt` (`-r requirements.txt` plus `pytest==9.2.0`).
  Installed pytest into the local venv only (`pytest`, `pluggy`, `iniconfig`).
- Reviewed Python compatibility: `Dockerfile` targets `python:3.11-slim` and CI
  now runs Python 3.11; the local venv is Python 3.14.0 and was used for
  verification. No compatibility claim is made for other versions.
- Reviewed `Dockerfile`, `docker-compose.yml`, `Procfile`: no changes required
  beyond `.dockerignore` from Phase 0; existing limitations (root user, no
  `CMD`/`HEALTHCHECK`, no database service in compose) are documented instead.
- Did **not** create `LICENSE` — ownership/licensing is unconfirmed (release
  blocker).

### Files created

- `tests/` (test package and unit suite)
- `requirements-dev.txt`
- `pytest.ini`
- `conftest.py` (offline/dummy-environment test guard)
- `.github/workflows/ci.yml`

### Files modified

- `requirements.txt`

### Verification performed

| Check | Result |
| --- | --- |
| Imports/references checked before keeping root modules in place | PASS |
| `requirements.txt` additions traceable to source imports | PASS |
| `python -m compileall` over all application modules | PASS |
| Dependency pins otherwise unchanged | PASS |

### Remaining issues

- `LICENSE` missing by design; owner must confirm ownership and license.
- Docker image runs as root and has no `CMD`/`HEALTHCHECK`; compose has no
  PostgreSQL service (documented in `docs/operations/runbook.md`).
- Local venv contains extra packages (e.g. `chromadb`, `onnxruntime`) not listed
  in `requirements.txt`; it is gitignored and dockerignored.

---

## Phase 3 — Code Quality, Testing, and Reliability

**Status:** COMPLETED

### Tasks completed

- Fixed unsafe HTML interpolation of model- and database-derived text:
  - `analytics/email_reporter.py`: all dynamic values (priority actions,
    executive summary, predictions, five department insights) are now passed
    through `html.escape`.
  - `dashboard_app.py`: dynamic values rendered into HTML (assessment level,
    target language, areas for growth, objection text, proposed answer,
    executive summary, predictions) are now passed through `html.escape`.
- Built an offline automated unit-test suite under `tests/unit/` using local
  fakes for Gemini, Telegram, and PostgreSQL. No application business logic was
  changed.
- Added root `conftest.py` which, before any application import:
  - injects placeholder credentials and disables `python-dotenv` so the real
    `.env` is never read in tests;
  - blocks outbound TCP connections to non-loopback hosts (loopback kept for
    asyncio's Windows socket-pair emulation);
  - has a self-test proving external connects are blocked.
- Scoped pytest discovery with `pytest.ini` (`testpaths = tests`) so the root
  `test_*.py` manual scripts are never collected by plain `pytest`.
- Added `.github/workflows/ci.yml`: Python 3.11, installs
  `requirements-dev.txt`, byte-compiles application modules, runs `pytest -q`
  with no secrets and no external services.
- Added a repository hygiene test scanning publishable files for
  credential-shaped patterns and asserting `.gitignore` / `.dockerignore`
  protections.
- Documented (not fixed) architecture issues in Phase 4 docs: unwired
  gatekeeper, HITL integration gaps, receipt verification without provider
  check, campaign approval/consent gaps, voice assessment limitations, admin bot
  authorization gaps, unauthenticated Streamlit apps, optional webhook secret,
  missing schema/migrations, per-message pool/compile lifecycle, import-time
  clients, logging/PII exposure, dead modules, `datetime.utcnow()`.

### Files created

- `pytest.ini`
- `conftest.py`
- `tests/conftest.py`
- `tests/unit/test_config.py`
- `tests/unit/test_booking_code.py`
- `tests/unit/test_retriever.py`
- `tests/unit/test_graph.py`
- `tests/unit/test_receipt_verifier.py`
- `tests/unit/test_email_template.py`
- `tests/unit/test_webhook.py`
- `tests/unit/test_repository_hygiene.py`
- `tests/unit/test_network_guard.py`
- `.github/workflows/ci.yml`

### Files modified

- `analytics/email_reporter.py`
- `dashboard_app.py`

### Verification performed

| Check | Result |
| --- | --- |
| `pytest -q` (local venv, Python 3.14.0) | **40 passed, 0 failed, 0 skipped** |
| Collection scope check (`--collect-only`) | Only `tests/unit/*`; no root manual scripts |
| `python -m compileall` application modules | PASS |
| External network guard active | PASS (`test_external_tcp_connect_is_blocked`) |
| Credential-pattern scan in publishable files | PASS (0 matches) |
| `.gitignore` / `.dockerignore` assertions | PASS |
| External services contacted | None (all fakes; `.env` not loaded) |

### Remaining issues

- The manual root `test_*.py` scripts are **not** part of the automated suite;
  they still target real Gemini/Telegram/SMTP/PostgreSQL and must only be run
  deliberately with isolated credentials.
- `dashboard_app.py` and `app.py` have no automated tests because importing them
  starts Streamlit UI execution; the escaping change in `dashboard_app.py` was
  verified by compilation and code review only.
- CI has not been executed on GitHub; it was validated locally only.
- Known architecture/security limitations listed above remain open by scope and
  are documented for CONVIA rather than refactored.

---

## Phase 4 — Documentation and CONVIA Technical Reference

**Status:** COMPLETED

### Tasks completed

- Preserved as-built architecture docs `docs/architecture/01`–`06`; fixed two
  consistency points:
  - `02-component-architecture.md` config table now includes
    `ESCROW_PAYMENT_NUMBER` and `LEAD_THREAD_ID`.
  - `04-sequence-diagrams.md` SQ-12 now shows `thread_id=LEAD_THREAD_ID` and
    notes the previously hard-coded chat id is gone.
- Created documentation index with reading order and status legend.
- Created CONVIA mapping with the six required sections:
  Reusable Concepts and Patterns; Existing Implementations Worth Studying;
  Legacy Implementations – Reference Only; Incomplete or Unwired Components;
  Missing Capabilities; Lessons to Apply Differently in CONVIA.
- Created legacy-modules inventory with static import evidence, dependency
  notes, manual-script hazard table, and "not legacy" contrast list.
- Created lessons-learned reference grounded in source evidence and a CONVIA
  checklist.
- Created development setup guide (Python versions, env table, installation,
  safe tests, running components, manual-script hazards).
- Created testing strategy (categories, safety mechanisms, test inventory,
  coverage gaps, manual scripts, CI description).
- Created operations runbook (entry points, pre-flight, health checks, failure
  modes, deployment gaps, Docker review notes).
- Created ADR 0001 recording scope and explicit non-goals.

### Files created

- `docs/README.md`
- `docs/reference/convia-mapping.md`
- `docs/reference/legacy-modules.md`
- `docs/reference/lessons-learned.md`
- `docs/development/setup.md`
- `docs/testing/test-strategy.md`
- `docs/operations/runbook.md`
- `docs/decisions/0001-scope-and-non-goals.md`

### Files modified

- `docs/architecture/02-component-architecture.md`
- `docs/architecture/04-sequence-diagrams.md`

### Verification performed

| Check | Result |
| --- | --- |
| Local markdown links across all publishable `.md` files | PASS (61 links checked, 0 broken) |
| Reference diagrams exist under `docs/architecture/assets/` and are linked | PASS |
| Wired / unwired / incomplete / missing distinctions present | PASS (architecture docs + mapping) |
| CONVIA mapping has all six required section headings | PASS |
| Docs match actual modules/entry points/volumes checked against source | PASS |

### Remaining issues

- `knowledge_base/sop.md` sample policy should be confirmed publishable by the
  owner.
- CI workflow and live external behavior remain unverified on real services.

---

## Phase 5 — Final GitHub Release Preparation

**Status:** COMPLETED (publishable after owner actions listed below)

### Tasks completed

- Rewrote `README.md` with: reference-only notice, introduction, original
  purpose, status-at-a-glance, key capabilities, accurate high-level
  architecture diagram and flow notes, technology stack, repository structure,
  prerequisites, environment table (including `ESCROW_PAYMENT_NUMBER`,
  `LEAD_THREAD_ID`), sanitized `.env.example` note and credential-rotation
  warning, safe local setup, testing instructions, manual-script warnings,
  component run table, documentation links, known limitations/security warnings,
  legacy/reference-only notice, and license status.
  Removed stale claims that `.env.example` contains credentials, that
  `nest_asyncio` is missing, or that `APScheduler` is pinned directly.
- Added `SECURITY.md` with credential-exposure/rotation notice (owner action for
  5 credential groups), private reporting guidance, contribution secret rules,
  and documented known security limitations.
- Added `CONTRIBUTING.md` with reference-repo scope, test rules, workflow,
  pull-request checklist, and license-ownership note.
- Did **not** create `LICENSE` (ownership/licensing unconfirmed).
- Final secret scan across publishable files (excluding `.env`, `venv/`,
  `__pycache__/`, `.pytest_cache/`, binaries): 0 matches for Google API key
  shape, Telegram bot token shape, Egyptian payment number shape, known chat-id
  shape; the only `postgres://user:pass@` match is the intentional placeholder
  in `.env.example`.
- Re-verified `.env` SHA-256 unchanged
  (`BD02C0BD8040AB3038425383B0AD288A19D6DD84CBF7E5006FC553FA6BD32B50`, 603 bytes).
- Verified `.gitignore` and `.dockerignore` protections via automated tests and
  inspection; Docker build context excludes `.env`, venv, docs/tests, runtime
  data, while keeping `knowledge_base/sop.md`.
- Confirmed repository was not initialized as Git and no commits/pushes were
  made.
- Final offline test run after all code/doc changes: **40 passed, 0 failed,
  0 skipped**; `compileall` passed.

### Files created

- `SECURITY.md`
- `CONTRIBUTING.md`

### Files modified

- `README.md`
- `docs/REPOSITORY_PREPARATION_PROGRESS.md`

### Release-readiness checklist

- [x] Secret scan passed (publishable files; placeholders only in `.env.example`).
- [x] Sensitive content sanitized (payment number, chat id, runtime SOP lines, diagrams relocated).
- [x] `.gitignore` verified.
- [x] `.dockerignore` verified.
- [x] Docker configuration reviewed (limitations documented; `.dockerignore` prevents secret inclusion).
- [x] Repository structure reviewed.
- [x] Dependencies reviewed (`typing_extensions`, `nest_asyncio` added; `APScheduler` direct pin removed; dev requirements separated).
- [x] Safe tests executed (40 passed offline; network blocked).
- [x] Documentation completed.
- [x] README completed.
- [x] Architecture references verified (local links and asset paths valid).
- [x] No accidental business-logic changes (only intentional safety/config changes: env externalization, HTML escaping).
- [x] No unapproved legacy module deletion (zero source modules deleted).
- [x] Ownership and license status documented (LICENSE intentionally absent; blocker recorded).

### Remaining owner actions (blockers for public publication)

1. **Rotate exposed credentials** in provider dashboards: Gemini API key,
   customer Telegram bot token, admin Telegram bot token, PostgreSQL password,
   SMTP password (see `SECURITY.md`). The old `.env.example` contained values
   identical to the local `.env`.
2. **Confirm ownership and choose a license.** No `LICENSE` exists; until this
   is confirmed, do not publish publicly.
3. Optional: confirm `knowledge_base/sop.md` sample business policy may be
   published.
4. Owner to initialize Git, review final report, commit, and push manually.
   Before pushing, run `git status --ignored` (or equivalent) to confirm `.env`,
   `academy_sop.txt`, `venv/`, caches, and `executive_report_preview.html` are
   not staged.
