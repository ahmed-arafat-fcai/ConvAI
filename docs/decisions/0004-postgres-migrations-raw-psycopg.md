# ADR 0004 — PostgreSQL Persistence, Raw psycopg, and Checksummed SQL Migrations

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** 1

## Context

The repository had no DDL/migrations, constraints, or indexes; schema existed only as SQL strings. PostgreSQL and `psycopg` 3 / `psycopg-pool` are already used and installed, and LangGraph checkpointing is PostgreSQL-specific. Alembic and SQLAlchemy are not installed, and this engagement forbids network installs/external dependencies. The schema is modest and raw SQL already dominates.

## Decision

- Keep **PostgreSQL + psycopg 3 async + psycopg-pool**.
- Use explicit repository classes/unit-of-work with parameterized SQL, transactions, and pooled connections; no ORM.
- Create versioned SQL files under `convai/db/migrations/` and a small custom runner:
  - `0001_baseline.sql` for clean installs with full PK/FK/unique/check/index definitions.
  - `0002_upgrade_legacy.sql` additive, idempotent, non-destructive upgrade (IF NOT EXISTS, `NOT VALID` constraints where needed, audit-preserving relabel of legacy unverified receipts).
  - Runner takes an advisory lock, validates checksums in `schema_migrations`, applies each file transactionally, fails on drift, supports dry-run/status, never runs automatically at app startup and never targets production without explicit owner flags.
- Balance: no destructive drops, no silent data discard; forward-only migrations with backup/restore rollback documented.

## Consequences

- Zero new dependencies and works offline; constraints/indexes become reviewable artefacts.
- More manual SQL maintenance and no autogeneration; runner must be well tested (tests use fake connections because local PostgreSQL is unavailable).
- Live migration verification on a clean DB is blocked in this workspace (`psql`/Docker missing) and must be performed in CI/owner staging.
