"""Unit tests for webhook/main.py using FastAPI's in-process TestClient.

`workflow.ainvoke` and `send_message` are replaced by local fakes, so no LLM or
Telegram call is made.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


class FakeWorkflow:
    def __init__(self, result):
        self.result = result
        self.calls: list[dict] = []

    async def ainvoke(self, state):
        self.calls.append(state)
        return self.result


@pytest.fixture
def web_env(clean_webhook_state, monkeypatch):
    web = clean_webhook_state
    sent: list[tuple[str, str]] = []
    workflow = FakeWorkflow({"final_reply": "أهلاً بيك!", "stage": "qualifying"})

    async def fake_send_message(chat_id, text):
        sent.append((str(chat_id), text))
        return True

    monkeypatch.setattr(web, "send_message", fake_send_message)
    monkeypatch.setattr(web, "workflow", workflow)
    monkeypatch.setattr(web.config, "TELEGRAM_WEBHOOK_SECRET", "")
    return web, sent, workflow


def _text_update(update_id: int, text: str = "عايز كورس إنجليزي", chat_id: int = 555):
    return {
        "update_id": update_id,
        "message": {
            "text": text,
            "chat": {"id": chat_id},
            "from": {"first_name": "Ali"},
        },
    }


def test_healthz(web_env):
    web, _, _ = web_env
    client = TestClient(web.app)

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "service": "webhook_layer"}


def test_text_message_is_processed_and_reply_sent(web_env):
    web, sent, workflow = web_env
    client = TestClient(web.app)

    response = client.post("/telegram/webhook", json=_text_update(101))

    assert response.status_code == 200
    assert response.json() == {"ok": True, "status": "processed"}
    assert sent == [("555", "أهلاً بيك!")]
    assert len(workflow.calls) == 1
    session = web.sessions["555"]
    assert session["stage"] == "qualifying"
    assert [m.content for m in session["messages"]] == ["عايز كورس إنجليزي", "أهلاً بيك!"]


def test_duplicate_update_id_is_skipped(web_env):
    web, sent, workflow = web_env
    client = TestClient(web.app)
    payload = _text_update(202)

    first = client.post("/telegram/webhook", json=payload)
    second = client.post("/telegram/webhook", json=payload)

    assert first.json() == {"ok": True, "status": "processed"}
    assert second.json() == {"ok": True, "status": "duplicate_skipped"}
    assert len(sent) == 1
    assert len(workflow.calls) == 1


def test_start_command_resets_session(web_env):
    web, sent, workflow = web_env
    client = TestClient(web.app)

    response = client.post("/telegram/webhook", json=_text_update(303, "/start", chat_id=777))

    assert response.json() == {"ok": True, "status": "session_reset"}
    assert len(workflow.calls) == 0
    assert sent and sent[0][0] == "777"
    assert web.sessions["777"]["stage"] == "new"
    assert web.sessions["777"]["messages"] == []


def test_empty_text_is_ignored(web_env):
    web, sent, workflow = web_env
    client = TestClient(web.app)

    response = client.post(
        "/telegram/webhook",
        json={"update_id": 404, "message": {"chat": {"id": 555}, "text": "   "}},
    )

    assert response.json() == {"ok": True, "status": "empty_text_or_chat"}
    assert sent == []
    assert workflow.calls == []


def test_webhook_secret_is_enforced_when_configured(web_env, monkeypatch):
    web, sent, workflow = web_env
    monkeypatch.setattr(web.config, "TELEGRAM_WEBHOOK_SECRET", "expected-secret")
    client = TestClient(web.app)
    payload = _text_update(505)

    missing = client.post("/telegram/webhook", json=payload)
    wrong = client.post(
        "/telegram/webhook",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong-secret"},
    )
    correct = client.post(
        "/telegram/webhook",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": "expected-secret"},
    )

    assert missing.status_code == 403
    assert wrong.status_code == 403
    assert correct.status_code == 200
    assert correct.json()["status"] == "processed"
    assert len(sent) == 1
    assert len(workflow.calls) == 1
