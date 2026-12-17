"""Verifies that the offline test guard is active."""
from __future__ import annotations

import socket

import pytest


def test_external_tcp_connect_is_blocked():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(RuntimeError, match="External network access is disabled"):
            sock.connect(("203.0.113.1", 80))
    finally:
        sock.close()
