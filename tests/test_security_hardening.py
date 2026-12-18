"""Regression tests for the security hardening pass."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings
from twistclip.media import captions
from twistclip.mcp import bridge


class FakeResponse:
    def __init__(self, body=b"{}"):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.mark.parametrize(
    "value",
    [
        "http://localhost.evil.example/v1",
        "http://127.0.0.1.evil.example/v1",
        "file:///etc/passwd",
        "https://user:pass@openrouter.ai/api/v1",
        "javascript:alert(1)",
    ],
)
def test_endpoint_validation_rejects_bypasses(value):
    with pytest.raises(settings.SettingsError):
        settings.validate_saved("or_base", value)


def test_endpoint_validation_accepts_loopback_http_and_remote_https():
    assert settings.validate_saved("or_base", "http://localhost:9000/v1/") == "http://localhost:9000/v1"
    assert settings.validate_saved("or_base", "http://127.0.0.1:9000/v1") == "http://127.0.0.1:9000/v1"
    assert (
        settings.validate_saved("or_base", "https://openrouter.ai/api/v1/")
        == "https://openrouter.ai/api/v1"
    )


def test_ass_color_rejects_row_injection():
    for bad in ("#FFFFFF,Extra", "&H00FFFFFF\nDialogue: bad", "#GGGGGG"):
        with pytest.raises(ValueError):
            captions.ass_color(bad)


def test_ass_font_is_sanitised_in_output():
    style = captions.CaptionStyle(font="Inter,Bold\nDialogue: 0,0:00:00.00,0:00:01.00,base,,0,0,0,,evil")
    plan = captions.CaptionPlan(
        play_w=1080,
        play_h=1920,
        styles={"base": style},
        cues=[captions.CaptionCue(start_ms=0, end_ms=1000, text=captions.escape_ass_text("hi\r\n{D\\pos(0,0)}"))],
    )
    doc = captions.build_ass(plan)
    lines = doc.splitlines()
    style_line = next(line for line in lines if line.startswith("Style: base"))
    assert style_line.count(",") == captions.STYLE_FORMAT.count(",")
    assert len([line for line in lines if line.startswith("Style: base")]) == 1
    dialogue = [line for line in lines if line.startswith("Dialogue:")]
    assert len(dialogue) == 1
    assert "{" not in dialogue[0]


def test_bridge_requires_http_url_and_sends_desktop_token(monkeypatch):
    monkeypatch.setenv("TWISTCLIP_URL", "file:///etc/passwd")
    with pytest.raises(RuntimeError):
        bridge.base_url()

    monkeypatch.setenv("TWISTCLIP_URL", "http://127.0.0.1:9999")
    monkeypatch.setenv("TWISTCLIP_TOKEN", "desktop-secret")
    seen = {}

    def fake_urlopen(req, timeout=60):
        seen["url"] = req.full_url
        seen["auth"] = req.get_header("Authorization")
        return FakeResponse(json.dumps({"ok": True}).encode())

    monkeypatch.setattr(bridge.urllib.request, "urlopen", fake_urlopen)
    assert bridge.api("GET", "/health") == {"ok": True}
    assert seen["url"] == "http://127.0.0.1:9999/api/v1/health"
    assert seen["auth"] == "Bearer desktop-secret"

    with bridge.engine_url("http://localhost:4321"):
        assert bridge.base_url() == "http://localhost:4321"
    assert bridge.base_url() == "http://127.0.0.1:9999"


def test_cross_site_fetch_metadata_is_refused_without_origin():
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/check",
            json={"step": "disk"},
            headers={"x-twistclip": "1", "sec-fetch-site": "cross-site"},
        )
    assert r.status_code == 403
    assert r.json()["code"] == "cross_origin"


def test_callback_rejects_foreign_host():
    with TestClient(app) as client:
        r = client.get("/callback", headers={"host": "evil.example"})
    assert r.status_code == 421


def test_mcp_rejects_lookalike_origin():
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"origin": "http://localhost.evil.example", "x-twistclip": "1"},
        )
    assert r.status_code in {400, 403}
