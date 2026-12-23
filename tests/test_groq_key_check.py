"""The Groq key check must not call a good key bad.

Groq sits behind Cloudflare, which refuses Python's default user agent with
403 "error code: 1010" before Groq ever sees the key.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request

import pytest

from apps.api import routes

BASE = "https://api.groq.com/openai/v1"


def _refuse(code: int, body: bytes):
    def fake(request, timeout=0):
        raise urllib.error.HTTPError(request.full_url, code, "refused", {}, io.BytesIO(body))

    return fake


def test_groq_check_names_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = {}

    def fake(request, timeout=0):
        seen["agent"] = request.get_header("User-agent")
        return io.BytesIO(json.dumps({"data": [{"id": "whisper-large-v3-turbo"}]}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert routes._probe_groq("gsk_good_12345678", BASE)["ok"] is True
    assert seen["agent"] and "twistclip" in seen["agent"].lower()


def test_a_blocked_request_is_not_blamed_on_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _refuse(403, b"error code: 1010"))
    result = routes._probe_groq("gsk_good_12345678", BASE)
    assert result["ok"] is False
    assert "rejected this key" not in result["detail"]
    assert "403" in result["detail"]


def test_a_bad_key_is_still_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _refuse(401, b'{"error":{"code":"invalid_api_key"}}'))
    result = routes._probe_groq("gsk_bad_123456789", BASE)
    assert result["ok"] is False
    assert "rejected this key" in result["detail"]
