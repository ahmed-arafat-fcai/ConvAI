# ADR 0008 — Background Workers: Asyncio Scheduler and DB-Claimed Campaign Worker

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** 1

## Context

The custom asyncio scheduler existed but campaign job registration in polling was disabled; the standalone scheduler was a bare loop using sync DB in a thread; multiple workers would double-send; no per-recipient delivery record, consent, retry, or graceful shutdown existed. No broker (Redis/RabbitMQ/Celery) is installed or justified for current volume.

## Decision

- Extract a robust `convai.workers.scheduler.AsyncScheduler` (cancellable tasks, timeout per job, error logging, graceful `shutdown`, no bare `print`) usable by polling or standalone worker.
- Campaign worker (`convai.workers.campaign_worker`):
  - claims due approved/scheduled/ready campaigns in a transaction using `SELECT ... FOR UPDATE SKIP LOCKED` and transitions to `running` so multiple workers cannot double-run;
  - builds/uses recipient snapshot, filters `contacts.consent_status='opted_in'` and suppression, logs each recipient outcome (`sent`, `failed`, `skipped_no_consent`, `skipped_test`) in `campaign_deliveries`;
  - sends through injected sender port with bounded retry/backoff and rate limit per campaign/message; never constructs Bot at import;
  - finalises `completed` / `completed_with_errors` / `failed`, persists sent/failed counts, supports resuming failed recipients manually (idempotent per campaign+recipient unique key).
- `python -m convai.cli campaign-worker` runs scheduler loop with health logs and signal/graceful shutdown; polling does not own campaign scheduling (process separation), though an optional scheduler flag can enable it for dev.

## Consequences

- Safe horizontal worker scaling at DB claim level without broker infrastructure.
- Delivery is at-least-once at transport boundary; unique delivery log + status transition prevents duplicate sends after recorded success; provider idempotency not available for Telegram (inherent).
- Per-recipient rows can grow; indexes/retention documented.
