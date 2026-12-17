"""Repository hygiene checks: no credential-shaped values in publishable files
and required ignore rules in place. Only counts and file locations are reported,
never the matched values.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

EXCLUDED_DIRS = {
    "venv",
    ".venv",
    "env",
    "ENV",
    "__pycache__",
    ".git",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "htmlcov",
}
EXCLUDED_FILES = {".env"}
BINARY_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".pyc", ".pyo"}

FORBIDDEN_PATTERNS = {
    "google_api_key": re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    "telegram_bot_token": re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),
    "egyptian_payment_number": re.compile(r"\b01[0-9]{9}\b"),
    "telegram_chat_id": re.compile(r"\b5[0-9]{9}\b"),
}


def _publishable_files():
    for current_dir, dirnames, filenames in os.walk(ROOT):
        # Prune excluded directories in place so virtualenvs are never walked.
        dirnames[:] = [name for name in dirnames if name not in EXCLUDED_DIRS]
        for filename in filenames:
            path = Path(current_dir) / filename
            if filename in EXCLUDED_FILES:
                continue
            if path.suffix.lower() in BINARY_EXTENSIONS:
                continue
            yield path


def test_no_credential_shaped_values_in_publishable_files():
    violations: list[str] = []
    for path in _publishable_files():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = path.relative_to(ROOT).as_posix()
        for name, pattern in FORBIDDEN_PATTERNS.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                violations.append(f"{rel}:{line} ({name})")

    assert violations == [], "Credential-shaped values found: " + ", ".join(violations)


def test_gitignore_protects_secrets_venvs_and_runtime_data():
    content = (ROOT / ".gitignore").read_text(encoding="utf-8")
    required = [
        ".env",
        ".env.*",
        "!.env.example",
        "venv/",
        ".venv/",
        "__pycache__/",
        "*.py[cod]",
        ".pytest_cache/",
        "*.log",
        "*.db",
        "academy_sop.txt",
        "executive_report_preview.html",
    ]
    for pattern in required:
        assert pattern in content, f".gitignore missing: {pattern}"

    lines = {line.strip() for line in content.splitlines()}
    assert "!.env" not in lines


def test_dockerignore_excludes_secrets_and_keeps_runtime_sop():
    content = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    required = [
        ".env",
        ".env.*",
        "venv/",
        ".venv/",
        "__pycache__/",
        ".git/",
        "docs/",
        "tests/",
        "*.log",
        "*.db",
        "!knowledge_base/sop.md",
    ]
    for pattern in required:
        assert pattern in content, f".dockerignore missing: {pattern}"

    lines = {line.strip() for line in content.splitlines()}
    assert "!.env" not in lines


def test_env_example_contains_placeholders_only():
    content = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name, pattern in FORBIDDEN_PATTERNS.items():
        assert pattern.search(content) is None, f".env.example matches {name}"

    for key in (
        "GOOGLE_API_KEY",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_ADMIN_BOT_TOKEN",
        "TELEGRAM_ADMIN_CHAT_ID",
        "TELEGRAM_WEBHOOK_SECRET",
        "POSTGRES_DB_URL",
        "ESCROW_PAYMENT_NUMBER",
        "LEAD_THREAD_ID",
        "SMTP_PASSWORD",
    ):
        assert re.search(rf"^{key}=", content, re.MULTILINE), f".env.example missing {key}"
