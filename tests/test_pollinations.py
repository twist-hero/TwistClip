"""Pollinations settings and faceless image routes."""

from __future__ import annotations

import io
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings


@pytest.fixture(autouse=True)
def clean_pollinations():
    for field in ("pollinations_key", "pollinations_base", "pollinations_model"):
        try:
            settings.clear_value(field)
        except settings.SettingsError:
            pass
    settings.refresh()
    yield
    for field in ("pollinations_key", "pollinations_base", "pollinations_model"):
        try:
            settings.clear_value(field)
        except settings.SettingsError:
            pass
    settings.refresh()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _fake_image_response(body: bytes = b"\x89PNG\r\n\x1a\nfake", mime: str = "image/png"):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return body

        @property
        def headers(self):
            return {"Content-Type": mime}

    return Resp()


def test_missing_key_returns_error(client):
    r = client.post(
        "/api/v1/faceless/image",
        headers={"x-twistclip": "1"},
        json={"prompt": "faceless person"},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "no_pollinations_key"


def test_bad_key_returns_error(client, monkeypatch):
    settings.save_values({"pollinations_key": "sk_bad_12345678"})
    settings.refresh()

    def boom(req, timeout=180):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"bad"))

    monkeypatch.setattr("apps.api.routes.urllib.request.urlopen", boom)

    r = client.post(
        "/api/v1/faceless/image",
        headers={"x-twistclip": "1"},
        json={"prompt": "faceless person"},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "bad_key"


def test_save_key(client):
    r = client.post(
        "/api/v1/settings/keys",
        headers={"x-twistclip": "1"},
        json={"pollinations_key": "sk_test_pollinations_12345678"},
    )
    assert r.status_code == 200
    assert r.json()["keys"]["pollinations_key"]["set"] is True


def test_clear_key(client):
    settings.save_values({"pollinations_key": "sk_test_pollinations_12345678"})
    settings.refresh()

    r = client.post(
        "/api/v1/settings/keys/clear",
        headers={"x-twistclip": "1"},
        json={"name": "pollinations"},
    )
    assert r.status_code == 200
    assert r.json()["keys"]["pollinations_key"]["set"] is False


def _test_key(client, key: str = "sk_test_pollinations_12345678") -> dict:
    r = client.post("/api/v1/settings/keys/test", headers={"x-twistclip": "1"}, json={"name": "pollinations", "key": key})
    assert r.status_code == 200
    return r.json()


def _refuse(req, code: int):
    raise urllib.error.HTTPError(req.full_url, code, "no", {}, io.BytesIO(b"no"))


def test_test_key_ok(client, monkeypatch):
    seen = []

    def answer(req, timeout=60):
        seen.append((req.full_url, req.get_header("Authorization")))
        return _fake_image_response(b'{"valid": true, "type": "secret", "pollenBudget": null}', "application/json")

    monkeypatch.setattr("apps.api.routes.urllib.request.urlopen", answer)
    assert _test_key(client)["ok"] is True
    assert seen == [("https://gen.pollinations.ai/account/key", "Bearer sk_test_pollinations_12345678")]


def test_test_key_bad(client, monkeypatch):
    def boom(req, timeout=60):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"bad"))

    monkeypatch.setattr("apps.api.routes.urllib.request.urlopen", boom)
    r = client.post(
        "/api/v1/settings/keys/test",
        headers={"x-twistclip": "1"},
        json={"name": "pollinations", "key": "sk_bad_12345678"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is False


def test_a_picture_is_not_proof_of_a_key(client, monkeypatch):
    """Pollinations hands a picture it drew before to anyone, key or not."""

    def answer(req, timeout=60):
        return _fake_image_response() if "/image/" in req.full_url else _refuse(req, 401)

    monkeypatch.setattr("apps.api.routes.urllib.request.urlopen", answer)
    assert _test_key(client, "sk_made_up_12345678")["ok"] is False


@pytest.mark.parametrize("body", [b'{"valid": false}', b"{}", b"[]", b"not json"])
def test_only_a_clear_yes_counts(client, monkeypatch, body):
    monkeypatch.setattr("apps.api.routes.urllib.request.urlopen", lambda req, timeout=60: _fake_image_response(body, "application/json"))
    assert _test_key(client)["ok"] is False


def test_an_app_key_is_explained(client, monkeypatch):
    monkeypatch.setattr("apps.api.routes.urllib.request.urlopen", lambda req, timeout=60: _refuse(req, 401))
    result = _test_key(client, "pk_app_12345678")
    assert result["ok"] is False and "sk_" in result["detail"]


def test_a_spent_budget_is_mentioned(client, monkeypatch):
    monkeypatch.setattr("apps.api.routes.urllib.request.urlopen", lambda req, timeout=60: _fake_image_response(b'{"valid": true, "pollenBudget": 0}', "application/json"))
    result = _test_key(client)
    assert result["ok"] is True and "budget is used up" in result["detail"]


def test_an_own_copy_without_the_key_page_draws_a_new_picture(client, monkeypatch):
    drawn = []

    def answer(req, timeout=60):
        if "/account/key" in req.full_url:
            _refuse(req, 404)
        drawn.append(req.full_url)
        return _fake_image_response()

    monkeypatch.setattr("apps.api.routes.urllib.request.urlopen", answer)
    assert _test_key(client)["ok"] is True and _test_key(client)["ok"] is True
    assert len(set(drawn)) == 2


def test_generate_and_serve_image(client, monkeypatch, data_dir):
    settings.save_values({"pollinations_key": "sk_test_pollinations_12345678"})
    settings.refresh()

    monkeypatch.setattr(
        "apps.api.routes.urllib.request.urlopen",
        lambda req, timeout=180: _fake_image_response(b"PNGDATA", "image/png"),
    )

    r = client.post(
        "/api/v1/faceless/image",
        headers={"x-twistclip": "1"},
        json={"prompt": "faceless person", "width": 64, "height": 64},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    filename = body["filename"]
    assert body["url"] == f"/api/v1/faceless/image/{filename}"

    served = client.get(body["url"])
    assert served.status_code == 200
    assert served.content == b"PNGDATA"

    # file exists on disk
    assert (data_dir / "images" / filename).is_file()


def test_serve_missing_image(client):
    r = client.get("/api/v1/faceless/image/does-not-exist.png")
    assert r.status_code == 404


def test_serve_bad_filename(client):
    r = client.get("/api/v1/faceless/image/..%2fsecret.png")
    # Either rejected as bad filename or not found; must not serve a file.
    assert r.status_code in (400, 404, 422)


def test_serve_existing_file(client, data_dir):
    images = data_dir / "images"
    images.mkdir(parents=True, exist_ok=True)
    (images / "hello.png").write_bytes(b"HELLO")
    r = client.get("/api/v1/faceless/image/hello.png")
    assert r.status_code == 200
    assert r.content == b"HELLO"


def test_list_images_newest_first_and_skips_non_faceless(client, data_dir):
    import os

    images = data_dir / "images"
    images.mkdir(parents=True, exist_ok=True)
    for stale in images.glob("faceless-*"):
        stale.unlink()
    older = images / "faceless-old.png"
    newer = images / "faceless-new.jpg"
    other = images / "hello.png"
    older.write_bytes(b"OLD")
    newer.write_bytes(b"NEWER")
    other.write_bytes(b"OTHER")
    os.utime(older, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_700_000_100, 1_700_000_100))

    r = client.get("/api/v1/faceless/images")
    assert r.status_code == 200
    items = r.json()["items"]
    assert [it["filename"] for it in items] == ["faceless-new.jpg", "faceless-old.png"]
    assert items[0]["url"] == "/api/v1/faceless/image/faceless-new.jpg"
    assert items[0]["bytes"] == len(b"NEWER")
    assert items[0]["created_at"] == 1_700_000_100_000


def test_list_images_empty(client, data_dir):
    images = data_dir / "images"
    images.mkdir(parents=True, exist_ok=True)
    for stale in images.glob("faceless-*"):
        stale.unlink()
    r = client.get("/api/v1/faceless/images")
    assert r.status_code == 200
    assert r.json()["items"] == []


def test_nav_has_faceless_link():
    html = (Path(__file__).resolve().parents[1] / "apps" / "api" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'href="#/faceless"' in html
    assert 'data-nav="faceless"' in html
    assert 'aria-label="Faceless videos"' in html
