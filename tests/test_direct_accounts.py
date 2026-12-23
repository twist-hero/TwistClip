"""YouTube and TikTok connected straight from TwistClip.

A small server on this computer plays Google and TikTok, so the real requests
are sent and checked, and nothing leaves the machine.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings
from twistclip.publish import accounts, direct

KEYS = (*(k for pair in direct.APP_KEYS.values() for k in pair), *direct.ACCOUNT_KEY.values())


class Platform:
    """What the pretend Google and TikTok were sent, and how they should answer."""

    def __init__(self):
        self.seen = []  # (method, path, headers, body)
        self.video = b""
        self.meta = {}
        self.inbox = {}
        self.post = {}
        self.creator = {
            "creator_nickname": "Me Clips", "creator_username": "meclips", "max_video_post_duration_sec": 60,
            "privacy_level_options": ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"],
            "comment_disabled": False, "duet_disabled": False, "stitch_disabled": True,
        }
        self.refresh = 0
        self.scope = None
        self.fail = {}  # path -> list of (status, doc), used up one by one
        self.tiktok_state = "SEND_TO_USER_INBOX"
        self.site = {"ready": True, "client_key": "twistclip-key", "approved": True}
        self.yt_site = {"ready": True, "client_key": "twistclip-google", "approved": False}

    def of(self, path):
        return [s for s in self.seen if s[1].split("?")[0] == path]


@pytest.fixture
def platform(monkeypatch):
    p = Platform()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def answer(self, status, doc, **headers):
            body = json.dumps(doc).encode()
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def handle_any(self):
            size = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(size)
            path = self.path.split("?")[0]
            p.seen.append((self.command, self.path, dict(self.headers), body))
            if p.fail.get(path):
                status, doc = p.fail[path].pop(0)
                return self.answer(status, doc)
            form = dict(urllib.parse.parse_qsl(body.decode("latin-1"))) if path.endswith("token") else {}
            if path == "/yt_token":
                scope = p.scope if p.scope is not None else direct.SCOPES["youtube"]
                doc = {"access_token": "yt-access", "expires_in": 3600, "scope": scope}
                if form["grant_type"] == "authorization_code":
                    doc["refresh_token"] = "yt-refresh"
                return self.answer(200, doc)
            if path == "/yt_channels":
                return self.answer(200, {"items": [{"snippet": {"title": "Käthe's Clips 🎬"}}]})
            if path == "/yt_upload":
                p.meta = json.loads(body)
                return self.answer(200, {}, Location=f"http://{self.headers['host']}/yt_bytes")
            if path == "/yt_bytes":
                span, total = self.headers["content-range"].removeprefix("bytes ").split("/")
                if span != "*":
                    assert int(span.split("-")[0]) == len(p.video)
                    p.video += body
                if len(p.video) == int(total):
                    return self.answer(200, {"id": "vid123"})
                got = {"Range": f"bytes=0-{len(p.video) - 1}"} if p.video else {}
                return self.answer(308, {}, **got)
            if path == "/tt_token":
                p.refresh += 1
                scope = p.scope if p.scope is not None else direct.SCOPES["tiktok"]
                return self.answer(
                    200, {"access_token": f"tt-access-{p.refresh}", "refresh_token": f"tt-refresh-{p.refresh}", "expires_in": 7200, "scope": scope}
                )
            if path == "/yt_site":
                return self.answer(200, p.yt_site)
            if path == "/yt_site_token":
                sent = json.loads(body)
                doc = {"access_token": "yt-access", "expires_in": 3600, "scope": p.scope if p.scope is not None else direct.SCOPES["youtube"]}
                return self.answer(200, doc | ({"refresh_token": "yt-refresh"} if sent["grant_type"] == "authorization_code" else {}))
            if path == "/tt_site":
                return self.answer(200, p.site)
            if path == "/tt_site_token":
                p.refresh += 1
                doc = {"access_token": f"tt-access-{p.refresh}", "refresh_token": f"tt-refresh-{p.refresh}", "expires_in": 7200, "scope": p.scope if p.scope is not None else direct.SCOPES["tiktok"]}
                return self.answer(200, doc)
            if path == "/tt_user":
                return self.answer(200, {"data": {"user": {"display_name": "meclips"}}, "error": {"code": "ok"}})
            if path == "/tt_creator":
                return self.answer(200, {"data": p.creator, "error": {"code": "ok"}})
            if path in ("/tt_inbox", "/tt_direct"):
                p.inbox = json.loads(body)["source_info"]
                p.post = json.loads(body).get("post_info")
                link = f"http://{self.headers['host']}/tt_bytes"
                return self.answer(200, {"data": {"publish_id": "pub1", "upload_url": link}, "error": {"code": "ok"}})
            if path == "/tt_bytes":
                p.video += body
                return self.answer(201 if len(p.video) == p.inbox["video_size"] else 206, {})
            if path == "/tt_status":
                return self.answer(200, {"data": {"status": p.tiktok_state, "fail_reason": "file_format_check_failed"}, "error": {"code": "ok"}})
            return self.answer(200, {})

        do_GET = do_POST = do_PUT = handle_any

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(direct, "URLS", {k: f"{base}/{k}" for k in direct.URLS})
    monkeypatch.setattr(direct.time, "sleep", lambda s: None)
    yield p
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        for key in KEYS:
            settings.clear_value(key)
        settings.refresh()
        direct._ACCESS.clear()
        direct._STATES.clear()
        direct._ENDED.clear()
        direct._SITE.clear()

    wipe()
    yield
    wipe()


@pytest.fixture
def client():
    with TestClient(app, headers={"x-twistclip": "1"}) as c:
        yield c


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"0123456789" * 100)
    return path


def _codes(platform_name):
    id_key, secret_key = direct.APP_KEYS[platform_name]
    assert settings.save_values({id_key: f"{platform_name}-id-123", secret_key: f"{platform_name}-secret-123"}) == {}


def _sign_in(platform_name):
    _codes(platform_name)
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(direct.authorize_url(platform_name, 8080)).query))
    return query, direct.finish_sign_in(platform_name, "the-code", query["state"])


# --- signing in ----------------------------------------------------------- #


def test_youtube_sign_in_keeps_the_account_encrypted(platform):
    query, name = _sign_in("youtube")
    assert name == "Käthe's Clips 🎬"
    assert query["redirect_uri"] == "http://127.0.0.1:8080/callback/youtube/"
    assert query["access_type"] == "offline"
    sent = dict(urllib.parse.parse_qsl(platform.of("/yt_token")[0][3].decode()))
    want = direct.base64.urlsafe_b64encode(hashlib.sha256(sent["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert query["code_challenge"] == want
    assert direct.list_accounts() == [{"id": "direct:youtube", "name": name, "type": "youtube", "direct": True}]
    settings.refresh()
    assert direct.connected("youtube")
    if settings.os.name == "nt":
        assert "yt-refresh" not in settings.saved_path().read_text(encoding="utf-8")


def test_tiktok_challenge_is_hex(platform):
    query, name = _sign_in("tiktok")
    assert name == "meclips"
    sent = dict(urllib.parse.parse_qsl(platform.of("/tt_token")[0][3].decode()))
    assert query["code_challenge"] == hashlib.sha256(sent["code_verifier"].encode()).hexdigest()
    assert query["scope"] == "user.info.basic,video.upload"
    assert sent["redirect_uri"] == query["redirect_uri"] == "http://127.0.0.1:8080/callback/tiktok/"


def test_a_sign_in_works_once_and_only_for_its_platform(platform):
    query, name = _sign_in("youtube")
    assert direct.finish_sign_in("youtube", "again", query["state"]) == name  # a refreshed page
    assert len(platform.of("/yt_token")) == 1  # the code itself is never used twice
    with pytest.raises(direct.DirectError):
        direct.finish_sign_in("tiktok", "again", query["state"])
    _codes("tiktok")
    other = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(direct.authorize_url("tiktok", 8080)).query))
    with pytest.raises(direct.DirectError):
        direct.finish_sign_in("youtube", "code", other["state"])


def test_an_unticked_upload_box_is_explained(platform):
    platform.scope = "https://www.googleapis.com/auth/youtube.readonly"
    with pytest.raises(direct.DirectError) as err:
        _sign_in("youtube")
    assert "did not allow uploads" in str(err.value) and "tick every box" in str(err.value)
    platform.scope = direct.YT_UPLOAD
    with pytest.raises(direct.DirectError) as err:
        _sign_in("youtube")
    assert "tick every box" in str(err.value)
    assert not direct.connected("youtube")


def test_a_refreshed_page_keeps_the_real_reason(platform, client):
    platform.scope = direct.YT_READ
    query, page = _one_press_youtube(client)
    again = client.get("/callback/youtube/", params={"code": "c", "state": query["state"]})
    for got in (page, again):
        assert got.status_code == 400 and "did not allow uploads" in got.text
        assert "href='http://localhost:" in got.text and "/#/social'" in got.text and "/static/signed-in.js" in got.text
    assert len(platform.of("/yt_site_token")) == 1
    lines = [row["text"] for row in client.get("/api/v1/logs").json()["items"]]
    assert any("YouTube sign-in failed: YouTube did not allow uploads" in line for line in lines)
    assert not any(query["state"] in line for line in lines)


def test_wrong_codes_and_api_off_are_explained(platform):
    platform.fail["/yt_token"] = [(401, {"error": "invalid_client", "error_description": "x"})]
    with pytest.raises(direct.DirectError) as err:
        _sign_in("youtube")
    assert "does not know these codes" in str(err.value)
    off = {"error": {"message": "off", "errors": [{"reason": "accessNotConfigured"}]}}
    platform.fail["/yt_channels"] = [(403, off)]
    with pytest.raises(direct.DirectError) as err:
        _sign_in("youtube")
    assert "YouTube Data API is still off" in str(err.value)


def test_tiktok_keeps_the_new_refresh_token(platform):
    _sign_in("tiktok")
    direct._ACCESS.clear()
    assert direct._access("tiktok") == "tt-access-2"
    settings.refresh()
    direct._ACCESS.clear()
    direct._access("tiktok")
    assert dict(urllib.parse.parse_qsl(platform.of("/tt_token")[-1][3].decode()))["refresh_token"] == "tt-refresh-2"


def test_an_ended_sign_in_says_connect_again(platform, video):
    _sign_in("youtube")
    direct._ACCESS.clear()
    platform.fail["/yt_token"] = [(400, {"error": "invalid_grant"})]
    with pytest.raises(direct.DirectError) as err:
        direct.post("youtube", video, title="A")
    assert "connect again" in str(err.value)


def test_disconnect_forgets_the_account(platform):
    _sign_in("youtube")
    direct.disconnect("youtube")
    assert not direct.connected("youtube")
    assert direct.configured("youtube")
    assert b"yt-refresh" in platform.of("/yt_revoke")[0][3]


# --- posting -------------------------------------------------------------- #


def test_youtube_upload_in_pieces(platform, video, monkeypatch):
    monkeypatch.setattr(direct, "CHUNK", 256)
    _sign_in("youtube")
    shares = []
    done = direct.post("youtube", video, title="My <clip>", content="Hello\n#a", chosen={"type": "unlisted", "tags": [{"value": "tech"}]}, on_progress=shares.append)
    assert done["url"] == "https://youtu.be/vid123"
    assert platform.video == video.read_bytes()
    assert platform.meta["snippet"]["title"] == "My clip"
    assert platform.meta["snippet"]["tags"] == ["tech"]
    assert platform.meta["status"] == {"privacyStatus": "unlisted", "selfDeclaredMadeForKids": False}
    assert shares == sorted(shares) and shares[-1] == 1.0


def test_youtube_carries_on_after_a_break(platform, video, monkeypatch):
    monkeypatch.setattr(direct, "CHUNK", 256)
    _sign_in("youtube")
    platform.fail["/yt_bytes"] = [(503, {}), (503, {})]
    direct.post("youtube", video, title="A")
    assert platform.video == video.read_bytes()


def test_youtube_gives_up_in_the_end(platform, video):
    _sign_in("youtube")
    platform.fail["/yt_bytes"] = [(503, {})] * 20
    with pytest.raises(direct.DirectError):
        direct.post("youtube", video, title="A")
    assert len(platform.of("/yt_bytes")) == direct.RETRIES + 1


def test_youtube_schedule_and_draft(platform, video):
    _sign_in("youtube")
    direct.post("youtube", video, title="A", when="schedule", date="2030-01-02T03:04:05.000Z")
    assert platform.meta["status"]["privacyStatus"] == "private"
    assert platform.meta["status"]["publishAt"] == "2030-01-02T03:04:05Z"
    platform.video = b""
    direct.post("youtube", video, title="A", when="draft")
    assert platform.meta["status"]["privacyStatus"] == "private"
    assert "publishAt" not in platform.meta["status"]


def test_long_text_fits_youtube(platform, video):
    _sign_in("youtube")
    direct.post("youtube", video, title="x" * 300, content="é" * 5000)
    assert len(platform.meta["snippet"]["title"]) == 100
    assert len(platform.meta["snippet"]["description"].encode()) <= 5000


def test_tiktok_goes_to_the_inbox(platform, video, monkeypatch):
    monkeypatch.setattr(direct, "CHUNK", 300)
    _sign_in("tiktok")
    done = direct.post("tiktok", video)
    assert platform.inbox == {"source": "FILE_UPLOAD", "video_size": 1000, "chunk_size": 300, "total_chunk_count": 3}
    spans = [{k.lower(): v for k, v in s[2].items()}["content-range"] for s in platform.of("/tt_bytes")]
    assert spans == ["bytes 0-299/1000", "bytes 300-599/1000", "bytes 600-999/1000"]
    assert platform.video == video.read_bytes()
    assert "TikTok inbox" in done["note"]


def test_a_short_tiktok_video_is_sent_whole(platform, video):
    _sign_in("tiktok")
    direct.post("tiktok", video)
    assert platform.inbox["chunk_size"] == 1000 and platform.inbox["total_chunk_count"] == 1


def test_tiktok_refusals_are_explained(platform, video):
    _sign_in("tiktok")
    platform.fail["/tt_inbox"] = [(403, {"error": {"code": "spam_risk_too_many_pending_share", "message": "x"}})]
    with pytest.raises(direct.DirectError) as err:
        direct.post("tiktok", video)
    assert "Five videos already wait" in str(err.value)
    platform.tiktok_state = "FAILED"
    with pytest.raises(direct.DirectError) as err:
        direct.post("tiktok", video)
    assert "file format check failed" in str(err.value)


def test_a_failed_question_does_not_ask_to_send_the_video_again(platform, video):
    _sign_in("tiktok")
    platform.fail["/tt_status"] = [(500, {})] * 20
    assert "still checking" in direct.post("tiktok", video)["note"]
    assert len(platform.of("/tt_inbox")) == 1


# --- straight to the TikTok profile ---------------------------------------- #


def _allow_profile(platform):
    _codes("tiktok")
    platform.scope = "user.info.basic,video.upload,video.publish"
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(direct.authorize_url("tiktok", 8080, profile=True)).query))
    direct.finish_sign_in("tiktok", "the-code", query["state"])
    return query


PROFILE = {"mode": "profile", "privacy": "SELF_ONLY"}


def test_the_profile_is_only_asked_for_when_wanted(platform):
    query, _ = _sign_in("tiktok")
    assert "video.publish" not in query["scope"]
    assert direct.status(8080)["tiktok"]["profile"] is False
    assert "profile" not in direct.list_accounts()[0]
    assert _allow_profile(platform)["scope"] == "user.info.basic,video.upload,video.publish"
    assert direct.status(8080)["tiktok"]["profile"] is True
    assert direct.list_accounts()[0]["profile"] is True
    direct._ACCESS.clear()
    direct._access("tiktok")  # a renewed sign-in still knows it
    assert direct.can_post_to_profile("tiktok")


def test_an_unticked_profile_box_keeps_the_old_sign_in(platform):
    _sign_in("tiktok")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(direct.authorize_url("tiktok", 8080, profile=True)).query))
    with pytest.raises(direct.DirectError) as err:
        direct.finish_sign_in("tiktok", "the-code", query["state"])
    assert "Turn on Direct Post" in str(err.value)
    assert direct.connected("tiktok") and not direct.can_post_to_profile("tiktok")


def test_only_tiktok_has_a_profile_step(platform):
    _codes("youtube")
    with pytest.raises(direct.DirectError):
        direct.authorize_url("youtube", 8080, profile=True)


def test_tiktok_goes_straight_to_the_profile(platform, video):
    _allow_profile(platform)
    platform.tiktok_state = "PUBLISH_COMPLETE"
    chosen = {"mode": "profile", "privacy": "PUBLIC_TO_EVERYONE", "comment": True, "stitch": True, "paid": True}
    done = direct.post("tiktok", video, content="  Hello #cars  ", chosen=chosen)
    assert not platform.of("/tt_inbox")
    assert platform.post == {
        "title": "Hello #cars", "privacy_level": "PUBLIC_TO_EVERYONE",
        "disable_comment": False, "disable_duet": True, "disable_stitch": True,  # the account itself has stitch off
        "brand_content_toggle": True, "brand_organic_toggle": False, "is_aigc": False,
    }
    assert platform.video == video.read_bytes()
    assert done["note"] == "Posted to your TikTok profile. Who can see it: Everyone."


def test_the_inbox_stays_the_way_unless_the_profile_is_chosen(platform, video):
    _allow_profile(platform)
    direct.post("tiktok", video)
    direct.post("tiktok", video, when="draft", chosen=PROFILE)
    assert len(platform.of("/tt_inbox")) == 2 and not platform.of("/tt_direct")


def test_nothing_is_posted_without_a_proper_choice(platform, video, monkeypatch):
    _sign_in("tiktok")
    with pytest.raises(direct.DirectError) as err:
        direct.post("tiktok", video, chosen=PROFILE)
    assert "not turned on" in str(err.value)
    _allow_profile(platform)
    for chosen, when, says in (
        ({"mode": "profile"}, {}, "Choose who can see"),
        ({**PROFILE, "privacy": "FOLLOWER_OF_CREATOR"}, {}, "Choose who can see"),
        ({**PROFILE, "paid": True}, {}, "paid partnership"),
        (PROFILE, {"when": "schedule", "date": "2099-01-02T03:04:05Z"}, "cannot wait"),
    ):
        with pytest.raises(direct.DirectError) as err:
            direct.post("tiktok", video, chosen=chosen, **when)
        assert says in str(err.value)
    monkeypatch.setattr(direct, "_seconds", lambda v: 75.0)
    with pytest.raises(direct.DirectError) as err:
        direct.post("tiktok", video, chosen=PROFILE)
    assert "75 seconds" in str(err.value) and "60 seconds" in str(err.value)
    assert not platform.of("/tt_direct")


def test_a_time_that_has_passed_posts_now(platform, video):
    _allow_profile(platform)
    platform.tiktok_state = "PUBLISH_COMPLETE"
    done = direct.post("tiktok", video, when="schedule", date="2020-01-02T03:04:05Z", chosen=PROFILE)
    assert "Only you can see it" in done["note"]


def test_an_app_tiktok_has_not_approved_is_explained(platform, video):
    _allow_profile(platform)
    code = "unaudited_client_can_only_post_to_private_accounts"
    platform.fail["/tt_direct"] = [(403, {"error": {"code": code, "message": "x"}})]
    with pytest.raises(direct.DirectError) as err:
        direct.post("tiktok", video, chosen=PROFILE)
    assert "not approved your app yet" in str(err.value)


def test_a_long_caption_fits_tiktok():
    assert direct._caption("\U0001f600" * 2000) == "\U0001f600" * 1100
    assert direct._caption("a" + "\U0001f600" * 2000) == "a" + "\U0001f600" * 1099


def test_profile_choices_through_the_app(platform, client):
    assert client.get("/api/v1/direct/tiktok/creator").status_code == 400
    _codes("tiktok")
    platform.scope = "user.info.basic,video.upload,video.publish"
    url = client.post("/api/v1/direct/tiktok/connect?profile=true").json()["url"]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    assert "video.publish" in query["scope"]
    assert client.get("/callback/tiktok/", params={"code": "c", "state": query["state"]}).status_code == 200
    got = client.get("/api/v1/direct/tiktok/creator").json()
    assert got["name"] == "Me Clips" and got["stitch"] is False and got["max_seconds"] == 60
    assert [x["name"] for x in got["privacy"]] == ["Everyone", "Friends", "Only me"]
    assert client.get("/api/v1/social/accounts").json()["items"][0]["profile"] is True


# --- TikTok with TwistClip's own app --------------------------------------- #


def _one_press():
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(direct.authorize_url("tiktok", 8080, own=False)).query))
    return query, direct.finish_sign_in("tiktok", "the-code", query["state"])


def test_one_press_needs_no_codes(platform, video):
    query, name = _one_press()
    assert name == "meclips" and query["client_key"] == "twistclip-key"
    sent = json.loads(platform.of("/tt_site_token")[0][3])
    assert sent == {"grant_type": "authorization_code", "code": "the-code", "redirect_uri": query["redirect_uri"], "code_verifier": sent["code_verifier"]}
    assert query["code_challenge"] == hashlib.sha256(sent["code_verifier"].encode()).hexdigest()
    assert not platform.of("/tt_token") and not direct.configured("tiktok")
    now = direct.status(8080)["tiktok"]
    assert now["connected"] and now["one_press"]
    direct.post("tiktok", video)
    assert platform.video == video.read_bytes()


def test_one_press_renews_and_ends_through_the_site(platform):
    _one_press()
    direct._ACCESS.clear()
    assert direct._access("tiktok") == "tt-access-2"
    direct._ACCESS.clear()
    direct._access("tiktok")
    assert json.loads(platform.of("/tt_site_token")[-1][3]) == {"grant_type": "refresh_token", "refresh_token": "tt-refresh-2"}
    direct.disconnect("tiktok")
    assert json.loads(platform.of("/tt_site_revoke")[0][3]) == {"token": "tt-access-3"}
    assert not platform.of("/tt_revoke") and not direct.connected("tiktok")


def test_one_press_can_post_to_the_profile_too(platform, video, client):
    query, _ = _one_press()
    assert "video.publish" not in query["scope"] and not direct.can_post_to_profile("tiktok")
    url = client.post("/api/v1/direct/tiktok/connect?one_press=true&profile=true").json()["url"]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    assert query["client_key"] == "twistclip-key" and "video.publish" in query["scope"]
    # A box left unticked keeps the sign-in they had, and does not talk about an app they never made.
    with pytest.raises(direct.DirectError) as err:
        direct.finish_sign_in("tiktok", "the-code", query["state"])
    assert "your profile. Try again" in str(err.value) and "your TikTok app" not in str(err.value)
    assert direct.connected("tiktok") and not direct.can_post_to_profile("tiktok")
    platform.scope = "user.info.basic,video.upload,video.publish"
    url = client.post("/api/v1/direct/tiktok/connect?one_press=true&profile=true").json()["url"]
    direct.finish_sign_in("tiktok", "the-code", dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))["state"])
    now = direct.status(8080)["tiktok"]
    assert now["profile"] and now["one_press"] and not now["configured"]
    direct._ACCESS.clear()  # a renewed sign-in still knows both
    platform.tiktok_state = "PUBLISH_COMPLETE"
    assert "Only you can see it" in direct.post("tiktok", video, chosen=PROFILE)["note"]
    assert direct.status(8080)["tiktok"]["profile"] and platform.video == video.read_bytes()
    assert not platform.of("/tt_token") and not platform.of("/tt_inbox")
    code = "unaudited_client_can_only_post_to_private_accounts"
    platform.fail["/tt_direct"] = [(403, {"error": {"code": code, "message": "x"}})]
    with pytest.raises(direct.DirectError) as err:
        direct.post("tiktok", video, chosen=PROFILE)
    assert "not approved TwistClip" in str(err.value)


def test_a_site_that_is_down_does_not_end_the_sign_in(platform, video):
    _one_press()
    for status, doc in ((503, {"error": "not_ready"}), (429, {}), (403, {}), (404, {})):
        direct._ACCESS.clear()
        platform.fail["/tt_site_token"] = [(status, doc)]
        with pytest.raises(direct.DirectError) as err:
            direct.post("tiktok", video)
        assert "having trouble" in str(err.value)
    direct._ACCESS.clear()
    platform.fail["/tt_site_token"] = [(400, {"error": "invalid_grant"})]
    with pytest.raises(direct.DirectError) as err:
        direct.post("tiktok", video)
    assert "connect again" in str(err.value)


def test_no_button_while_the_site_does_not_offer_it(platform, client):
    platform.site = {"ready": False}
    assert client.get("/api/v1/direct/one-press").json() == {"youtube": {"approved": False}}
    r = client.post("/api/v1/direct/tiktok/connect?one_press=true")
    assert r.status_code == 400 and "use your own TikTok app" in r.text
    direct._SITE.clear()
    platform.fail["/tt_site"] = [(500, {})]
    assert direct.one_press("tiktok") == {}


def test_one_press_through_the_app(platform, client):
    assert client.get("/api/v1/direct/one-press").json() == {"youtube": {"approved": False}, "tiktok": {"approved": True}}
    url = client.post("/api/v1/direct/tiktok/connect?one_press=true").json()["url"]
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))["state"]
    assert "TikTok is connected" in client.get("/callback/tiktok/", params={"code": "c", "state": state}).text


def test_own_app_still_uses_its_own_codes(platform):
    _one_press()
    _sign_in("tiktok")
    assert not direct.status(8080)["tiktok"]["one_press"]
    direct._ACCESS.clear()
    direct._access("tiktok")
    assert b"tiktok-secret-123" in platform.of("/tt_token")[-1][3]
    assert len(platform.of("/tt_site_token")) == 1


def _one_press_youtube(client):
    url = client.post("/api/v1/direct/youtube/connect?one_press=true").json()["url"]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    return query, client.get("/callback/youtube/", params={"code": "c", "state": query["state"]})


def test_one_press_youtube_needs_no_codes(platform, video, client):
    query, page = _one_press_youtube(client)
    assert "YouTube is connected" in page.text and query["client_id"] == "twistclip-google"
    sent = json.loads(platform.of("/yt_site_token")[0][3])
    assert sent == {"grant_type": "authorization_code", "code": "c", "redirect_uri": query["redirect_uri"], "code_verifier": sent["code_verifier"]}
    now = direct.status(8080)["youtube"]
    assert now["connected"] and now["one_press"] and not now["configured"] and not now["profile"]
    direct._ACCESS.clear()
    assert direct.post("youtube", video, title="A")["id"] == "vid123" and platform.video == video.read_bytes()
    assert json.loads(platform.of("/yt_site_token")[-1][3]) == {"grant_type": "refresh_token", "refresh_token": "yt-refresh"}
    assert not platform.of("/yt_token")
    direct.disconnect("youtube")  # Google ends a sign-in without the secret
    assert platform.of("/yt_revoke")[0][3] == b"token=yt-refresh" and not direct.connected("youtube")


def test_one_press_youtube_problems_do_not_blame_the_person(platform, video, client):
    _one_press_youtube(client)
    for reason, says in (("quotaExceeded", "all its users"), ("uploadLimitExceeded", "upload limit for today"), ("accessNotConfigured", "not ready yet")):
        platform.fail["/yt_upload"] = [(403, {"error": {"message": "x", "errors": [{"reason": reason}]}})]
        with pytest.raises(direct.DirectError) as err:
            direct.post("youtube", video, title="A")
        assert says in str(err.value) and "Google project" not in str(err.value)
    direct._ACCESS.clear()
    platform.fail["/yt_site_token"] = [(503, {"error": "not_ready"})]
    with pytest.raises(direct.DirectError) as err:
        direct.post("youtube", video, title="A")
    assert "TwistClip's YouTube sign-in is having trouble" in str(err.value) and direct.connected("youtube")


# --- all accounts together ------------------------------------------------ #


def test_one_failing_account_does_not_hide_the_other(platform, video):
    _sign_in("youtube")
    _sign_in("tiktok")
    platform.fail["/tt_inbox"] = [(429, {"error": {"code": "rate_limit_exceeded"}})]
    with pytest.raises(accounts.PublishError) as err:
        accounts.publish(video, account_ids=["direct:tiktok", "direct:youtube"], title="A")
    assert "TikTok wants a short break" in str(err.value)
    assert "did go to YouTube" in str(err.value)


def test_an_account_that_is_gone_is_named_and_the_rest_still_goes_out(platform, video):
    _sign_in("youtube")
    with pytest.raises(accounts.PublishError) as err:
        accounts.publish(video, account_ids=["direct:youtube", "ig1"], title="A")
    assert "not connected to TwistClip any more" in str(err.value)
    assert "did go to YouTube" in str(err.value)
    assert platform.video


def test_the_app_lists_only_accounts_that_are_signed_in(platform, client):
    assert client.get("/api/v1/social/accounts").json() == {"items": []}
    _sign_in("youtube")
    assert [i["id"] for i in client.get("/api/v1/social/accounts").json()["items"]] == ["direct:youtube"]
    assert client.get("/api/v1/faceless/catalog").json()["social"] == {"available": True}


def test_posting_a_clip_from_the_app(platform, client):
    from twistclip.domain.models import Clip, Project, ProjectOptions, Render, Source
    from twistclip.store import repo

    ws = "ws_test"
    source = repo.insert_source(
        Source(workspace_id=ws, storage_path="/tmp/x.mp4", sha256="b" * 64, size_bytes=1, duration_ms=1000, width=10, height=10, fps=30.0, has_audio=True)
    )
    project = repo.insert_project(Project(workspace_id=ws, title="P", source_id=source.id, options=ProjectOptions()))
    clip = repo.replace_clips(project.id, [Clip(project_id=project.id, idx=0, start_ms=0, end_ms=1000)])[0]
    path = settings.get().renders_dir / "social.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake video")
    repo.insert_render(Render(clip_id=clip.id, plan_hash="h", path=str(path), bytes=10))
    ask = {"clip_id": clip.id, "integration_ids": ["direct:youtube"], "content": "hi", "type": "now",
           "integration_settings": {"direct:youtube": {"__type": "youtube", "title": "My title"}}}

    refused = client.post("/api/v1/social/publish", json=ask)
    assert refused.status_code == 400 and "No account is connected" in refused.text

    _sign_in("youtube")
    job = client.post("/api/v1/social/publish", json=ask).json()
    for _ in range(100):
        now = client.get(f"/api/v1/jobs/{job['id']}").json()
        if now["status"] in {"done", "failed", "cancelled"}:
            break
        time.sleep(0.1)
    assert now["status"] == "done", now
    assert platform.video == b"fake video"
    assert platform.meta["snippet"]["title"] == "My title"


def test_keys_from_postiz_are_dropped_with_the_next_save():
    settings.save_values({"youtube_client_id": "id-12345678"})
    saved = settings.saved_path()
    doc = json.loads(saved.read_text(encoding="utf-8"))
    saved.write_text(json.dumps({**doc, "postiz_key": "old"}), encoding="utf-8")
    settings.refresh()
    assert "postiz_key" not in settings.public_values()
    settings.save_values({"tiktok_client_key": "key-12345678"})
    after = json.loads(saved.read_text(encoding="utf-8"))
    assert "postiz_key" not in after and "youtube_client_id" in after


# --- routes --------------------------------------------------------------- #


def test_connect_through_the_app(platform, client):
    assert client.post("/api/v1/direct/youtube/connect").status_code == 400
    r = client.post("/api/v1/settings/keys", json={"youtube_client_id": "id-12345678", "youtube_client_secret": "sec-12345678"})
    assert r.status_code == 200
    url = client.post("/api/v1/direct/youtube/connect").json()["url"]
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))["state"]
    page = client.get("/callback/youtube/", params={"code": "c", "state": state, "scope": "x"})
    assert page.status_code == 200 and "YouTube is connected" in page.text
    status = client.get("/api/v1/direct/status").json()
    assert status["youtube"]["connected"] is True
    assert status["tiktok"]["connected"] is False
    everything = client.get("/api/v1/settings").text + json.dumps(status)
    assert "yt-refresh" not in everything and "sec-12345678" not in everything
    assert client.post("/api/v1/direct/youtube/disconnect").status_code == 200
    assert client.get("/api/v1/direct/status").json()["youtube"]["connected"] is False


def test_callback_refuses_strangers(platform, client):
    assert client.get("/callback/youtube/", params={"code": "c", "state": "made-up"}).status_code == 400
    assert client.get("/callback/youtube/", params={"error": "access_denied"}).status_code == 400
    assert client.get("/callback/other/").status_code == 404
    assert client.get("/callback/youtube/", headers={"host": "evil.example"}).status_code == 421
    page = client.get("/callback/tiktok/", params={"error": "x", "error_description": "<script>alert(1)</script>"})
    assert "<script>alert" not in page.text


def test_a_sign_in_cannot_be_typed_into_settings(client):
    r = client.post("/api/v1/settings/keys", json={"youtube_account": '{"refresh":"stolen"}'})
    assert r.status_code == 400
    assert not direct._account("youtube")


def test_old_states_expire(platform, monkeypatch):
    _codes("youtube")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(direct.authorize_url("youtube", 8080)).query))
    later = time.time() + direct.STATE_LIFE_S + 5
    monkeypatch.setattr(direct.time, "time", lambda: later)
    with pytest.raises(direct.DirectError):
        direct.finish_sign_in("youtube", "c", query["state"])


def test_tiktok_gets_its_own_file_and_its_trouble_stays_its_own(platform, video, tmp_path):
    from twistclip.domain.errors import MediaError

    _sign_in("youtube")
    _sign_in("tiktok")
    both = ["direct:tiktok", "direct:youtube"]

    def broken(tell):
        raise MediaError("Export it again.")

    with pytest.raises(accounts.PublishError, match="Export it again") as err:
        accounts.publish(video, account_ids=both, content="x", tiktok_video=broken)
    assert "YouTube" in str(err.value)
    assert platform.video == video.read_bytes()

    platform.video = b""
    clean = tmp_path / "clean.mp4"
    clean.write_bytes(b"no logo here")
    steps = []

    def make(tell):
        tell(1.0)
        return clean

    accounts.publish(video, account_ids=["direct:tiktok"], content="x", tiktok_video=make, on_progress=steps.append)
    assert platform.video == b"no logo here"
    assert steps == sorted(steps) and steps[-1] <= 1.0
