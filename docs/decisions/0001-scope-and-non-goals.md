# ADR 0001 — Repository Preparation Scope and Non-Goals

- **Status:** Accepted (repository preparation)
- **Date:** 2026-12-17
- **Context:** ConvAI is being published to GitHub as a technical reference and
  learning resource for the CONVIA team. It must be safe to publish, honest
  about its limitations, and still behave like the original project.

---

## Context

The repository was audited and found to contain exposed credential-like values
in `.env.example`, a hard-coded payment number and chat id, runtime-mutated
policy files, a `test_*` script that could call Gemini during collection, unsafe
HTML interpolation, and numerous architectural/security gaps. The goal was
**preparation for publication**, not modernization or a rewrite.

---

## Decision

Execute six sequential phases with the following permitted changes:

1. **Security containment:** sanitize `.env.example`; add `.gitignore` and
   `.dockerignore`; externalize the escrow payment number (`ESCROW_PAYMENT_NUMBER`)
   and the `read_lead.py` chat id (`LEAD_THREAD_ID`); replace identifiers in
   docs with placeholders. Never modify `.env`.
2. **Content sanitization:** remove runtime-appended lines from
   `knowledge_base/sop.md`; keep `academy_sop.txt` locally, gitignore it, add
   `knowledge_base/academy_sop.example.txt`; move architecture PNGs to
   `docs/architecture/assets/`; add warning banners to manual `test_*.py`
   scripts.
3. **Structure/configuration:** keep root entry modules in place; fix missing
   direct dependencies (`typing_extensions`, `nest_asyncio`); drop the unused
   explicit `APScheduler` pin; add `requirements-dev.txt` and `pytest.ini`.
4. **Quality/testing:** escape dynamic HTML in `analytics/email_reporter.py`
   and `dashboard_app.py`; add an offline unit test suite and root
   `conftest.py` guard; add `.github/workflows/ci.yml`.
5. **Documentation:** preserve `docs/architecture/01`–`06`, add documentation
   index, CONVIA mapping, legacy-modules inventory, lessons learned,
   development setup, test strategy, operations runbook, and this ADR.
6. **Release preparation:** rewrite `README.md`, add `SECURITY.md` and
   `CONTRIBUTING.md`, run final secret scan, and produce a release-readiness
   checklist.

---

## Non-goals (explicitly not done)

| Not done | Reason |
| --- | --- |
| Rebuilding or redesigning the application | Preserve architecture and business logic per instructions. |
| Fixing unwired HITL gatekeeper, campaign approval/consent, admin-bot authorization, Streamlit auth, payment verification semantics, schema/migrations, per-message pool/compile, import-time clients, logging/PII, stage vocabulary conflicts, policy conflicts | Business-logic/architectural changes beyond safe preparation scope; documented for CONVIA instead. |
| Deleting legacy or apparently unused modules | Prohibited without owner decision; catalogued in `docs/reference/legacy-modules.md`. |
| Creating `LICENSE` | Ownership and licensing are unconfirmed; documented as an owner blocker. |
| Rotating credentials | Owner action through provider dashboards; the agent must not rotate credentials. |
| Initializing Git, committing, or pushing | Owner will initialize and publish after review. |
| Contacting Telegram, Gemini, SMTP, or PostgreSQL | Not permitted during preparation; all tests use fakes/offline guard. |
| Adding frameworks or upgrading pinned packages | No unnecessary dependencies; preserved working pins except justified additions. |
| Editing `.env` or `academy_sop.txt` | Protected local data. |

---

## Consequences

- The repository is safe for owner review with placeholders and ignore rules,
  and passes an offline unit suite.
- Known security/operational limitations remain in the code; they are
  documented, not claimed fixed.
- Credentials that were previously in `.env.example` remain a risk until the
  owner rotates them.
- Ownership/licensing must be resolved before public publication.
- Future work for CONVIA should follow `docs/reference/convia-mapping.md` rather
  than treating ConvAI as production-ready.
