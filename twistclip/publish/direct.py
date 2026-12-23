"""Post straight to the person's own YouTube and TikTok, with no service in between.

Each person makes their own small app at Google or TikTok and signs in once.
The sign-in is kept encrypted with the other keys (see ``twistclip.settings``).

Both can also be connected with TwistClip's own app, with nothing to paste.
They want that app's secret with every sign-in, and this program is public, so
twistclip.site adds the secret (``SITE``). Videos never go through it.

* YouTube uploads the video, public, unlisted or private, now or at a set time.
* TikTok takes the video in one of two ways. To the person's TikTok inbox, where
  they add the text and finish the post. Or straight to their profile, once they
  allowed that. Until TikTok has approved the app, it only accepts posts to a
  private account that nobody else can see.
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from twistclip import settings

NAMES = {"youtube": "YouTube", "tiktok": "TikTok"}
PREFIX = "direct:"

URLS = {
    "yt_auth": "https://accounts.google.com/o/oauth2/v2/auth",
    "yt_token": "https://oauth2.googleapis.com/token",
    "yt_revoke": "https://oauth2.googleapis.com/revoke",
    "yt_channels": "https://youtube.googleapis.com/youtube/v3/channels",
    "yt_upload": "https://youtube.googleapis.com/upload/youtube/v3/videos",
    "tt_auth": "https://www.tiktok.com/v2/auth/authorize/",
    "tt_token": "https://open.tiktokapis.com/v2/oauth/token/",
    "tt_revoke": "https://open.tiktokapis.com/v2/oauth/revoke/",
    "tt_user": "https://open.tiktokapis.com/v2/user/info/",
    "tt_inbox": "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/",
    "tt_creator": "https://open.tiktokapis.com/v2/post/publish/creator_info/query/",
    "tt_direct": "https://open.tiktokapis.com/v2/post/publish/video/init/",
    "tt_status": "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
    "tt_site": "https://twistclip.site/api/tiktok",
    "tt_site_token": "https://twistclip.site/api/tiktok/token",
    "tt_site_revoke": "https://twistclip.site/api/tiktok/revoke",
    "yt_site": "https://twistclip.site/api/youtube",
    "yt_site_token": "https://twistclip.site/api/youtube/token",
}
SITE = "site"  # how a sign-in made with TwistClip's own app is marked
SITE_ASK_S = 600
SHORT = {"youtube": "yt", "tiktok": "tt"}
YT_UPLOAD = "https://www.googleapis.com/auth/youtube.upload"
YT_READ = "https://www.googleapis.com/auth/youtube.readonly"
SCOPES = {
    "youtube": f"{YT_UPLOAD} {YT_READ}",
    "tiktok": "user.info.basic,video.upload",
}
TT_PROFILE = "video.publish"  # asked for only when the person wants posts straight on their profile
# Where each platform keeps the app's two codes and the sign-in.
APP_KEYS = {
    "youtube": ("youtube_client_id", "youtube_client_secret"),
    "tiktok": ("tiktok_client_key", "tiktok_client_secret"),
}
ACCOUNT_KEY = {"youtube": "youtube_account", "tiktok": "tiktok_account"}

CHUNK = 8 * 1024 * 1024  # YouTube wants a multiple of 256 KB, TikTok 5 to 64 MB
STATE_LIFE_S = 600
RETRIES = 5

_STATES: dict[str, dict[str, Any]] = {}
_ENDED: dict[str, dict[str, Any]] = {}  # sign-in -> {platform, name or problem, at}, so a refreshed page says the same
_ACCESS: dict[str, tuple[str, float]] = {}
_SITE: dict[str, dict[str, Any]] = {}  # platform -> {at, doc}
_LOCK = threading.RLock()


class DirectError(RuntimeError):
    """A platform refused, in a sentence for the person."""


class _HttpError(Exception):
    def __init__(self, status: int, doc: Any, headers: Any = None):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.doc = doc if isinstance(doc, dict) else {}
        self.headers = headers or {}


def _check(platform: str) -> str:
    if platform not in NAMES:
        raise DirectError("Choose YouTube or TikTok.")
    return platform


def _http(
    method: str, url: str, *, data: Any = None, headers: dict[str, str] | None = None, timeout: float = 60
) -> tuple[Any, Any]:
    """One request. Returns (answer, headers) or raises _HttpError / OSError."""
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw, got = resp.read(), resp.headers
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            doc = json.loads(raw.decode("utf-8", "replace") or "{}")
        except json.JSONDecodeError:
            doc = {}
        raise _HttpError(exc.code, doc, exc.headers) from exc
    try:
        return json.loads(raw.decode("utf-8", "replace") or "{}"), got
    except json.JSONDecodeError:
        return {}, got


def _site(url: str, fields: dict[str, str]) -> dict[str, Any]:
    """Ask twistclip.site to pass a sign-in on, with the secret added."""
    body = json.dumps(fields).encode("utf-8")
    doc, _ = _http("POST", url, data=body, headers={"content-type": "application/json", "user-agent": "TwistClip"}, timeout=30)
    return doc


def _token(platform: str, own: bool, fields: dict[str, str]) -> dict[str, Any]:
    """Get a token, with the person's own app or with TwistClip's."""
    if not own:
        return _site(URLS[f"{SHORT[platform]}_site_token"], fields)
    id_key, secret_key = APP_KEYS[platform]
    codes = {
        ("client_id" if platform == "youtube" else "client_key"): settings.configured(id_key),
        "client_secret": settings.configured(secret_key),
    }
    return _form(URLS[f"{SHORT[platform]}_token"], codes | fields)


def one_press(platform: str) -> dict[str, Any]:
    """TwistClip's own app at the platform, when the site has it: {client_key, approved}. Else {}."""
    with _LOCK:
        known = _SITE.get(platform)
        if known and time.time() - known["at"] < (SITE_ASK_S if known["doc"] else 30):
            return known["doc"]
    try:
        doc, _ = _http("GET", URLS[f"{SHORT[_check(platform)]}_site"], headers={"user-agent": "TwistClip"}, timeout=8)
    except (_HttpError, OSError):
        doc = {}
    key = doc.get("client_key") if isinstance(doc, dict) and doc.get("ready") is True else ""
    found = {"client_key": key, "approved": doc.get("approved") is True} if isinstance(key, str) and key else {}
    with _LOCK:
        _SITE[platform] = {"at": time.time(), "doc": found}
    return found


def _form(url: str, fields: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(fields).encode("ascii")
    doc, _ = _http("POST", url, data=body, headers={"content-type": "application/x-www-form-urlencoded"}, timeout=30)
    if doc.get("error") and not doc.get("access_token"):  # TikTok answers 200 with an error inside
        raise _HttpError(400, doc)
    return doc


# --------------------------------------------------------------------------- #
# Saved codes and sign-ins
# --------------------------------------------------------------------------- #


def configured(platform: str) -> bool:
    return all(settings.configured(k) for k in APP_KEYS[_check(platform)])


def _account(platform: str) -> dict[str, Any]:
    try:
        doc = json.loads(settings.saved(ACCOUNT_KEY[platform]) or "{}")
    except json.JSONDecodeError:
        doc = {}
    return doc if isinstance(doc, dict) and doc.get("refresh") else {}


def _save_account(platform: str, doc: dict[str, Any]) -> None:
    errors = settings.save_values({ACCOUNT_KEY[platform]: json.dumps(doc, separators=(",", ":"))})
    if errors:
        raise DirectError(next(iter(errors.values())))


def _own(account: dict[str, Any]) -> bool:
    """Was this sign-in made with the person's own app?"""
    return account.get("via") != SITE


def connected(platform: str) -> bool:
    account = _account(platform)
    return bool(account) and (not _own(account) or configured(platform))


def can_post_to_profile(platform: str) -> bool:
    """Did the person allow TikTok posts straight on their profile?"""
    return platform == "tiktok" and connected(platform) and _account(platform).get("profile") is True


def list_accounts() -> list[dict[str, Any]]:
    """The signed-in accounts a video can go to."""
    return [
        {"id": PREFIX + p, "name": _account(p).get("name") or NAMES[p], "type": p, "direct": True}
        | ({"profile": True} if can_post_to_profile(p) else {})
        for p in NAMES
        if connected(p)
    ]


def redirect_uri(platform: str, port: int | str) -> str:
    """Where the platform sends the person back. TikTok compares it letter by letter."""
    return f"http://127.0.0.1:{port}/callback/{_check(platform)}/"


def status(port: int | str) -> dict[str, dict[str, Any]]:
    return {
        p: {
            "configured": configured(p),
            "connected": connected(p),
            "name": _account(p).get("name") or "",
            "one_press": connected(p) and not _own(_account(p)),
            "profile": can_post_to_profile(p),
            "redirect_uri": redirect_uri(p, port),
        }
        for p in NAMES
    }


# --------------------------------------------------------------------------- #
# Signing in
# --------------------------------------------------------------------------- #


def authorize_url(platform: str, port: int | str, *, own: bool = True, profile: bool = False) -> str:
    """The sign-in page. ``own`` uses the person's own app, otherwise TwistClip's.

    ``profile`` also asks TikTok to let videos go straight to the person's profile.
    """
    _check(platform)
    if profile and platform != "tiktok":
        raise DirectError("Only TikTok asks for this.")
    if own and not configured(platform):
        raise DirectError(f"Save the two {NAMES[platform]} codes first.")
    client = settings.configured(APP_KEYS[platform][0]) if own else one_press(platform).get("client_key")
    if not client:
        name = NAMES[platform]
        raise DirectError(f"TwistClip's {name} sign-in cannot be reached right now. Try again later, or use your own {name} app.")
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    back = redirect_uri(platform, port)
    with _LOCK:
        for old in [k for k, v in _STATES.items() if time.time() - v["at"] > STATE_LIFE_S]:
            _STATES.pop(old, None)
        _STATES[state] = {"platform": platform, "verifier": verifier, "redirect": back, "own": own, "profile": profile, "at": time.time()}
    digest = hashlib.sha256(verifier.encode("ascii"))
    query = {
        "response_type": "code",
        "scope": SCOPES[platform] + (f",{TT_PROFILE}" if profile else ""),
        "redirect_uri": back,
        "state": state,
        "code_challenge_method": "S256",
    }
    if platform == "youtube":
        challenge = base64.urlsafe_b64encode(digest.digest()).rstrip(b"=").decode("ascii")
        query |= {"client_id": client, "code_challenge": challenge, "access_type": "offline", "prompt": "consent"}
        return f"{URLS['yt_auth']}?{urllib.parse.urlencode(query)}"
    query |= {"client_key": client, "code_challenge": digest.hexdigest()}  # TikTok wants hex, not base64
    return f"{URLS['tt_auth']}?{urllib.parse.urlencode(query)}"


def finish_sign_in(platform: str, code: str, state: str) -> str:
    """Trade the code from the sign-in page for a lasting sign-in. Returns the account's name.

    A code works once. Loading the page again repeats what happened the first time.
    """
    _check(platform)
    with _LOCK:
        for old in [k for k, v in _ENDED.items() if time.time() - v["at"] > STATE_LIFE_S]:
            _ENDED.pop(old, None)
        started, ended = _STATES.pop(state, None), _ENDED.get(state)
    if ended and ended["platform"] == platform:
        if ended.get("problem"):
            raise DirectError(ended["problem"])
        return ended["name"]
    if not started or started["platform"] != platform or time.time() - started["at"] > STATE_LIFE_S:
        raise DirectError("This sign-in took too long or was already used. Go back to TwistClip and connect again.")
    done: dict[str, str] = {}
    try:
        done = {"name": _trade(platform, code, started)}
    except DirectError as exc:
        done = {"problem": str(exc)}
        raise
    finally:
        with _LOCK:
            _ENDED[state] = {"platform": platform, "at": time.time()} | (done or {"problem": "The sign-in did not finish. Connect again."})
    return done["name"]


def _trade(platform: str, code: str, started: dict[str, Any]) -> str:
    own = started["own"]
    fields = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": started["redirect"],
        "code_verifier": started["verifier"],
    }
    try:
        doc = _token(platform, own, fields)
    except _HttpError as exc:
        if not own and exc.status >= 500:
            raise DirectError(_site_down(platform)) from exc
        raise DirectError(_sign_in_problem(platform, exc)) from exc
    except OSError as exc:
        raise DirectError(f"Could not reach {NAMES[platform]}. Check the internet connection.") from exc
    granted = str(doc.get("scope") or "")
    if (YT_UPLOAD if platform == "youtube" else "video.upload") not in granted:
        tick = "tick every box Google shows" if platform == "youtube" else "leave every box ticked"
        raise DirectError(f"{NAMES[platform]} did not allow uploads. Connect again and {tick}.")
    if platform == "youtube" and YT_READ not in granted:
        raise DirectError("YouTube did not allow TwistClip to see your channel's name. Connect again and tick every box Google shows.")
    profile = platform == "tiktok" and TT_PROFILE in granted
    if started["profile"] and not profile:
        first = "Turn on Direct Post in your TikTok app, then try" if own else "Try"
        raise DirectError(f"TikTok did not allow posting to your profile. {first} again and leave every box ticked.")
    if not doc.get("access_token") or not doc.get("refresh_token"):
        raise DirectError(f"{NAMES[platform]} did not finish the sign-in. Connect again.")
    name = _account_name(platform, doc["access_token"], own)
    with _LOCK:
        _save_account(platform, {"refresh": doc["refresh_token"], "name": name} | ({} if own else {"via": SITE}) | ({"profile": True} if profile else {}))
        _ACCESS[platform] = (doc["access_token"], time.time() + float(doc.get("expires_in") or 3600))
    return name


def _site_down(platform: str) -> str:
    return f"TwistClip's {NAMES[platform]} sign-in is having trouble. Try again in a few minutes."


def _sign_in_problem(platform: str, exc: _HttpError) -> str:
    code = str(exc.doc.get("error") or "")
    if code in {"invalid_client", "unauthorized_client"}:
        return f"{NAMES[platform]} does not know these codes. Copy the ID and the secret again, with nothing left out."
    if code == "redirect_uri_mismatch":
        return "The address TwistClip uses is not allowed in your app. In Google, the application type must be Desktop app."
    detail = str(exc.doc.get("error_description") or code or f"error {exc.status}")
    return f"{NAMES[platform]} refused the sign-in: {detail[:200]}"


def _account_name(platform: str, access: str, own: bool) -> str:
    auth = {"authorization": f"Bearer {access}"}
    try:
        if platform == "tiktok":
            doc, _ = _http("GET", f"{URLS['tt_user']}?fields=open_id,display_name", headers=auth, timeout=30)
            return str(((doc.get("data") or {}).get("user") or {}).get("display_name") or NAMES[platform])[:100]
        doc, _ = _http("GET", f"{URLS['yt_channels']}?part=snippet&mine=true", headers=auth, timeout=30)
    except _HttpError as exc:
        if platform == "youtube":
            raise DirectError(_youtube_problem(exc, own)) from exc
        return NAMES[platform]
    except OSError as exc:
        raise DirectError(f"Could not reach {NAMES[platform]}. Check the internet connection.") from exc
    items = doc.get("items") or []
    if not items:
        raise DirectError("This Google account has no YouTube channel. Create one on YouTube, then connect again.")
    return str((items[0].get("snippet") or {}).get("title") or NAMES[platform])[:100]


def _access(platform: str) -> str:
    """A working access token, renewed when the old one is about to end."""
    with _LOCK:
        token, ends = _ACCESS.get(platform, ("", 0.0))
        if token and ends - time.time() > 120:
            return token
        account = _account(platform)
        if not connected(platform):
            raise DirectError(f"{NAMES[platform]} is not connected. Open Social profiles and connect it.")
        own = _own(account)
        try:
            doc = _token(platform, own, {"grant_type": "refresh_token", "refresh_token": account["refresh"]})
        except _HttpError as exc:
            # Only the platform itself can say the sign-in is over, not a site that is down or busy.
            if not own and exc.doc.get("error") != "invalid_grant":
                raise DirectError(_site_down(platform)) from exc
            if exc.status >= 500:
                raise DirectError(f"{NAMES[platform]} is having trouble. Try again in a few minutes.") from exc
            raise DirectError(f"The {NAMES[platform]} sign-in has ended. Open Social profiles and connect again.") from exc
        except OSError as exc:
            raise DirectError(f"Could not reach {NAMES[platform] if own else 'twistclip.site'}. Check the internet connection.") from exc
        if not doc.get("access_token"):
            raise DirectError(f"{NAMES[platform]} did not renew the sign-in. Try again in a few minutes.")
        # TikTok hands out a new refresh token each time and drops the old one.
        if doc.get("refresh_token") and doc["refresh_token"] != account["refresh"]:
            _save_account(platform, {**account, "refresh": doc["refresh_token"]})
        _ACCESS[platform] = (str(doc["access_token"]), time.time() + float(doc.get("expires_in") or 3600))
        return _ACCESS[platform][0]


def forget_access(platform: str) -> None:
    with _LOCK:
        _ACCESS.pop(platform, None)


def disconnect(platform: str) -> None:
    """Sign out here, and ask the platform to end the sign-in too."""
    _check(platform)
    account = _account(platform)
    try:
        if account and platform == "youtube":
            _form(URLS["yt_revoke"], {"token": account["refresh"]})
        elif account and not _own(account):
            _site(URLS["tt_site_revoke"], {"token": _access(platform)})
        elif account:
            id_key, secret_key = APP_KEYS[platform]
            _form(
                URLS["tt_revoke"],
                {
                    "client_key": settings.configured(id_key),
                    "client_secret": settings.configured(secret_key),
                    "token": _access(platform),
                },
            )
    except (_HttpError, OSError, DirectError):
        pass  # already ended, or offline: it is forgotten here either way
    settings.clear_value(ACCOUNT_KEY[platform])
    forget_access(platform)


# --------------------------------------------------------------------------- #
# Posting
# --------------------------------------------------------------------------- #


def post(
    platform: str,
    path: str | Path,
    *,
    title: str = "",
    content: str = "",
    when: str = "now",
    date: str | None = None,
    chosen: dict[str, Any] | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Send one finished video. Returns {platform, id, url, note}."""
    _check(platform)
    video = Path(path)
    if not video.is_file() or not video.stat().st_size:
        raise DirectError("The finished video is missing. Export it again.")
    tell = on_progress or (lambda share: None)
    try:
        if platform == "youtube":
            return _post_youtube(video, title, content, when, date, chosen or {}, tell)
        # A draft is what the TikTok inbox is for.
        if (chosen or {}).get("mode") == "profile" and when != "draft":
            return _post_tiktok(video, content, when, date, chosen or {}, tell)
        return _send_tiktok(video, tell)
    except OSError as exc:
        raise DirectError(f"The connection to {NAMES[platform]} was lost. Check the internet and try again.") from exc


def _plain(text: str, limit: int) -> str:
    """YouTube refuses < and >, and counts the description in bytes."""
    clean = text.replace("<", "").replace(">", "").strip()
    return clean.encode("utf-8")[:limit].decode("utf-8", "ignore").strip()


def _tags(raw: Any) -> list[str]:
    out: list[str] = []
    used = 0
    for tag in raw if isinstance(raw, list) else []:
        text = str(tag.get("value") if isinstance(tag, dict) else tag or "").strip().replace("<", "").replace(">", "")
        cost = len(text) + 3  # a comma, and quotes around a tag with a space
        if text and text not in out and used + cost <= 500:
            out.append(text)
            used += cost
    return out


def _utc(date: str) -> str:
    try:
        at = datetime.fromisoformat(date.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DirectError("The date and time could not be read. Choose them again.") from exc
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _post_youtube(
    video: Path, title: str, content: str, when: str, date: str | None, chosen: dict[str, Any], tell: Callable[[float], None]
) -> dict[str, Any]:
    lines = (str(chosen.get("title") or ""), title, *content.splitlines())
    name = next((t for t in (_plain(x, 4000)[:100].strip() for x in lines) if t), "New video")
    privacy = chosen.get("type") if chosen.get("type") in {"public", "unlisted", "private"} else "public"
    state: dict[str, Any] = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
    note = {"public": "Posted on YouTube.", "unlisted": "Posted on YouTube, unlisted.", "private": "On YouTube, private."}[privacy]
    if when == "draft":
        state["privacyStatus"] = "private"
        note = "Saved on YouTube as private. Publish it in YouTube Studio."
    elif when == "schedule":
        if not date:
            raise DirectError("Choose a date and time.")
        if privacy == "public":  # YouTube makes it public by itself at that time
            state |= {"privacyStatus": "private", "publishAt": _utc(date)}
            note = "Uploaded. YouTube makes it public at the time you chose."
        else:
            note += " YouTube can only wait for a time with public videos, so it is there now."
    snippet: dict[str, Any] = {"title": name, "description": _plain(content, 5000), "categoryId": "22"}
    if tags := _tags(chosen.get("tags")):
        snippet["tags"] = tags
    size = video.stat().st_size
    mime = mimetypes.guess_type(video.name)[0] or "video/mp4"
    body = json.dumps({"snippet": snippet, "status": state}).encode("utf-8")
    try:
        _, headers = _http(
            "POST",
            f"{URLS['yt_upload']}?uploadType=resumable&part=snippet,status",
            data=body,
            headers={
                "authorization": f"Bearer {_access('youtube')}",
                "content-type": "application/json; charset=UTF-8",
                "x-upload-content-length": str(size),
                "x-upload-content-type": mime,
            },
        )
        link = headers.get("location")
        if not link:
            raise DirectError("YouTube did not start the upload. Try again.")
        doc = _youtube_bytes(link, video, size, mime, tell)
    except _HttpError as exc:
        if exc.status == 401:
            forget_access("youtube")
        raise DirectError(_youtube_problem(exc, _own(_account("youtube")))) from exc
    vid = str(doc.get("id") or "")
    return {"platform": "youtube", "id": vid, "url": f"https://youtu.be/{vid}" if vid else "", "note": note}


def _youtube_bytes(link: str, video: Path, size: int, mime: str, tell: Callable[[float], None]) -> dict[str, Any]:
    """Send the file in pieces. After a break, ask YouTube how much arrived and carry on."""
    at, failures, ask = 0, 0, False
    with video.open("rb") as fh:
        while True:
            if ask:
                data, span = b"", f"bytes */{size}"
            else:
                fh.seek(at)
                data = fh.read(CHUNK)
                span = f"bytes {at}-{at + len(data) - 1}/{size}"
            try:
                doc, _ = _http(
                    "PUT", link, data=data, timeout=300,
                    headers={"content-type": mime, "content-length": str(len(data)), "content-range": span},
                )
                tell(1.0)
                return doc
            except _HttpError as exc:
                if exc.status == 308:
                    got = str(exc.headers.get("range") or "")
                    reached = int(got.rsplit("-", 1)[1]) + 1 if "-" in got else 0
                    if reached > at:
                        failures = 0
                    elif not ask:
                        failures += 1
                    at, ask = reached, False
                    tell(at / size)
                    if failures <= RETRIES:
                        continue
                    raise DirectError("YouTube stopped taking the video. Try again.") from exc
                if exc.status < 500:
                    raise
                failures += 1
                if failures > RETRIES:
                    raise
            except OSError:
                failures += 1
                if failures > RETRIES:
                    raise
            ask = True
            time.sleep(min(2 ** (failures - 1), 16))


def _youtube_problem(exc: _HttpError, own: bool) -> str:
    error = exc.doc.get("error")
    error = error if isinstance(error, dict) else {}
    reasons = {str(e.get("reason") or "") for e in error.get("errors") or [] if isinstance(e, dict)}
    if reasons & {"accessNotConfigured", "SERVICE_DISABLED"} or "has not been used in project" in str(error.get("message")):
        if not own:
            return "TwistClip's YouTube sign-in is not ready yet. Try again later, or use your own YouTube app."
        return "The YouTube Data API is still off in your Google project. Turn it on (step 2), wait a minute, then try again."
    if "youtubeSignupRequired" in reasons:
        return "This Google account has no YouTube channel. Create one on YouTube, then connect again."
    if not own and reasons & {"quotaExceeded", "rateLimitExceeded"}:  # one limit for everyone who uses TwistClip's app
        return "TwistClip reached YouTube's limit for all its users today. Try again tomorrow, or use your own YouTube app."
    if reasons & {"quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded"}:
        return "YouTube's upload limit for today is used up. Try again tomorrow."
    if exc.status == 401:
        return "The YouTube sign-in has ended. Open Social profiles and connect again."
    if error.get("message"):
        return f"YouTube refused: {str(error['message'])[:220]}"
    return f"YouTube answered {exc.status}. Try again in a few minutes."


_TIKTOK_SAYS = {
    "spam_risk_too_many_pending_share": "Five videos already wait in your TikTok inbox. Post or delete some there, then try again.",
    "spam_risk_user_banned_from_posting": "TikTok does not let this account post right now.",
    "rate_limit_exceeded": "TikTok wants a short break. Wait a minute, then try again.",
    "scope_not_authorized": "TikTok did not allow uploads. Connect TikTok again and leave every box ticked.",
    "unaudited_client_can_only_post_to_private_accounts": (
        "TikTok has not approved your app yet, so it only posts to a private account, for you alone. "
        "Set your TikTok account to private and choose Only me, or send the video to your TikTok inbox."
    ),
    "privacy_level_option_mismatch": "TikTok does not offer that choice of who can see the video. Open the post again and choose another.",
    "spam_risk_too_many_posts": "This account reached TikTok's limit of posts from apps for today. Try again tomorrow.",
    "reached_active_user_cap": "Your TikTok app reached its limit of people posting today. Try again tomorrow.",
    "access_token_invalid": "The TikTok sign-in has ended. Open Social profiles and connect again.",
}
# The same, for someone who connected with TwistClip's own app and has none to look after.
_TIKTOK_SAYS_SITE = _TIKTOK_SAYS | {
    "unaudited_client_can_only_post_to_private_accounts": (
        "TikTok has not approved TwistClip for this yet, so it only posts to a private account, for you alone. "
        "Set your TikTok account to private and choose Only me, or send the video to your TikTok inbox."
    ),
    "reached_active_user_cap": "Too many people posted with TwistClip today, so TikTok stopped taking more. Try again tomorrow.",
}


def _tiktok(url: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        doc, _ = _http(
            "POST", url, data=json.dumps(body).encode("utf-8"),
            headers={"authorization": f"Bearer {_access('tiktok')}", "content-type": "application/json; charset=UTF-8"},
        )
    except _HttpError as exc:
        doc = exc.doc or {"error": {"code": f"error {exc.status}"}}
    error = doc.get("error") if isinstance(doc.get("error"), dict) else {}
    code = str(error.get("code") or "ok")
    if code != "ok":
        if code == "access_token_invalid":
            forget_access("tiktok")
        says = _TIKTOK_SAYS if _own(_account("tiktok")) else _TIKTOK_SAYS_SITE
        raise DirectError(says.get(code) or f"TikTok refused: {str(error.get('message') or code)[:220]}")
    return doc.get("data") or {}


def _source(size: int) -> dict[str, Any]:
    count = max(1, size // CHUNK)  # the last piece also takes what is left over
    return {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": size if count == 1 else CHUNK, "total_chunk_count": count}


def _tiktok_bytes(link: str, video: Path, source: dict[str, Any], tell: Callable[[float], None]) -> None:
    size, piece, count = source["video_size"], source["chunk_size"], source["total_chunk_count"]
    mime = mimetypes.guess_type(video.name)[0] or "video/mp4"
    with video.open("rb") as fh:
        for i in range(count):
            first = i * piece
            data = fh.read(size - first if i == count - 1 else piece)
            headers = {
                "content-type": mime,
                "content-length": str(len(data)),
                "content-range": f"bytes {first}-{first + len(data) - 1}/{size}",
            }
            for attempt in range(RETRIES + 1):
                try:
                    _http("PUT", link, data=data, headers=headers, timeout=300)
                    break
                except _HttpError as exc:
                    if exc.status < 500 or attempt == RETRIES:
                        raise DirectError(f"TikTok stopped taking the video (error {exc.status}). Try again.") from exc
                except OSError:
                    if attempt == RETRIES:
                        raise
                time.sleep(min(2**attempt, 16))
            tell((i + 1) / count)


def _tiktok_upload(url: str, extra: dict[str, Any], video: Path, tell: Callable[[float], None], tries: int) -> tuple[str, bool]:
    """Start, send the file, and wait for TikTok's check. Returns (its id, is it finished)."""
    source = _source(video.stat().st_size)
    started = _tiktok(url, {"source_info": source} | extra)
    link, publish_id = started.get("upload_url"), str(started.get("publish_id") or "")
    if not link:
        raise DirectError("TikTok did not start the upload. Try again.")
    _tiktok_bytes(link, video, source, tell)
    for _ in range(tries):  # TikTok checks the file after it arrives
        try:
            state = _tiktok(URLS["tt_status"], {"publish_id": publish_id})
        except (DirectError, OSError):
            state = {}  # the video is there already, so a failed question must not make anyone send it twice
        if state.get("status") == "FAILED":
            raise DirectError(f"TikTok could not use this video: {str(state.get('fail_reason') or 'no reason given').replace('_', ' ')}.")
        if state.get("status") in {"SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"}:
            return publish_id, True
        time.sleep(3)
    return publish_id, False


def _send_tiktok(video: Path, tell: Callable[[float], None]) -> dict[str, Any]:
    publish_id, finished = _tiktok_upload(URLS["tt_inbox"], {}, video, tell, 10)
    note = (
        "Sent to your TikTok inbox. Open TikTok, tap the message, add your text and post it."
        if finished
        else "TikTok has the video and is still checking it. Look in your TikTok inbox in a few minutes."
    )
    return {"platform": "tiktok", "id": publish_id, "url": "", "note": note}


# --- straight to the TikTok profile ---------------------------------------- #

TT_PRIVACY = {
    "PUBLIC_TO_EVERYONE": "Everyone",
    "FOLLOWER_OF_CREATOR": "Followers",
    "MUTUAL_FOLLOW_FRIENDS": "Friends",
    "SELF_ONLY": "Only me",
}


def creator() -> dict[str, Any]:
    """What TikTok lets this person choose right now. It has to be asked before every post."""
    if not can_post_to_profile("tiktok"):
        raise DirectError("Posting to your TikTok profile is not turned on. Open Social profiles and turn it on.")
    try:
        doc = _tiktok(URLS["tt_creator"], {})
    except OSError as exc:
        raise DirectError("Could not reach TikTok. Check the internet connection.") from exc
    offered = doc.get("privacy_level_options")
    return {
        "name": str(doc.get("creator_nickname") or _account("tiktok").get("name") or "TikTok")[:100],
        "username": str(doc.get("creator_username") or "")[:100],
        "privacy": [{"id": x, "name": TT_PRIVACY[x]} for x in (offered if isinstance(offered, list) else []) if x in TT_PRIVACY],
        "comment": doc.get("comment_disabled") is not True,
        "duet": doc.get("duet_disabled") is not True,
        "stitch": doc.get("stitch_disabled") is not True,
        "max_seconds": int(doc.get("max_video_post_duration_sec") or 0),
    }


def _caption(text: str) -> str:
    """TikTok allows 2,200 UTF-16 units, and an emoji takes two."""
    return text.strip().encode("utf-16-le")[:4400].decode("utf-16-le", "ignore").strip()


def _seconds(video: Path) -> float:
    from twistclip.media.probe import probe

    try:
        return float(probe(video).get("duration_ms") or 0) / 1000
    except Exception:  # TikTok checks the length itself, so an unreadable file is its call
        return 0.0


def _post_tiktok(
    video: Path, content: str, when: str, date: str | None, chosen: dict[str, Any], tell: Callable[[float], None]
) -> dict[str, Any]:
    if when == "schedule":
        at = datetime.fromisoformat(_utc(date or "").replace("Z", "+00:00"))
        if at.timestamp() > time.time() + 60:
            raise DirectError("TikTok cannot wait for a time when a video goes straight to your profile. Choose Now.")
    may = creator()
    names = {x["id"]: x["name"] for x in may["privacy"]}
    privacy = str(chosen.get("privacy") or "")
    if privacy not in names:
        raise DirectError("Choose who can see the TikTok video.")
    paid, own_brand = chosen.get("paid") is True, chosen.get("own_brand") is True
    if paid and privacy == "SELF_ONLY":
        raise DirectError("TikTok does not allow a paid partnership that only you can see. Choose who can see it again.")
    length = _seconds(video)
    if may["max_seconds"] and length > may["max_seconds"]:
        raise DirectError(f"This video is {round(length)} seconds long. TikTok lets this account post up to {may['max_seconds']} seconds.")
    info = {
        "title": _caption(content),
        "privacy_level": privacy,
        **{f"disable_{k}": not (may[k] and chosen.get(k) is True) for k in ("comment", "duet", "stitch")},
        "brand_content_toggle": paid,
        "brand_organic_toggle": own_brand,
        "is_aigc": chosen.get("ai") is True,
    }
    publish_id, finished = _tiktok_upload(URLS["tt_direct"], {"post_info": info}, video, tell, 40)
    who = "Only you can see it." if privacy == "SELF_ONLY" else f"Who can see it: {names[privacy]}."
    note = f"Posted to your TikTok profile. {who}" if finished else "TikTok has the video and is still working on it. It shows on your profile in a few minutes."
    return {"platform": "tiktok", "id": publish_id, "url": "", "note": note}
