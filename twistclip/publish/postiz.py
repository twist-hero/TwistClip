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
            msg = str(doc.get("msg") or doc.get("message") or doc.get("error") or "")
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
    doc = _request("GET", "/public/v1/integrations")
    if isinstance(doc, list):
        return doc
    if isinstance(doc, dict):
        for key in ("integrations", "data", "items"):
            if isinstance(doc.get(key), list):
                return doc[key]
    return []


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
    posts = []
    for iid in integration_ids:
        per = (integration_settings or {}).get(iid) or settings or {}
        # Postiz wants the platform type in settings.__type; keep it if provided.
        posts.append(
            {
                "integration": {"id": iid},
                "value": [{"content": content, "image": media_list}],
                "settings": per,
            }
        )
    payload = {
        "type": schedule_type,
        "date": date if schedule_type == "schedule" else None,
        "shortLink": False,
        "tags": [],
        "posts": posts,
    }
    doc = _request("POST", "/public/v1/posts", data=json.dumps(payload).encode("utf-8"), content_type="application/json")
    return doc if isinstance(doc, dict) else {"result": doc}
