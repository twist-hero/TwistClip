"""The free account: signing in on the website, coming back here, and signing out."""

from __future__ import annotations

import base64
import io
import json
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import account, settings

API = "/api/v1"
CSRF = {"x-twistclip": "1", "origin": "http://127.0.0.1:8080"}
AMA = {"name": "Ama Example", "email": "ama@example.com"}

JPEG = b"\xff\xd8\xff" + b"face" * 20
AT_GOOGLE = "https://lh3.googleusercontent.com/a/ACg8oc_x-y=s288-c"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    def wipe():
        account._started.clear()
        account._ready = (0.0, False)
        account.sign_out()
    monkeypatch.setattr(account.urllib.request, "urlopen", lambda *a, **k: pytest.fail("the website was asked"))
    wipe()
    yield
    wipe()


@pytest.fixture
def client():
    with TestClient(app, base_url="http://127.0.0.1:8080") as c:
        yield c


def _site(monkeypatch, answer):
    asked = []

    def urlopen(request, timeout=0):
        asked.append(request.full_url)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)
    monkeypatch.setattr(account.urllib.request, "urlopen", urlopen)
    return asked


def _start(client):
    url = client.post(f"{API}/account/start", headers=CSRF).json()["url"]
    return url, parse_qs(urlparse(url).query)["state"][0]


def _finish(client, **doc):
    return client.post("/callback/account/", json=doc, headers=CSRF)


def test_signing_in_and_out(client):
    url, state = _start(client)
    assert url.startswith("https://twistclip.site/account?app=8080&state=")
    reply = _finish(client, state=state, **AMA)
    assert reply.status_code == 200 and reply.json() == AMA
    assert client.get(f"{API}/account").json() == {"account": AMA, "picture": "", "ready": True}
    assert client.get(f"{API}/me").json()["account"] == "Ama Example"
    assert client.post(f"{API}/account/sign-out", headers=CSRF).json() == {"ok": True}
    assert account.saved() == {} and client.get(f"{API}/me").json()["account"] == ""


def _google(monkeypatch, answer):
    asked = []

    class Opener:
        def open(self, request, timeout=0):
            asked.append(request.full_url)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer)
    monkeypatch.setattr(account.urllib.request, "build_opener", lambda *a: Opener())
    return asked


def test_the_google_picture_is_fetched_once_and_leaves_with_the_account(client, monkeypatch):
    asked = _google(monkeypatch, JPEG)
    _, state = _start(client)
    assert _finish(client, state=state, picture=AT_GOOGLE, **AMA).json() == AMA
    shown = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
    for _ in range(2):
        assert client.get(f"{API}/account").json()["picture"] == shown
        assert client.get(f"{API}/me").json()["account_picture"] == shown
    assert asked == [AT_GOOGLE]
    client.post(f"{API}/account/sign-out", headers=CSRF)
    assert not account._picture_path().exists() and client.get(f"{API}/me").json()["account_picture"] == ""


def test_the_next_person_does_not_get_the_old_picture(client, monkeypatch):
    _google(monkeypatch, JPEG)
    for given, there in ((AT_GOOGLE, True), ("", False)):
        _, state = _start(client)
        _finish(client, state=state, picture=given, **AMA)
        assert bool(account.picture()) is there


@pytest.mark.parametrize("url", [
    "http://lh3.googleusercontent.com/a/x", "https://lh3.googleusercontent.com.evil.example/x", "https://evil.example/x",
    "https://lh3.googleusercontent.com@127.0.0.1/x", "http://127.0.0.1:8080/api/v1/settings", "file:///C:/x", AT_GOOGLE + "\n", None, 5])
def test_a_picture_from_anywhere_else_is_not_fetched(client, monkeypatch, url):
    asked = _google(monkeypatch, JPEG)
    _, state = _start(client)
    assert _finish(client, state=state, picture=url, **AMA).status_code == 200
    assert asked == [] and account.picture() == ""


@pytest.mark.parametrize("answer", [OSError("offline"), b"", b"<svg onload=alert(1)>", JPEG + b"x" * account.PICTURE_MAX])
def test_signing_in_works_when_the_picture_does_not(client, monkeypatch, answer):
    _google(monkeypatch, answer)
    _, state = _start(client)
    assert _finish(client, state=state, picture=AT_GOOGLE, **AMA).status_code == 200
    assert account.saved() == AMA and account.picture() == ""


def test_the_account_is_kept_encrypted_and_not_in_the_settings_answer(client):
    _, state = _start(client)
    _finish(client, state=state, **AMA)
    on_disk = settings.saved_path().read_text(encoding="utf-8")
    if settings.sys.platform == "win32":
        assert "ama@example.com" not in on_disk
    shown = client.get(f"{API}/settings").text
    assert "ama@example.com" not in shown and "Ama Example" not in shown


def test_only_the_sign_in_this_app_started_counts(client):
    for state in ("", "made-up-by-another-website", None, 7):
        assert _finish(client, state=state, **AMA).status_code == 400
    _, state = _start(client)
    assert _finish(client, state=state, **AMA).status_code == 200
    again = _finish(client, state=state, name="Someone Else", email="else@example.com")
    assert again.status_code == 400 and "sign in again" in again.json()["message"]
    assert account.saved() == AMA


def test_an_old_sign_in_is_refused(client, monkeypatch):
    _, state = _start(client)
    now = account.time.time()
    monkeypatch.setattr(account.time, "time", lambda: now + account.STATE_LIFE_S + 5)
    assert _finish(client, state=state, **AMA).status_code == 400
    assert account.saved() == {}


def test_another_website_cannot_sign_anybody_in(client):
    _, state = _start(client)
    body = {"state": state, **AMA}
    assert client.post("/callback/account/", json=body, headers={"origin": "https://evil.example", "x-twistclip": "1"}).status_code == 403
    assert client.post("/callback/account/", json=body, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.post("/callback/account/", json=body, headers={"origin": "http://127.0.0.1:8080"}).status_code == 403
    assert account.saved() == {}


@pytest.mark.parametrize("email", ["", "no-at-sign", "a b@example.com", "<b>@example.com", "a" * 80 + "@example.com", None, 5])
def test_a_wrong_email_is_refused(client, email):
    _, state = _start(client)
    assert _finish(client, state=state, name="Ama", email=email).status_code == 400
    assert account.saved() == {}


def test_names_are_tidied_and_may_be_missing(client):
    for given, kept in (("  Kofi\n\tMensah\x07 ", "Kofi Mensah"), ("Akosúa 🎬", "Akosúa 🎬"), ("x" * 200, "x" * 80), (None, "")):
        _, state = _start(client)
        assert _finish(client, state=state, name=given, email="k@example.com").json()["name"] == kept
    assert client.get(f"{API}/me").json()["account"] == "k@example.com"


def test_the_page_after_signing_in(client):
    page = client.get("/callback/account/")
    assert page.status_code == 200 and "/static/account-done.js" in page.text and "#/settings/account" in page.text
    assert client.get("/static/account-done.js").status_code == 200
    assert client.get("/static/signed-in.css").status_code == 200
    assert "data-state='work'" in page.text  # the logo twists until account-done.js has the answer


def test_the_page_after_a_failed_sign_in_says_so(client):
    page = client.get("/callback/youtube", params={"error": "<script>alert(1)</script>"})
    assert page.status_code == 400 and "data-state='bad'" in page.text and "account-done.js" not in page.text
    assert "<script>alert" not in page.text and "&lt;script&gt;" in page.text


def test_the_website_is_asked_only_on_the_account_page_and_not_every_time(client, monkeypatch):
    client.get(f"{API}/me")  # would fail the test if it asked
    asked = _site(monkeypatch, json.dumps({"ready": True}).encode())
    for _ in range(3):
        assert client.get(f"{API}/account").json() == {"account": {}, "picture": "", "ready": True}
    assert asked == ["https://twistclip.site/api/account"]


@pytest.mark.parametrize("answer", [OSError("offline"), b"<html>", b'{"ready": "yes"}', b"[]", b""])
def test_no_sign_in_when_the_website_cannot_offer_it(client, monkeypatch, answer):
    _site(monkeypatch, answer)
    assert client.get(f"{API}/account").json() == {"account": {}, "picture": "", "ready": False}


def test_a_phone_does_not_get_the_account(monkeypatch):
    settings.save_values({account.KEY: json.dumps(AMA)})
    account._keep_picture(JPEG)
    with TestClient(app, base_url="http://127.0.0.1:8080", client=("192.168.1.77", 5000)) as phone:
        assert phone.get(f"{API}/me").json()["account"] == ""
        assert phone.get(f"{API}/me").json()["account_picture"] == ""
        assert phone.get(f"{API}/account").status_code == 400
        assert phone.post(f"{API}/account/start", headers=CSRF).status_code == 400


def test_a_damaged_save_counts_as_signed_out():
    for text in ("{}", "[1]", "not json", '{"name": "x"}'):
        settings.save_values({account.KEY: text})
        assert account.saved() == {}
