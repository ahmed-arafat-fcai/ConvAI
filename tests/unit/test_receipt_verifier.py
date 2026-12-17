"""Unit tests for core_engine/receipt_verifier.py.

The Gemini client and psycopg async connection are replaced by local fakes.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import core_engine.receipt_verifier as rv


class FakeModels:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls: list[dict] = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return SimpleNamespace(text=self.outcome)


class FakeClient:
    def __init__(self, outcome):
        self.models = FakeModels(outcome)


class FakeCursor:
    def __init__(self, existing):
        self.existing = existing
        self.calls: list[tuple] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def execute(self, query, params):
        self.calls.append((query, params))

    async def fetchone(self):
        query, params = self.calls[-1]
        if "INSERT INTO receipt_transactions" in query:
            if self.existing is not None:
                return None  # ON CONFLICT DO NOTHING -> repository selects existing row
            from datetime import UTC, datetime

            now = datetime.now(UTC)
            # Mirrors INSERT ... RETURNING <14 receipt columns>.
            return (
                params[0],
                params[1],
                params[2],
                params[3],
                params[4],
                params[5],
                params[6],
                params[7],
                params[8],
                None,
                None,
                None,
                now,
                now,
            )
        return self.existing


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    def cursor(self):
        return self._cursor


def _install_db_fake(monkeypatch, existing=None):
    cursor = FakeCursor(existing)
    conn = FakeConnection(cursor)

    async def fake_connect(*args, **kwargs):
        return conn

    monkeypatch.setattr(rv.psycopg.AsyncConnection, "connect", fake_connect)
    return cursor


def _valid_payload(**overrides):
    payload = {
        "is_valid_receipt": True,
        "transaction_id": "TX-1001",
        "amount": 250.0,
        "payment_method": "InstaPay",
        "sender": "0100000000",
        "receiver": "0150000000",
        "fraud_signals": [],
    }
    payload.update(overrides)
    return payload


def test_verifier_uses_gemini_and_rejects_non_receipt(monkeypatch):
    client = FakeClient(json.dumps({"is_valid_receipt": False, "transaction_id": None}))
    monkeypatch.setattr(rv, "get_client", lambda: client)

    async def forbidden_connect(*args, **kwargs):  # pragma: no cover
        raise AssertionError("database must not be touched for an invalid receipt")

    monkeypatch.setattr(rv.psycopg.AsyncConnection, "connect", forbidden_connect)

    result = asyncio.run(rv.verify_payment_receipt(b"fake-image", "thread-1", "MK-1"))

    assert result["status"] == "rejected"
    assert len(client.models.calls) == 1
    call = client.models.calls[0]
    assert call["model"] == "gemini-3.6-flash"
    assert call["config"].temperature == 0.0


def test_verifier_rejects_receipt_without_transaction_id(monkeypatch):
    client = FakeClient(json.dumps(_valid_payload(transaction_id=None)))
    monkeypatch.setattr(rv, "get_client", lambda: client)

    result = asyncio.run(rv.verify_payment_receipt(b"fake-image", "thread-1"))

    assert result["status"] == "rejected"


def test_verifier_requires_database_url(monkeypatch):
    client = FakeClient(json.dumps(_valid_payload()))
    monkeypatch.setattr(rv, "get_client", lambda: client)
    monkeypatch.setattr(rv, "POSTGRES_DB_URL", "")

    result = asyncio.run(rv.verify_payment_receipt(b"fake-image", "thread-1"))

    assert result["status"] == "error"
    assert "قاعدة البيانات" in result["message"]


def test_verifier_returns_error_when_analysis_fails(monkeypatch):
    monkeypatch.setattr(rv, "get_client", lambda: FakeClient(RuntimeError("boom")))

    result = asyncio.run(rv.verify_payment_receipt(b"fake-image", "thread-1"))

    assert result["status"] == "error"


def test_verifier_returns_error_on_malformed_model_json(monkeypatch):
    monkeypatch.setattr(rv, "get_client", lambda: FakeClient("not-json"))

    result = asyncio.run(rv.verify_payment_receipt(b"fake-image", "thread-1"))

    assert result["status"] == "error"


def test_verifier_flags_duplicate_transaction(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(rv, "get_client", lambda: FakeClient(json.dumps(_valid_payload())))
    existing = (
        "TX-1001",
        "MK-1",
        "thread-old",
        250.0,
        "0100000000",
        "0150000000",
        "InstaPay",
        "extracted_pending_verification",
        "[]",
        None,
        None,
        None,
        datetime.now(UTC),
        datetime.now(UTC),
    )
    cursor = _install_db_fake(monkeypatch, existing=existing)

    result = asyncio.run(rv.verify_payment_receipt(b"fake-image", "thread-2", "MK-2"))

    assert result["status"] == "fraud_detected"
    # Atomic INSERT ... ON CONFLICT DO NOTHING followed by SELECT of the existing claim.
    assert len(cursor.calls) == 2
    assert "ON CONFLICT (transaction_id) DO NOTHING" in cursor.calls[0][0]
    assert "SELECT" in cursor.calls[1][0]


def test_verifier_persists_new_transaction_pending_verification(monkeypatch):
    monkeypatch.setattr(rv, "get_client", lambda: FakeClient(json.dumps(_valid_payload())))
    cursor = _install_db_fake(monkeypatch, existing=None)

    result = asyncio.run(rv.verify_payment_receipt(b"fake-image", "thread-2", "MK-2"))

    # Extraction is persisted as pending; AI image reading is never proof of payment.
    assert result["status"] == "extracted_pending_verification"
    assert result["verified"] is False
    assert result["data"]["transaction_id"] == "TX-1001"
    assert result["claim"]["status"] == "extracted_pending_verification"
    # One atomic INSERT ... ON CONFLICT DO NOTHING RETURNING statement.
    assert len(cursor.calls) == 1
    insert_query, insert_params = cursor.calls[0]
    assert "INSERT INTO receipt_transactions" in insert_query
    assert "ON CONFLICT (transaction_id) DO NOTHING" in insert_query
    assert insert_params[0] == "TX-1001"
    assert insert_params[1] == "MK-2"
    assert insert_params[2] == "thread-2"
    assert insert_params[3] == 250.0
    assert insert_params[7] == "extracted_pending_verification"


def test_verifier_returns_error_when_database_write_fails(monkeypatch):
    monkeypatch.setattr(rv, "get_client", lambda: FakeClient(json.dumps(_valid_payload())))

    async def failing_connect(*args, **kwargs):
        raise OSError("database unavailable")

    monkeypatch.setattr(rv.psycopg.AsyncConnection, "connect", failing_connect)

    result = asyncio.run(rv.verify_payment_receipt(b"fake-image", "thread-2", "MK-2"))

    assert result["status"] == "error"
