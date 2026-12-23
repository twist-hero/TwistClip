"""Away access: a password and an added phone, both, or nothing."""

import json
import re
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from apps.api import away, phone, pieces
from apps.api.main import app
from twistclip import settings
from twistclip.domain.errors import ValidationError

HOST = "my-pc.tail1234.ts.net"
API = "/api/v1"
PASSWORD = "blue kettle 47 river"


@pytest.fixture
def pc():
    with TestClient(app, headers={"x-twistclip": "1"}) as client:
        yield client
    away.door.stop()
    for name in ("away.json", "away-phones.json"):
        (settings.get().data_dir / name).unlink(missing_ok=True)


@pytest.fixture
def door(pc):
    door = away.AwayDoor()
    door.host = HOST
    door.set_password(PASSWORD)
    door.new_link()
    return door


def _phone(door, **headers) -> TestClient:
    return TestClient(away.AwayGate(app, door), base_url=f"https://{HOST}", client=("127.0.0.1", 50000),
                      headers={"x-twistclip": "1", "origin": f"https://{HOST}", "user-agent": "Mozilla/5.0 (iPhone)", **headers})


def _add(door, client, password=PASSWORD, link=None):
    return client.post("/phone/pair", json={"link": link or door._link, "password": password})


@pytest.fixture
def added(door):
    client = _phone(door)
    assert _add(door, client).status_code == 200
    return client


# ---- getting in ------------------------------------------------------------


def test_a_stranger_sees_nothing_and_cannot_try_passwords(door):
    client = _phone(door)
    page = client.get("/")
    assert "Add this phone" in page.text and door._link not in page.text
    for path in ("/static/app.js", f"{API}/me", f"{API}/projects", f"{API}/settings", f"{API}/away", "/phone/login"):
        assert client.get(path).status_code == 401, path
    assert client.post("/phone/login", json={"password": PASSWORD}).status_code == 401
    wrong = _add(door, client, link="A" * 43)
    right = _add(door, client, link="A" * 43, password="nope nope nope")
    assert wrong.status_code == right.status_code == 403
    assert wrong.json() == right.json()
    assert wrong.json()["code"] == "old_link"


def test_a_phone_needs_the_link_and_the_password_and_the_link_works_once(door):
    link = door._link
    client = _phone(door)
    assert _add(door, client, "wrong password").json()["code"] == "wrong_password"
    assert client.get(f"{API}/me").status_code == 401
    done = _add(door, client)
    assert done.status_code == 200
    cookie = done.headers["set-cookie"]
    for word in ("__Host-twistclip=", "Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
        assert word in cookie
    assert "Domain" not in cookie
    assert client.get(f"{API}/me").json()["phone"] is True
    assert "TWISTCLIP" in client.get("/").text
    assert _add(door, _phone(door), link=link).status_code == 403


def test_wrong_passwords_kill_the_link(door):
    link = door._link
    client = _phone(door)
    for _ in range(away.LINK_TRIES):
        assert _add(door, client, "wrong password", link).json()["code"] == "wrong_password"
    assert _add(door, client, link=link).json()["code"] == "old_link"


def test_an_old_link_does_not_work(door):
    link = door._link
    door._link_ends = time.time() - 1
    assert _add(door, _phone(door), link=link).json()["code"] == "old_link"


@pytest.mark.parametrize("body", [b"", b"{", b"[]", b'"x"', b'{"link": 5, "password": "x"}', b'{"link": "x"}',
                                  b'{"link": "\xc3\xa9", "password": "\xc3\xa9"}', b'{"link":"' + b"A" * 6000 + b'"}'])
def test_a_broken_request_is_refused(door, body):
    assert _phone(door).post("/phone/pair", content=body).status_code in {400, 403}


def test_the_password_is_asked_again_after_a_month(door, added):
    rows = door.devices._read()
    rows[0]["signed_in"] = time.time() - away.SIGNED_IN - 5
    door.devices._write(rows)
    assert added.get(f"{API}/projects").status_code == 401
    assert "Welcome back" in added.get("/").text
    assert added.post("/phone/login", json={"password": "wrong password"}).status_code == 403
    assert added.post("/phone/login", json={"password": PASSWORD}).status_code == 200
    assert added.get(f"{API}/projects").status_code == 200


def test_a_stolen_signed_out_phone_cannot_guess(door, added):
    door.devices.sign_out_all()
    for _ in range(away.PASSWORD_TRIES):
        assert added.post("/phone/login", json={"password": "wrong password"}).status_code == 403
    assert added.post("/phone/login", json={"password": PASSWORD}).status_code == 429
    rows = door.devices._read()
    rows[0]["blocked_until"] = time.time() - 1
    door.devices._write(rows)
    assert added.post("/phone/login", json={"password": PASSWORD}).status_code == 200


def test_a_new_password_signs_every_phone_out(door, added):
    door.set_password("another good one 12")
    assert added.get(f"{API}/me").status_code == 401
    assert added.post("/phone/login", json={"password": PASSWORD}).status_code == 403
    assert added.post("/phone/login", json={"password": "another good one 12"}).status_code == 200


def test_a_removed_phone_is_locked_out(door, added):
    door.devices.remove(door.devices.list()[0]["id"])
    assert added.get(f"{API}/me").status_code == 401
    assert "Add this phone" in added.get("/").text
    assert added.post("/phone/login", json={"password": PASSWORD}).status_code == 401


def test_home_and_away_phones_are_separate(door, added, pc):
    token = added.cookies[away.COOKIE]
    home = phone.Door()
    assert not home.devices.knows(token)
    other = _phone(door, cookie=f"{phone.COOKIE}={token}")
    assert other.get(f"{API}/me").status_code == 401


def test_nothing_secret_is_stored_in_the_clear(door, added):
    folder = settings.get().data_dir
    text = (folder / "away.json").read_text() + (folder / "away-phones.json").read_text()
    assert PASSWORD not in text and added.cookies[away.COOKIE] not in text


@pytest.mark.parametrize("bad", ["", "short", "aaaaaaaaaaaaaa", None, 5, "x" * 500])
def test_weak_passwords_are_refused(door, bad):
    with pytest.raises(ValidationError):
        door.set_password(bad)
    assert door.config.is_password(PASSWORD)


# ---- other websites, caches ------------------------------------------------


def test_only_the_exact_address_is_answered(added):
    for host in ("evil.example", "127.0.0.1:8100", "localhost", f"{HOST}:8443", f"x.{HOST}", ""):
        assert added.get(f"{API}/me", headers={"host": host}).status_code == 421, host


def test_writes_from_another_page_are_refused(added):
    for origin in (f"http://{HOST}", "https://evil.example", "https://other.tail1234.ts.net", "null", ""):
        assert added.post(f"{API}/look", json={}, headers={"origin": origin}).status_code == 403, origin


def test_nothing_may_be_kept_on_the_way(door, added):
    for client, path in ((added, "/"), (added, f"{API}/me"), (added, "/static/app.js"), (added, f"{API}/nope"), (_phone(door), "/")):
        res = client.get(path)
        kept = [v for k, v in res.headers.multi_items() if k == "cache-control"] if hasattr(res.headers, "multi_items") else [res.headers["cache-control"]]
        assert len(kept) == 1 and "private" in kept[0], path
        assert "noindex" in res.headers["x-robots-tag"]
        assert "max-age" in res.headers["strict-transport-security"]


def test_an_away_phone_cannot_reach_the_pc_only_parts(added):
    for path in ("/settings", "/phone", "/away", "/logs", "/social/accounts", "/doctor"):
        assert added.get(API + path).status_code == 403, path
    for method, path in (("put", "/away/password"), ("post", "/away/stop"), ("post", "/phone/start"), ("put", "/settings/keys")):
        assert getattr(added, method)(API + path, json={"password": "another good one 12"}).status_code == 403, path


def test_only_the_pc_manages_away_access(pc):
    assert pc.get(f"{API}/away").status_code == 200
    assert pc.get(f"{API}/away", headers={"x-forwarded-for": "8.8.8.8"}).status_code == 400
    assert pc.post(f"{API}/away/link").json()["code"] == "away_off"


# ---- a video in pieces -----------------------------------------------------


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setattr(pieces, "PIECE", 1000)
    yield
    for key in list(pieces._open):
        pieces.drop(key)


def _put(client, up, n, data, kind="application/octet-stream"):
    return client.put(f"{API}/uploads/parts/{up['id']}/{n}", content=data, headers={"content-type": kind})


def test_a_video_arrives_whole_even_when_an_answer_is_lost(added, small, monkeypatch):
    data = bytes(range(256)) * 10  # 2560 bytes: three pieces
    seen = {}

    def ingest(ws, path, **kwargs):
        seen.update(data=path.read_bytes(), suffix=path.suffix)
        raise ValidationError("stop here", code="seen")

    monkeypatch.setattr("apps.api.routes.ingest.ingest_local", ingest)
    up = added.post(f"{API}/uploads/parts", json={"name": "a b.MOV", "size": len(data)}).json()
    assert up["pieces"] == 3
    assert _put(added, up, 0, data[:1000]).status_code == 200
    assert _put(added, up, 0, data[:1000]).status_code == 200
    assert _put(added, up, 2, data[2000:]).json()["code"] == "wrong_piece"
    assert _put(added, up, 1, data[1000:1500]).json()["code"] == "piece_short"
    assert added.post(f"{API}/uploads/parts/{up['id']}/finish", json={}).json()["code"] == "upload_incomplete"
    assert _put(added, up, 1, data[1000:2000] + b"x").json()["code"] == "wrong_piece"
    assert _put(added, up, 1, data[1000:2000]).status_code == 200
    assert _put(added, up, 2, data[2000:]).status_code == 200
    assert added.post(f"{API}/uploads/parts/{up['id']}/finish", json={}).json()["code"] == "seen"
    assert seen == {"data": data, "suffix": ".mov"}
    assert not list(settings.get().work_dir.glob("pieces-*"))
    assert _put(added, up, 2, data[2000:]).status_code == 404


def test_pieces_are_checked(added, small):
    for size in (0, -1, None, "5", True, 10**15):
        assert added.post(f"{API}/uploads/parts", json={"name": "a.mp4", "size": size}).status_code == 400, size
    up = added.post(f"{API}/uploads/parts", json={"name": "..\\..\\x.mp4/../e", "size": 10}).json()
    assert re.fullmatch(r"[0-9a-f]{24}", up["id"])
    assert all(p.parent == settings.get().work_dir for p in settings.get().work_dir.glob("pieces-*"))
    assert _put(added, up, 0, b"0123456789", "text/plain").status_code == 415
    assert added.delete(f"{API}/uploads/parts/{up['id']}").status_code == 200
    assert not list(settings.get().work_dir.glob("pieces-*"))
    for _ in range(pieces.MAX_OPEN):
        assert added.post(f"{API}/uploads/parts", json={"name": "a.mp4", "size": 10}).status_code == 201
    assert added.post(f"{API}/uploads/parts", json={"name": "a.mp4", "size": 10}).json()["code"] == "too_many_uploads"


# ---- Tailscale -------------------------------------------------------------


FAKE = """
import sys, time
print("Available on the internet:", flush=True) if {ok} else print("To enable, visit:\\n\\n  https://login.tailscale.com/f/funnel?node=abc", flush=True)
time.sleep({secs})
print("connection lost", flush=True)
"""


@pytest.fixture
def tailscale(monkeypatch):
    """A stand-in for the real program: same words on the screen."""
    real = subprocess.Popen
    run = {"code": FAKE.format(ok=True, secs=60), "calls": [], "state": ("ready", HOST), "live": []}

    def popen(args, **kwargs):
        if args[0] != "tailscale.exe":  # the app starts other programs too
            return real(args, **kwargs)
        run["calls"].append(args[1:])
        run["live"].append(real([sys._base_executable, "-c", run["code"]], **kwargs))
        return run["live"][-1]

    monkeypatch.setattr(away.subprocess, "Popen", popen)
    monkeypatch.setattr(away, "find_tailscale", lambda: "tailscale.exe")
    monkeypatch.setattr(away, "tailscale_state", lambda: run["state"])
    monkeypatch.setattr(away, "RETRY_AFTER", 0.2)
    yield run
    for process in run["live"]:
        assert process.poll() is not None, "the helper was left running"


def _until(check, secs=10):
    ends = time.monotonic() + secs
    while time.monotonic() < ends:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_turning_on_and_off(pc, tailscale):
    away.door._seen = (0.0, ("missing", ""))
    assert pc.post(f"{API}/away/start").json()["code"] == "no_password"
    assert pc.put(f"{API}/away/password", json={"password": PASSWORD}).json()["has_password"] is True
    tailscale["state"] = ("missing", "")
    assert pc.post(f"{API}/away/start").json()["code"] == "no_tailscale"
    tailscale["state"] = ("signed_out", "")
    assert pc.post(f"{API}/away/start").json()["code"] == "tailscale_signed_out"
    tailscale["state"] = ("ready", HOST)
    pc.post(f"{API}/away/start")
    assert _until(lambda: away.door.funnel.state == "on")
    assert re.fullmatch(r"http://127\.0\.0\.1:81\d\d", tailscale["calls"][0][1]) and tailscale["calls"][0][0] == "funnel"
    shown = pc.post(f"{API}/away/link").json()
    assert shown["link"].startswith(f"https://{HOST}/#add=") and shown["url"] == f"https://{HOST}/"
    assert away.door.config.wanted
    off = pc.post(f"{API}/away/stop").json()
    assert off["state"] == "off" and off["link"] == "" and not away.door.config.wanted
    assert tailscale["live"][0].poll() is not None


def test_the_owner_is_sent_to_tailscale_to_allow_it(pc, tailscale):
    tailscale["code"] = FAKE.format(ok=False, secs=60)
    pc.put(f"{API}/away/password", json={"password": PASSWORD})
    pc.post(f"{API}/away/start")
    assert _until(lambda: pc.get(f"{API}/away").json()["state"] == "allow")
    assert pc.get(f"{API}/away").json()["allow_url"] == "https://login.tailscale.com/f/funnel?node=abc"
    away.door.stop()


def test_a_lost_connection_comes_back_by_itself(pc, tailscale):
    tailscale["code"] = FAKE.format(ok=True, secs=0)
    pc.put(f"{API}/away/password", json={"password": PASSWORD})
    pc.post(f"{API}/away/start")
    assert _until(lambda: len(tailscale["calls"]) >= 3)
    assert away.door.funnel.message == "connection lost" or away.door.funnel.state == "on"
    away.door.stop()


def test_it_comes_back_after_a_restart_only_when_left_on(pc, tailscale):
    pc.put(f"{API}/away/password", json={"password": PASSWORD})
    away.door.resume(app)
    assert not away.door.is_open()
    pc.post(f"{API}/away/start")
    away.door.stop(forget=False)
    assert not away.door.is_open()
    away.door.resume(app)
    assert away.door.is_open()
    away.door.stop()


def test_the_state_of_tailscale_is_read_with_care(monkeypatch):
    def says(out):
        monkeypatch.setattr(away.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, b""))
        return away.tailscale_state()

    monkeypatch.setattr(away, "find_tailscale", lambda: "x")
    good = {"BackendState": "Running", "Self": {"DNSName": "My-PC.tail1234.ts.net."}}
    assert says(json.dumps(good)) == ("ready", HOST)
    assert says(json.dumps({**good, "BackendState": "NeedsLogin"})) == ("signed_out", "")
    assert says(json.dumps({**good, "Self": {"DNSName": "evil.example/x"}})) == ("signed_out", "")
    assert says(json.dumps({"BackendState": "NoState", "Self": None})) == ("signed_out", "")
    assert says("no json")[0] == says("[]")[0] == "signed_out"
    monkeypatch.setattr(away, "find_tailscale", lambda: "")
    assert away.tailscale_state() == ("missing", "")
