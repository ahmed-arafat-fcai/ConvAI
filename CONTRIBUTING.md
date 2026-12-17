# Contributing

ConvAI is maintained as a **technical reference and learning resource** for the
CONVIA team. Contributions should improve clarity, safety, and testability
without turning the repository into a rewrite of the original project.

---

## Before You Start

- Read `README.md`, `docs/reference/convia-mapping.md`, and
  `docs/decisions/0001-scope-and-non-goals.md` to understand what is wired,
  unwired, legacy, or intentionally unchanged.
- Do not include credentials, personal data, real chat ids, payment numbers, or
  copy of a local `.env`. See `SECURITY.md`.
- Do not delete legacy or apparently unused modules without an owner decision;
  record status in `docs/reference/legacy-modules.md` instead.
- No `LICENSE` file exists yet because ownership/licensing has not been
  confirmed. Do not add a license file or relicense code; raise it with the
  owner first.

---

## Useful Contributions

- Correcting documentation where it does not match the source code.
- Adding **offline** unit tests under `tests/unit/` with fakes for external
  services.
- Small, safe fixes (for example output escaping, input validation that does not
  alter intended business logic) with tests.
- Improving setup/runbook guidance and failure-mode documentation.
- Reporting bugs with clear reproduction notes (without secrets or personal
  data).

For larger architectural changes (auth, schema migrations, payment verification,
campaign consent, HITL wiring, etc.), open a discussion with the owner first;
these are documented as CONVIA implementation work rather than repository
preparation changes.

---

## Development Workflow

1. Create a branch in your own fork/clone (the owner manages publication).
2. Set up an environment as described in `docs/development/setup.md`:

   ```bash
   python3.11 -m venv .venv
   source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   ```

3. Make your change, keeping edits focused and consistent with surrounding
   style. Do not upgrade pinned dependencies casually or introduce new
   frameworks.
4. Run verification:

   ```bash
   python -m compileall -q core_engine analytics integrations webhook hitl followup config.py graph.py llm.py app.py dashboard_app.py run_polling.py read_lead.py
   pytest -q
   ```

5. Update relevant docs (including `docs/REPOSITORY_PREPARATION_PROGRESS.md` if
   the change affects preparation status or inventory).

---

## Test Rules

- Automated tests belong in `tests/` and must run without real credentials or
  external calls. Keep `pytest.ini`'s `testpaths = tests` scoping and the
  offline guard in root `conftest.py`.
- Do not put token-shaped secrets in test files; dummy values are constructed in
  `conftest.py`.
- Do not run the root `test_*.py` manual scripts (or target them with pytest)
  unless you have isolated credentials/data and explicit authorization — they
  call Gemini, send Telegram messages/emails, and insert database rows.
- If you fix a security issue, add a test that would fail without the fix, and
  only describe it as fixed if verified.

---

## Pull Request Checklist

- [ ] Change is limited to the stated purpose; no business-logic rewrite.
- [ ] No secrets, personal data, `.env`, virtualenvs, caches, or generated
      reports added.
- [ ] `pytest -q` passes locally (offline).
- [ ] `python -m compileall ...` passes.
- [ ] Docs updated if behavior/structure changed.
- [ ] Legacy modules not deleted; changes to their status documented.
- [ ] Security implications documented (or fixed with tests).

---

## Reporting Bugs and Security Issues

- Regular bugs: open an issue with component, expected vs actual behavior, and
  sanitized logs.
- Security issues: follow `SECURITY.md` and report privately; do not include
  exploit details or secrets in public issues.
