"""Checksummed, transactional SQL migration runner.

Design:
- migrations are ordered ``NNNN_name.sql`` files under ``convai/db/migrations``;
- a PostgreSQL session advisory lock serializes concurrent runners;
- applied versions, names, checksums and timings live in ``schema_migrations``;
- drift (edited checksum, deleted file, out-of-order pending file) fails closed;
- each migration runs in its own transaction and records its checksum atomically;
- the runner is explicit (CLI/job), never invoked automatically at app startup.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from convai.db.database import Database, QueryExecutor

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
APPLIED_BY_DEFAULT = "convai-migrator"
MIGRATION_LOCK_ID = 0x434F4E564149  # 'CONVAI' + 'I' (fits signed bigint)

_FILENAME_RE = re.compile(r"^(?P<version>\d{4})_(?P<name>[a-z0-9_]+)\.sql$")

_CREATE_MIGRATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    execution_ms INTEGER,
    applied_by TEXT NOT NULL DEFAULT 'convai-migrator'
);
"""


class MigrationError(Exception):
    """Base class for migration failures safe to show to operators."""


class MigrationDriftError(MigrationError):
    """Raised when applied migrations disagree with files on disk."""


class MigrationExecutionError(MigrationError):
    """Raised when a migration SQL file fails; the transaction is rolled back."""

    def __init__(self, version: str, name: str, reason: str) -> None:
        self.version = version
        self.name = name
        self.reason = reason
        super().__init__(f"Migration {version}_{name} failed: {reason}")


@dataclass(frozen=True)
class MigrationFile:
    version: str
    name: str
    path: Path
    sql: str
    checksum: str

    @property
    def filename(self) -> str:
        return self.path.name

    @property
    def label(self) -> str:
        return f"{self.version}_{self.name}"


@dataclass(frozen=True)
class MigrationStatus:
    version: str
    name: str
    checksum: str
    state: str  # "applied" | "pending" | "drifted"
    applied_at: datetime | None = None
    applied_checksum: str | None = None
    execution_ms: int | None = None


@dataclass(frozen=True)
class MigrationPlan:
    files: tuple[MigrationFile, ...]
    statuses: tuple[MigrationStatus, ...]
    drift: tuple[str, ...]

    @property
    def has_drift(self) -> bool:
        return bool(self.drift)

    @property
    def pending(self) -> tuple[MigrationFile, ...]:
        pending_versions = {s.version for s in self.statuses if s.state == "pending"}
        return tuple(f for f in self.files if f.version in pending_versions)

    @property
    def applied_versions(self) -> tuple[str, ...]:
        return tuple(s.version for s in self.statuses if s.state == "applied")


@dataclass(frozen=True)
class MigrationRunResult:
    applied: tuple[str, ...]
    pending: tuple[str, ...]
    statuses: tuple[MigrationStatus, ...]
    dry_run: bool


def load_migrations(directory: str | Path | None = None) -> tuple[MigrationFile, ...]:
    """Load and validate SQL migration files in ascending version order."""
    base = Path(directory) if directory is not None else MIGRATIONS_DIR
    if not base.is_dir():
        raise MigrationError(f"Migrations directory not found: {base}")
    files: list[MigrationFile] = []
    seen: dict[str, Path] = {}
    for path in sorted(base.glob("*.sql")):
        match = _FILENAME_RE.match(path.name)
        if match is None:
            raise MigrationError(
                f"Invalid migration filename {path.name!r}; expected NNNN_lower_snake.sql"
            )
        version = match.group("version")
        name = match.group("name")
        if version in seen:
            raise MigrationError(
                f"Duplicate migration version {version}: {seen[version].name} and {path.name}"
            )
        raw = path.read_bytes()
        if not raw.strip():
            raise MigrationError(f"Migration file is empty: {path.name}")
        sql = raw.decode("utf-8-sig")
        files.append(
            MigrationFile(
                version=version,
                name=name,
                path=path,
                sql=sql,
                checksum=hashlib.sha256(raw).hexdigest(),
            )
        )
        seen[version] = path
    if not files:
        raise MigrationError(f"No migration files found in {base}")
    files.sort(key=lambda item: item.version)
    return tuple(files)


def _rows_to_applied(
    rows: list[tuple[object, ...]],
) -> dict[str, tuple[str, str, datetime | None, int | None]]:
    applied: dict[str, tuple[str, str, datetime | None, int | None]] = {}
    for row in rows:
        version, name, checksum = str(row[0]), str(row[1]), str(row[2])
        applied_at = row[3] if isinstance(row[3], datetime) else None
        raw_ms = row[4] if len(row) > 4 else None
        execution_ms = int(raw_ms) if isinstance(raw_ms, (int, str)) else None
        applied[version] = (name, checksum, applied_at, execution_ms)
    return applied


def _build_plan(
    files: tuple[MigrationFile, ...],
    applied: dict[str, tuple[str, str, datetime | None, int | None]],
) -> MigrationPlan:
    statuses: list[MigrationStatus] = []
    drift: list[str] = []
    file_versions = {item.version for item in files}
    for item in files:
        recorded = applied.get(item.version)
        if recorded is None:
            statuses.append(
                MigrationStatus(
                    version=item.version,
                    name=item.name,
                    checksum=item.checksum,
                    state="pending",
                )
            )
            continue
        recorded_name, recorded_checksum, applied_at, execution_ms = recorded
        problems: list[str] = []
        if recorded_checksum != item.checksum:
            problems.append("checksum mismatch")
        if recorded_name != item.name:
            problems.append("name mismatch")
        if problems:
            drift.append(
                f"Applied migration {item.label} differs from disk ({', '.join(problems)})"
            )
            state = "drifted"
        else:
            state = "applied"
        statuses.append(
            MigrationStatus(
                version=item.version,
                name=item.name,
                checksum=item.checksum,
                state=state,
                applied_at=applied_at,
                applied_checksum=recorded_checksum,
                execution_ms=execution_ms,
            )
        )
    for version, (name, _checksum, _applied_at, _ms) in applied.items():
        if version not in file_versions:
            drift.append(f"Applied migration {version}_{name} is missing from disk")
    applied_versions = [item.version for item in files if item.version in applied]
    if applied_versions:
        newest_applied = max(applied_versions)
        for item in files:
            if item.version not in applied and item.version < newest_applied:
                drift.append(
                    f"Pending migration {item.label} sorts before applied migration {newest_applied}"
                )
    return MigrationPlan(files=files, statuses=tuple(statuses), drift=tuple(drift))


class MigrationRunner:
    """Applies migration files through a :class:`Database` adapter."""

    def __init__(
        self,
        database: Database,
        migrations_dir: str | Path | None = None,
        *,
        applied_by: str = APPLIED_BY_DEFAULT,
        lock_id: int = MIGRATION_LOCK_ID,
    ) -> None:
        self._db = database
        self._migrations_dir = migrations_dir
        self._applied_by = applied_by
        self._lock_id = lock_id
        self._files: tuple[MigrationFile, ...] | None = None

    def files(self) -> tuple[MigrationFile, ...]:
        if self._files is None:
            self._files = load_migrations(self._migrations_dir)
        return self._files

    async def _ensure_table(self, tx: QueryExecutor) -> None:
        await tx.execute(_CREATE_MIGRATIONS_TABLE)

    async def _load_applied(self, tx: QueryExecutor) -> dict[str, tuple[str, str, datetime | None, int | None]]:
        rows = await tx.fetchall(
            "SELECT version, name, checksum, applied_at, execution_ms "
            "FROM schema_migrations ORDER BY version;"
        )
        return _rows_to_applied(rows)

    async def plan(self) -> MigrationPlan:
        files = self.files()
        async with self._db.transaction() as tx:
            await self._ensure_table(tx)
            applied = await self._load_applied(tx)
        return _build_plan(files, applied)

    async def status(self) -> MigrationPlan:
        return await self.plan()

    async def run(
        self,
        *,
        dry_run: bool = False,
        target: str | None = None,
        allow_drift: bool = False,
    ) -> MigrationRunResult:
        files = self.files()
        target_version: str | None = None
        if target is not None:
            target_clean = str(target).strip()
            if not target_clean:
                raise MigrationError("Target migration cannot be empty")
            match = next(
                (
                    item
                    for item in files
                    if target_clean in {item.version, item.filename, item.label}
                ),
                None,
            )
            if match is None:
                raise MigrationError(f"Unknown target migration: {target_clean}")
            target_version = match.version

        async with self._db.advisory_lock(self._lock_id):
            async with self._db.transaction() as tx:
                await self._ensure_table(tx)
                applied = await self._load_applied(tx)
            plan = _build_plan(files, applied)
            if plan.drift and not allow_drift:
                raise MigrationDriftError("; ".join(plan.drift))

            pending = list(plan.pending)
            if target_version is not None:
                pending = [item for item in pending if item.version <= target_version]
            pending_versions = tuple(item.version for item in pending)
            if dry_run:
                return MigrationRunResult(
                    applied=(),
                    pending=pending_versions,
                    statuses=plan.statuses,
                    dry_run=True,
                )

            applied_now: list[str] = []
            for item in pending:
                started = time.perf_counter()
                try:
                    async with self._db.transaction() as tx:
                        await tx.execute(item.sql)
                        elapsed_ms = int((time.perf_counter() - started) * 1000)
                        await tx.execute(
                            "INSERT INTO schema_migrations "
                            "(version, name, checksum, execution_ms, applied_by) "
                            "VALUES (%s, %s, %s, %s, %s);",
                            (
                                item.version,
                                item.name,
                                item.checksum,
                                elapsed_ms,
                                self._applied_by,
                            ),
                        )
                except MigrationError:
                    raise
                except Exception as exc:
                    raise MigrationExecutionError(
                        item.version, item.name, str(exc) or type(exc).__name__
                    ) from exc
                applied_now.append(item.version)

            async with self._db.transaction() as tx:
                applied_after = await self._load_applied(tx)
            final_plan = _build_plan(files, applied_after)
            return MigrationRunResult(
                applied=tuple(applied_now),
                pending=pending_versions,
                statuses=final_plan.statuses,
                dry_run=False,
            )


__all__ = [
    "APPLIED_BY_DEFAULT",
    "MIGRATION_LOCK_ID",
    "MIGRATIONS_DIR",
    "MigrationDriftError",
    "MigrationError",
    "MigrationExecutionError",
    "MigrationFile",
    "MigrationPlan",
    "MigrationRunResult",
    "MigrationRunner",
    "MigrationStatus",
    "load_migrations",
]
