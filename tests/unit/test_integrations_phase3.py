"""Offline tests for Phase 3 wiring: Telegram adapters, composition, migration
CLI, compatibility helpers and the rewritten legacy HITL/campaign facades.

Every test uses in-memory repositories or scripted fakes; no database, Telegram
API, LLM provider or SMTP service is contacted.
"""
from __future__ import annotations

import asyncio
import inspect
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import convai.compat as compat
import convai.db.migrate as migrate_module
import followup.broadcast_sender as broadcast_sender
import followup.campaign_manager as campaign_manager
import followup.scheduler as scheduler
import hitl.cli_manager as cli_module
import hitl.controller as controller_module
import hitl.dispatcher as dispatcher_module
import hitl.gatekeeper as gatekeeper_module
import hitl.notifier as notifier_module
from convai.composition import build_core_services, build_pooled_database
from convai.db.database import PostgresDatabase
from convai.db.migrate import build_parser
from convai.db.migrate import main as migrate_main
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
    UserRole,
)
from convai.domain.models import Campaign, Contact, HitlAction, utcnow
from convai.errors import (
    ConfigurationError,
    ConvAIError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from convai.integrations.telegram import (
    TelegramActionNotifier,
    TelegramMessageSender,
    parse_id_set,
)
from convai.security.rbac import Principal
from convai.services.bookings import BookingService
from convai.services.campaigns import CampaignService
from convai.services.hitl import HitlService
from convai.services.knowledge import KnowledgeService
from convai.services.placement import PlacementService
from convai.services.receipts import ReceiptService
from convai.settings import get_settings
from convai.testing.in_memory import (
    FakeActionNotifier,
    FakeMessageSender,
    FakeReceiptExtractor,
    FakeVoiceAssessor,
    InMemoryAuditRepository,
    InMemoryCampaignRepository,
    InMemoryHitlRepository,
    InMemoryKnowledgeRepository,
)

ADMIN = Principal(username="tester", role=UserRole.ADMIN)


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeBot:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict] = []

    async def send_message(self, **kwargs):
        if self.fail:
            raise RuntimeError("simulated telegram failure")
        self.calls.append(kwargs)
        return {"ok": True}


def _bot_factory(bot: FakeBot, calls: list[str] | None = None):
    def factory(token: str) -> FakeBot:
        if calls is not None:
            calls.append(token)
        return bot

    return factory


def _fake_services():
    """In-memory service bundle mirroring ``build_core_services`` wiring."""
    settings = get_settings()
    audit = InMemoryAuditRepository()
    knowledge = KnowledgeService(
        InMemoryKnowledgeRepository(),
        sop_write_path="",
        audit_repository=audit,
        settings=settings,
    )
    hitl_repo = InMemoryHitlRepository()
    notifier = FakeActionNotifier()
    sender = FakeMessageSender()
    hitl = HitlService(
        hitl_repo, notifier, sender, knowledge=knowledge, audit_repository=audit
    )
    campaign_repo = InMemoryCampaignRepository()
    campaigns = CampaignService(
        campaign_repo,
        hitl,
        sender,
        audit_repository=audit,
        settings=settings,
        max_attempts=1,
        retry_backoff_seconds=0.0,
        message_delay_seconds=0.0,
    )

    async def _approve_campaign_ticket(action: HitlAction, principal: Principal) -> None:
        campaign_id = (
            action.input_payload.get("campaign_id")
            if isinstance(action.input_payload, dict)
            else None
        )
        if campaign_id is None:
            raise DomainValidationError("Campaign approval ticket is missing campaign_id")
        await campaigns.approve_campaign(int(campaign_id), principal)

    hitl.set_campaign_approver(_approve_campaign_ticket)
    return SimpleNamespace(
        settings=settings,
        audit=audit,
        knowledge=knowledge,
        hitl_repo=hitl_repo,
        notifier=notifier,
        sender=sender,
        hitl=hitl,
        campaign_repo=campaign_repo,
        campaigns=campaigns,
    )


class _CliSession:
    def __init__(self, db: "_CliFakeDB") -> None:
        self._db = db

    async def execute(self, query, params=None) -> int:
        if query.lstrip().upper().startswith("INSERT INTO SCHEMA_MIGRATIONS"):
            version, name, checksum, elapsed_ms, applied_by = params
            self._db.staged[version] = (
                name,
                checksum,
                datetime.now(UTC),
                elapsed_ms,
                applied_by,
            )
        return 1

    async def fetchone(self, query, params=None):
        return None

    async def fetchall(self, query, params=None):
        if "FROM SCHEMA_MIGRATIONS" in query.upper():
            return [
                (version, data[0], data[1], data[2], data[3])
                for version, data in sorted(self._db.applied.items())
            ]
        return []


class _CliFakeDB:
    def __init__(self) -> None:
        self.applied: dict[str, tuple] = {}
        self.staged: dict[str, tuple] = {}
        self.locks: list[int] = []

    @asynccontextmanager
    async def advisory_lock(self, lock_id: int):
        self.locks.append(lock_id)
        yield

    @asynccontextmanager
    async def transaction(self):
        self.staged = dict(self.applied)
        yield _CliSession(self)
        self.applied = self.staged


# ---------------------------------------------------------------------------
# Telegram adapters
# ---------------------------------------------------------------------------


def test_telegram_sender_is_lazy_and_handles_missing_config_or_failures():
    bot = FakeBot()
    factory_calls: list[str] = []
    sender = TelegramMessageSender("token-value", bot_factory=_bot_factory(bot, factory_calls))
    assert factory_calls == []  # no client at construction

    assert run(sender.send_message("chat-1", "hello")) is True
    assert run(sender.send_message("chat-2", "again", parse_mode="HTML")) is True
    assert factory_calls == ["token-value"]  # created once, lazily
    assert [call["chat_id"] for call in bot.calls] == ["chat-1", "chat-2"]
    assert "parse_mode" not in bot.calls[0]
    assert bot.calls[1]["parse_mode"] == "HTML"

    failing = TelegramMessageSender("token-value", bot_factory=_bot_factory(FakeBot(fail=True)))
    assert run(failing.send_message("chat-1", "hello")) is False
    assert run(sender.send_message("   ", "hello")) is False

    unconfigured_calls: list[str] = []
    unconfigured = TelegramMessageSender(
        "", bot_factory=_bot_factory(FakeBot(), unconfigured_calls)
    )
    assert unconfigured.is_configured is False
    assert run(unconfigured.send_message("chat-1", "hello")) is False
    assert unconfigured_calls == []


def test_telegram_action_notifier_escapes_html_and_builds_keyboard():
    bot = FakeBot()
    notifier = TelegramActionNotifier(
        "token-value", "chat-admin", bot_factory=_bot_factory(bot)
    )
    assert notifier.is_configured()
    assert notifier.admin_chat_id == "chat-admin"

    sent = run(
        notifier.send_action_request(
            7,
            "new_question",
            "<b>Title</b>",
            "details <script>alert(1)</script>",
            "proposed <code>x</code>",
        )
    )
    assert sent is True
    call = bot.calls[0]
    assert call["chat_id"] == "chat-admin"
    assert call["parse_mode"] == "HTML"
    assert "&lt;b&gt;Title&lt;/b&gt;" in call["text"]
    assert "<b>Title</b>" not in call["text"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in call["text"]
    assert "&lt;code&gt;x&lt;/code&gt;" in call["text"]
    assert "<code>x</code>" not in call["text"]
    keyboard = call["reply_markup"].inline_keyboard
    callbacks = [button.callback_data for row in keyboard for button in row]
    assert callbacks == ["approve_7", "edit_7", "reject_7"]

    action = HitlAction(
        id=9,
        action_type="broadcast_campaign",
        thread_id="campaign_broadcast",
        customer_name="<i>Ali</i>",
        input_payload={"campaign_id": 3, "target_segment": "vip"},
        proposed_response="Hello <world>",
    )
    assert run(notifier.notify_action(action)) is True
    text = bot.calls[1]["text"]
    assert "&lt;i&gt;Ali&lt;/i&gt;" in text
    assert "الحملة: #3" in text
    assert "الشريحة: vip" in text
    assert "Hello &lt;world&gt;" in text


def test_telegram_action_notifier_missing_config_and_delivery_failure():
    factory_calls: list[str] = []
    missing = TelegramActionNotifier(
        "", "", bot_factory=_bot_factory(FakeBot(), factory_calls)
    )
    assert missing.is_configured() is False
    assert run(missing.send_simple_alert("x")) is False
    assert run(missing.send_action_request(1, "new_question", "t", "d")) is False
    assert factory_calls == []

    failing = TelegramActionNotifier(
        "token-value", "chat-admin", bot_factory=_bot_factory(FakeBot(fail=True))
    )
    assert run(failing.send_simple_alert("x")) is False
    assert run(failing.send_action_request(1, "new_question", "t", "d")) is False
    assert run(failing.notify_action(HitlAction(thread_id="t"))) is False


def test_telegram_admin_allow_list_is_fail_closed():
    closed = TelegramActionNotifier("tok", "")
    assert closed.is_configured() is False
    assert closed.is_authorized_update(chat_id="1", user_id="2") is False
    assert closed.allowed_chat_ids == frozenset()

    configured = TelegramActionNotifier(
        "tok", "100", admin_chat_ids="200, 300", admin_user_ids="400"
    )
    assert configured.is_authorized_update(chat_id="100") is True
    assert configured.is_authorized_update(chat_id=200) is True
    assert configured.is_authorized_update(user_id=400) is True
    assert configured.is_authorized_update(chat_id="999", user_id="999") is False
    assert configured.is_authorized_update() is False
    assert configured.allowed_chat_ids == frozenset({"100", "200", "300"})
    assert configured.allowed_user_ids == frozenset({"400"})

    only_users = TelegramActionNotifier("tok", "", admin_user_ids="400")
    assert only_users.is_authorized_update(user_id=400) is True
    assert only_users.is_authorized_update(chat_id="100") is False

    assert parse_id_set("1, 2;3 4\n5") == frozenset({"1", "2", "3", "4", "5"})
    assert parse_id_set(None) == frozenset()
    assert parse_id_set("  ") == frozenset()


# ---------------------------------------------------------------------------
# Compatibility helpers
# ---------------------------------------------------------------------------


def test_run_sync_from_sync_and_from_running_loop():
    async def answer(value: int) -> int:
        await asyncio.sleep(0)
        return value

    assert compat.run_sync(answer(42)) == 42

    async def outer() -> int:
        return compat.run_sync(answer(7))

    assert asyncio.run(outer()) == 7


def test_configure_event_loop_policy_selects_psycopg_compatible_loop():
    compat.configure_event_loop_policy()
    if sys.platform == "win32":
        assert isinstance(
            asyncio.get_event_loop_policy(), asyncio.WindowsSelectorEventLoopPolicy
        )
    # Idempotent.
    compat.configure_event_loop_policy()


# ---------------------------------------------------------------------------
# Composition root
# ---------------------------------------------------------------------------


def test_build_core_services_wires_services_without_opening_connections():
    services = build_core_services(database=SimpleNamespace())
    assert isinstance(services.audit_repo, PostgresAuditRepository)
    assert isinstance(services.booking_repo, PostgresBookingRepository)
    assert isinstance(services.receipt_repo, PostgresReceiptRepository)
    assert isinstance(services.placement_repo, PostgresPlacementRepository)
    assert isinstance(services.knowledge_repo, PostgresKnowledgeRepository)
    assert isinstance(services.hitl_repo, PostgresHitlRepository)
    assert isinstance(services.campaign_repo, PostgresCampaignRepository)
    assert isinstance(services.bookings, BookingService)
    assert isinstance(services.knowledge, KnowledgeService)
    assert isinstance(services.hitl, HitlService)
    assert isinstance(services.campaigns, CampaignService)
    assert isinstance(services.notifier, TelegramActionNotifier)
    assert isinstance(services.sender, TelegramMessageSender)
    assert services.receipts is None
    assert services.placements is None


def test_build_core_services_accepts_injected_adapters():
    notifier = FakeActionNotifier()
    sender = FakeMessageSender()
    extractor = FakeReceiptExtractor(Exception("unused"))
    assessor = FakeVoiceAssessor(Exception("unused"))
    services = build_core_services(
        database=SimpleNamespace(),
        notifier=notifier,
        sender=sender,
        receipt_extractor=extractor,
        voice_assessor=assessor,
    )
    assert services.notifier is notifier
    assert services.sender is sender
    assert isinstance(services.receipts, ReceiptService)
    assert isinstance(services.placements, PlacementService)


def test_build_core_services_wires_campaign_approver_callback(monkeypatch):
    services = build_core_services(database=SimpleNamespace())
    recorded: list[tuple[int, Principal]] = []

    async def fake_approve(campaign_id: int, principal: Principal):
        recorded.append((campaign_id, principal))

    monkeypatch.setattr(services.campaigns, "approve_campaign", fake_approve)
    action = HitlAction(
        id=4,
        action_type="broadcast_campaign",
        input_payload={"campaign_id": 12},
    )
    approver = services.hitl._campaign_approver
    assert approver is not None
    result = approver(action, ADMIN)
    if inspect.isawaitable(result):
        run(result)
    assert recorded == [(12, ADMIN)]

    with pytest.raises(DomainValidationError):
        bad = HitlAction(id=5, action_type="broadcast_campaign", input_payload={})
        result = approver(bad, ADMIN)
        if inspect.isawaitable(result):
            run(result)


def test_build_pooled_database_is_lazy_and_validated():
    pooled = build_pooled_database(get_settings())
    assert isinstance(pooled, PostgresDatabase)
    assert pooled.is_open is False

    with pytest.raises(ConfigurationError):
        build_core_services(dsn="postgresql://replace_with_real_url")


# ---------------------------------------------------------------------------
# Migration CLI
# ---------------------------------------------------------------------------


def test_migration_cli_parser_defaults():
    parser = build_parser()
    args = parser.parse_args([])
    assert args.command == "status"
    assert args.dry_run is False and args.target is None and args.allow_drift is False
    assert args.applied_by == "convai-migrator"
    args = parser.parse_args(["run", "--dry-run", "--target", "0001"])
    assert args.command == "run" and args.dry_run is True and args.target == "0001"


def test_migration_cli_status_dry_run_apply_and_drift(capsys):
    db = _CliFakeDB()

    assert migrate_main(["status"], database=db) == 0
    out = capsys.readouterr().out
    assert "[+] 0001_baseline (pending)" in out
    assert "[+] 0002_upgrade_legacy (pending)" in out

    assert migrate_main(["run", "--dry-run"], database=db) == 0
    out = capsys.readouterr().out
    assert "DRY RUN: none" in out
    assert "PENDING: 0001, 0002" in out
    assert db.applied == {}
    assert db.locks  # advisory lock used

    assert migrate_main(["run", "--target", "0001", "--applied-by", "ci-job"], database=db) == 0
    out = capsys.readouterr().out
    assert "APPLIED: 0001" in out
    assert set(db.applied) == {"0001"}
    assert db.applied["0001"][4] == "ci-job"

    assert migrate_main(["plan"], database=db) == 0
    out = capsys.readouterr().out
    assert "[=] 0001_baseline (applied)" in out
    assert "[+] 0002_upgrade_legacy (pending)" in out

    # Simulate edited applied migration -> drift is reported with exit code 1.
    name, _checksum, _applied_at, elapsed_ms, applied_by = db.applied["0001"]
    db.applied["0001"] = (name, "f" * 64, datetime.now(UTC), elapsed_ms, applied_by)
    assert migrate_main(["status"], database=db) == 1
    out = capsys.readouterr().out
    assert "[!] 0001_baseline (drifted)" in out
    assert "DRIFT:" in out
    assert migrate_main(["run"], database=db) == 1
    err = capsys.readouterr().err
    assert "Migration error" in err
    assert "0002" not in db.applied


def test_migration_cli_argument_and_target_errors(capsys):
    db = _CliFakeDB()
    with pytest.raises(SystemExit) as excinfo:
        migrate_main(["bogus"], database=db)
    assert excinfo.value.code == 2

    with pytest.raises(SystemExit) as excinfo:
        migrate_main(["status", "--dry-run"], database=db)
    assert excinfo.value.code == 2

    with pytest.raises(SystemExit) as excinfo:
        migrate_main(["plan", "--target", "0001"], database=db)
    assert excinfo.value.code == 2

    capsys.readouterr()
    assert migrate_main(["run", "--target", "9999_missing"], database=db) == 1
    err = capsys.readouterr().err
    assert "Migration error" in err
    assert db.applied == {}


# ---------------------------------------------------------------------------
# Legacy notifier facade
# ---------------------------------------------------------------------------


def test_legacy_notifier_escapes_plain_text_and_uses_patchable_bot(monkeypatch):
    fake_bot = FakeBot()
    monkeypatch.setattr(notifier_module, "BOT_TOKEN", "dummy-admin-token")
    monkeypatch.setattr(notifier_module, "ADMIN_CHAT_ID", "900")
    monkeypatch.setattr(notifier_module, "bot", fake_bot)

    assert run(notifier_module.send_simple_alert("<b>hi</b> & <script>")) is True
    call = fake_bot.calls[0]
    assert call["chat_id"] == "900"
    assert call["parse_mode"] == "HTML"
    assert call["text"] == "&lt;b&gt;hi&lt;/b&gt; &amp; &lt;script&gt;"

    assert (
        run(
            notifier_module.send_action_request(
                7,
                "new_question",
                "<b>Title</b>",
                "Details <x>",
                "<code>Proposal</code>",
            )
        )
        is True
    )
    call = fake_bot.calls[1]
    assert "&lt;b&gt;Title&lt;/b&gt;" in call["text"]
    assert "Details &lt;x&gt;" in call["text"]
    assert "&lt;code&gt;Proposal&lt;/code&gt;" in call["text"]
    callbacks = [
        button.callback_data
        for row in call["reply_markup"].inline_keyboard
        for button in row
    ]
    assert callbacks == ["approve_7", "edit_7", "reject_7"]

    monkeypatch.setattr(notifier_module, "bot", FakeBot(fail=True))
    assert run(notifier_module.send_simple_alert("x")) is False
    assert run(notifier_module.send_action_request(1, "new_question", "t", "d")) is False

    monkeypatch.setattr(notifier_module, "BOT_TOKEN", "")
    monkeypatch.setattr(notifier_module, "ADMIN_CHAT_ID", "")
    monkeypatch.setattr(notifier_module, "bot", None)
    assert run(notifier_module.send_simple_alert("x")) is False
    assert run(notifier_module.send_action_request(1, "new_question", "t", "d")) is False


# ---------------------------------------------------------------------------
# Legacy gatekeeper facade
# ---------------------------------------------------------------------------


def test_legacy_gatekeeper_auto_answers_and_escalates_idempotently(monkeypatch):
    knowledge = KnowledgeService(InMemoryKnowledgeRepository(), sop_write_path="")
    run(knowledge.add_verified("بكام الكورس؟", "السعر 250 جنيه", write_sop=False))
    hitl_repo = InMemoryHitlRepository()
    notifier_actions: list[HitlAction] = []

    async def fake_send_action_request(action_id, action_type, title, details, proposed_response=None):
        notifier_actions.append(
            HitlAction(
                id=action_id,
                action_type=action_type,
                input_payload={"details": details},
                proposed_response=proposed_response,
            )
        )
        return True

    alerts: list[str] = []

    async def fake_send_simple_alert(text):
        alerts.append(text)
        return True

    monkeypatch.setattr(gatekeeper_module, "send_action_request", fake_send_action_request)
    monkeypatch.setattr(gatekeeper_module, "send_simple_alert", fake_send_simple_alert)
    services = SimpleNamespace(
        knowledge=knowledge,
        hitl=HitlService(
            hitl_repo,
            gatekeeper_module._ModuleNotifier(),
            FakeMessageSender(),
            knowledge=knowledge,
        ),
    )
    monkeypatch.setattr(gatekeeper_module, "_services", lambda: services)

    answer = run(gatekeeper_module.process_customer_query("thread-1", "Ali", "بكام الكورس؟"))
    assert answer == {"status": "auto_answered", "reply": "السعر 250 جنيه", "requires_hitl": False}
    assert gatekeeper_module.search_verified_knowledge("بكام الكورس؟") == "السعر 250 جنيه"
    assert gatekeeper_module.search_verified_knowledge("سؤال غير معروف تماماً") is None
    assert notifier_actions == []

    first = run(
        gatekeeper_module.process_customer_query("thread-1", "Ali", "هل يوجد خصم؟", "ممكن")
    )
    assert first["status"] == "pending_approval"
    assert first["requires_hitl"] is True
    assert isinstance(first["action_id"], int)
    assert "جاري مراجعة" in first["reply"]
    assert len(notifier_actions) == 1
    sent = notifier_actions[0]
    assert sent.id == first["action_id"]
    assert sent.action_type == "new_question"
    assert "هل يوجد خصم؟" in sent.input_payload["details"]
    assert sent.proposed_response == "ممكن"

    # Same thread + message reuses the open ticket instead of creating a new one.
    second = run(
        gatekeeper_module.process_customer_query("thread-1", "Ali", "هل يوجد خصم؟", "ممكن")
    )
    assert second["action_id"] == first["action_id"]
    assert len(notifier_actions) == 1
    assert len(run(hitl_repo.list())) == 1

    assert run(gatekeeper_module.notify_sales_conversion("<Ali>", "English", "010")) is True
    assert alerts and "<Ali>" in alerts[0]
    assert "English" in alerts[0]


def test_legacy_gatekeeper_requires_database_url(monkeypatch):
    monkeypatch.setattr(gatekeeper_module, "POSTGRES_DB_URL", "")
    with pytest.raises(RuntimeError, match="POSTGRES_DB_URL"):
        gatekeeper_module.search_verified_knowledge("question")
    with pytest.raises(RuntimeError, match="POSTGRES_DB_URL"):
        gatekeeper_module.get_db_connection()


# ---------------------------------------------------------------------------
# Legacy dispatcher facade
# ---------------------------------------------------------------------------


def test_legacy_dispatcher_approves_dispatches_and_records(monkeypatch):
    services = _fake_services()
    monkeypatch.setattr(dispatcher_module, "_services", lambda: services)

    action = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-1",
            customer_name="Ali",
            input_payload={"question": "What is the schedule?"},
            proposed_response="Proposed answer",
            notify=False,
        )
    )
    assert run(dispatcher_module.dispatch_approved_response(action.id, "Final answer")) is True
    assert services.sender.messages == [("thread-1", "Final answer")]
    stored = run(services.hitl.get_action(action.id))
    assert stored.status == HitlStatus.DISPATCHED
    assert stored.final_response == "Final answer"
    # Approved Q&A was published to verified knowledge.
    assert (
        run(services.knowledge.get_verified_answer("What is the schedule?")) == "Final answer"
    )

    history = dispatcher_module.get_customer_context_history("thread-1", limit=5)
    assert len(history) == 1
    assert history[0][0] == "new_question"
    assert history[0][1] == {"question": "What is the schedule?"}
    assert history[0][2] == "Final answer"
    assert isinstance(history[0][3], datetime)
    assert dispatcher_module.get_customer_context_history("other-thread") == []
    assert dispatcher_module.get_customer_context_history("thread-1", limit=0) == []

    # Failed delivery leaves dispatch_failed (never pretends success).
    second = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-1",
            customer_name="Ali",
            input_payload={"question": "Second question?"},
            proposed_response="Another proposed",
            notify=False,
        )
    )
    services.sender.fail_for.add("thread-1")
    assert run(dispatcher_module.dispatch_approved_response(second.id, "Second answer")) is False
    failed = run(services.hitl.get_action(second.id))
    assert failed.status == HitlStatus.DISPATCH_FAILED
    assert failed.last_error

    assert run(dispatcher_module.dispatch_approved_response(9999, "Nope")) is False


def test_legacy_dispatcher_sender_honours_bot_seam(monkeypatch):
    fake_bot = FakeBot()
    monkeypatch.setattr(dispatcher_module, "bot", fake_bot)
    sender = dispatcher_module._LegacySender()
    assert run(sender.send_message("thread-9", "hello")) is True
    assert fake_bot.calls == [{"chat_id": "thread-9", "text": "hello"}]

    monkeypatch.setattr(dispatcher_module, "bot", FakeBot(fail=True))
    assert run(sender.send_message("thread-9", "hello")) is False


def test_legacy_dispatcher_requires_database_url(monkeypatch):
    monkeypatch.setattr(dispatcher_module, "POSTGRES_DB_URL", "")
    with pytest.raises(RuntimeError, match="POSTGRES_DB_URL"):
        dispatcher_module.get_db_connection()
    assert run(dispatcher_module.dispatch_approved_response(1, "x")) is False


# ---------------------------------------------------------------------------
# Legacy CLI manager facade
# ---------------------------------------------------------------------------


def test_legacy_cli_manager_never_writes_local_sop(tmp_path, monkeypatch):
    services = _fake_services()
    monkeypatch.setattr(cli_module, "_services", lambda: services)
    monkeypatch.setattr(
        "convai.services.knowledge.get_settings",
        lambda: SimpleNamespace(sop_write_path=""),
    )
    local_sop = Path(cli_module.SOP_FILE_PATH)
    before = local_sop.read_bytes() if local_sop.exists() else None

    assert cli_module.append_to_sop_file("Q1", "A1") is False
    assert (local_sop.read_bytes() if local_sop.exists() else None) == before

    configured = tmp_path / "configured_sop.md"
    monkeypatch.setattr(
        "convai.services.knowledge.get_settings",
        lambda: SimpleNamespace(sop_write_path=str(configured)),
    )
    assert cli_module.append_to_sop_file("Q2", "A2") is True
    assert "Q2" in configured.read_text(encoding="utf-8")
    assert "A2" in configured.read_text(encoding="utf-8")
    assert (local_sop.read_bytes() if local_sop.exists() else None) == before

    monkeypatch.setattr(
        "convai.services.knowledge.get_settings",
        lambda: SimpleNamespace(sop_write_path=""),
    )
    assert cli_module.save_to_knowledge_base("How much?", "250 EGP") is True
    assert run(services.knowledge.get_verified_answer("How much?")) == "250 EGP"
    assert (local_sop.read_bytes() if local_sop.exists() else None) == before


def test_legacy_cli_manager_lists_and_resolves_actions(monkeypatch):
    services = _fake_services()
    monkeypatch.setattr(cli_module, "_services", lambda: services)
    first = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-1",
            customer_name="Ali",
            input_payload={"question": "Q1?"},
            proposed_response="A1",
            notify=False,
        )
    )
    second = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-2",
            customer_name="Sara",
            input_payload={"question": "Q2?"},
            proposed_response="A2",
            notify=False,
        )
    )
    third = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-3",
            customer_name="Omar",
            input_payload={"question": "Q3?"},
            proposed_response="A3",
            notify=False,
        )
    )

    pending = cli_module.list_pending_actions()
    assert [row[0] for row in pending] == [first.id, second.id, third.id]
    assert pending[0][3] == {"question": "Q1?"}
    assert pending[0][5] == "pending"

    assert cli_module.resolve_action(first.id, "approved") == (
        {"question": "Q1?"},
        "new_question",
    )
    assert run(services.hitl.get_action(first.id)).status == HitlStatus.DISPATCHED

    assert cli_module.resolve_action(second.id, "modified", "Edited A2") == (
        {"question": "Q2?"},
        "new_question",
    )
    edited = run(services.hitl.get_action(second.id))
    assert edited.status == HitlStatus.DISPATCHED
    assert edited.final_response == "Edited A2"

    assert cli_module.resolve_action(third.id, "rejected") == (
        {"question": "Q3?"},
        "new_question",
    )
    assert run(services.hitl.get_action(third.id)).status == HitlStatus.REJECTED

    with pytest.raises(ValueError):
        cli_module.resolve_action(first.id, "unknown-status")
    with pytest.raises(NotFoundError):
        cli_module.resolve_action(9999, "approved")
    with pytest.raises(ConvAIError):
        cli_module.resolve_action(second.id, "approved")  # terminal state


# ---------------------------------------------------------------------------
# Legacy controller facade
# ---------------------------------------------------------------------------


class _FakeQuery:
    def __init__(self, data, text="admin message") -> None:
        self.data = data
        self.message = SimpleNamespace(text=text)
        self.answers: list[tuple] = []
        self.edits: list[dict] = []

    async def answer(self, *args, **kwargs):
        self.answers.append((args, kwargs))

    async def edit_message_text(self, **kwargs):
        self.edits.append(kwargs)


class _FakeAdminBot:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    async def send_message(self, **kwargs):
        self.messages.append(kwargs)


def _fake_update(*, chat_id: int, user_id: int, callback_query=None, text=None):
    return SimpleNamespace(
        callback_query=callback_query,
        effective_chat=SimpleNamespace(id=chat_id),
        effective_user=SimpleNamespace(id=user_id),
        effective_message=SimpleNamespace(text=text),
    )


def _controller_settings(chat="100", chats="", users="200"):
    return SimpleNamespace(
        telegram_admin_bot_token="dummy-admin-token",
        telegram_admin_chat_id=chat,
        telegram_admin_chat_ids=chats,
        telegram_admin_user_ids=users,
    )


def test_controller_authorization_is_allow_listed(monkeypatch):
    monkeypatch.setattr(controller_module, "get_settings", lambda: _controller_settings())
    assert controller_module._is_authorized(_fake_update(chat_id=100, user_id=999)) is True
    assert controller_module._is_authorized(_fake_update(chat_id=999, user_id=200)) is True
    assert controller_module._is_authorized(_fake_update(chat_id=999, user_id=999)) is False

    monkeypatch.setattr(
        controller_module, "get_settings", lambda: _controller_settings(chat="", chats="", users="")
    )
    assert controller_module._is_authorized(_fake_update(chat_id=100, user_id=200)) is False


def test_controller_callback_handlers_reject_unauthorized_and_malformed(monkeypatch):
    services = _fake_services()
    monkeypatch.setattr(controller_module, "_services", lambda: services)
    monkeypatch.setattr(controller_module, "get_settings", lambda: _controller_settings())
    context = SimpleNamespace(bot=_FakeAdminBot())
    action = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-1",
            customer_name="Ali",
            input_payload={"question": "Q?"},
            proposed_response="Proposed",
            notify=False,
        )
    )

    # Unauthorized chat/user: rejected, callback answered with denial, state untouched.
    query = _FakeQuery(f"approve_{action.id}")
    update = _fake_update(chat_id=999, user_id=999, callback_query=query)
    run(controller_module.handle_callback_query(update, context))
    assert query.edits == []
    assert query.answers and query.answers[0][0] == ("غير مصرح",)
    assert run(services.hitl.get_action(action.id)).status == HitlStatus.PENDING

    # Malformed callback payloads are ignored safely.
    for bad_data in ("approve_abc", "drop_table_1", "", None, "approve_1_extra"):
        query = _FakeQuery(bad_data)
        update = _fake_update(chat_id=100, user_id=1, callback_query=query)
        run(controller_module.handle_callback_query(update, context))
        assert query.edits == []
        assert run(services.hitl.get_action(action.id)).status == HitlStatus.PENDING

    # Unauthorized incoming text is ignored.
    run(
        controller_module.handle_all_incoming_updates(
            _fake_update(chat_id=999, user_id=999, text="malicious edit"), context
        )
    )
    assert context.bot.messages == []


def test_controller_approve_edit_and_reply_flow(monkeypatch):
    services = _fake_services()
    monkeypatch.setattr(controller_module, "_services", lambda: services)
    monkeypatch.setattr(controller_module, "get_settings", lambda: _controller_settings())
    context = SimpleNamespace(bot=_FakeAdminBot())

    approve_action = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-1",
            customer_name="Ali",
            input_payload={"question": "Approve me?"},
            proposed_response="Approved answer",
            notify=False,
        )
    )
    edit_action = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-2",
            customer_name="Sara",
            input_payload={"question": "Edit me?"},
            proposed_response="Old answer",
            notify=False,
        )
    )
    reject_action = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-3",
            customer_name="Omar",
            input_payload={"question": "Reject me?"},
            proposed_response="Rejected answer",
            notify=False,
        )
    )

    # Approve via callback -> dispatched + knowledge published.
    query = _FakeQuery(f"approve_{approve_action.id}", text="action <msg>")
    update = _fake_update(chat_id=100, user_id=1, callback_query=query)
    run(controller_module.handle_callback_query(update, context))
    assert len(query.edits) == 1
    assert "تمت الموافقة" in query.edits[0]["text"]
    assert query.edits[0]["parse_mode"] == "HTML"
    assert query.edits[0]["text"].startswith("action <msg>")
    assert run(services.hitl.get_action(approve_action.id)).status == HitlStatus.DISPATCHED
    assert ("thread-1", "Approved answer") in services.sender.messages
    assert run(services.knowledge.get_verified_answer("Approve me?")) == "Approved answer"

    # Reject via callback.
    query = _FakeQuery(f"reject_{reject_action.id}")
    run(
        controller_module.handle_callback_query(
            _fake_update(chat_id=100, user_id=1, callback_query=query), context
        )
    )
    assert "تم رفض" in query.edits[0]["text"]
    assert run(services.hitl.get_action(reject_action.id)).status == HitlStatus.REJECTED

    # Edit via callback -> status editing + prompt sent to admin chat.
    query = _FakeQuery(f"edit_{edit_action.id}")
    run(
        controller_module.handle_callback_query(
            _fake_update(chat_id=100, user_id=1, callback_query=query), context
        )
    )
    assert run(services.hitl.get_action(edit_action.id)).status == HitlStatus.EDITING
    assert context.bot.messages[-1]["chat_id"] == 100
    assert f"#{edit_action.id}" in context.bot.messages[-1]["text"]
    active = controller_module.get_active_editing_action()
    assert active is not None and active[0] == edit_action.id
    assert active[1] == {"question": "Edit me?"}

    # Admin sends replacement text -> edited + dispatched + knowledge published.
    run(
        controller_module.handle_all_incoming_updates(
            _fake_update(chat_id=100, user_id=1, text="New <answer> & more"), context
        )
    )
    updated = run(services.hitl.get_action(edit_action.id))
    assert updated.status == HitlStatus.DISPATCHED
    assert updated.final_response == "New <answer> & more"
    assert ("thread-2", "New <answer> & more") in services.sender.messages
    assert run(services.knowledge.get_verified_answer("Edit me?")) == "New <answer> & more"
    confirmation = context.bot.messages[-1]
    assert "New &lt;answer&gt; &amp; more" in confirmation["text"]
    assert "New <answer>" not in confirmation["text"]
    assert controller_module.get_active_editing_action() is None

    # Incoming text with no active editing action is ignored.
    sent_before = len(context.bot.messages)
    run(
        controller_module.handle_all_incoming_updates(
            _fake_update(chat_id=100, user_id=1, text="random admin note"), context
        )
    )
    assert len(context.bot.messages) == sent_before


def test_controller_helpers_and_missing_token(monkeypatch):
    assert controller_module.extract_question({"question": "Q"}) == "Q"
    assert controller_module.extract_question('{"question": "From JSON"}') == "From JSON"
    assert controller_module.extract_question("not-json") == ""
    assert controller_module.extract_question(None) == ""
    assert controller_module.extract_question({"question": 123}) == "123"

    services = _fake_services()
    monkeypatch.setattr(controller_module, "_services", lambda: services)
    monkeypatch.setattr(
        "convai.services.knowledge.get_settings",
        lambda: SimpleNamespace(sop_write_path=""),
    )
    assert controller_module.save_to_knowledge_base("Helper Q", "Helper A") is True
    assert controller_module.append_to_sop_file("Q", "A") is False
    assert controller_module.set_action_editing_state(9999) is False
    assert controller_module.update_action_resolved(9999, "approved") is None

    action = run(
        services.hitl.create_action(
            action_type="new_question",
            thread_id="thread-5",
            customer_name="Ali",
            input_payload={"question": "Legacy?"},
            proposed_response="Legacy answer",
            notify=False,
        )
    )
    result = controller_module.update_action_resolved(action.id, "approved")
    assert result == ({"question": "Legacy?"}, "Legacy answer", "new_question", "thread-5")

    monkeypatch.setattr(controller_module, "BOT_TOKEN", "")
    monkeypatch.setattr(
        controller_module,
        "get_settings",
        lambda: SimpleNamespace(telegram_admin_bot_token=""),
    )
    with pytest.raises(RuntimeError, match="TELEGRAM_ADMIN_BOT_TOKEN"):
        controller_module.run_hitl_listener()


# ---------------------------------------------------------------------------
# Legacy follow-up/campaign facades
# ---------------------------------------------------------------------------


def test_campaign_manager_facade_enforces_approval_and_consent(monkeypatch):
    services = _fake_services()
    monkeypatch.setattr(campaign_manager, "_services", lambda: services)
    run(
        services.campaign_repo.upsert_contact(
            Contact(thread_id="t1", name="Ali", consent_status=ConsentStatus.OPTED_IN, segment="vip")
        )
    )
    run(
        services.campaign_repo.upsert_contact(
            Contact(thread_id="t2", name="Mona", consent_status=ConsentStatus.UNKNOWN, segment="vip")
        )
    )
    run(
        services.campaign_repo.upsert_contact(
            Contact(
                thread_id="test_5",
                name="Test",
                consent_status=ConsentStatus.OPTED_IN,
                segment="vip",
                is_test=True,
            )
        )
    )
    run(
        services.campaign_repo.upsert_contact(
            Contact(thread_id="t3", name="Omar", consent_status=ConsentStatus.OPTED_IN, segment="basic")
        )
    )

    # require_hitl=False is accepted but ignored: campaign still awaits approval.
    saved = campaign_manager.save_campaign(
        {
            "campaign_name": "Offer",
            "message_copy": "Hello {name}",
            "target_segment": "vip",
            "call_to_action": "Join",
        },
        require_hitl=False,
    )
    assert saved["status"] == "pending_approval"
    assert isinstance(saved["campaign_id"], int) and isinstance(saved["action_id"], int)
    campaign = run(services.campaigns.get_campaign(saved["campaign_id"]))
    assert campaign is not None
    assert campaign.status == CampaignStatus.PENDING_APPROVAL
    assert campaign.approval_action_id == saved["action_id"]
    ticket = run(services.hitl.get_action(saved["action_id"]))
    assert ticket.action_type == "broadcast_campaign"
    assert ticket.input_payload["campaign_id"] == saved["campaign_id"]

    assert campaign_manager.get_target_leads("vip") == [("t1", "Ali")]
    assert campaign_manager.get_target_leads("all") == [("t1", "Ali"), ("t3", "Omar")]
    details = campaign_manager.get_campaign_details(saved["campaign_id"])
    assert details == (
        saved["campaign_id"],
        "Offer",
        "vip",
        "Hello {name}",
        "pending_approval",
        0,
        None,
    )
    assert campaign_manager.get_campaign_details(9999) is None

    with pytest.raises(DomainValidationError):
        campaign_manager.save_campaign({"campaign_name": "Broken", "message_copy": ""})


def test_broadcast_sender_facade_requires_approval_and_reports_counts(monkeypatch):
    services = _fake_services()
    monkeypatch.setattr(
        broadcast_sender, "_services", lambda delay: services
    )
    run(
        services.campaign_repo.upsert_contact(
            Contact(thread_id="t1", name="Ali", consent_status=ConsentStatus.OPTED_IN, segment="vip")
        )
    )
    run(
        services.campaign_repo.upsert_contact(
            Contact(thread_id="t2", name="Mona", consent_status=ConsentStatus.UNKNOWN, segment="vip")
        )
    )
    run(
        services.campaign_repo.upsert_contact(
            Contact(
                thread_id="test_9",
                name="Test",
                consent_status=ConsentStatus.OPTED_IN,
                segment="vip",
                is_test=True,
            )
        )
    )
    campaigns = [c for c in run(services.campaign_repo.list_campaigns())]
    assert campaigns == []
    saved = campaign_manager_save_with(services, "vip")

    # Unapproved campaign cannot be dispatched by the facade.
    refused = run(broadcast_sender.send_campaign_broadcast(saved["campaign_id"], 0))
    assert refused["success"] is False
    assert "approved" in refused["error"]
    assert services.sender.messages == []

    # Approve the HITL ticket -> campaign becomes approved via wired callback.
    run(services.hitl.approve(saved["action_id"], ADMIN))
    result = run(broadcast_sender.send_campaign_broadcast(saved["campaign_id"], 0))
    assert result["success"] is True
    assert result["sent"] == 1
    assert result["failed"] == 0
    assert result["skipped"] == 2
    assert result["status"] == "completed"
    assert services.sender.messages == [("t1", "Hello Ali")]
    deliveries = run(services.campaigns.list_deliveries(saved["campaign_id"]))
    by_thread = {d.thread_id: d.status for d in deliveries}
    assert by_thread == {
        "t1": DeliveryStatus.SENT,
        "t2": DeliveryStatus.SKIPPED_NO_CONSENT,
        "test_9": DeliveryStatus.SKIPPED_TEST,
    }

    # Second dispatch of a completed campaign is refused (no duplicate sends).
    again = run(broadcast_sender.send_campaign_broadcast(saved["campaign_id"], 0))
    assert again["success"] is False
    assert services.sender.messages == [("t1", "Hello Ali")]

    missing = run(broadcast_sender.send_campaign_broadcast(9999, 0))
    assert missing == {"success": False, "error": "Campaign not found"}


def campaign_manager_save_with(services, segment: str) -> dict:
    """Create a pending campaign directly through the service (test helper)."""
    campaign = run(
        services.campaigns.create_campaign(
            {
                "campaign_name": "Offer",
                "message_copy": "Hello {name}",
                "target_segment": segment,
            },
            principal=ADMIN,
        )
    )
    return {
        "campaign_id": campaign.id,
        "action_id": campaign.approval_action_id,
        "status": campaign.status.value,
    }


def test_broadcast_sender_and_scheduler_facades_failure_paths(monkeypatch):
    # Sender facade: service errors and configuration errors become result dicts.
    monkeypatch.setattr(
        broadcast_sender,
        "_services",
        lambda delay: (_ for _ in ()).throw(ConfigurationError("not configured")),
    )
    assert run(broadcast_sender.send_campaign_broadcast(1, 0)) == {
        "success": False,
        "error": "Campaign service is not configured",
    }

    class _RaisingCampaigns:
        async def dispatch_campaign(self, campaign_id, *, principal=None):
            raise InvalidStateTransitionError("not approved", code="campaign_not_approved")

    monkeypatch.setattr(
        broadcast_sender, "_services", lambda delay: SimpleNamespace(campaigns=_RaisingCampaigns())
    )
    result = run(broadcast_sender.send_campaign_broadcast(1, 0))
    assert result == {"success": False, "error": "not approved"}

    # Legacy campaign sender honours the module-level bot seam.
    fake_bot = FakeBot()
    monkeypatch.setattr(broadcast_sender, "bot", fake_bot)
    sender = broadcast_sender._LegacyCampaignSender()
    assert run(sender.send_message("chat-1", "hello")) is True
    assert fake_bot.calls == [{"chat_id": "chat-1", "text": "hello"}]
    monkeypatch.setattr(broadcast_sender, "bot", FakeBot(fail=True))
    assert run(sender.send_message("chat-1", "hello")) is False

    # Scheduler facade delegates due campaigns to CampaignService.process_due_campaigns.
    calls: list[str] = []
    fake_result = SimpleNamespace(
        campaign=SimpleNamespace(id=3, status=CampaignStatus.COMPLETED),
        sent=2,
        failed=0,
        skipped=1,
    )

    class _SchedulerCampaigns:
        async def process_due_campaigns(self):
            calls.append("process")
            return [fake_result]

    monkeypatch.setattr(scheduler, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(
        scheduler,
        "build_core_services",
        lambda **kwargs: SimpleNamespace(campaigns=_SchedulerCampaigns()),
    )
    results = run(scheduler.check_and_run_due_campaigns())
    assert results == [fake_result]
    assert calls == ["process"]
