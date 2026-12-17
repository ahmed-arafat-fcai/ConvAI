"""Migration CLI: ``python -m convai.db.migrate [status|plan|run]``.

The runner is explicit: application startup never migrates automatically.
Docker/CI/staging invoke this command as a dedicated job before starting the
API/worker processes. No secrets are printed.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from convai.compat import configure_event_loop_policy
from convai.db.database import Database, database_from_settings
from convai.db.migrations import (
    MigrationDriftError,
    MigrationError,
    MigrationExecutionError,
    MigrationPlan,
    MigrationRunner,
)
from convai.settings import get_settings


def _format_plan(plan: MigrationPlan) -> str:
    lines = []
    for status in plan.statuses:
        marker = {"applied": "=", "pending": "+", "drifted": "!"}.get(status.state, "?")
        line = f"[{marker}] {status.version}_{status.name} ({status.state})"
        if status.execution_ms is not None:
            line += f" {status.execution_ms}ms"
        lines.append(line)
    for warning in plan.drift:
        lines.append(f"DRIFT: {warning}")
    return "\n".join(lines) if lines else "No migrations found"


async def _run_async(args: argparse.Namespace, database: Database) -> int:
    runner = MigrationRunner(database, applied_by=args.applied_by)
    if args.command in {"status", "plan"}:
        plan = await runner.plan()
        print(_format_plan(plan))
        return 1 if plan.has_drift else 0

    result = await runner.run(
        dry_run=args.dry_run,
        target=args.target,
        allow_drift=args.allow_drift,
    )
    mode = "DRY RUN" if result.dry_run else "APPLIED"
    print(f"{mode}: {', '.join(result.applied) if result.applied else 'none'}")
    if result.dry_run:
        print(f"PENDING: {', '.join(result.pending) if result.pending else 'none'}")
    for status in result.statuses:
        print(f"[{status.state}] {status.version}_{status.name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m convai.db.migrate",
        description="Plan or apply ConvAI PostgreSQL migrations.",
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="status",
        choices=("status", "plan", "run"),
        help="status/plan are read-only; run applies pending migrations",
    )
    parser.add_argument("--dry-run", action="store_true", help="show pending migrations without applying")
    parser.add_argument("--target", default=None, help="apply up to this migration (version, label or filename)")
    parser.add_argument("--allow-drift", action="store_true", help="continue despite detected drift (operator override)")
    parser.add_argument("--applied-by", default="convai-migrator", help="actor recorded in schema_migrations")
    return parser


def main(argv: Sequence[str] | None = None, *, database: Database | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command in {"status", "plan"} and (args.dry_run or args.target or args.allow_drift):
        parser.error("--dry-run/--target/--allow-drift only apply to the 'run' command")
    try:
        configure_event_loop_policy()
        target_db = database or database_from_settings(get_settings(), pooled=False)
        return asyncio.run(_run_async(args, target_db))
    except (MigrationDriftError, MigrationExecutionError, MigrationError) as exc:
        print(f"Migration error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # connection/configuration errors: safe, no DSN
        print(f"Migration failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
