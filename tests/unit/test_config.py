"""Unit tests for config.py environment handling."""
from __future__ import annotations

import importlib

import config


def test_missing_environment_reports_only_absent_keys(monkeypatch):
    monkeypatch.setenv("CONVAI_TEST_PRESENT", "value")
    monkeypatch.delenv("CONVAI_TEST_ABSENT", raising=False)
    assert config.missing_environment(
        ["CONVAI_TEST_PRESENT", "CONVAI_TEST_ABSENT"]
    ) == ["CONVAI_TEST_ABSENT"]


def test_validate_environment_raises_with_all_missing_keys(monkeypatch):
    for key in ("TELEGRAM_BOT_TOKEN", "GOOGLE_API_KEY", "POSTGRES_DB_URL"):
        monkeypatch.delenv(key, raising=False)

    try:
        config.validate_environment()
    except RuntimeError as exc:
        message = str(exc)
    else:  # pragma: no cover
        raise AssertionError("validate_environment should have raised")

    assert "TELEGRAM_BOT_TOKEN" in message
    assert "GOOGLE_API_KEY" in message
    assert "POSTGRES_DB_URL" in message


def test_validate_environment_passes_when_required_keys_are_set(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "dummy")
    monkeypatch.setenv("GOOGLE_API_KEY", "dummy")
    config.validate_environment(require_database=False)

    monkeypatch.delenv("POSTGRES_DB_URL", raising=False)
    try:
        config.validate_environment()
    except RuntimeError as exc:
        assert "POSTGRES_DB_URL" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("database URL should be required by default")


def test_llm_configured_reflects_module_value(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "")
    assert config.llm_configured() is False
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "dummy")
    assert config.llm_configured() is True


def test_escrow_payment_number_defaults_when_unset(monkeypatch):
    monkeypatch.delenv("ESCROW_PAYMENT_NUMBER", raising=False)
    try:
        reloaded = importlib.reload(config)
        assert reloaded.ESCROW_PAYMENT_NUMBER == "PAYMENT_NUMBER_NOT_CONFIGURED"
    finally:
        monkeypatch.setenv("ESCROW_PAYMENT_NUMBER", "TEST-PAYMENT-NUMBER")
        importlib.reload(config)

    assert config.ESCROW_PAYMENT_NUMBER == "TEST-PAYMENT-NUMBER"
