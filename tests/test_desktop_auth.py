"""Desktop shell authentication.

The engine is loopback-only, but loopback is not an authorisation boundary: any
process on the machine can reach 127.0.0.1. Desktop mode therefore adds a
per-launch bearer token that only the shell's network session can attach. These
tests pin the three states that matter:

* no token in the environment  -> original browser behaviour, no header needed
* token present, none supplied -> 401
* token present, wrong token   -> 401, correct token -> the normal answer
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from apps.api.main import app

TOKEN = "3f0c4b1e" + "9a" * 28


def _client() -> TestClient:
    return TestClient(app)


def test_browser_mode_keeps_working_without_a_token(monkeypatch):
    monkeypatch.delenv("TWISTCLIP_TOKEN", raising=False)
    with _client() as client:
        response = client.get("/api/v1/me")
    assert response.status_code == 200


def test_token_mode_refuses_a_request_without_the_header(monkeypatch):
    monkeypatch.setenv("TWISTCLIP_TOKEN", TOKEN)
    with _client() as client:
        response = client.get("/api/v1/me")
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorised"


def test_token_mode_refuses_a_wrong_token(monkeypatch):
    monkeypatch.setenv("TWISTCLIP_TOKEN", TOKEN)
    with _client() as client:
        response = client.get("/api/v1/me", headers={"authorization": "Bearer nope"})
    assert response.status_code == 401


def test_token_mode_accepts_the_right_token(monkeypatch):
    monkeypatch.setenv("TWISTCLIP_TOKEN", TOKEN)
    with _client() as client:
        response = client.get("/api/v1/me", headers={"authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    body = response.json()
    assert body["workspace"]["id"]
    assert body["entitlements"]["plan"]


def test_preflight_is_not_refused_by_the_token_check(monkeypatch):
    """A CORS preflight carries no token by definition; it must reach CORS."""
    monkeypatch.setenv("TWISTCLIP_TOKEN", TOKEN)
    with _client() as client:
        response = client.options(
            "/api/v1/me",
            headers={
                "origin": "app://twistclip",
                "access-control-request-method": "GET",
                "access-control-request-headers": "authorization",
            },
        )
    assert response.status_code != 401


def test_desktop_origin_may_write_with_token_and_csrf_header(monkeypatch):
    """The shell's own origin is not the engine's host, so the origin check needs
    the desktop exemption; the CSRF header is still required."""
    monkeypatch.setenv("TWISTCLIP_TOKEN", TOKEN)
    headers = {
        "authorization": f"Bearer {TOKEN}",
        "origin": "app://twistclip",
        "x-twistclip": "1",
    }
    with _client() as client:
        accepted = client.post("/api/v1/check", json={"step": "unknown-step"}, headers=headers)
        refused = client.post("/api/v1/check", json={"step": "unknown-step"}, headers={k: v for k, v in headers.items() if k != "x-twistclip"})
    assert accepted.status_code in {200, 201, 400}, accepted.text
    assert refused.status_code == 403
    assert refused.json()["code"] == "missing_csrf_header"


def test_a_foreign_origin_still_cannot_write(monkeypatch):
    monkeypatch.setenv("TWISTCLIP_TOKEN", TOKEN)
    with _client() as client:
        response = client.post(
            "/api/v1/projects",
            json={"title": "Cross origin"},
            headers={
                "authorization": f"Bearer {TOKEN}",
                "origin": "https://evil.example",
                "x-twistclip": "1",
            },
        )
    assert response.status_code == 403
    assert response.json()["code"] == "cross_origin"
