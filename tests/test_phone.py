"""Phone access: closed by default, paired phones only, and only the listed actions."""

import json
import re
import time
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient

from apps.api import phone
from apps.api.main import app
from twistclip import settings
from twistclip.domain.models import Job, Project, ProjectOptions
from twistclip.store import repo

HOST = "192.168.1.5:8090"
API = "/api/v1"


@pytest.fixture
def pc():
    with TestClient(app, headers={"x-twistclip": "1"}) as client:
        yield client
    (settings.get().data_dir / "phones.json").unlink(missing_ok=True)


@pytest.fixture
def door(pc):
    door = phone.Door()
    door.address, door.port = HOST.split(":")[0], int(HOST.split(":")[1])
    door.new_code()
    return door


def _phone(door, **headers) -> TestClient:
    """A phone that is not paired yet. No lifespan: the door never starts the engine twice."""
    return TestClient(phone.PhoneGate(app, door), base_url=f"http://{HOST}", client=("192.168.1.77", 50000),
                      headers={"x-twistclip": "1", "origin": f"http://{HOST}", "user-agent": "Mozilla/5.0 (iPhone)", **headers})


@pytest.fixture
def paired(door):
    client = _phone(door)
    assert client.post("/phone/pair", json={"code": door._code}).status_code == 200
    return client


# ---- pairing ---------------------------------------------------------------


def test_a_phone_that_is_not_paired_sees_only_the_pairing_page(door):
    client = _phone(door)
    page = client.get("/")
    assert page.status_code == 200 and "Connect this phone" in page.text
    assert door._code not in page.text
    for path in ("/static/app.js", f"{API}/me", f"{API}/projects", f"{API}/settings", "/phone", "/callback/tiktok"):
        assert client.get(path).status_code == 401, path
    assert client.post(f"{API}/projects", json={"url": "https://example.com/a"}).status_code == 401


def test_the_code_pairs_once_and_its_key_is_not_kept_in_the_clear(door):
    code = door._code
    client = _phone(door)
    done = client.post("/phone/pair", json={"code": f"{code[:4].lower()}-{code[4:]}"})
    assert done.status_code == 200
    cookie = done.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert client.get(f"{API}/me").json()["phone"] is True
    assert "TWISTCLIP" in client.get("/").text

    assert _phone(door).post("/phone/pair", json={"code": code}).status_code == 403
    token = client.cookies[phone.COOKIE]
    assert token not in (settings.get().data_dir / "phones.json").read_text(encoding="utf-8")
    assert [p["name"] for p in door.devices.list()] == ["iPhone"]
    assert "key" not in door.devices.list()[0]


def test_guessing_kills_the_code(door):
    code = door._code
    client = _phone(door)
    for _ in range(phone.CODE_TRIES):
        assert client.post("/phone/pair", json={"code": "WRONG222"}).status_code == 403
    assert client.post("/phone/pair", json={"code": code}).status_code == 403


def test_an_old_code_does_not_work(door):
    door._code_ends = time.time() - 1
    assert _phone(door).post("/phone/pair", json={"code": door._code}).status_code == 403


@pytest.mark.parametrize("body", [b"", b"{", b"[]", b'"x"', b'{"code": 5}', b'{"code": "\xc3\xa9"}', b'{"code":"' + b"A" * 2000 + b'"}'])
def test_a_broken_pairing_request_is_refused(door, body):
    assert _phone(door).post("/phone/pair", content=body).status_code in {400, 403}


def test_a_removed_or_expired_phone_is_locked_out(door, paired):
    device = door.devices.list()[0]["id"]
    door.devices.remove(device)
    assert paired.get(f"{API}/me").status_code == 401
    assert "Connect this phone" in paired.get("/").text

    door.new_code()
    assert paired.post("/phone/pair", json={"code": door._code}).status_code == 200
    rows = door.devices._read()
    rows[0]["paired_at"] = time.time() - phone.DEVICE_LIFE - 5
    door.devices._write(rows)
    assert paired.get(f"{API}/me").status_code == 401


# ---- other websites --------------------------------------------------------


def test_only_the_exact_address_is_answered(paired):
    for host in ("evil.example", "evil.example:8090", "192.168.1.5", "192.168.1.5:80", "localhost:8090", ""):
        assert paired.get(f"{API}/me", headers={"host": host}).status_code == 421, host


def test_writes_from_another_page_are_refused(paired, door):
    for origin in ("http://evil.example", "http://192.168.1.5:9999", "null", ""):
        assert paired.post(f"{API}/look", json={}, headers={"origin": origin}).status_code == 403, origin
    bare = TestClient(phone.PhoneGate(app, door), base_url=f"http://{HOST}", cookies=dict(paired.cookies))
    assert bare.post(f"{API}/look", json={}).status_code == 403


# ---- what a paired phone may do --------------------------------------------


def test_a_paired_phone_can_work_on_its_videos(paired):
    project = repo.insert_project(Project(workspace_id="ws_test", title="Mine", options=ProjectOptions()))
    assert project.id in [p["id"] for p in paired.get(f"{API}/projects").json()["items"]]
    assert paired.patch(f"{API}/projects/{project.id}", json={"title": "Renamed"}).json()["title"] == "Renamed"
    for path in ("capabilities", "jobs", "exports", "assets", "brand", "faceless/catalog", "faceless/videos", "motion/engine"):
        assert paired.get(f"{API}/{path}").status_code == 200, path
    assert paired.get("/static/app.js").status_code == 200
    up = paired.post(f"{API}/assets", files={"file": ("song.mp3", b"sound", "audio/mpeg")})
    assert up.status_code == 201
    kept = paired.patch(f"{API}/projects/{project.id}", json={"options": {"audio": {"music_asset": up.json()["path"]}}})
    assert kept.status_code != 403
    assert paired.delete(f"{API}/projects/{project.id}").status_code == 200


OPEN_TO_PHONES = {
    "POST /uploads/parts", "PUT /uploads/parts/{upload_id}/{number}", "POST /uploads/parts/{upload_id}/finish",
    "DELETE /uploads/parts/{upload_id}",
    "GET /me", "GET /capabilities", "GET /projects", "POST /projects", "POST /projects/batch",
    "GET /projects/{project_id}", "PATCH /projects/{project_id}", "DELETE /projects/{project_id}",
    "POST /projects/{project_id}/auto-edit", "POST /projects/{project_id}/split", "GET /projects/{project_id}/auto-edit/file",
    "POST /projects/{project_id}/analyse", "POST /projects/{project_id}/render", "POST /projects/{project_id}/package",
    "PATCH /projects/{project_id}/clips/order", "GET /projects/{project_id}/frames/{index}",
    "GET /projects/{project_id}/exports", "GET /projects/{project_id}/exports/{name}", "POST /projects/{project_id}/export-clips",
    "GET /clips/{clip_id}", "PATCH /clips/{clip_id}", "POST /clips/{clip_id}/post", "PUT /clips/{clip_id}/post",
    "GET /clips/{clip_id}/explain", "GET /clips/{clip_id}/envelope", "GET /clips/{clip_id}/preview", "GET /clips/{clip_id}/words",
    "GET /clips/{clip_id}/captions", "POST /clips/{clip_id}/captions/draft", "PUT /clips/{clip_id}/captions",
    "POST /clips/{clip_id}/render", "POST /clips/{clip_id}/split", "GET /clips/{clip_id}/renders", "GET /clips/{clip_id}/poster",
    "GET /analytics/top-clips", "POST /look", "GET /sources/{source_id}/frames/{index}", "POST /uploads",
    "POST /assets", "GET /assets", "GET /assets/{name}", "DELETE /assets/{name}", "GET /files/{render_id}", "GET /exports",
    "GET /brand", "GET /brand/stamp", "GET /jobs", "GET /jobs/{job_id}", "POST /jobs/{job_id}/cancel", "POST /jobs/{job_id}/retry",
    "GET /jobs/{job_id}/events", "GET /speech/install", "GET /motion/engine",
    "POST /faceless/image", "POST /faceless/ideas", "GET /faceless/images", "GET /faceless/image/{filename}", "POST /faceless/music",
    "GET /faceless/music/{filename}", "GET /faceless/soundtrack/{mood}", "GET /faceless/catalog", "POST /faceless/videos",
    "GET /faceless/videos", "GET /faceless/videos/{video_id}", "POST /faceless/videos/{video_id}/scenes/{index}/image",
    "POST /faceless/videos/{video_id}/scenes/{index}/voice", "GET /faceless/videos/{video_id}/file",
    "DELETE /faceless/videos/{video_id}",
}


def test_every_other_route_is_closed_to_phones():
    """Adding a route must not open it to phones by accident."""
    from apps.api.routes import router

    opened = set()
    for route in router.routes:
        path = re.sub(r"\{(index|number)\}", "1", route.path)
        path = API + re.sub(r"\{\w+\}", "abc", path)
        for method in route.methods - {"HEAD", "OPTIONS"}:
            if any(phone._listed(rules, method, path) for rules in (phone.JSON_RULES, phone.FILE_RULES, phone.PIECE_RULES)):
                opened.add(f"{method} {route.path}")
    # "abc" also fits routes such as /faceless/image, so compare against the written list only.
    assert opened == OPEN_TO_PHONES


@pytest.mark.parametrize("method,path", [
    ("GET", "settings"), ("POST", "settings/keys"), ("GET", "logs"), ("GET", "mcp"), ("POST", "mcp"), ("GET", "system"),
    ("PUT", "brand"), ("POST", "brand/logo"), ("GET", "social/accounts"), ("POST", "social/publish"), ("GET", "docs/url"),
    ("POST", "direct/tiktok/connect"), ("POST", "clips/abc/publish"), ("POST", "storage/clean"), ("POST", "speech/install"),
    ("GET", "away"), ("POST", "away/start"), ("PUT", "away/password"), ("GET", "phone"), ("POST", "phone/start"), ("POST", "phone/code"), ("DELETE", "phone/devices/abc"),
])
def test_the_private_parts_stay_on_the_pc(paired, method, path):
    answer = paired.request(method, f"{API}/{path}", json={} if method != "GET" else None)
    assert (answer.status_code, answer.json()["code"]) == (403, "pc_only")


def test_docs_and_odd_addresses_are_closed(paired):
    for path in ("/api/docs", "/api/openapi.json", "/callback/tiktok?code=1&state=2", f"{API}/projects/a%2F..%2Fb"):
        assert paired.get(path).status_code in {403, 404}, path


@pytest.mark.parametrize("path,body", [
    ("projects", {"path": "C:/Users/me/private.mp4"}),
    ("projects/batch", {"paths": ["C:/Users/me/private.mp4"]}),
    ("projects/batch", {"items": [{"path": "C:/Users/me/private.mp4"}]}),
    ("projects/abc/analyse", {"path": "/etc/passwd"}),
    ("projects/abc/render", {"audio": {"music_asset": "C:/Users/me/song.mp3"}}),
    ("projects/abc/render", {"audio": {"music_asset": "\\\\evil.example\\share\\a.mp3"}}),
    ("projects/abc/render", {"audio": {"music_asset": "//evil.example/share/a.mp3"}}),
    ("projects/abc/render", {"intro": {"asset": "../twistclip.db"}}),
    ("faceless/videos", {"spec": {"topic": "x", "schedule_mode": "now"}}),
])
def test_a_phone_cannot_name_a_file_or_post_by_itself(paired, path, body):
    answer = paired.post(f"{API}/{path}", json=body)
    assert (answer.status_code, answer.json()["code"]) == (403, "pc_only")


def test_a_file_next_to_the_assets_folder_is_not_an_asset():
    cfg = settings.get()
    assert not phone._own_media(str(cfg.assets_dir / ".." / "twistclip.db"))
    assert not phone._own_media(str(cfg.assets_dir))
    assert not phone._own_media(5)


def test_a_phone_cannot_repeat_a_failed_post(paired):
    project = repo.insert_project(Project(workspace_id="ws_test", title="P", options=ProjectOptions()))
    job = repo.insert_job(Job(workspace_id="ws_test", project_id=project.id, kind="publish", status="failed"), {})
    answer = paired.post(f"{API}/jobs/{job.id}/retry")
    assert answer.status_code == 400 and answer.json()["code"] == "pc_only"


def test_big_or_broken_bodies_are_refused(paired):
    assert paired.post(f"{API}/look", content=b"{").status_code == 400
    assert paired.post(f"{API}/look", content=b"[" * 200_000).status_code == 400
    assert paired.post(f"{API}/look", content=b" " * (phone.MAX_BODY + 1)).status_code == 413
    assert paired.post(f"{API}/uploads", json={"path": "C:/a.mp4"}).status_code == 415


# ---- the switch on the computer --------------------------------------------


def _over_the_network(url, body=None, **headers):
    request = urllib.request.Request(url, data=body, headers={"x-twistclip": "1", "user-agent": "iPhone", **headers})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5) as answer:
        return answer.read().decode("utf-8"), answer.headers


def test_the_pc_turns_it_on_and_off(pc, monkeypatch):
    assert pc.get(f"{API}/me").json()["phone"] is False
    assert pc.get(f"{API}/phone").json()["on"] is False
    assert pc.post(f"{API}/phone/code").status_code == 400
    # Tests stay on this computer: 127.0.0.1 plays the part of the Wi-Fi address.
    monkeypatch.setattr(phone, "addresses", lambda: ["127.0.0.1"])
    try:
        status = pc.post(f"{API}/phone/start").json()
        assert status["on"] and re.fullmatch(r"http://127\.0\.0\.1:809\d/", status["url"]) and len(status["code"]) == 8
        base = status["url"].rstrip("/")
        page, _ = _over_the_network(base + "/")
        assert "Connect this phone" in page
        body = json.dumps({"code": status["code"]}).encode()
        _, headers = _over_the_network(base + "/phone/pair", body, origin=base)
        cookie = headers["set-cookie"].split(";")[0]
        me, _ = _over_the_network(f"{base}{API}/me", cookie=cookie)
        assert json.loads(me)["phone"] is True
        with pytest.raises(urllib.error.HTTPError, match="403"):
            _over_the_network(f"{base}{API}/phone", cookie=cookie)
        after = pc.get(f"{API}/phone").json()
        assert after["code"] == "" and len(after["phones"]) == 1
        assert pc.delete(f"{API}/phone/devices/{after['phones'][0]['id']}").json()["phones"] == []
        assert len(pc.post(f"{API}/phone/code").json()["code"]) == 8
        assert pc.post(f"{API}/phone/stop").json()["on"] is False
        with pytest.raises(OSError):
            _over_the_network(base + "/")
    finally:
        phone.door.stop()


def test_it_closes_with_the_app(monkeypatch):
    monkeypatch.setattr(phone, "addresses", lambda: ["127.0.0.1"])
    with TestClient(app, headers={"x-twistclip": "1"}) as client:
        assert client.post(f"{API}/phone/start").json()["on"]
    assert not phone.door.is_open()


def test_it_needs_a_home_network(pc, monkeypatch):
    monkeypatch.setattr(phone, "addresses", lambda: [])
    answer = pc.post(f"{API}/phone/start")
    assert answer.status_code == 400 and answer.json()["code"] == "no_wifi"
    monkeypatch.setattr(phone, "addresses", lambda: ["192.168.1.5"])
    assert pc.post(f"{API}/phone/start", json={"address": "0.0.0.0"}).json()["code"] == "bad_address"


def test_only_home_addresses_count():
    for good in ("192.168.1.2", "10.0.0.4", "172.20.10.2"):
        assert phone._is_home_address(good)
    for bad in ("127.0.0.1", "169.254.3.4", "8.8.8.8", "0.0.0.0", "172.32.0.1", "100.64.0.1", "::1", "home"):
        assert not phone._is_home_address(bad)
