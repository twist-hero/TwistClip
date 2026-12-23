"""Postiz client: upload rendered clips and schedule posts to social accounts.

Postiz is optional. When no API key is saved, ``available()`` is False and the
rest of the app keeps working.
"""

from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from twistclip import settings

# in-memory state for the OAuth flow (single operator, local app)
_OAUTH_STATES: dict[str, float] = {}


class PostizError(RuntimeError):
    """Raised when the Postiz API rejects a request."""


def _cfg() -> tuple[str | None, str]:
    cfg = settings.get()
    return cfg.postiz_api_key, cfg.postiz_base_url.rstrip("/")


def _validated_base() -> str:
    try:
        return settings.validate_endpoint(settings.get().postiz_base_url).rstrip("/")
    except settings.SettingsError as exc:
        raise PostizError(f"The Postiz base URL is not valid: {exc}") from exc


def available() -> bool:
    key, _ = _cfg()
    return bool(key)


def new_state() -> str:
    import secrets

    state = secrets.token_urlsafe(24)
    _OAUTH_STATES[state] = time.time()
    # prune old
    cutoff = time.time() - 600
    for k in [k for k, v in _OAUTH_STATES.items() if v < cutoff]:
        _OAUTH_STATES.pop(k, None)
    return state


def verify_state(state: str) -> bool:
    ts = _OAUTH_STATES.pop(state, None)
    if ts is None:
        return False
    return (time.time() - ts) < 600


def oauth_configured() -> bool:
    cfg = settings.get()
    return bool(cfg.postiz_client_id and cfg.postiz_client_secret)


def _auth_urls() -> tuple[str, str]:
    """Return (authorize_url, token_url) derived from the configured base."""
    base = _validated_base()
    host = (urllib.parse.urlparse(base).hostname or "").lower()
    if host in {"api.postiz.com", "platform.postiz.com"}:
        return "https://platform.postiz.com/oauth/authorize", "https://api.postiz.com/oauth/token"
    # self-hosted: assume the same origin serves both
    return f"{base}/oauth/authorize", f"{base}/oauth/token"


def authorize_url(state: str, redirect_uri: str) -> str:
    auth_url, _ = _auth_urls()
    params = {
        "client_id": settings.get().postiz_client_id or "",
        "response_type": "code",
        "state": state,
        "redirect_uri": redirect_uri,
    }
    qs = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    return f"{auth_url}?{qs}"


def exchange_code(code: str, redirect_uri: str) -> str:
    """Exchange an authorization code for an access token. Returns the token."""
    _, token_url = _auth_urls()
    cfg = settings.get()
    body = urllib.parse.urlencode(
        {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": cfg.postiz_client_id or "",
            "client_secret": cfg.postiz_client_secret or "",
            "redirect_uri": redirect_uri,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        token_url,
        data=body,
        method="POST",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            doc = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        body_txt = exc.read().decode("utf-8", "replace")
        raise PostizError(f"Postiz token exchange failed ({exc.code}): {body_txt[:300]}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PostizError(f"Could not reach Postiz: {exc}") from exc
    token = doc.get("access_token")
    if not token:
        raise PostizError("Postiz did not return an access token.")
    return str(token)


def _friendly_error(status: int, body: str) -> str:
    """Turn a Postiz error answer into one sentence a person can act on."""
    msg = ""
    try:
        doc = json.loads(body or "{}")
        if isinstance(doc, dict):
            found = doc.get("msg") or doc.get("message") or doc.get("error") or ""
            msg = ", ".join(str(x) for x in found) if isinstance(found, list) else str(found)
            if msg and doc.get("provider") and doc.get("name"):
                msg = f"{doc['name']}: {msg}"  # which of the accounts it is about
    except json.JSONDecodeError:
        msg = body.strip()
    low = msg.lower()
    if "no subscription" in low:
        return (
            "Your Postiz account has no active plan, so Postiz locks its API. "
            "Open Postiz, start or renew the plan, then press Refresh here."
        )
    if "invalid oauth token" in low or "invalid api key" in low or "no api key" in low or status in (401, 403):
        return (
            "Postiz does not accept the saved key. Open Postiz, copy a current "
            "public API key, and paste it below."
        )
    if msg:
        return f"Postiz answered {status}: {msg[:220]}"
    return f"Postiz answered {status}. Try again in a moment."


def _request(method: str, path: str, *, data: bytes | None = None, headers: dict[str, str] | None = None, content_type: str | None = None) -> Any:
    key, _ = _cfg()
    if not key:
        raise PostizError("Postiz is not set up. Save an API key in Settings.")
    base = _validated_base()
    url = f"{base}{path}"
    req_headers = {"authorization": key}
    if headers:
        req_headers.update(headers)
    if content_type:
        req_headers["content-type"] = content_type
    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise PostizError(_friendly_error(exc.code, body)) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PostizError(
            "Could not reach Postiz. Check the internet connection and the base URL."
        ) from exc
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return raw.decode("utf-8", "replace")


def probe_key(key: str) -> None:
    """Check an API key (typed or saved) without storing it. Raises PostizError."""
    base = _validated_base()
    req = urllib.request.Request(
        f"{base}/public/v1/integrations",
        headers={"authorization": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise PostizError(_friendly_error(exc.code, body)) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PostizError(
            "Could not reach Postiz. Check the internet connection and the base URL."
        ) from exc


def list_integrations() -> list[dict[str, Any]]:
    """The connected accounts. ``type`` is the platform, which Postiz calls ``identifier``."""
    doc = _request("GET", "/public/v1/integrations")
    items: list[Any] = []
    if isinstance(doc, list):
        items = doc
    elif isinstance(doc, dict):
        items = next((doc[k] for k in ("integrations", "data", "items") if isinstance(doc.get(k), list)), [])
    return [{**i, "type": i.get("type") or i.get("identifier") or ""} for i in items if isinstance(i, dict)]


# Postiz refuses a post when one of these is missing, so each has a usual value.
_TIKTOK = {
    "privacy_level": "PUBLIC_TO_EVERYONE",
    "duet": True,
    "stitch": True,
    "comment": True,
    "autoAddMusic": "no",
    "brand_content_toggle": False,
    "brand_organic_toggle": False,
    "content_posting_method": "DIRECT_POST",
}
_REQUIRED: dict[str, dict[str, Any]] = {
    "tiktok": _TIKTOK,
    "tiktok-business": _TIKTOK,
    "youtube": {"type": "public"},
    "instagram": {"post_type": "post"},
    "instagram-standalone": {"post_type": "post"},
    "x": {"who_can_reply_post": "everyone"},
    "mewe": {"postType": "timeline"},
}


def _complete_settings(platform: str, chosen: dict[str, Any], *, title: str, content: str) -> dict[str, Any]:
    """The chosen settings, plus whatever this platform needs and nobody chose."""
    full = {**_REQUIRED.get(platform, {}), **{k: v for k, v in chosen.items() if v is not None}}
    if platform:
        full["__type"] = platform
    if platform == "youtube":
        lines = (str(full.get("title") or "").strip(), title.strip(), *(x.strip() for x in content.splitlines()))
        full["title"] = next((x for x in lines if x), "New video")[:100].strip()
    return full


def upload_file(path: str | Path) -> dict[str, Any]:
    """Upload a media file. Returns the Postiz media object (id + path)."""
    p = Path(path)
    if not p.is_file():
        raise PostizError(f"File not found: {p}")
    mime = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
    boundary = "----twistclip" + os.urandom(8).hex()
    with open(p, "rb") as fh:
        file_bytes = fh.read()
    safe_name = p.name.replace('"', "").replace("\r", "").replace("\n", "")
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8") + file_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
    doc = _request(
        "POST",
        "/public/v1/upload",
        data=body,
        content_type=f"multipart/form-data; boundary={boundary}",
    )
    if not isinstance(doc, dict):
        raise PostizError("Postiz did not return an upload result.")
    return doc


def create_post(
    *,
    integration_ids: list[str],
    content: str,
    media: dict[str, Any] | None = None,
    schedule_type: str = "schedule",
    date: str | None = None,
    settings: dict[str, Any] | None = None,
    integration_settings: dict[str, dict[str, Any]] | None = None,
    title: str = "",
) -> dict[str, Any]:
    if not integration_ids:
        raise PostizError("Pick at least one social account.")
    if schedule_type not in {"now", "schedule", "draft"}:
        raise PostizError("schedule_type must be now, schedule or draft.")
    if schedule_type == "schedule" and not date:
        raise PostizError("A schedule date is required.")
    media_list = []
    if media:
        media_list = [{"id": media.get("id"), "path": media.get("path")}]
    chosen = {iid: (integration_settings or {}).get(iid) or settings or {} for iid in integration_ids}
    platforms = {iid: str(per.get("__type") or "") for iid, per in chosen.items()}
    if not all(platforms.values()):
        known = {str(i.get("id")): i["type"] for i in list_integrations()}
        platforms = {iid: name or known.get(iid, "") for iid, name in platforms.items()}
    posts = []
    for iid in integration_ids:
        posts.append(
            {
                "integration": {"id": iid},
                "value": [{"content": content, "image": media_list}],
                "settings": _complete_settings(platforms[iid], chosen[iid], title=title, content=content),
            }
        )
    payload = {
        "type": schedule_type,
        # Postiz wants a date on every post, even one that goes out now.
        "date": date if schedule_type == "schedule" else time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
        "shortLink": False,
        "tags": [],
        "posts": posts,
    }
    doc = _request("POST", "/public/v1/posts", data=json.dumps(payload).encode("utf-8"), content_type="application/json")
    return doc if isinstance(doc, dict) else {"result": doc}
