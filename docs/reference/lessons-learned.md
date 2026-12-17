# Lessons Learned from ConvAI

Practical lessons extracted from reading the implemented code, its
documentation, and the repository-preparation work. Each item names the
evidence in this repository so it can be verified.

---

## 1. Workflow and architecture

1. **A graph node named like a gate must actually gate.**
   `graph.gatekeeper_interceptor` records `latest_user_query` and always routes
   to `compose_reply`. The real escalation machinery (`hitl/gatekeeper.py`)
   exists but is never called. Names created a false impression of safety in
   the architecture. *Lesson:* verify wiring from entry point to side effect,
   not from module existence.
2. **Keep one vocabulary per concept.**
   `core_engine/state_schema.Stage` (`new, qualifying, answering, objection,
   booking, booked, escalated`), the prompt stages (`qualifying, assessing,
   negotiating, awaiting_deposit, booked`), and polling (`completed`) disagree.
   *Lesson:* define a validated enum and use it everywhere state transitions
   are read or written.
3. **One authoritative policy source.**
   The graph prompt asks for a 25% deposit via Vodafone Cash/InstaPay;
   `knowledge_base/sop.md` states 50% with card/bank; legacy `engine.py` and
   `academy_sop.txt` add variants. *Lesson:* prompts should retrieve policy
   from a single versioned store, never embed duplicate facts.
4. **Design the human handoff end-to-end.**
   The HITL UI, admin bot, notifier, dispatcher, and knowledge promotion all
   exist, but the customer ingress never creates a ticket. *Lesson:* trace the
   full loop (customer message → ticket → operator → customer reply → knowledge
   update) before calling it implemented.
5. **UI-embedded business logic diverges.**
   `app.py`, `hitl/cli_manager.py`, `hitl/controller.py`, and `hitl/dispatcher.py`
   implement overlapping action-resolution logic with different side effects.
   *Lesson:* put state transitions in one service layer with tests; keep UIs
   thin.

## 2. LLM integration

1. **Model output is a proposal, not a command.**
   `compose_reply` trusts `data["stage"]` directly to trigger
   `create_booking`. A malformed or manipulated model response can trigger
   booking side effects. *Lesson:* validate against an allow-list and trigger
   side effects from explicit, deterministic rules.
2. **Structured output needs graceful degradation.**
   The `try: json.loads(...) except: fallback` pattern in `graph.py` keeps the
   bot responding when the model violates the JSON contract. Keep it, and log
   the fallback rate.
3. **Never fabricate success on failure.**
   `placement_agent.evaluate_voice_test` returns a positive-sounding fallback
   reply when Gemini fails, which is then persisted as a placement result.
   *Lesson:* return an explicit error/retry state instead of invented feedback.
4. **Deterministic facts belong in code.**
   Appending the booking code and configured escrow number in
   `graph.py` after generation prevents the model from inventing payment
   details. This is a good pattern once the surrounding transition is
   validated.
5. **Configure clients lazily and inject them.**
   Import-time `genai.Client` / `telegram.Bot` / `ChatGoogleGenerativeAI`
   construction in several modules couples imports to environment validity and
   makes testing harder. `receipt_verifier.get_client()` shows the lazy
   alternative.
6. **Don't trust model/database text in HTML.**
   `dashboard_app.py` and `analytics/email_reporter.py` interpolated values
   directly into HTML. Phase 3 added `html.escape`; future templates must keep
   escaping at the rendering edge.
7. **Retrieval quality is a product decision.**
   `core_engine/retriever.py` is a small keyword scorer with an Arabic keyword
   list and a full-document fallback. It is a good zero-infra baseline, but
   needs evaluation data and language/policy ownership before reuse.

## 3. Data and persistence

1. **Schema is part of the application.**
   No migrations or DDL exist; different modules disagree on column names
   (for example `pending_objections`). *Lesson:* commit versioned migrations
   and test them against a clean database.
2. **Constraints enforce invariants that code alone cannot.**
   `receipt_verifier.py` checks for duplicate transaction ids with a `SELECT`
   then `INSERT`, without a shown unique constraint or transaction lock.
   Concurrent requests could double-insert. *Lesson:* enforce uniqueness in the
   database.
3. **"Verified" must mean verified.**
   The receipt flow labels an extracted image `verified` without contacting a
   payment provider or checking amount, receiver, or booking ownership.
   *Lesson:* separate extraction from verification and use explicit states.
4. **Initialise checkpoint storage explicitly.**
   `AsyncPostgresSaver(pool)` is created but `.setup()` is never called and no
   migration creates checkpoint tables. *Lesson:* bootstrap/verify checkpoint
   schema in deployment.
5. **Don't open a pool per message.**
   `run_polling.py` creates `AsyncConnectionPool` and compiles the workflow for
   every incoming update inside the handler. *Lesson:* create once at startup,
   reuse for the process lifetime.
6. **Preserve runtime-mutated data outside source control.**
   `academy_sop.txt` and `knowledge_base/sop.md` accumulated runtime-appended
   operational lines. The repository now gitignores `academy_sop.txt` and ships a
   sanitized template. *Lesson:* runtime data stores belong outside publishable
   source.

## 4. Security and configuration

1. **Sanitize examples before sharing, and rotate anyway.**
   `.env.example` previously held credential-identical values. Placeholders are
   now in place and `.env`/venvs are ignored, but credentials that lived in a
   shared file must be rotated by the owner. *Lesson:* use placeholders in
   templates from day one.
2. **Optional security controls are usually disabled.**
   `TELEGRAM_WEBHOOK_SECRET` only applies if set; the webhook is not registered
   anywhere. *Lesson:* make required secrets fail closed in non-local
   environments.
3. **Authorization cannot be token secrecy.**
   `hitl/controller.py` accepts callbacks/messages from any chat that can reach
   the admin bot, and sends customer replies with the admin bot application.
   Streamlit apps have no login. *Lesson:* implement identity, roles, and
   sender allow-lists at the service boundary.
4. **Marketing needs consent as data.**
   `followup/campaign_manager.get_target_leads` selects distinct `thread_id`s
   from `hitl_actions` and ignores `target_segment`; no opt-out filter exists.
   *Lesson:* model consent/suppression explicitly and enforce approval status
   in the sender path.
5. **In-memory idempotency is per-process only.**
   `webhook/main.py` deduplicates in `_seen` and stores sessions in `sessions`
   in memory; restarts/multiple workers duplicate or lose state. *Lesson:* use
   durable shared storage for ingress state.
6. **Logs leak PII by default.**
   Frequent `print()` calls include customer names, questions, and booking
   references. *Lesson:* structured logging with redaction and retention rules.

## 5. Testing, delivery, and operations

1. **Naming a script `test_*` does not make it a test.**
   Root `test_*.py` files call live Gemini, Telegram, SMTP, and PostgreSQL.
   Pointing pytest at the repository root would execute them. `pytest.ini`
   limits discovery to `tests/`; the offline guard in `conftest.py` blocks
   external connects as a second line of defence.
2. **Test seams need to exist.**
   Faked Gemini, Telegram, and psycopg in `tests/unit/` worked because call
   sites are module-level names that can be monkeypatched. The suite still does
   not cover Streamlit modules or real SQL. *Lesson:* design for injection and
   keep business logic out of UI/import-time code.
3. **Deployment manifests told a smaller story than the code.**
   Compose and Procfile start only the Streamlit control center and polling
   worker; the dashboard, webhook, admin listener, scheduler, and email job are
   absent or disabled. *Lesson:* treat deploy manifests as part of the
   architecture and test the declared process list.
4. **Docker hygiene matters.**
   The image runs as root and has no `CMD`/`HEALTHCHECK`; `.dockerignore` now
   keeps `.env`, virtualenvs, docs, tests, and runtime data out of the build
   context while retaining `knowledge_base/sop.md`. *Lesson:* run as a
   non-root user, define health checks, and exclude runtime policy stores that
   should be mounted.
5. **Python version claims must be measured.**
   The Dockerfile targets Python 3.11; local verification ran on Python 3.14.0
   and CI targets 3.11. Only claim versions that are actually exercised.
6. **Small safe fixes still need verification.**
   HTML escaping was patched and covered by unit tests; `dashboard_app.py`
   could only be compile-checked because importing it runs Streamlit. Document
   the limit instead of overclaiming.

---

## Quick checklist derived from these lessons for CONVIA

- [ ] One policy source; one stage enum; validated transitions.
- [ ] Deterministic side effects with idempotency keys and DB constraints.
- [ ] Payments have submitted/confirmed/rejected states with provider checks.
- [ ] AuthN/AuthZ and audit logs at the service layer.
- [ ] Consent and audience modeled explicitly.
- [ ] Migrations + checkpoint bootstrap versioned and tested.
- [ ] Long-lived pools/clients/graphs initialized once.
- [ ] Offline unit tests in CI; isolated integration tests against disposable DB.
- [ ] Structured logging without PII; real health/readiness checks.
- [ ] Deployment manifests cover every process; containers non-root with health checks.
