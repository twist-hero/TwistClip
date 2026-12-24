"""FastAPI application.

Boundary decisions that are deliberate:

* **Loopback by default.** The Host header is checked against an allowlist, so a
  DNS-rebinding page cannot reach the API even though it runs on localhost. Set
  ``TWISTCLIP_ALLOWED_HOSTS`` to widen it behind a reverse proxy.
* **Custom-header CSRF.** A mutating request that carries an ``Origin`` must also
  carry ``x-twistclip: 1`` and an Origin whose host matches the request's Host.
  A plain ``<form>`` or a cross-site fetch cannot set either.
* **No API key in browser mode.** This is a single-operator local service. If it is
  ever exposed, that is a deployment decision with a proxy in front, not something
  the app pretends to solve with a shared secret in a config file.
* **Bearer token in desktop mode.** The desktop shell launches the engine with
  ``TWISTCLIP_TOKEN`` set and injects ``Authorization: Bearer …`` on every request
  from its own session, so the token never reaches renderer JavaScript. Requests
  without it are refused with 401. The browser app is unaffected: no token in the
  environment means the original loopback-only behaviour.
* **Phones use their own door.** ``apps/api/phone.py`` opens a second address on the
  home network while the owner has it on. It checks the phone, the address and the
  action itself, then marks the request, so the two checks below that only fit
  this computer are skipped for it.
"""

from __future__ import annotations

import functools
import json
import os
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from apps.api import away, phone
from apps.api.routes import router
from twistclip import account, logs, settings
from twistclip.domain.entitlements import for_plan
from twistclip.domain.errors import TwistclipError
from twistclip.domain.models import BrandKit, ENGINE_VERSION
from twistclip.pipeline import runner
from twistclip.store import db, repo

STATIC_DIR = Path(__file__).with_name("static")
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def _allowed_hosts() -> set[str]:
    raw = os.environ.get("TWISTCLIP_ALLOWED_HOSTS", "")
    hosts = {"127.0.0.1", "localhost", "::1", "[::1]"}
    # TestClient uses http://testserver without a port. Keep that host alive for
    # pytest only, not for a real deployment.
    if "PYTEST_CURRENT_TEST" in os.environ:
        hosts.add("testserver")
    for item in raw.split(","):
        item = item.strip().lower()
        if item:
            hosts.add(item)
    return hosts


def _host_of(value: str) -> str:
    parsed = urlparse(value if "//" in value else f"//{value}")
    host = (parsed.hostname or "").lower()
    return host


DESKTOP_ORIGIN = "app://twistclip"


def _desktop_token() -> str:
    """Per-launch bearer token set by the desktop shell, empty in browser mode."""
    return os.environ.get("TWISTCLIP_TOKEN", "").strip()


def _docs_token() -> str:
    """A local key for the API reference page. Created once, kept in the data folder."""
    path = settings.get().data_dir / "docs_token"
    try:
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(24)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.write_text(token, encoding="utf-8")
        settings.lock_file(path)
    except OSError:
        pass
    return token


def _docs_ok(request: Request) -> bool:
    """The docs cookie is the only key that opens the page. It never rides in a URL."""
    token = getattr(request.app.state, "docs_token", "")
    if not token:
        return False
    given = request.cookies.get("twistclip_docs") or ""
    return secrets.compare_digest(str(given), str(token))


def _docs_ticket(request: Request) -> str:
    """A one-time link code. It dies after ten minutes or after one use."""
    tickets: dict[str, float] = getattr(request.app.state, "docs_tickets", None) or {}
    request.app.state.docs_tickets = tickets
    now = time.time()
    for key, expires in list(tickets.items()):
        if expires < now:
            tickets.pop(key, None)
    ticket = secrets.token_urlsafe(18)
    tickets[ticket] = now + 600
    return ticket


def _docs_take_ticket(request: Request, ticket: str) -> bool:
    tickets: dict[str, float] = getattr(request.app.state, "docs_tickets", None) or {}
    expires = tickets.pop(ticket, 0.0)
    return bool(expires) and expires > time.time()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    cfg = settings.get()
    cfg.ensure_dirs()
    db.migrate()
    logs.install()
    logs.get_logger().info("Engine started · data %s · workspace %s", cfg.data_dir, cfg.default_workspace)

    workspace = cfg.default_workspace
    repo.ensure_workspace(workspace, "Local", cfg.default_plan)
    if repo.get_brand_kit(workspace) is None:
        repo.upsert_brand_kit(BrandKit(workspace_id=workspace, created_at=db.now_ms()))

    app.state.workspace_id = workspace
    app.state.allowed_hosts = _allowed_hosts()
    app.state.docs_token = _docs_token()
    app.state.desktop_token = _desktop_token()

    job_runner = runner.get_runner()
    job_runner.start()
    threading.Thread(target=away.door.resume, args=(app,), name="away-resume", daemon=True).start()
    try:
        yield
    finally:
        await run_in_threadpool(away.door.stop, forget=False)
        await run_in_threadpool(phone.door.stop)
        job_runner.stop()


app = FastAPI(
    title="TWISTCLIP",
    version=ENGINE_VERSION,
    description="Long video to captioned short clips. Local first, model optional.",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url="/api/openapi.json",
)


TAG_NAMES = {
    "projects": ("Projects", "Create a project, run it, render and package clips."),
    "clips": ("Clips", "Read and change one clip, render it, get its envelope."),
    "jobs": ("Jobs", "Queue state and progress for long work."),
    "settings": ("Settings", "Engine settings, keys and this computer."),
    "speech": ("Speech", "Check or install the local speech engine."),
    "social": ("Publishing", "Connected accounts and posting to them."),
    "direct": ("Publishing", "Sign in to YouTube and TikTok without a service in between."),
    "brand": ("Brand", "Logo, colours and caption style."),
    "assets": ("Assets", "Uploaded files and media."),
    "uploads": ("Uploads", "Send a file from this computer."),
    "exports": ("Exports", "Rendered files on disk."),
    "files": ("Files", "Download a rendered file."),
    "check": ("Diagnostics", "Self-check steps for the engine."),
    "logs": ("Logs", "The live log stream."),
    "usage": ("Usage", "Minutes in, renders out and storage."),
    "phone": ("Phone", "Let your own phone use TwistClip, at home or away."),
    "away": ("Phone", "Let your own phone use TwistClip, at home or away."),
    "health": ("System", "Engine, disk and database facts."),
    "me": ("System", "Plan and limits for this workspace."),
    "capabilities": ("System", "What this build can do."),
    "entitlements": ("System", "Plan limits."),
    "system": ("System", "Engine facts."),
    "docs": ("System", "Open the API reference."),
}


def _custom_openapi() -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title="TWISTCLIP API",
        version=ENGINE_VERSION,
        description=(
            "Local API for TWISTCLIP. It answers on this computer only. Phones you connect use their own address.\n\n"
            "**Writes** (POST, PUT, PATCH, DELETE) from a browser must send the header "
            "`x-twistclip: 1`. A request with a foreign `Origin` is refused."
        ),
        routes=app.routes,
    )
    used: dict[str, str] = {}
    for path, ops in schema.get("paths", {}).items():
        parts = [p for p in path.split("/") if p]
        seg = parts[2] if len(parts) > 2 else "system"
        name, desc = TAG_NAMES.get(seg, (seg.replace("-", " ").title(), ""))
        used[name] = desc
        for op in ops.values():
            if isinstance(op, dict):
                op["tags"] = [name]
    schema["tags"] = [{"name": n, "description": d} for n, d in used.items()]
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi  # type: ignore[method-assign]


DOCS_CSS = """
:root{color-scheme:dark}
html,body{margin:0;background:#08080a;color:#e9e9ec}
body{font-family:'Plus Jakarta Sans',system-ui,-apple-system,'Segoe UI',sans-serif;-webkit-font-smoothing:antialiased}
.tc-head{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;
  padding:16px 28px;border-bottom:1px solid #1d1d21;background:#0b0b0d;position:sticky;top:0;z-index:20}
.tc-brand{display:flex;align-items:baseline;gap:12px}
.tc-mark{font-family:'Space Grotesk',system-ui,sans-serif;font-size:17px;font-weight:700;letter-spacing:-.02em;color:#fff}
.tc-mark b{color:#c9f24d;font-weight:700}
.tc-tag{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#8b8b93;font-weight:600}
.tc-badges{display:flex;gap:8px}
.tc-badge{font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#c9f24d;
  border:1px solid #2c3a12;background:#141a08;border-radius:999px;padding:4px 10px}
.tc-badge.dim{color:#a9a9b2;border-color:#26262b;background:#121215}
.tc-note{margin:0;padding:12px 28px;font-size:12.5px;line-height:1.5;color:#a9a9b2;
  background:#0d0d10;border-bottom:1px solid #1d1d21}
.tc-note code{background:#1a1a1f;border:1px solid #2a2a31;border-radius:5px;padding:1px 5px;color:#e9e9ec;font-size:11.5px}
.tc-note b{color:#e9e9ec;font-weight:600}
.swagger-ui{background:transparent;color:#e9e9ec;font-family:inherit}
.swagger-ui .topbar{display:none}
.swagger-ui .wrapper{max-width:1180px;padding:0 28px}
.swagger-ui .info{margin:26px 0 18px}
.swagger-ui .info .title,.swagger-ui .info .title small,.swagger-ui .info p,.swagger-ui .info li{color:#e9e9ec}
.swagger-ui .info .title small{background:#1a1a1f;border:1px solid #2a2a31;color:#a9a9b2}
.swagger-ui .info .title small.version-stamp{background:#141a08;border-color:#2c3a12;color:#c9f24d}
.swagger-ui .info a{color:#c9f24d}
.swagger-ui .info .base-url{color:#8b8b93}
.swagger-ui .scheme-container{background:#0b0b0d;box-shadow:none;border:1px solid #1d1d21;border-radius:12px;padding:12px 16px}
.swagger-ui .filter .operation-filter-input{background:#121215;border:1px solid #26262b;color:#e9e9ec;border-radius:8px}
.swagger-ui .opblock-tag{color:#fff;border-bottom:1px solid #1d1d21;font-family:'Space Grotesk',system-ui,sans-serif;font-size:16px}
.swagger-ui .opblock-tag small{color:#8b8b93}
.swagger-ui .opblock-tag:hover{background:#0e0e11}
.swagger-ui .opblock{border-radius:10px;border:1px solid #1d1d21;background:#0c0c0f;box-shadow:none;margin:0 0 6px}
.swagger-ui .opblock .opblock-summary{border-color:#1d1d21;padding:2px 0}
.swagger-ui .opblock .opblock-summary-method{font-size:10.5px;font-weight:700;letter-spacing:.04em;border-radius:6px;min-width:66px;text-shadow:none}
.swagger-ui .opblock .opblock-summary-path,.swagger-ui .opblock .opblock-summary-path__deprecated{color:#e9e9ec;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12.5px}
.swagger-ui .opblock .opblock-summary-description{color:#8b8b93;font-size:12px}
.swagger-ui .opblock.opblock-get{background:#0c0f14;border-color:#1b2531}
.swagger-ui .opblock.opblock-get .opblock-summary-method{background:#1d4ed8;color:#fff}
.swagger-ui .opblock.opblock-post{background:#0c120e;border-color:#1b2a20}
.swagger-ui .opblock.opblock-post .opblock-summary-method{background:#15803d;color:#fff}
.swagger-ui .opblock.opblock-patch{background:#12100c;border-color:#2a2418}
.swagger-ui .opblock.opblock-patch .opblock-summary-method{background:#b45309;color:#fff}
.swagger-ui .opblock.opblock-delete{background:#140c0c;border-color:#2e1b1b}
.swagger-ui .opblock.opblock-delete .opblock-summary-method{background:#b91c1c;color:#fff}
.swagger-ui .opblock-body{background:#0a0a0d}
.swagger-ui .opblock-description-wrapper p,.swagger-ui .opblock-external-docs-wrapper p,.swagger-ui .opblock-title_normal p{color:#a9a9b2}
.swagger-ui .opblock-section-header{background:#101014;border-bottom:1px solid #1d1d21;box-shadow:none}
.swagger-ui .opblock-section-header h4,.swagger-ui .opblock-section-header label{color:#e9e9ec}
.swagger-ui table thead tr td,.swagger-ui table thead tr th{color:#8b8b93;border-bottom:1px solid #1d1d21;font-size:11px;letter-spacing:.04em;text-transform:uppercase}
.swagger-ui table tbody tr td{border-bottom:1px solid #17171b;color:#c9c9d1}
.swagger-ui .parameter__name{color:#e9e9ec}
.swagger-ui .parameter__type,.swagger-ui .parameter__in{color:#8b8b93}
.swagger-ui .response-col_status{color:#e9e9ec}
.swagger-ui .responses-inner{padding:12px 0}
.swagger-ui .response-col_links{color:#8b8b93}
.swagger-ui .model-box,.swagger-ui section.models{background:#0c0c0f;border:1px solid #1d1d21;border-radius:10px}
.swagger-ui section.models .model-container{background:#0a0a0d;border-radius:8px}
.swagger-ui .model,.swagger-ui .model-title,.swagger-ui .model .property{color:#c9c9d1}
.swagger-ui .model-toggle:after{filter:invert(1)}
.swagger-ui select,.swagger-ui input[type=text],.swagger-ui input[type=email],.swagger-ui input[type=file],.swagger-ui textarea{
  background:#121215;color:#e9e9ec;border:1px solid #26262b;border-radius:7px}
.swagger-ui .btn{background:#17171b;color:#e9e9ec;border:1px solid #2a2a31;border-radius:7px;box-shadow:none;font-weight:600}
.swagger-ui .btn:hover{background:#1d1d22}
.swagger-ui .btn.execute{background:#c9f24d;border-color:#c9f24d;color:#0a0a0b}
.swagger-ui .btn.execute:hover{background:#d7ff63}
.swagger-ui .btn.authorize{background:#121215;border-color:#2a2a31;color:#e9e9ec}
.swagger-ui .btn.authorize svg{fill:#c9f24d}
.swagger-ui .highlight-code,.swagger-ui .microlight{background:#08080a!important;border:1px solid #1d1d21;border-radius:8px}
.swagger-ui .microlight{color:#d7d7de}
.swagger-ui .copy-to-clipboard{background:#17171b;border-radius:6px}
.swagger-ui .copy-to-clipboard button{background:transparent}
.swagger-ui .loading-container .loading:after{border-color:#c9f24d transparent transparent}
.swagger-ui .errors-wrapper{background:#140c0c;border:1px solid #2e1b1b;border-radius:10px}
.swagger-ui .errors-wrapper .errors h4,.swagger-ui .errors-wrapper .errors small{color:#ff8f85}
.swagger-ui .dialog-ux .modal-ux{background:#0c0c0f;border:1px solid #26262b;border-radius:14px}
.swagger-ui .dialog-ux .modal-ux-header h3,.swagger-ui .dialog-ux .modal-ux-content p,.swagger-ui .dialog-ux .modal-ux-content h4{color:#e9e9ec}
.swagger-ui .dialog-ux .modal-ux-header{border-bottom:1px solid #1d1d21}
.swagger-ui .dialog-ux .modal-ux-content code{background:#17171b;color:#e9e9ec}
.swagger-ui .dialog-ux .backdrop-ux{background:rgba(0,0,0,.7)}
.swagger-ui .auth-container{border-bottom:1px solid #1d1d21}
.swagger-ui .scopes h2,.swagger-ui .auth-container h4{color:#e9e9ec}
.swagger-ui .markdown p,.swagger-ui .markdown li{color:#a9a9b2}
.swagger-ui .markdown code,.swagger-ui .renderedMarkdown code{background:#17171b;border:1px solid #26262b;color:#e9e9ec}
.swagger-ui .tab li{color:#8b8b93}
.swagger-ui .tab li.active{color:#e9e9ec}
.swagger-ui .tab li:after{background:#c9f24d}
.swagger-ui .expand-operation svg,.swagger-ui .models-control svg{fill:#a9a9b2}
.swagger-ui .model-example .tab button{color:#8b8b93}
.swagger-ui .model-example .tab button.active{color:#e9e9ec}
.swagger-ui .response-col_description__inner div.markdown,.swagger-ui .response-col_description__inner div.renderedMarkdown{color:#a9a9b2}
.swagger-ui .curl-command .copy-to-clipboard{background:#17171b}
.swagger-ui .opblock .tab-header .tab-item.active h4 span:after{background:#c9f24d}
.swagger-ui .servers>label{color:#8b8b93}
.swagger-ui .servers-title{color:#e9e9ec}
.swagger-ui .download-contents{background:#17171b;color:#e9e9ec;border-radius:6px}
.swagger-ui .model-hint{background:#17171b;color:#a9a9b2}
.swagger-ui .prop-type{color:#8fb3ff}
.swagger-ui .prop-format{color:#8b8b93}
.swagger-ui .property-row{color:#c9c9d1}
.swagger-ui .opblock-tag-section{margin-bottom:18px}
.swagger-ui .no-margin{padding:0}
.swagger-ui .info .title{border:0}
.swagger-ui .info .title small{vertical-align:middle}
.swagger-ui .opblock-summary-control:focus,.swagger-ui .btn:focus{outline:2px solid #c9f24d;outline-offset:2px}
"""


DOCS_DENIED = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>TWISTCLIP API · locked</title>
<style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#08080a;color:#e9e9ec;
  font-family:system-ui,-apple-system,'Segoe UI',sans-serif}
.card{max-width:430px;padding:28px;border:1px solid #1d1d21;border-radius:16px;background:#0c0c0f}
.eyebrow{font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:#8b8b93;font-weight:700;margin-bottom:8px}
h1{font-size:20px;margin:0 0 8px}
p{font-size:13.5px;line-height:1.6;color:#a9a9b2;margin:0 0 10px}
a{display:inline-block;margin-top:8px;color:#0a0a0b;background:#c9f24d;text-decoration:none;
  font-weight:700;font-size:13px;padding:9px 14px;border-radius:9px}
</style></head><body><div class="card"><div class="eyebrow">TWISTCLIP</div>
<h1>This page is locked</h1>
<p>The API reference opens only from the app. It uses a private key that stays on this computer.</p>
<p>Open TWISTCLIP, then go to <b>Agents</b> and press <b>Open API docs</b>.</p>
<a href="/#/agents">Open TWISTCLIP</a></div></body></html>"""


@app.get("/api/docs", include_in_schema=False)
def api_docs(request: Request):
    from fastapi.openapi.docs import get_swagger_ui_html
    from fastapi.responses import HTMLResponse

    ticket = request.query_params.get("ticket") or ""
    if ticket:
        if not _docs_take_ticket(request, ticket):
            return HTMLResponse(DOCS_DENIED, status_code=403)
        target = RedirectResponse(url="/api/docs", status_code=303)
        target.set_cookie(
            "twistclip_docs",
            getattr(request.app.state, "docs_token", ""),
            httponly=True,
            samesite="strict",
            path="/api",
            max_age=60 * 60 * 12,
        )
        return target

    if not _docs_ok(request):
        return HTMLResponse(DOCS_DENIED, status_code=403)

    base = get_swagger_ui_html(
        openapi_url="/api/openapi.json",
        title="TWISTCLIP API",
        swagger_js_url="/static/swagger-ui/swagger-ui-bundle.js",
        swagger_css_url="/static/swagger-ui/swagger-ui.css",
        swagger_ui_parameters={
            "defaultModelsExpandDepth": -1,
            "docExpansion": "none",
            "filter": True,
            "tryItOutEnabled": False,
            "displayRequestDuration": True,
        },
    )
    html = base.body.decode("utf-8")
    header = (
        '<header class="tc-head"><div class="tc-brand">'
        '<span class="tc-mark">twist<b>clip</b></span>'
        '<span class="tc-tag">API reference</span></div>'
        f'<div class="tc-badges"><span class="tc-badge">Local only</span>'
        f'<span class="tc-badge dim">v{ENGINE_VERSION}</span></div></header>'
        '<p class="tc-note"><b>Private to this computer.</b> Writes need the header '
        '<code>x-twistclip: 1</code>. Foreign origins are refused. Do not expose this port '
        'to the internet.</p>'
    )
    html = html.replace("<div id=\"swagger-ui\">", header + '<div id="swagger-ui">', 1)
    html = html.replace("</head>", f"<style>{DOCS_CSS}</style></head>", 1)
    html = html.replace("https://fastapi.tiangolo.com/img/favicon.png", "/favicon.svg")
    import base64
    import hashlib
    import re as _re

    hashes = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"
        for script in _re.findall(r"<script>(.*?)</script>", html, _re.S)
    )
    return HTMLResponse(
        html,
        headers={
            "cache-control": "no-store",
            "content-security-policy": (
                f"default-src 'self'; script-src 'self' {hashes}; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
            ),
        },
    )


@app.middleware("http")
async def guard(request: Request, call_next):
    request_id = uuid.uuid4().hex[:12]
    host_header = request.headers.get("host", "")
    host = _host_of(host_header)
    from_phone = request.scope.get(phone.FLAG) is True

    allowed = request.app.state.allowed_hosts if hasattr(request.app.state, "allowed_hosts") else _allowed_hosts()
    check_host = request.url.path.startswith("/api/") or request.url.path.startswith("/callback")
    if check_host and host not in allowed and not from_phone:
        return JSONResponse(
            status_code=421,
            content={
                "code": "host_not_allowed",
                "message": f"Host {host_header!r} is not allowed. This service is loopback-only by default.",
                "retryable": False,
                "request_id": request_id,
            },
        )

    # Desktop mode: a per-launch token from the shell. The shell injects it on
    # every request in its own session; a local process that finds the port
    # without the token is refused here.
    desktop_token = getattr(request.app.state, "desktop_token", "") or _desktop_token()
    if desktop_token and not from_phone and request.url.path.startswith("/api/") and request.method != "OPTIONS":
        supplied = request.headers.get("authorization", "")
        supplied = supplied[7:].strip() if supplied[:7].lower() == "bearer " else ""
        if not secrets.compare_digest(supplied, desktop_token):
            return JSONResponse(
                status_code=401,
                content={
                    "code": "unauthorised",
                    "message": "This engine runs for the desktop app. Start a request with its token.",
                    "retryable": False,
                    "request_id": request_id,
                },
            )

    if request.url.path == "/api/openapi.json" and not _docs_ok(request):
        return JSONResponse(
            status_code=403,
            content={
                "code": "docs_locked",
                "message": "The API schema opens only from the app. Go to Agents and press Open API docs.",
                "retryable": False,
                "request_id": request_id,
            },
        )

    if request.method in MUTATING:
        origin = request.headers.get("origin")
        desktop_call = bool(desktop_token and origin and origin.rstrip("/") == DESKTOP_ORIGIN)
        fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        # Modern browsers label the initiator even when they omit Origin (for
        # example some form posts). Refuse cross-site / sibling-site writes.
        if fetch_site in {"cross-site", "same-site"} and not desktop_call:
            return JSONResponse(
                status_code=403,
                content={
                    "code": "cross_origin",
                    "message": "Cross-origin writes are not accepted.",
                    "retryable": False,
                    "request_id": request_id,
                },
            )
        if origin:
            try:
                origin_scheme = urlparse(origin).scheme.lower()
            except ValueError:
                origin_scheme = ""
            origin_ok = origin_scheme in {"http", "https"} or desktop_call
            same_host = desktop_call or _host_of(origin) == host
            if not same_host or not origin_ok:
                return JSONResponse(
                    status_code=403,
                    content={
                        "code": "cross_origin",
                        "message": "Cross-origin writes are not accepted.",
                        "retryable": False,
                        "request_id": request_id,
                    },
                )
            if request.headers.get("x-twistclip") != "1":
                return JSONResponse(
                    status_code=403,
                    content={
                        "code": "missing_csrf_header",
                        "message": "Mutating requests from a browser must send x-twistclip: 1.",
                        "retryable": False,
                        "request_id": request_id,
                    },
                )

    started = time.perf_counter()
    response = await call_next(request)
    if not request.url.path.startswith("/static"):
        # The live log page shows these lines. They are the backbone of it: a
        # failing request is visible there even when the UI only sees a toast.
        logs.get_logger().info(
            "%s %s %s · %d ms",
            request.method,
            request.url.path,
            response.status_code,
            round((time.perf_counter() - started) * 1000),
        )
    response.headers["x-request-id"] = request_id
    if request.url.path in {"/api/v1/settings", "/api/openapi.json"}:
        response.headers["cache-control"] = "no-store"
    elif request.url.path == "/" or (request.url.path.startswith("/static/") and request.url.path.endswith((".js", ".css"))):
        # The app shell is edited in place; force revalidation so a stale JS
        # bundle can never hide a new button or fix.
        response.headers["cache-control"] = "no-cache"
    response.headers["x-content-type-options"] = "nosniff"
    response.headers["referrer-policy"] = "no-referrer"
    response.headers["x-frame-options"] = "DENY"
    if not request.url.path.startswith("/api/"):
        response.headers["content-security-policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "media-src 'self' blob:; "
            "connect-src 'self'; "
            "object-src 'none'; "
            "base-uri 'none'; "
            "frame-ancestors 'none'"
        )
    return response


@app.exception_handler(TwistclipError)
async def twistclip_error(request: Request, exc: TwistclipError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            **exc.to_dict(),
            "request_id": request.headers.get("x-request-id"),
        },
    )


def _validation_detail(errors: list[dict[str, object]]) -> list[dict[str, object]]:
    """Make pydantic's error list JSON-safe.

    Custom validators put the raised exception object in ``ctx``, which the
    default JSON encoder cannot serialise. Clients only need the message.
    """
    out: list[dict[str, object]] = []
    for err in errors[:8]:
        item = dict(err)
        ctx = item.get("ctx")
        if isinstance(ctx, dict):
            item["ctx"] = {str(key): str(value) for key, value in ctx.items()}
        try:
            json.dumps(item)
        except (TypeError, ValueError):
            item.pop("input", None)
            item.pop("ctx", None)
        out.append(item)
    return out


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={
            "code": "invalid_request",
            "message": "The request body did not validate.",
            "retryable": False,
            "detail": _validation_detail(list(exc.errors())),
        },
    )


app.include_router(router, prefix="/api/v1")

if _desktop_token():
    # Registered last so it is the outermost layer: a CORS preflight is answered
    # before the token check, which is correct — the preflight carries no token
    # by definition, and the real request that follows is still token-checked.
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[DESKTOP_ORIGIN],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["authorization", "content-type", "x-twistclip", "x-request-id"],
        expose_headers=["x-request-id", "content-length", "content-range", "accept-ranges"],
        max_age=600,
    )


if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def shell() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


    def _sign_in_page(title, message, status=200, home="", script=""):
        import html

        from fastapi.responses import HTMLResponse

        LOGO = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64' width='64' height='64'>"
                "<circle cx='32' cy='32' r='28' fill='#FFFFFF'/>"
                "<path d='M25 23L43 32L25 41Z' fill='#0A0A0A' stroke='#0A0A0A' stroke-width='3' "
                "stroke-linejoin='round'/>"
                "<path d='M2 41C22 58 40 6 62 23' fill='none' stroke='#0A0A0A' stroke-width='4'/>"
                "</svg>")

        title = html.escape(str(title))
        message = html.escape(str(message))
        # The script closes the tab. When the browser does not allow that, the link opens TWISTCLIP.
        # The desktop app has its own window, so there the button only closes.
        link = f" href='{html.escape(home)}'" if home else " role='button' tabindex='0'"
        return HTMLResponse(
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>" + title + " - TWISTCLIP</title>"
            "<style>*{box-sizing:border-box}body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
            "font-family:-apple-system,'Segoe UI',Roboto,sans-serif;background:#000;color:#fff}"
            ".card{width:min(400px,92vw);background:#0a0a0a;border:1px solid #2a2a2a;border-radius:16px;"
            "padding:40px 28px;text-align:center}"
            ".logo{margin:0 auto 20px;display:block}"
            "h1{margin:0 0 8px;font-size:20px;font-weight:600}p{margin:0 0 24px;color:#9a9a9a;font-size:14px;line-height:1.5}"
            "a{display:block;padding:13px 18px;border-radius:10px;background:#fff;color:#0a0a0a;font-size:14px;font-weight:600;"
            "text-decoration:none;cursor:pointer}a:hover{background:#e4e4e4}a:focus-visible{outline:2px solid #fff;outline-offset:3px}"
            "</style></head><body><div class='card'>"
            + LOGO +
            "<h1>" + title + "</h1><p id='says'>" + message + "</p>"
            "<a id='back'" + link + ">Close and go back to TWISTCLIP</a>"
            "</div><script src='/static/signed-in.js'></script>"
            + (f"<script src='/static/{script}'></script>" if script else "") +
            "</body></html>",
            status_code=status,
        )

    @app.get("/callback/account/", include_in_schema=False)
    @app.get("/callback/account", include_in_schema=False)
    def account_callback(request: Request):
        """twistclip.site sends the person back here. The page itself passes on who signed in."""
        desktop = getattr(request.app.state, "desktop_token", "") or _desktop_token()
        home = "" if desktop else f"http://localhost:{request.url.port or settings.get().port}/#/settings/account"
        return _sign_in_page("One moment", "TwistClip is finishing your sign-in.", home=home, script="account-done.js")

    @app.post("/callback/account/", include_in_schema=False)
    def account_finish(body: dict):
        try:
            return account.finish(body.get("state"), body.get("name"), body.get("email"))
        except (account.AccountError, settings.SettingsError) as exc:
            return JSONResponse(status_code=400, content={"code": "sign_in_failed", "message": str(exc)})

    @app.get("/callback/{platform}/", include_in_schema=False)
    @app.get("/callback/{platform}", include_in_schema=False)
    def direct_callback(request: Request, platform: str):
        """YouTube and TikTok send the person back here after signing in."""
        from twistclip import settings
        from twistclip.publish import direct

        desktop = getattr(request.app.state, "desktop_token", "") or _desktop_token()
        home = "" if desktop else f"http://localhost:{request.url.port or settings.get().port}/#/social"
        page = functools.partial(_sign_in_page, home=home)
        if platform not in direct.NAMES:
            return page("Page not found", "Go back to TWISTCLIP and connect again.", status=404)
        name = direct.NAMES[platform]
        asked = request.query_params
        if asked.get("error"):
            why = asked.get("error_description") or asked["error"].replace("_", " ")
            if asked["error"] == "access_denied":
                why = f"The sign-in was cancelled, or {name} did not allow this account. Connect again to retry."
            return page(f"{name} was not connected", why, status=400)
        if not asked.get("code"):
            return page(f"{name} was not connected", f"{name} did not finish the sign-in. Connect again.", status=400)
        try:
            account = direct.finish_sign_in(platform, asked["code"], asked.get("state") or "")
        except (direct.DirectError, settings.SettingsError) as exc:
            logs.get_logger().warning("%s sign-in failed: %s", name, exc)
            return page(f"{name} was not connected", str(exc), status=400)
        return page(f"{name} is connected", f"Signed in as {account}. You can post to it now.")

@app.get("/api/v1/entitlements", include_in_schema=False)
def entitlements() -> dict[str, object]:
    return for_plan(settings.get().default_plan).as_dict()
