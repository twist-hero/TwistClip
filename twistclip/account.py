"""The free TwistClip account. Nobody needs one: everything works without it.

People sign in on twistclip.site, with Google or with an email and a password,
and Firebase keeps the account.
The website then sends the browser back to this computer with the name and the
email behind the ``#`` of the address, so they are in no server's log. Those two
are kept here, encrypted with the other sign-ins. No password, no token.
Somebody who used Google also has a picture. It is fetched from Google once,
while signing in, and kept in a file, so showing it later asks nobody.
"""

from __future__ import annotations

import base64
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from twistclip import settings

SITE = "https://twistclip.site/account"
ASK = "https://twistclip.site/api/account"
KEY = "account"
STATE_LIFE_S = 1800
READY_S = 600  # how long the website's answer counts

PICTURE_FILE = "account-picture"
PICTURE_MAX = 1_000_000
_PICTURE = re.compile(r"^https://lh3\.googleusercontent\.com/[A-Za-z0-9/_=.-]{1,1000}\Z")
_EMAIL = re.compile(r"^[^\s@<>\"]{1,64}@[^\s@<>\"]{1,190}$")
_LOCK = threading.Lock()
_started: dict[str, float] = {}
_ready: tuple[float, bool] = (0.0, False)


class AccountError(RuntimeError):
    """The sign-in did not work, in a sentence for the person."""


def saved() -> dict[str, str]:
    """{name, email} of the person who signed in, or {}."""
    try:
        doc = json.loads(settings.saved(KEY) or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(doc, dict) or not doc.get("email"):
        return {}
    return {"name": str(doc.get("name") or ""), "email": str(doc["email"])}


def _picture_path() -> Path:
    return settings.saved_path().with_name(PICTURE_FILE)


def _picture_type(data: bytes) -> str:
    """Told by the file itself, not by what the server calls it. '' for anything else."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def picture() -> str:
    """The picture of the person who signed in, as a data: address for the page, or ''."""
    if not saved():
        return ""
    try:
        data = _picture_path().read_bytes()
    except OSError:
        return ""
    kind = _picture_type(data)
    return f"data:{kind};base64,{base64.b64encode(data).decode()}" if kind else ""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _fetch_picture(url: Any) -> bytes:
    """The picture at Google's address, or b''. No other address is asked, and a missing picture stops nobody."""
    if not isinstance(url, str) or not _PICTURE.match(url):
        return b""
    try:
        request = urllib.request.Request(url, headers={"user-agent": "TwistClip"})
        with urllib.request.build_opener(_NoRedirects()).open(request, timeout=6) as reply:
            data = reply.read(PICTURE_MAX + 1)
    except (OSError, ValueError):
        return b""
    return data if len(data) <= PICTURE_MAX and _picture_type(data) else b""


def _keep_picture(data: bytes) -> None:
    try:
        if data:
            _picture_path().write_bytes(data)
        else:
            _picture_path().unlink(missing_ok=True)
    except OSError:
        pass


def open_for_sign_in() -> bool:
    """Does the website offer accounts yet? Asked only when the person opens the Account page."""
    global _ready
    with _LOCK:
        at, known = _ready
        if at and time.time() - at < (READY_S if known else 30):
            return known
    try:
        request = urllib.request.Request(ASK, headers={"user-agent": "TwistClip"})
        with urllib.request.urlopen(request, timeout=8) as reply:
            doc = json.loads(reply.read(2048).decode("utf-8", "replace") or "{}")
        ready = isinstance(doc, dict) and doc.get("ready") is True
    except (OSError, ValueError):
        ready = False
    with _LOCK:
        _ready = (time.time(), ready)
    return ready


def start(port: int | str) -> str:
    """The website page to open. Its answer is only taken with the ``state`` made here."""
    state = secrets.token_urlsafe(24)
    now = time.time()
    with _LOCK:
        for old in [k for k, at in _started.items() if now - at > STATE_LIFE_S]:
            _started.pop(old, None)
        _started[state] = now
    return f"{SITE}?{urllib.parse.urlencode({'app': int(port), 'state': state})}"


def finish(state: Any, name: Any, email: Any, picture_url: Any = "") -> dict[str, str]:
    """Keep who signed in. A ``state`` works once, so no other website can change the account."""
    with _LOCK:
        at = _started.pop(state, 0.0) if isinstance(state, str) else 0.0
    if not at or time.time() - at > STATE_LIFE_S:
        raise AccountError("This sign-in took too long or was already used. Go back to TwistClip and sign in again.")
    email = email.strip() if isinstance(email, str) else ""
    if not _EMAIL.match(email):
        raise AccountError("The website did not send an email address. Go back to TwistClip and sign in again.")
    name = " ".join("".join(c if c.isprintable() else " " for c in name).split())[:80] if isinstance(name, str) else ""
    _keep_picture(_fetch_picture(picture_url))  # first, so that it is there as soon as the app sees the name
    errors = settings.save_values({KEY: json.dumps({"name": name, "email": email}, separators=(",", ":"))})
    if errors:
        raise AccountError(next(iter(errors.values())))
    return saved()


def sign_out() -> None:
    """Forget the account on this computer. The account itself stays until it is deleted on the website."""
    settings.clear_value(KEY)
    _keep_picture(b"")
