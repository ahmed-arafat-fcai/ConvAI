"""Unit tests for booking code generation."""
from __future__ import annotations

import re

from core_engine.booking_manager import generate_booking_code


def test_booking_code_format():
    pattern = re.compile(r"^MK-\d{4}$")
    codes = {generate_booking_code() for _ in range(50)}
    assert len(codes) > 1
    assert all(pattern.match(code) for code in codes)
