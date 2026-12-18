"""Postiz client and publish route, with the network mocked.

Postiz is optional and may be down, so the client must turn HTTP errors into
PostizError and the routes must report them instead of crashing.
"""

from __future__ import annotations

import io
import json
import time

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings
from twistclip.publish import postiz


class FakeResponse:
    def __init__(self, body, status=200):
        self._body = body if isinstance(body, (bytes, bytearray)) else body.encode("utf-8")
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def clean_postiz():
    for field in ("postiz_key", "postiz_base", "postiz_client_id", "postiz_client_secret"):
        try:
            settings.clear_value(field)
        except settings.SettingsError:
            pass
    settings.refresh()
    yield
    for field in ("postiz_key", "postiz_base", "postiz_client_id", "postiz_client_secret"):
        try:
            settings.clear_value(field)
        except settings.SettingsError:
            pass
    settings.refresh()


def _set_key():
    assert settings.save_values({"postiz_key": "pk_test_12345678"}) == {}
    settings.refresh()


# ---------------------------------------------------------------------------
# client
# ---------------------------------------------------------------------------


def test_available_reflects_key():
    assert postiz.available() is False
    _set_key()
    assert postiz.available() is True


def test_list_integrations_accepts_list(monkeypatch):
    _set_key()
    payload = [{"id": "yt1", "name": "My YT", "type": "youtube"}]
    monkeypatch.setattr(
        "twistclip.publish.postiz.urllib.request.urlopen",
        lambda req, timeout=120: FakeResponse(json.dumps(payload)),
    )
    assert postiz.list_integrations() == payload


def test_list_integrations_accepts_wrapped_dict(monkeypatch):
    _set_key()
    payload = {"integrations": [{"id": "tt1", "name": "TikTok", "type": "tiktok"}]}
    monkeypatch.setattr(
        "twistclip.publish.postiz.urllib.request.urlopen",
        lambda req, timeout=120: FakeResponse(json.dumps(payload)),
    )
    items = postiz.list_integrations()
    assert len(items) == 1 and items[0]["id"] == "tt1"


def test_list_integrations_requires_key():
    with pytest.raises(postiz.PostizError):
        postiz.list_integrations()


def test_upload_file_returns_media(monkeypatch, tmp_path):
    _set_key()
    media = {"id": "m-1", "path": "https://uploads.postiz.com/v.mp4"}
    monkeypatch.setattr(
        "twistclip.publish.postiz.urllib.request.urlopen",
        lambda req, timeout=120: FakeResponse(json.dumps(media)),
    )
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    result = postiz.upload_file(video)
    assert result["id"] == "m-1"
    assert result["path"].endswith(".mp4")


def test_upload_file_missing_raises():
    _set_key()
    with pytest.raises(postiz.PostizError):
        postiz.upload_file("/no/such/file.mp4")


def test_create_post_builds_payload(monkeypatch):
    _set_key()
    captured = {}

    def fake_urlopen(req, timeout=120):
        captured["data"] = req.data
        captured["method"] = req.method
        captured["url"] = req.full_url
        return FakeResponse(json.dumps({"id": "post-1"}))

    monkeypatch.setattr("twistclip.publish.postiz.urllib.request.urlopen", fake_urlopen)

    media = {"id": "m-1", "path": "https://uploads.postiz.com/v.mp4"}
    integration_settings = {
        "yt1": {"__type": "youtube", "title": "My title", "type": "public", "tags": [{"value": "tech", "label": "tech"}]},
        "tt1": {"__type": "tiktok", "privacy_level": "PUBLIC_TO_EVERYONE", "duet": True, "stitch": False},
    }
    result = postiz.create_post(
        integration_ids=["yt1", "tt1"],
        content="hello",
        media=media,
        schedule_type="schedule",
        date="2025-01-15T10:00:00+00:00",
        integration_settings=integration_settings,
    )
    assert result["id"] == "post-1"
    body = json.loads(captured["data"].decode("utf-8"))
    assert body["type"] == "schedule"
    assert body["posts"][0]["integration"]["id"] == "yt1"
    assert body["posts"][0]["settings"]["title"] == "My title"
    assert body["posts"][0]["settings"]["__type"] == "youtube"
    assert body["posts"][1]["integration"]["id"] == "tt1"
    assert body["posts"][1]["settings"]["privacy_level"] == "PUBLIC_TO_EVERYONE"
    assert body["posts"][1]["settings"]["stitch"] is False
    assert body["posts"][0]["value"][0]["image"][0]["id"] == "m-1"


def test_create_post_requires_integrations():
    _set_key()
    with pytest.raises(postiz.PostizError):
        postiz.create_post(integration_ids=[], content="x")


def test_create_post_schedule_requires_date():
    _set_key()
    with pytest.raises(postiz.PostizError):
        postiz.create_post(integration_ids=["a"], content="x", schedule_type="schedule")


def test_http_error_becomes_postiz_error(monkeypatch):
    _set_key()
    import urllib.error

    def boom(req, timeout=120):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"bad key"))

    monkeypatch.setattr("twistclip.publish.postiz.urllib.request.urlopen", boom)
    with pytest.raises(postiz.PostizError):
        postiz.list_integrations()


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_postiz_status_route(client):
    r = client.get("/api/v1/postiz/status")
    assert r.status_code == 200
    assert r.json()["available"] is False


def test_postiz_integrations_not_configured(client):
    r = client.get("/api/v1/postiz/integrations")
    assert r.status_code == 200
    assert r.json().get("items") == []
    assert r.json().get("error")


def test_postiz_publish_route_mocked(client, monkeypatch):
    _set_key()
    monkeypatch.setattr("twistclip.publish.postiz.available", lambda: True)
    monkeypatch.setattr("twistclip.publish.postiz.upload_file", lambda path: {"id": "m-9", "path": "https://x/v.mp4"})
    captured = {}

    def fake_create_post(**kwargs):
        captured.update(kwargs)
        return {"id": "post-9"}

    monkeypatch.setattr("twistclip.publish.postiz.create_post", fake_create_post)

    from twistclip.store import repo
    from twistclip.domain.models import Project, ProjectOptions, Clip, Source, Render
    from twistclip import settings as S
    ws = "ws_test"
    source = repo.insert_source(
        Source(workspace_id=ws, storage_path="/tmp/x.mp4", sha256="a" * 64, size_bytes=1, duration_ms=1000, width=10, height=10, fps=30.0, has_audio=True)
    )
    project = repo.insert_project(Project(workspace_id=ws, title="P", source_id=source.id, options=ProjectOptions()))
    clip = repo.replace_clips(project.id, [Clip(project_id=project.id, idx=0, start_ms=0, end_ms=1000)])[0]
    render_path = S.get().renders_dir / "r.mp4"
    render_path.parent.mkdir(parents=True, exist_ok=True)
    render_path.write_bytes(b"fake")
    repo.insert_render(Render(clip_id=clip.id, plan_hash="h", path=str(render_path), bytes=4))

    r = client.post(
        "/api/v1/postiz/publish",
        headers={"x-twistclip": "1"},
        json={
            "clip_id": clip.id,
            "integration_ids": ["yt1"],
            "content": "hi",
            "type": "draft",
            "integration_settings": {"yt1": {"__type": "youtube", "title": "T"}},
        },
    )
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    # wait for the background job to finish
    time.sleep(0.5)
    for _ in range(50):
        jr = client.get(f"/api/v1/jobs/{job_id}")
        status = jr.json().get("status")
        if status in {"done", "failed", "cancelled"}:
            break
        time.sleep(0.2)
    jr = client.get(f"/api/v1/jobs/{job_id}")
    assert jr.json()["status"] == "done", jr.text
    result = jr.json().get("result") or {}
    assert result.get("ok") is True
    assert captured.get("integration_settings") == {"yt1": {"__type": "youtube", "title": "T"}}
    assert captured.get("schedule_type") == "draft"
    assert captured.get("date") is None


# ---------------------------------------------------------------------------
# OAuth
# ---------------------------------------------------------------------------


def _set_oauth_creds():
    assert settings.save_values({"postiz_client_id": "pca_test", "postiz_client_secret": "pcs_test"}) == {}
    settings.refresh()


def test_oauth_configured_reflects_creds():
    assert postiz.oauth_configured() is False
    _set_oauth_creds()
    assert postiz.oauth_configured() is True


def test_new_state_and_verify_state():
    state = postiz.new_state()
    assert isinstance(state, str) and len(state) > 0
    assert postiz.verify_state(state) is True
    # single use
    assert postiz.verify_state(state) is False
    assert postiz.verify_state("nope") is False


def test_authorize_url_contains_params():
    _set_oauth_creds()
    url = postiz.authorize_url("abc123", "http://127.0.0.1:8080/callback")
    assert "client_id=pca_test" in url
    assert "response_type=code" in url
    assert "state=abc123" in url
    assert "redirect_uri=http" in url
    assert url.startswith("https://platform.postiz.com/oauth/authorize")


def test_exchange_code_success(monkeypatch):
    _set_oauth_creds()
    payload = {"access_token": "pos_token_xyz", "token_type": "bearer"}
    monkeypatch.setattr(
        "twistclip.publish.postiz.urllib.request.urlopen",
        lambda req, timeout=30: FakeResponse(json.dumps(payload)),
    )
    token = postiz.exchange_code("code123", "http://127.0.0.1:8080/callback")
    assert token == "pos_token_xyz"


def test_exchange_code_http_error(monkeypatch):
    _set_oauth_creds()
    import urllib.error

    def boom(req, timeout=30):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b"invalid code"))

    monkeypatch.setattr("twistclip.publish.postiz.urllib.request.urlopen", boom)
    with pytest.raises(postiz.PostizError):
        postiz.exchange_code("code123", "http://127.0.0.1:8080/callback")


def test_exchange_code_missing_token(monkeypatch):
    _set_oauth_creds()
    monkeypatch.setattr(
        "twistclip.publish.postiz.urllib.request.urlopen",
        lambda req, timeout=30: FakeResponse(json.dumps({})),
    )
    with pytest.raises(postiz.PostizError):
        postiz.exchange_code("code123", "http://127.0.0.1:8080/callback")


def test_oauth_url_route_not_configured(client):
    r = client.get("/api/v1/postiz/oauth/url")
    assert r.status_code in (400, 422)


def test_oauth_url_route_configured(client):
    _set_oauth_creds()
    r = client.get("/api/v1/postiz/oauth/url")
    assert r.status_code == 200
    body = r.json()
    assert "url" in body and "state" in body
    assert body["state"] in body["url"]


def test_callback_missing_code(client):
    r = client.get("/callback")
    assert r.status_code == 400
    assert "Missing code" in r.text or "missing" in r.text.lower()


def test_callback_invalid_state(client):
    r = client.get("/callback?code=abc&state=not-a-real-state")
    assert r.status_code == 400
    assert "Invalid state" in r.text


def test_callback_access_denied(client):
    r = client.get("/callback?error=access_denied&error_description=User+cancelled")
    assert r.status_code == 400
    assert "Connection denied" in r.text
    assert "User cancelled" in r.text


def test_callback_success(client, monkeypatch):
    _set_oauth_creds()
    state = postiz.new_state()
    monkeypatch.setattr(
        "twistclip.publish.postiz.exchange_code",
        lambda code, redirect_uri: "pos_saved_token",
    )
    r = client.get(f"/callback?code=abc123&state={state}")
    assert r.status_code == 200
    assert "Connected to Postiz" in r.text
    settings.refresh()
    assert settings.get().postiz_api_key == "pos_saved_token"


def test_callback_exchange_failure(client, monkeypatch):
    _set_oauth_creds()
    state = postiz.new_state()

    def boom(code, redirect_uri):
        raise postiz.PostizError("token exchange failed")

    monkeypatch.setattr("twistclip.publish.postiz.exchange_code", boom)
    r = client.get(f"/callback?code=abc123&state={state}")
    assert r.status_code == 400
    assert "Connection failed" in r.text
    assert "token exchange failed" in r.text
