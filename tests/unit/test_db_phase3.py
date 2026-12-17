"""Offline unit tests for the Phase 3 database layer.

The real PostgreSQL server is not available in this environment, so these tests
exercise the migration runner and every repository against deterministic
in-memory fakes and statically validate the SQL migration files. No network or
database connection is opened.
"""
from __future__ import annotations

import asyncio
import re
from collections import deque
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import convai.db.database as database_module
import convai.db.repositories as repositories_module
from convai.db.database import (
    Database,
    DirectAsyncDatabase,
    PostgresDatabase,
    QueryExecutor,
    _PsycopgSession,
    database_from_settings,
)
from convai.db.migrations import (
    MIGRATION_LOCK_ID,
    MIGRATIONS_DIR,
    MigrationDriftError,
    MigrationError,
    MigrationExecutionError,
    MigrationRunner,
    load_migrations,
)
from convai.db.repositories import (
    PostgresAuditRepository,
    PostgresBookingRepository,
    PostgresCampaignRepository,
    PostgresHitlRepository,
    PostgresKnowledgeRepository,
    PostgresPlacementRepository,
    PostgresReceiptRepository,
)
from convai.domain.enums import (
    CampaignStatus,
    ConsentStatus,
    DeliveryStatus,
    HitlStatus,
    ReceiptStatus,
)
from convai.domain.models import (
    AuditEntry,
    BookingRecord,
    Campaign,
    CampaignDelivery,
    Contact,
    HitlAction,
    KnowledgeEntry,
    PlacementRecord,
    ReceiptClaim,
)
from convai.errors import ConfigurationError, ConflictError, NotFoundError
from convai.services.ports import (
    AuditRepository,
    BookingRepository,
    CampaignRepository,
    HitlRepository,
    KnowledgeRepository,
    PlacementRepository,
    ReceiptRepository,
)

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeUniqueViolation(Exception):
    sqlstate = "23505"


class ScriptedSession:
    def __init__(self, db: "ScriptedDB") -> None:
        self._db = db

    async def execute(self, query, params=None):
        self._db.calls.append(("execute", query, params))
        return self._db._next("execute")

    async def fetchone(self, query, params=None):
        self._db.calls.append(("fetchone", query, params))
        return self._db._next("fetchone")

    async def fetchall(self, query, params=None):
        self._db.calls.append(("fetchall", query, params))
        return self._db._next("fetchall")


class ScriptedDB:
    """Database fake that answers queries from per-method queues."""

    def __init__(self, *, fetchone=(), fetchall=(), execute=()) -> None:
        self.queues = {
            "fetchone": deque(fetchone),
            "fetchall": deque(fetchall),
            "execute": deque(execute),
        }
        self.calls: list[tuple[str, str, object]] = []
        self.transactions = 0

    def _next(self, kind: str):
        queue = self.queues[kind]
        if not queue:
            if kind == "fetchall":
                return []
            if kind == "execute":
                return 0
            return None
        item = queue.popleft()
        if isinstance(item, BaseException):
            raise item
        return item

    @asynccontextmanager
    async def transaction(self):
        self.transactions += 1
        yield ScriptedSession(self)

    @asynccontextmanager
    async def advisory_lock(self, lock_id: int):
        yield


class MigrationSession:
    def __init__(self, staged: dict, executed: list, fail_markers: tuple[str, ...]) -> None:
        self._staged = staged
        self._executed = executed
        self._fail_markers = fail_markers

    async def execute(self, query, params=None) -> int:
        for marker in self._fail_markers:
            if marker in query:
                raise RuntimeError(f"simulated failure for marker {marker}")
        self._executed.append((query, params))
        stripped = query.lstrip().upper()
        if stripped.startswith("INSERT INTO SCHEMA_MIGRATIONS"):
            assert params is not None and len(params) == 5
            version, name, checksum, _elapsed, _applied_by = params
            self._staged[version] = (name, checksum, datetime.now(UTC), _elapsed)
        return 1

    async def fetchone(self, query, params=None):
        return None

    async def fetchall(self, query, params=None):
        if "FROM SCHEMA_MIGRATIONS" in query.upper():
            return [
                (version, data[0], data[1], data[2], data[3])
                for version, data in sorted(self._staged.items())
            ]
        return []


class MigrationFakeDB:
    """Transactional fake for the migration runner.

    Buffered writes are committed only when a transaction exits cleanly, so a
    failing migration visibly rolls back.
    """

    def __init__(self, fail_markers: tuple[str, ...] = ()) -> None:
        self.applied: dict[str, tuple] = {}
        self.executed: list[tuple[str, object]] = []
        self.lock_events: list[tuple[str, int]] = []
        self.transaction_count = 0
        self.fail_markers = fail_markers

    @asynccontextmanager
    async def advisory_lock(self, lock_id: int):
        self.lock_events.append(("acquire", lock_id))
        try:
            yield
        finally:
            self.lock_events.append(("release", lock_id))

    @asynccontextmanager
    async def transaction(self):
        self.transaction_count += 1
        staged = dict(self.applied)
        executed: list[tuple[str, object]] = []
        try:
            yield MigrationSession(staged, executed, self.fail_markers)
        except Exception:
            raise
        else:
            self.applied = staged
            self.executed.extend(executed)


def make_repo_db(**kwargs) -> ScriptedDB:
    return ScriptedDB(**kwargs)


def _row(base: list, names: tuple[str, ...], overrides: dict) -> tuple:
    for key, value in overrides.items():
        index = int(key) if str(key).isdigit() else names.index(key)
        base[index] = value
    return tuple(base)


BOOKING_FIELDS = (
    "booking_id",
    "thread_id",
    "customer_name",
    "target_language",
    "preferred_slot",
    "status",
    "payment_status",
    "created_at",
)
RECEIPT_FIELDS = (
    "transaction_id",
    "booking_id",
    "thread_id",
    "amount",
    "sender_account",
    "receiver_account",
    "payment_method",
    "status",
    "fraud_signals",
    "verified_by",
    "verification_reference",
    "verification_reason",
    "created_at",
    "updated_at",
)
PLACEMENT_FIELDS = (
    "thread_id",
    "booking_id",
    "target_language",
    "status",
    "assessed_level",
    "transcription",
    "strengths",
    "areas_for_growth",
    "feedback_summary",
    "created_at",
)
KNOWLEDGE_FIELDS = ("id", "topic", "question", "approved_answer", "source", "created_at")
HITL_FIELDS = (
    "id",
    "action_type",
    "thread_id",
    "customer_name",
    "input_payload",
    "proposed_response",
    "final_response",
    "status",
    "idempotency_key",
    "editing_by",
    "dispatch_attempts",
    "last_error",
    "created_at",
    "resolved_at",
    "updated_at",
)
AUDIT_FIELDS = ("id", "actor", "action", "entity_type", "entity_id", "payload", "created_at")
CAMPAIGN_FIELDS = (
    "id",
    "campaign_name",
    "target_segment",
    "message_copy",
    "call_to_action",
    "status",
    "approval_action_id",
    "scheduled_at",
    "sent_count",
    "failed_count",
    "skipped_count",
    "created_by",
    "approved_by",
    "created_at",
    "updated_at",
)
CONTACT_FIELDS = ("thread_id", "name", "consent_status", "segment", "is_test", "created_at", "updated_at")
DELIVERY_FIELDS = ("campaign_id", "thread_id", "status", "attempts", "error", "sent_at", "created_at", "updated_at")


def _booking_row(**overrides):
    base = [
        "MK-1234",
        "thread-1",
        "Ali",
        "English",
        "Evening",
        "pending_deposit",
        "pending_verification",
        NOW,
    ]
    return _row(base, BOOKING_FIELDS, overrides)


def _receipt_row(**overrides):
    base = [
        "TX-1001",
        "MK-1234",
        "thread-1",
        250.0,
        "0100",
        "0150",
        "InstaPay",
        "extracted_pending_verification",
        '["signal-a"]',
        None,
        None,
        None,
        NOW,
        NOW,
    ]
    return _row(base, RECEIPT_FIELDS, overrides)


def _placement_row(**overrides):
    base = [
        "thread-1",
        "MK-1234",
        "English",
        "evaluated",
        "B1",
        "transcript",
        "strengths",
        "growth",
        "summary",
        NOW,
    ]
    return _row(base, PLACEMENT_FIELDS, overrides)


def _knowledge_row(**overrides):
    base = [7, "pricing", "How much?", "250 EGP", "human_verified", NOW]
    return _row(base, KNOWLEDGE_FIELDS, overrides)


def _hitl_row(**overrides):
    base = [
        5,
        "new_question",
        "thread-1",
        "Ali",
        '{"question": "price?"}',
        "proposed",
        None,
        "pending",
        None,
        None,
        0,
        None,
        NOW,
        None,
        NOW,
    ]
    return _row(base, HITL_FIELDS, overrides)


def _audit_row(**overrides):
    base = [1, "admin", "approved", "hitl", "5", '{"k": "v"}', NOW]
    return _row(base, AUDIT_FIELDS, overrides)


def _campaign_row(**overrides):
    base = [
        3,
        "Offer",
        "all",
        "Hello",
        "Join",
        "pending_approval",
        5,
        None,
        0,
        0,
        0,
        "admin",
        None,
        NOW,
        NOW,
    ]
    return _row(base, CAMPAIGN_FIELDS, overrides)


def _contact_row(**overrides):
    base = ["thread-1", "Ali", "opted_in", "vip", False, NOW, NOW]
    return _row(base, CONTACT_FIELDS, overrides)


def _delivery_row(**overrides):
    base = [3, "thread-1", "sent", 1, None, NOW, NOW, NOW]
    return _row(base, DELIVERY_FIELDS, overrides)


# ---------------------------------------------------------------------------
# Migration file loading
# ---------------------------------------------------------------------------


def test_load_migrations_real_files_are_ordered_and_checksummed():
    files = load_migrations(MIGRATIONS_DIR)
    assert [item.version for item in files] == ["0001", "0002"]
    assert files[0].filename == "0001_baseline.sql"
    assert files[1].filename == "0002_upgrade_legacy.sql"
    assert files[0].label == "0001_baseline"
    assert all(len(item.checksum) == 64 for item in files)
    assert "CREATE TABLE IF NOT EXISTS bookings" in files[0].sql
    assert "legacy_unverified" in files[1].sql
    # Deterministic checksum across repeated loads.
    assert load_migrations(MIGRATIONS_DIR)[0].checksum == files[0].checksum


def test_load_migrations_validation(tmp_path):
    with pytest.raises(MigrationError):
        load_migrations(tmp_path)  # empty directory

    with pytest.raises(MigrationError):
        load_migrations(tmp_path / "missing")

    (tmp_path / "bad.sql").write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(MigrationError):
        load_migrations(tmp_path)
    (tmp_path / "bad.sql").unlink()

    (tmp_path / "0001_ok.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "0002_empty.sql").write_text("   \n", encoding="utf-8")
    with pytest.raises(MigrationError):
        load_migrations(tmp_path)
    (tmp_path / "0002_empty.sql").unlink()

    (tmp_path / "0001_duplicate.sql").write_text("SELECT 2;", encoding="utf-8")
    with pytest.raises(MigrationError):
        load_migrations(tmp_path)

    (tmp_path / "0001_duplicate.sql").unlink()
    (tmp_path / "0001_ok.sql").write_bytes(b"\xef\xbb\xbfSELECT 1;")
    files = load_migrations(tmp_path)
    assert files[0].sql == "SELECT 1;"  # UTF-8 BOM stripped


# ---------------------------------------------------------------------------
# Migration runner
# ---------------------------------------------------------------------------


def test_runner_applies_all_migrations_then_is_idempotent():
    db = MigrationFakeDB()
    runner = MigrationRunner(db)

    result = run(runner.run())

    assert result.applied == ("0001", "0002")
    assert result.dry_run is False
    assert [status.state for status in result.statuses] == ["applied", "applied"]
    assert set(db.applied) == {"0001", "0002"}
    # Advisory lock acquired and released around the run.
    assert db.lock_events == [
        ("acquire", MIGRATION_LOCK_ID),
        ("release", MIGRATION_LOCK_ID),
    ]
    # Checksums stored by the runner match the files on disk.
    files = load_migrations(MIGRATIONS_DIR)
    assert db.applied["0001"][1] == files[0].checksum
    assert db.applied["0002"][1] == files[1].checksum

    # Every migration SQL ran, followed by its schema_migrations record.
    executed_sql = [query for query, _params in db.executed]
    assert any("CREATE TABLE IF NOT EXISTS bookings" in sql for sql in executed_sql)
    assert any("legacy_unverified" in sql for sql in executed_sql)
    insert_calls = [params for query, params in db.executed if "INSERT INTO schema_migrations" in query]
    assert [call[0] for call in insert_calls] == ["0001", "0002"]
    assert insert_calls[0][4] == "convai-migrator"

    # Second run is a no-op.
    second = run(runner.run())
    assert second.applied == ()
    assert second.pending == ()
    assert [status.state for status in second.statuses] == ["applied", "applied"]


def test_runner_status_and_plan_before_and_after_apply():
    db = MigrationFakeDB()
    runner = MigrationRunner(db)

    before = run(runner.status())
    assert not before.has_drift
    assert before.applied_versions == ()
    assert [item.version for item in before.pending] == ["0001", "0002"]

    run(runner.run())
    after = run(runner.plan())
    assert after.applied_versions == ("0001", "0002")
    assert after.pending == ()
    assert all(status.applied_at is not None for status in after.statuses)


def test_runner_dry_run_does_not_apply_pending():
    db = MigrationFakeDB()
    runner = MigrationRunner(db)

    result = run(runner.run(dry_run=True))
    assert result.applied == ()
    assert result.pending == ("0001", "0002")
    assert result.dry_run is True
    assert db.applied == {}
    assert not any("INSERT INTO schema_migrations" in q for q, _ in db.executed)

    # Dry-run with target limits the pending list too.
    partial = run(runner.run(dry_run=True, target="0001"))
    assert partial.pending == ("0001",)
    assert db.applied == {}


def test_runner_target_selection_and_validation():
    db = MigrationFakeDB()
    runner = MigrationRunner(db)

    first = run(runner.run(target="0001"))
    assert first.applied == ("0001",)
    assert set(db.applied) == {"0001"}

    # Target can be given as filename or label; already applied -> no-op.
    assert run(runner.run(target="0001_baseline.sql")).applied == ()
    assert run(runner.run(target="0001_baseline")).applied == ()

    second = run(runner.run(target="0002_upgrade_legacy.sql"))
    assert second.applied == ("0002",)
    assert set(db.applied) == {"0001", "0002"}

    with pytest.raises(MigrationError):
        run(runner.run(target="9999_unknown"))
    with pytest.raises(MigrationError):
        run(runner.run(target="   "))


def test_runner_uses_custom_directory_and_applied_by(tmp_path):
    (tmp_path / "0001_alpha.sql").write_text("CREATE TABLE alpha (id INT);", encoding="utf-8")
    (tmp_path / "0002_beta.sql").write_text("CREATE TABLE beta (id INT);", encoding="utf-8")
    db = MigrationFakeDB()
    runner = MigrationRunner(db, tmp_path, applied_by="ci-job")

    result = run(runner.run())
    assert result.applied == ("0001", "0002")
    insert_calls = [params for query, params in db.executed if "INSERT INTO schema_migrations" in query]
    assert all(params[4] == "ci-job" for params in insert_calls)
    assert any("CREATE TABLE alpha" in q for q, _ in db.executed)


def test_runner_detects_checksum_drift_and_name_drift(tmp_path):
    path = tmp_path / "0001_alpha.sql"
    path.write_text("SELECT 1;", encoding="utf-8")
    db = MigrationFakeDB()
    runner = MigrationRunner(db, tmp_path)
    run(runner.run())

    # Edited file after apply -> checksum drift.
    path.write_text("SELECT 2;", encoding="utf-8")
    fresh_runner = MigrationRunner(db, tmp_path)
    plan = run(fresh_runner.plan())
    assert plan.has_drift
    assert plan.statuses[0].state == "drifted"
    assert plan.statuses[0].applied_checksum != plan.statuses[0].checksum
    with pytest.raises(MigrationDriftError):
        run(fresh_runner.run())

    # Explicit override allows a no-op run despite drift.
    override = run(fresh_runner.run(allow_drift=True))
    assert override.applied == ()

    # Drift in recorded name is also detected.
    db.applied["0001"] = ("renamed", db.applied["0001"][1], NOW, 1)
    plan = run(MigrationRunner(db, tmp_path).plan())
    assert any("name mismatch" in reason for reason in plan.drift)


def test_runner_detects_missing_and_out_of_order_files(tmp_path):
    first = tmp_path / "0001_alpha.sql"
    second = tmp_path / "0002_beta.sql"
    first.write_text("SELECT 1;", encoding="utf-8")
    second.write_text("SELECT 2;", encoding="utf-8")
    db = MigrationFakeDB()
    runner = MigrationRunner(db, tmp_path)
    run(runner.run(target="0002"))

    # A new migration sorting before the newest applied version is drift.
    (tmp_path / "0000_late.sql").write_text("SELECT 0;", encoding="utf-8")
    plan = run(MigrationRunner(db, tmp_path).plan())
    assert any("sorts before applied migration" in reason for reason in plan.drift)
    with pytest.raises(MigrationDriftError):
        run(MigrationRunner(db, tmp_path).run())

    # Applied migration removed from disk is drift.
    (tmp_path / "0000_late.sql").unlink()
    second.unlink()
    plan = run(MigrationRunner(db, tmp_path).plan())
    assert any("missing from disk" in reason for reason in plan.drift)


def test_runner_failure_rolls_back_and_can_be_retried(tmp_path, monkeypatch):
    (tmp_path / "0001_alpha.sql").write_text("SELECT 'ok';", encoding="utf-8")
    (tmp_path / "0002_beta.sql").write_text("SELECT 'FAIL_MARKER_2';", encoding="utf-8")
    db = MigrationFakeDB(fail_markers=("FAIL_MARKER_2",))
    runner = MigrationRunner(db, tmp_path)

    with pytest.raises(MigrationExecutionError) as excinfo:
        run(runner.run())
    assert excinfo.value.version == "0002"
    assert excinfo.value.name == "beta"
    assert "simulated failure" in excinfo.value.reason
    # First migration committed; second migration and its bookkeeping rolled back.
    assert set(db.applied) == {"0001"}
    assert not any(params[0] == "0002" for q, params in db.executed if "INSERT INTO" in q)
    # Lock still released after failure.
    assert db.lock_events[-1] == ("release", MIGRATION_LOCK_ID)

    # Retry after the transient failure is resolved applies only 0002.
    db.fail_markers = ()
    result = run(runner.run())
    assert result.applied == ("0002",)
    assert set(db.applied) == {"0001", "0002"}


def test_runner_failure_during_bookkeeping_rolls_back_migration_sql(tmp_path):
    (tmp_path / "0001_alpha.sql").write_text("SELECT 'FAIL_MARKER_2';", encoding="utf-8")
    db = MigrationFakeDB(fail_markers=("FAIL_MARKER_2",))
    runner = MigrationRunner(db, tmp_path)
    with pytest.raises(MigrationExecutionError):
        run(runner.run())
    assert db.applied == {}
    executed_sql = [q for q, _ in db.executed]
    assert not any("CREATE TABLE IF NOT EXISTS schema_migrations" in q for q in executed_sql if "INSERT" in q)


# ---------------------------------------------------------------------------
# SQL static validation
# ---------------------------------------------------------------------------


def _strip_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    return re.sub(r"--[^\n]*", " ", sql)


def _strip_comments_and_strings(sql: str) -> str:
    cleaned = _strip_comments(sql)
    return re.sub(r"'(?:''|[^'])*'", "''", cleaned)


def _migration_sql(name: str) -> str:
    return (MIGRATIONS_DIR / name).read_text(encoding="utf-8")


def test_sql_migrations_have_balanced_parentheses_and_are_non_destructive():
    for name in ("0001_baseline.sql", "0002_upgrade_legacy.sql"):
        raw = _migration_sql(name)
        cleaned = _strip_comments_and_strings(raw)
        assert cleaned.count("(") == cleaned.count(")"), f"unbalanced parentheses in {name}"
        assert cleaned.count("$$") % 2 == 0, f"unterminated dollar quote in {name}"
        for pattern in (
            r"\bDROP\s+TABLE\b",
            r"\bDROP\s+COLUMN\b",
            r"\bDROP\s+DATABASE\b",
            r"\bDROP\s+SCHEMA\b",
            r"\bDROP\s+VIEW\b",
            r"\bTRUNCATE\b",
            r"\bDELETE\s+FROM\b",
        ):
            assert not re.search(pattern, cleaned, flags=re.I), f"{pattern} found in {name}"


def test_baseline_sql_defines_all_tables_indexes_and_triggers():
    sql = _migration_sql("0001_baseline.sql")
    cleaned = _strip_comments_and_strings(sql)
    without_comments = _strip_comments(sql)
    required_tables = {
        "bookings",
        "receipt_transactions",
        "placement_evaluations",
        "knowledge_base",
        "pending_objections",
        "follow_up_queue",
        "hitl_actions",
        "broadcast_campaigns",
        "contacts",
        "campaign_deliveries",
        "audit_log",
        "llm_usage",
        "conversations",
        "conversation_messages",
        "processed_webhook_updates",
    }
    created = set(
        re.findall(r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([a-z_][a-z0-9_]*)", cleaned, flags=re.I)
    )
    assert required_tables <= created
    # Every CREATE TABLE must be idempotent.
    assert len(re.findall(r"CREATE\s+TABLE\b", cleaned, flags=re.I)) == len(
        re.findall(r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\b", cleaned, flags=re.I)
    )
    # Every CREATE INDEX must be idempotent.
    assert len(re.findall(r"CREATE\s+(?:UNIQUE\s+)?INDEX\b", cleaned, flags=re.I)) == len(
        re.findall(r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+IF\s+NOT\s+EXISTS\b", cleaned, flags=re.I)
    )
    for index_name in (
        "receipt_transactions_status_idx",
        "hitl_actions_status_created_idx",
        "hitl_actions_idempotency_key_uidx",
        "broadcast_campaigns_status_schedule_idx",
        "campaign_deliveries_status_idx",
        "conversations_stage_idx",
        "processed_webhook_updates_received_idx",
    ):
        assert index_name in cleaned
    for trigger in (
        "trg_bookings_updated_at",
        "trg_pending_objections_sync",
        "trg_broadcast_campaigns_sync_copy",
        "trg_conversations_updated_at",
    ):
        assert f"CREATE TRIGGER {trigger}" in cleaned
    # Legacy compatibility view and additive column compatibility statements.
    assert "CREATE OR REPLACE VIEW delivery_log" in cleaned
    assert "ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS action_type" in cleaned
    assert "ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS message_copy" in cleaned
    # Receipt extraction is never the default verified state.
    assert "DEFAULT 'extracted_pending_verification'" in without_comments
    assert "legacy_unverified" in without_comments


def test_legacy_upgrade_relabels_receipts_audits_and_keeps_constraints_not_valid():
    raw = _migration_sql("0002_upgrade_legacy.sql")
    cleaned = _strip_comments_and_strings(raw)
    without_comments = _strip_comments(raw)
    # Legacy verified rows become legacy_unverified, with an audit record.
    assert "legacy_unverified" in without_comments
    assert "legacy_receipts_relabelled" in without_comments
    assert "legacy_placement_levels_sanitized" in without_comments
    assert "INSERT INTO audit_log" in cleaned
    assert re.search(r"assessed_level\s*=\s*CASE", cleaned)
    # Canonical constraints use NOT VALID on existing tables.
    not_valid = re.findall(r"ADD CONSTRAINT\s+([a-z0-9_]+)[^;]*?NOT\s+VALID", cleaned, flags=re.I)
    assert {
        "bookings_status_check",
        "bookings_payment_status_check",
        "receipt_transactions_status_check",
        "placement_evaluations_level_check",
        "placement_evaluations_status_check",
        "hitl_actions_status_check",
        "broadcast_campaigns_status_check",
        "broadcast_campaigns_approval_action_id_fkey",
        "contacts_consent_status_check",
        "campaign_deliveries_status_check",
        "conversations_stage_check",
        "conversation_messages_role_check",
    } <= set(not_valid)
    # Duplicate business keys fail with an actionable error instead of deleting.
    assert cleaned.count("RAISE EXCEPTION") >= 2
    assert "CREATE UNIQUE INDEX IF NOT EXISTS receipt_transactions_transaction_id_uidx" in cleaned
    assert "CREATE UNIQUE INDEX IF NOT EXISTS bookings_booking_id_uidx" in cleaned
    assert "CREATE UNIQUE INDEX IF NOT EXISTS hitl_actions_idempotency_key_uidx" in cleaned
    # Conflicting legacy check constraints are removed before canonical ones are added.
    assert "DROP CONSTRAINT" in without_comments
    # Placeholder CEFR levels are never written by the migration.
    assert "غير محدد" not in without_comments


def test_migrations_cover_every_repository_table():
    sql = _migration_sql("0001_baseline.sql") + "\n" + _migration_sql("0002_upgrade_legacy.sql")
    for table in (
        "bookings",
        "receipt_transactions",
        "placement_evaluations",
        "knowledge_base",
        "hitl_actions",
        "audit_log",
        "broadcast_campaigns",
        "contacts",
        "campaign_deliveries",
    ):
        assert re.search(rf"(?:CREATE TABLE IF NOT EXISTS|ALTER TABLE|FROM|INTO|UPDATE)\s+{table}\b", sql, re.I)


# ---------------------------------------------------------------------------
# Database protocols / adapters
# ---------------------------------------------------------------------------


class FakeCursor:
    def __init__(self, connection: "FakeConnection") -> None:
        self.connection = connection

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, query, params=None):
        self.connection.executed.append((query, params))

    async def fetchone(self):
        return self.connection.next_one

    async def fetchall(self):
        return list(self.connection.next_all)


class FakeConnection:
    def __init__(self, *, next_one=None, next_all=()):
        self.executed: list[tuple[str, object]] = []
        self.commits = 0
        self.closed = False
        self.next_one = next_one
        self.next_all = list(next_all)

    def cursor(self):
        return FakeCursor(self)

    async def commit(self):
        self.commits += 1

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.closed = True
        return False


def test_psycopg_session_executes_and_maps_rows():
    connection = FakeConnection(next_one=[1, "x"], next_all=[[1], [2]])
    session = _PsycopgSession(connection)
    assert isinstance(session, QueryExecutor)
    assert run(session.execute("UPDATE t SET a = %s", (1,))) == 0  # FakeCursor has no rowcount
    assert run(session.fetchone("SELECT a FROM t WHERE id = %s", (1,))) == (1, "x")
    assert run(session.fetchall("SELECT a FROM t")) == [(1,), (2,)]
    assert [call[0] for call in connection.executed] == [
        "UPDATE t SET a = %s",
        "SELECT a FROM t WHERE id = %s",
        "SELECT a FROM t",
    ]


def test_psycopg_session_returns_none_when_no_row():
    session = _PsycopgSession(FakeConnection(next_one=None))
    assert run(session.fetchone("SELECT 1")) is None


def test_direct_database_opens_one_connection_per_transaction(monkeypatch):
    created: list[FakeConnection] = []

    async def fake_connect(dsn, **kwargs):
        connection = FakeConnection(next_one=("ok",))
        connection.dsn = dsn
        connection.kwargs = kwargs
        created.append(connection)
        return connection

    monkeypatch.setattr(database_module.psycopg.AsyncConnection, "connect", fake_connect)
    adapter = DirectAsyncDatabase("postgresql://u@127.0.0.1:1/db", autocommit=True)

    async def scenario():
        async with adapter.transaction() as tx:
            row = await tx.fetchone("SELECT 1")
        async with adapter.advisory_lock(99):
            pass
        return row

    assert run(scenario()) == ("ok",)
    assert len(created) == 2
    assert created[0].dsn == "postgresql://u@127.0.0.1:1/db"
    assert created[0].kwargs["autocommit"] is True
    assert created[0].closed and created[1].closed
    assert any("pg_advisory_lock" in q for q, _ in created[1].executed)
    assert any("pg_advisory_unlock" in q for q, _ in created[1].executed)


def test_database_adapter_validation_and_lazy_pool():
    with pytest.raises(ConfigurationError):
        PostgresDatabase("   ")
    with pytest.raises(ConfigurationError):
        DirectAsyncDatabase("postgresql://replace_with_real_url")
    with pytest.raises(ValueError):
        PostgresDatabase("postgresql://u@127.0.0.1:1/db", min_size=5, max_size=2)

    adapter = PostgresDatabase("postgresql://u@127.0.0.1:1/db", min_size=1, max_size=4)
    assert isinstance(adapter, Database)
    assert adapter.is_open is False  # lazy: no connection opened at construction

    async def scenario():
        await adapter.close()
        with pytest.raises(ConfigurationError):
            async with adapter.transaction():
                pass  # pragma: no cover

    run(scenario())


def test_database_from_settings_builds_adapters_without_connecting():
    settings = SimpleNamespace(
        postgres_db_url="postgresql://u@127.0.0.1:1/db",
        db_pool_min_size=2,
        db_pool_max_size=6,
    )
    pooled = database_from_settings(settings)  # type: ignore[arg-type]
    assert isinstance(pooled, PostgresDatabase)
    assert pooled.is_open is False

    direct = database_from_settings(settings, pooled=False)  # type: ignore[arg-type]
    assert isinstance(direct, DirectAsyncDatabase)

    broken = SimpleNamespace(
        postgres_db_url="",
        db_pool_min_size=1,
        db_pool_max_size=2,
    )
    with pytest.raises(ConfigurationError):
        database_from_settings(broken)  # type: ignore[arg-type]


def test_repositories_implement_service_ports():
    db = ScriptedDB()
    assert isinstance(PostgresBookingRepository(db), BookingRepository)
    assert isinstance(PostgresReceiptRepository(db), ReceiptRepository)
    assert isinstance(PostgresPlacementRepository(db), PlacementRepository)
    assert isinstance(PostgresKnowledgeRepository(db), KnowledgeRepository)
    assert isinstance(PostgresHitlRepository(db), HitlRepository)
    assert isinstance(PostgresAuditRepository(db), AuditRepository)
    assert isinstance(PostgresCampaignRepository(db), CampaignRepository)


def test_repository_module_has_no_destructive_or_interpolated_values():
    source = Path(repositories_module.__file__).read_text(encoding="utf-8")
    assert not re.search(r"\b(DROP\s+TABLE|TRUNCATE|DELETE\s+FROM)\b", source, flags=re.I)
    assert ".format(" not in source
    assert "%s" in source


def assert_parameter_placeholders(calls):
    for method, query, params in calls:
        placeholder_count = query.count("%s")
        if params is None:
            assert placeholder_count == 0, f"{method} query has placeholders but no params: {query}"
        else:
            assert placeholder_count == len(params), (
                f"{method} placeholder/param mismatch ({placeholder_count} vs {len(params)}): {query}"
            )


# ---------------------------------------------------------------------------
# Booking repository
# ---------------------------------------------------------------------------


def test_booking_repository_crud_and_mapping():
    db = make_repo_db(fetchone=[_booking_row(), _booking_row(customer_name="Sara"), _booking_row(), None])
    repo = PostgresBookingRepository(db)

    created = run(repo.add(BookingRecord(booking_id="MK-1234", thread_id="thread-1", customer_name="Ali")))
    assert created.booking_id == "MK-1234"
    assert created.status == "pending_deposit"
    assert created.payment_status == "pending_verification"
    assert created.created_at == NOW

    updated = run(repo.update(created.model_copy(update={"customer_name": "Sara"})))
    assert updated.customer_name == "Sara"

    fetched = run(repo.get("MK-1234"))
    assert fetched is not None and fetched.booking_id == "MK-1234"

    missing = run(repo.get_by_thread("thread-unknown"))
    assert missing is None
    assert "ORDER BY created_at DESC" in db.calls[-1][1]
    assert_parameter_placeholders(db.calls)


def test_booking_repository_maps_invalid_legacy_values_and_errors():
    repo = PostgresBookingRepository(
        make_repo_db(
            fetchone=[
                (_booking_row(**{"5": "weird-status", "6": "weird-payment"})),
                FakeUniqueViolation("duplicate"),
                None,
            ]
        )
    )
    legacy = run(repo.get("MK-1234"))
    assert legacy is not None
    assert legacy.status == "pending_deposit"
    assert legacy.payment_status == "pending_verification"

    with pytest.raises(ConflictError):
        run(repo.add(BookingRecord(booking_id="MK-1234", thread_id="t")))
    with pytest.raises(NotFoundError):
        run(repo.update(BookingRecord(booking_id="MK-9999", thread_id="t")))


# ---------------------------------------------------------------------------
# Receipt repository
# ---------------------------------------------------------------------------


def test_receipt_repository_create_if_absent_and_mapping():
    claim = ReceiptClaim(
        transaction_id="TX-1001",
        booking_id="MK-1234",
        thread_id="thread-1",
        amount=250.0,
        payment_method="InstaPay",
        fraud_signals=["signal-a"],
    )
    db = make_repo_db(
        fetchone=[_receipt_row(), None, _receipt_row(status="duplicate_flagged")]
    )
    repo = PostgresReceiptRepository(db)

    stored, created = run(repo.create_if_absent(claim))
    assert created is True
    assert stored.status == ReceiptStatus.EXTRACTED_PENDING_VERIFICATION
    assert stored.fraud_signals == ["signal-a"]
    assert stored.is_verified is False
    insert_call = db.calls[0]
    assert "ON CONFLICT (transaction_id) DO NOTHING" in insert_call[1]
    assert insert_call[2][7] == "extracted_pending_verification"
    assert '"signal-a"' in insert_call[2][8]

    # Insert conflicts -> falls back to selecting the existing row.
    existing, created_again = run(repo.create_if_absent(claim))
    assert created_again is False
    assert existing.status == ReceiptStatus.DUPLICATE_FLAGGED
    assert db.calls[1][0] == "fetchone"
    assert db.calls[2][0] == "fetchone"
    assert "SELECT" in db.calls[2][1]
    assert_parameter_placeholders(db.calls)


def test_receipt_repository_conflict_update_and_list():
    claim = ReceiptClaim(
        transaction_id="TX-1001",
        booking_id="MK-1234",
        thread_id="thread-1",
        amount=250.0,
    )
    verified = claim.model_copy(
        update={
            "status": ReceiptStatus.MANUAL_VERIFIED,
            "verified_by": "admin",
            "verification_reference": "REF-1",
        }
    )
    db = make_repo_db(
        fetchone=[
            None,
            None,  # create_if_absent: insert and select both empty -> conflict
            _receipt_row(status="manual_verified", **{"9": "admin"}),
            None,  # update missing
        ],
        fetchall=[[_receipt_row(status="legacy"), _receipt_row(status="not-a-status")]],
    )
    repo = PostgresReceiptRepository(db)

    with pytest.raises(ConflictError):
        run(repo.create_if_absent(claim))

    updated = run(repo.update(verified))
    assert updated.status == ReceiptStatus.MANUAL_VERIFIED
    update_call = [c for c in db.calls if c[1].startswith("UPDATE receipt_transactions")][0]
    assert update_call[2][0] == "manual_verified"
    assert update_call[2][2] == "admin"

    with pytest.raises(NotFoundError):
        run(repo.update(claim))

    claims = run(repo.list_claims())
    assert [item.status for item in claims] == [
        ReceiptStatus.LEGACY_UNVERIFIED,
        ReceiptStatus.LEGACY_UNVERIFIED,
    ]
    assert claims[0].is_verified is False
    assert_parameter_placeholders(db.calls)


# ---------------------------------------------------------------------------
# Placement repository
# ---------------------------------------------------------------------------


def test_placement_repository_mapping_and_persistence():
    db = make_repo_db(
        fetchone=[],
        fetchall=[
            [
                _placement_row(),
                _placement_row(**{"3": "evaluated", "4": "غير محدد"}),
                _placement_row(**{"3": "unavailable", "4": None}),
            ]
        ],
    )
    repo = PostgresPlacementRepository(db)
    record = PlacementRecord(
        thread_id="thread-1",
        booking_id="MK-1234",
        status="evaluated",
        assessed_level="B1",
        feedback_summary="summary",
    )
    saved = run(repo.add(record))
    assert saved is record
    insert_call = db.calls[0]
    assert "INSERT INTO placement_evaluations" in insert_call[1]
    assert insert_call[2][4] == "B1"

    rows = run(repo.list_for_thread("thread-1"))
    assert rows[0].status == "evaluated" and rows[0].assessed_level == "B1"
    # Non-CEFR level is never returned as an assessed level.
    assert rows[1].status == "unavailable" and rows[1].assessed_level is None
    assert rows[2].status == "unavailable" and rows[2].assessed_level is None
    assert_parameter_placeholders(db.calls)


# ---------------------------------------------------------------------------
# Knowledge / audit repositories
# ---------------------------------------------------------------------------


def test_knowledge_repository_add_and_list():
    db = make_repo_db(
        fetchone=[_knowledge_row()],
        fetchall=[[_knowledge_row(), _knowledge_row(**{"2": "Q2", "3": "A2"})]],
    )
    repo = PostgresKnowledgeRepository(db)
    stored = run(repo.add(KnowledgeEntry(question="How much?", approved_answer="250 EGP", topic="pricing")))
    assert stored.id == 7
    assert stored.question == "How much?"

    entries = run(repo.list_all())
    assert [entry.question for entry in entries] == ["How much?", "Q2"]
    assert entries[1].topic == "pricing"
    assert_parameter_placeholders(db.calls)


def test_audit_repository_add_and_list():
    db = make_repo_db(
        fetchone=[_audit_row()],
        fetchall=[[_audit_row(), _audit_row(**{"5": "not-json"})]],
    )
    repo = PostgresAuditRepository(db)
    stored = run(repo.add(AuditEntry(actor="admin", action="approved", entity_type="hitl", entity_id="5", payload={"k": "v"})))
    assert stored.payload == {"k": "v"}

    entries = run(repo.list())
    assert len(entries) == 2
    assert entries[0].actor == "admin"
    assert entries[1].payload == {}  # malformed JSON degrades safely
    add_call = db.calls[0]
    assert "INSERT INTO audit_log" in add_call[1]
    assert '"k": "v"' in add_call[2][4]
    assert_parameter_placeholders(db.calls)


# ---------------------------------------------------------------------------
# HITL repository
# ---------------------------------------------------------------------------


def test_hitl_repository_add_update_get_list_and_idempotency():
    pending = HitlAction(
        action_type="new_question",
        thread_id="thread-1",
        customer_name="Ali",
        input_payload={"question": "price?"},
        proposed_response="proposed",
        idempotency_key="idem-1",
    )
    db = make_repo_db(
        fetchone=[
            _hitl_row(),
            _hitl_row(status="approved", **{"5": "final"}),
            _hitl_row(),
            _hitl_row(**{"8": "idem-1"}),
            None,
        ],
        fetchall=[[_hitl_row(), _hitl_row(**{"7": "bogus", "4": "[1,2]"})], [_hitl_row()]],
    )
    repo = PostgresHitlRepository(db)

    created = run(repo.add(pending))
    assert created.id == 5
    assert created.status == HitlStatus.PENDING
    assert created.input_payload == {"question": "price?"}
    add_call = db.calls[0]
    assert "INSERT INTO hitl_actions" in add_call[1]
    assert add_call[2][3] == '{"question": "price?"}'

    created.status = HitlStatus.APPROVED
    updated = run(repo.update(created))
    assert updated.status == HitlStatus.APPROVED

    fetched = run(repo.get(5))
    assert fetched is not None and fetched.id == 5
    found = run(repo.find_by_idempotency_key("idem-1"))
    assert found is not None and found.idempotency_key == "idem-1"
    assert run(repo.get(999)) is None

    filtered = run(repo.list({HitlStatus.PENDING, HitlStatus.APPROVED}))
    assert "status = ANY(%s)" in db.calls[-1][1]
    assert set(db.calls[-1][2][0]) == {"pending", "approved"}
    assert filtered[1].status == HitlStatus.PENDING  # unknown legacy status falls back
    assert filtered[1].input_payload == {}  # non-dict JSON payload falls back

    all_rows = run(repo.list())
    assert len(all_rows) == 1
    assert_parameter_placeholders(db.calls)


def test_hitl_repository_conflict_not_found_and_missing_id():
    repo = PostgresHitlRepository(make_repo_db(fetchone=[FakeUniqueViolation("dup"), None]))
    action = HitlAction(thread_id="t", idempotency_key="idem-1")
    with pytest.raises(ConflictError) as excinfo:
        run(repo.add(action))
    assert excinfo.value.details == {"idempotency_key": "idem-1"}

    with pytest.raises(NotFoundError):
        run(repo.update(HitlAction(id=None, thread_id="t")))
    with pytest.raises(NotFoundError):
        run(repo.update(HitlAction(id=123, thread_id="t")))


# ---------------------------------------------------------------------------
# Campaign repository
# ---------------------------------------------------------------------------


def test_campaign_repository_campaign_crud_and_claiming():
    campaign = Campaign(
        campaign_name="Offer",
        target_segment="vip",
        message_copy="Hello",
        call_to_action="Join",
        status=CampaignStatus.PENDING_APPROVAL,
        created_by="admin",
    )
    db = make_repo_db(
        fetchone=[
            _campaign_row(),
            _campaign_row(status="approved", **{"6": 5, "12": "admin"}),
            _campaign_row(),
            None,  # get_campaign(999)
            (3,),  # claim candidate
            _campaign_row(status="running"),  # claim update
            None,  # second campaign claim: no candidate
        ],
        fetchall=[[(3,), (4,)], [_campaign_row()]],
    )
    repo = PostgresCampaignRepository(db)

    created = run(repo.add_campaign(campaign))
    assert created.id == 3
    assert created.status == CampaignStatus.PENDING_APPROVAL
    add_call = db.calls[0]
    assert "INSERT INTO broadcast_campaigns" in add_call[1]
    # Both legacy and canonical copy columns are populated.
    assert add_call[2][2] == "Hello" and add_call[2][3] == "Hello"

    campaign.id = 3
    campaign.status = CampaignStatus.APPROVED
    updated = run(repo.update_campaign(campaign))
    assert updated.status == CampaignStatus.APPROVED
    assert updated.approved_by == "admin"

    fetched = run(repo.get_campaign(3))
    assert fetched is not None and fetched.campaign_name == "Offer"
    assert run(repo.get_campaign(999)) is None

    due_ids = run(repo.due_campaign_ids(NOW, 10))
    assert due_ids == [3, 4]
    due_call = db.calls[-1]
    assert "scheduled_at <= %s" in due_call[1]
    assert due_call[2] == (NOW, NOW, 10)

    claimed = run(repo.try_claim_campaign(3, NOW))
    assert claimed is not None and claimed.status == CampaignStatus.RUNNING
    candidate_index = next(
        index for index, call in enumerate(db.calls) if "FOR UPDATE SKIP LOCKED" in call[1]
    )
    assert "SELECT id FROM broadcast_campaigns" in db.calls[candidate_index][1]
    assert db.calls[candidate_index][2] == (3, NOW, NOW)
    update_call = db.calls[candidate_index + 1]
    assert "SET status = 'running'" in update_call[1]

    assert run(repo.try_claim_campaign(3, NOW)) is None  # already claimed/not eligible
    assert_parameter_placeholders(db.calls)


def test_campaign_repository_contacts_and_deliveries():
    db = make_repo_db(
        fetchone=[
            _contact_row(),
            _contact_row(consent_status="bogus"),
            None,  # already sent -> conflict
            _delivery_row(),
            _delivery_row(status="failed", **{"4": "timeout", "5": None}),
        ],
        fetchall=[
            [_contact_row(), _contact_row(**{"0": "thread-2", "3": "basic"})],
            [_contact_row(), _contact_row(**{"0": "thread-2", "3": "basic"})],
            [_delivery_row()],
        ],
    )
    repo = PostgresCampaignRepository(db)

    stored = run(repo.upsert_contact(Contact(thread_id="thread-1", name="Ali", consent_status=ConsentStatus.OPTED_IN, segment="vip")))
    assert stored.consent_status == ConsentStatus.OPTED_IN
    assert "ON CONFLICT (thread_id) DO UPDATE" in db.calls[0][1]

    contact = run(repo.get_contact("thread-1"))
    assert contact is not None and contact.consent_status == ConsentStatus.UNKNOWN  # invalid fallback
    assert contact.is_test is False

    segment_contacts = run(repo.list_contacts("vip"))
    assert "WHERE segment = %s" in db.calls[-1][1]
    assert db.calls[-1][2] == ("vip",)
    assert [c.thread_id for c in segment_contacts] == ["thread-1", "thread-2"]

    all_contacts = run(repo.list_contacts())
    assert "WHERE segment" not in db.calls[-1][1]

    delivery = CampaignDelivery(campaign_id=3, thread_id="thread-1", status=DeliveryStatus.SENT, attempts=1, sent_at=NOW)
    with pytest.raises(ConflictError):
        run(repo.record_delivery(delivery))  # sent rows cannot be overwritten
    conflict_call = db.calls[-1]
    assert "WHERE campaign_deliveries.status <> 'sent'" in conflict_call[1]

    recorded = run(repo.record_delivery(delivery))
    assert recorded.status == DeliveryStatus.SENT

    failed = run(
        repo.record_delivery(
            CampaignDelivery(campaign_id=3, thread_id="thread-2", status=DeliveryStatus.FAILED, attempts=1, error="timeout")
        )
    )
    assert failed.status == DeliveryStatus.FAILED

    deliveries = run(repo.list_deliveries(3))
    assert len(deliveries) == 1 and deliveries[0].status == DeliveryStatus.SENT
    assert delivery.sent_at is not None
    assert_parameter_placeholders(db.calls)
