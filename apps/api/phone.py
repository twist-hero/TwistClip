"""Use TwistClip from a phone on the same Wi-Fi.

The engine itself still answers on this computer only. This module opens a second,
separate door on the computer's Wi-Fi address, and only while the owner has it
switched on:

* it is off when TwistClip starts, and closes when TwistClip stops;
* a phone must be paired first, with a one-time code shown on the computer;
* a paired phone may use the listed pages and actions and nothing else. Keys,
  posting, settings, logs and agents stay on the computer;
* a phone can never name a file on the computer.

``PhoneGate`` enforces all of that in front of the normal app, so a new route is
closed to phones until somebody adds it to the lists below.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from twistclip import logs, settings
from twistclip.domain.errors import NotFound, ValidationError

FLAG = "twistclip.phone"
COOKIE = "twistclip_phone"
PORTS = range(8090, 8100)
CODE_LIFE = 600
CODE_TRIES = 8
CODE_LETTERS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
DEVICE_LIFE = 90 * 24 * 3600
MAX_DEVICES = 20
MAX_BODY = 2 * 1024 * 1024

# --------------------------------------------------------------------------- #
# This computer's address on the Wi-Fi


_HOME_NETWORKS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def _is_home_address(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return ip.version == 4 and any(ip in net for net in _HOME_NETWORKS)


def addresses() -> list[str]:
    """Home-network addresses of this computer, the most likely one first."""
    found: list[str] = []
    # Connecting a UDP socket sends nothing. It only asks Windows which address it would use.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            found.append(probe.getsockname()[0])
        except OSError:
            pass
    try:
        found += [str(info[4][0]) for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return [a for a in dict.fromkeys(found) if _is_home_address(a)]


# --------------------------------------------------------------------------- #
# Phones that are paired


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def device_name(user_agent: str) -> str:
    for word, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"),
                       ("Macintosh", "iPad or Mac"), ("Windows", "Windows computer")):
        if word in user_agent:
            return name
    return "Phone"


class Devices:
    """Paired phones, kept in the data folder. Only a hash of each key is stored."""

    FILE = "phones.json"
    LIFE = DEVICE_LIFE

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _path(self) -> Path:
        return settings.get().data_dir / self.FILE

    def _read(self) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self._path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(rows, list):
            return []
        oldest = time.time() - self.LIFE
        return [
            r for r in rows
            if isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("key"), str)
            and isinstance(r.get("paired_at"), (int, float)) and r["paired_at"] > oldest
        ]

    def _write(self, rows: list[dict[str, Any]]) -> None:
        path = self._path()
        path.parent.mkdir(parents=True, exist_ok=True)
        draft = path.with_suffix(".tmp")
        draft.write_text(json.dumps(rows), encoding="utf-8")
        os.replace(draft, path)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._read()
        return [{"id": r["id"], "name": str(r.get("name") or "Phone"), "paired_at": int(r["paired_at"]),
                 "last_seen": int(r.get("last_seen") or r["paired_at"])} for r in rows]

    def add(self, name: str) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            rows = self._read()
            rows.append({"id": secrets.token_hex(6), "name": name, "key": _hash(token), "paired_at": now, "last_seen": now})
            self._write(rows[-MAX_DEVICES:])
        return token

    def remove(self, device_id: str) -> None:
        with self._lock:
            rows = self._read()
            left = [r for r in rows if r["id"] != device_id]
            if len(left) == len(rows):
                raise NotFound("That phone is not paired any more.", code="phone_not_found")
            self._write(left)

    def knows(self, token: str) -> bool:
        if not token:
            return False
        given = _hash(token)
        now = time.time()
        with self._lock:
            rows = self._read()
            match = next((r for r in rows if secrets.compare_digest(r["key"], given)), None)
            if match is None:
                return False
            if now - float(match.get("last_seen") or 0) > 300:
                match["last_seen"] = now
                try:
                    self._write(rows)
                except OSError:
                    pass
        return True


# --------------------------------------------------------------------------- #
# A small server of its own for a door


def bind(address: str, ports: range) -> socket.socket:
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Windows lets two programs share a port unless one asks for it alone.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((address, port))
            return sock
        except OSError:
            sock.close()
    raise ValidationError("Phone access could not start, because its ports are in use. Restart your computer and try again.",
                          code="phone_ports_busy")


def serve(gate: Any, sock: socket.socket, name: str) -> tuple[Any, threading.Thread]:
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(
        gate, log_config=None, access_log=False, lifespan="off", ws="none",
        proxy_headers=False, server_header=False, timeout_graceful_shutdown=2,
    ))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, name=name, daemon=True)
    thread.start()
    ends = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < ends:
        time.sleep(0.02)
    if not server.started:
        server.should_exit = True
        sock.close()
        raise ValidationError("Phone access could not start. Try again.", code="phone_failed")
    return server, thread


def halt(server: Any, thread: threading.Thread | None) -> None:
    if server is None or thread is None:
        return
    server.should_exit = True
    thread.join(6)
    if thread.is_alive():
        server.force_exit = True
        thread.join(4)


# --------------------------------------------------------------------------- #
# The door


class Door:
    """The second server, its address and the pairing code."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        # Its own lock: closing the door waits for a phone that is typing a code.
        self._code_lock = threading.Lock()
        self.devices = Devices()
        self.address = ""
        self.port = 0
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._code = ""
        self._code_ends = 0.0
        self._tries = 0

    @property
    def netloc(self) -> str:
        return f"{self.address}:{self.port}"

    @property
    def origin(self) -> str:
        return f"http://{self.netloc}"

    def is_open(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and self._server is not None)

    def new_code(self) -> None:
        with self._code_lock:
            self._code = "".join(secrets.choice(CODE_LETTERS) for _ in range(8))
            self._code_ends = time.time() + CODE_LIFE
            self._tries = 0

    def use_code(self, given: str) -> bool:
        """True once for the right code. It dies when used, when old, or after too many wrong tries."""
        given = re.sub(r"[\s-]", "", given).upper()
        with self._code_lock:
            if not self._code or time.time() > self._code_ends:
                self._code = ""
                return False
            if secrets.compare_digest(given.encode("utf-8"), self._code.encode("utf-8")):
                self._code = ""
                return True
            self._tries += 1
            if self._tries >= CODE_TRIES:
                self._code = ""
                logs.get_logger().warning("Phone pairing stopped after %d wrong codes", self._tries)
            return False

    def status(self) -> dict[str, Any]:
        with self._lock:
            on = self.is_open()
            found = addresses()
            with self._code_lock:
                left = int(self._code_ends - time.time()) if on and self._code else 0
                code = self._code if left > 0 else ""
            return {
                "on": on,
                "addresses": found,
                "address": self.address if on else (found[0] if found else ""),
                "url": f"http://{self.netloc}/" if on else "",
                "moved": on and self.address not in found,
                "code": code,
                "code_seconds": max(0, left),
                "phones": self.devices.list(),
            }

    def start(self, app: Any, address: str = "") -> None:
        with self._lock:
            found = addresses()
            if not found:
                raise ValidationError("This computer is not on a home network. Connect it to your Wi-Fi first.",
                                      code="no_wifi")
            address = address or found[0]
            if address not in found:
                raise ValidationError("That is not an address of this computer.", code="bad_address")
            if self.is_open():
                if address == self.address:
                    return
                self.stop()
            sock = bind(address, PORTS)
            self.address, self.port = address, sock.getsockname()[1]
            self._server, self._thread = serve(PhoneGate(app, self), sock, "phone-door")
            self.new_code()
            logs.get_logger().info("Phone access is on at %s", self.netloc)

    def stop(self) -> None:
        with self._lock:
            server, thread = self._server, self._thread
            self._server = self._thread = None
            with self._code_lock:
                self._code = ""
            if server is None or thread is None:
                return
            halt(server, thread)
            logs.get_logger().info("Phone access is off")


door = Door()


# --------------------------------------------------------------------------- #
# What a paired phone may do. Everything that is not here is refused.


_ID = r"[A-Za-z0-9_-]+"
_NAME = r"[^/\\]+"


def _rules(*lines: str) -> list[tuple[str, re.Pattern[str]]]:
    out = []
    for line in lines:
        method, path = line.split(" ", 1)
        path = path.replace("{id}", _ID).replace("{n}", r"\d+").replace("{name}", _NAME)
        out.append((method, re.compile("/api/v1" + path)))
    return out


JSON_RULES = _rules(
    "GET /(me|capabilities|entitlements)",
    "GET /projects",
    "GET /projects/{id}",
    "GET /projects/{id}/(auto-edit/file|frames/{n}|exports|exports/{name})",
    "GET /clips/{id}",
    "GET /clips/{id}/(explain|envelope|preview|captions|words|renders|poster)",
    "GET /sources/{id}/frames/{n}",
    "GET /files/{id}",
    "GET /exports",
    "GET /analytics/top-clips",
    "GET /assets(/{name})?",
    "GET /brand(/stamp)?",
    "GET /jobs",
    "GET /jobs/{id}(/events)?",
    "GET /(motion/engine|speech/install)",
    "GET /faceless/(catalog|images|videos)",
    "GET /faceless/(image|music|soundtrack)/{name}",
    "GET /faceless/videos/{id}(/file)?",
    "POST /uploads/parts",
    "POST /uploads/parts/{id}/finish",
    "DELETE /uploads/parts/{id}",
    "POST /projects(/batch)?",
    "PATCH /projects/{id}",
    "DELETE /projects/{id}",
    "POST /projects/{id}/(auto-edit|split|analyse|render|package|export-clips)",
    "PATCH /projects/{id}/clips/order",
    "PATCH /clips/{id}",
    "POST /clips/{id}/(render|split|post|captions/draft)",
    "PUT /clips/{id}/(captions|post)",
    "POST /look",
    "POST /jobs/{id}/(cancel|retry)",
    "DELETE /assets/{name}",
    "POST /faceless/(videos|image|ideas)",
    "POST /faceless/videos/{id}/scenes/{n}/(image|voice)",
    "DELETE /faceless/videos/{id}",
)
FILE_RULES = _rules("POST /(uploads|assets|faceless/music)")
PIECE_RULES = _rules("PUT /uploads/parts/{id}/{n}")


def _listed(rules: list[tuple[str, re.Pattern[str]]], method: str, path: str) -> bool:
    return any(m == method and rule.fullmatch(path) for m, rule in rules)


def _own_media(value: Any) -> bool:
    """A stored file the app itself offers: something in the asset or music folder, or the TwistClip logo."""
    if not isinstance(value, str) or value.startswith(("\\\\", "//", "\\/", "/\\")):
        return False
    from twistclip.media import branding

    cfg = settings.get()
    try:
        full = Path(os.path.abspath(value))
        if branding.default_logo() and full == Path(branding.default_logo()):
            return True
        for folder in (cfg.assets_dir, cfg.data_dir / "music"):
            # The first check reads nothing from disk, so a made-up network path is never opened.
            if Path(os.path.abspath(folder)) in full.parents and folder.resolve() in full.resolve().parents:
                return True
    except (OSError, ValueError):
        pass
    return False


def _pc_only_part(value: Any) -> bool:
    """True when a request body names a file on the computer or asks to post by itself."""
    if isinstance(value, list):
        return any(_pc_only_part(v) for v in value)
    if not isinstance(value, dict):
        return False
    for key, item in value.items():
        name = str(key).lower()
        if name in {"path", "paths"} and item:
            return True
        if (name == "asset" or name.endswith(("_path", "_asset"))) and item and not _own_media(item):
            return True
        if name == "schedule_mode" and item not in (None, "", "draft"):
            return True
        if _pc_only_part(item):
            return True
    return False


# --------------------------------------------------------------------------- #
# The gate


Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


class _TooBig(Exception):
    pass


async def _read_body(receive: Receive, limit: int) -> bytes:
    body = b""
    while True:
        message = await receive()
        if message["type"] != "http.request":
            raise _TooBig
        body += message.get("body", b"")
        if len(body) > limit:
            raise _TooBig
        if not message.get("more_body"):
            return body


def _header(scope: Scope, name: str) -> str:
    """One header. A repeated one counts as wrong, so nobody can hide a second value."""
    values = [v for k, v in scope["headers"] if k.lower() == name.encode()]
    return values[0].decode("latin-1").strip() if len(values) == 1 else ""


def _cookie(scope: Scope, name: str) -> str:
    for part in _header(scope, "cookie").split(";"):
        key, _, value = part.strip().partition("=")
        if key == name:
            return value
    return ""


async def _answer(send: Send, status: int, body: bytes, kind: str, extra: list[tuple[bytes, bytes]] | None = None) -> None:
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", kind.encode()), (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"), (b"x-frame-options", b"DENY"), *(extra or []),
    ]})
    await send({"type": "http.response.body", "body": body})


async def _refuse(send: Send, status: int, code: str, message: str) -> None:
    body = json.dumps({"code": code, "message": message, "retryable": False}).encode()
    await _answer(send, status, body, "application/json")


class PhoneGate:
    cookie = COOKIE

    def __init__(self, app: Any, door: Any) -> None:
        self.app = app
        self.door = door

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        path: str = scope["path"]
        method: str = scope["method"]
        netloc = self.door.netloc

        # A page that points its own name at this computer sends its own name here.
        if _header(scope, "host").lower() != netloc:
            return await _refuse(send, 421, "host_not_allowed", "Open TwistClip with the address shown on your computer.")
        if ".." in path or "\\" in path or "//" in path or "\x00" in path:
            return await _refuse(send, 404, "not_found", "Page not found.")
        writes = method not in {"GET", "HEAD"}
        if writes:
            origin = _header(scope, "origin").lower()
            sent = any(k.lower() == b"origin" for k, _ in scope["headers"])
            if (sent and origin != self.door.origin) or _header(scope, "x-twistclip") != "1":
                return await _refuse(send, 403, "cross_origin", "Cross-origin writes are not accepted.")

        if await self._entrance(scope, receive, send):
            return

        if not writes and (path in {"/", "/favicon.svg"} or path.startswith("/static/")):
            return await self._pass(scope, receive, send)
        if writes and _listed(FILE_RULES, method, path):
            if not _header(scope, "content-type").lower().startswith("multipart/form-data"):
                return await _refuse(send, 415, "bad_type", "Send a file.")
            return await self._pass(scope, receive, send)
        if writes and _listed(PIECE_RULES, method, path):
            if _header(scope, "content-type").lower() != "application/octet-stream":
                return await _refuse(send, 415, "bad_type", "Send a piece of a file.")
            return await self._pass(scope, receive, send)
        if not _listed(JSON_RULES, "GET" if method == "HEAD" else method, path):
            return await self._pc_only(send)
        if writes:
            try:
                body = await _read_body(receive, MAX_BODY)
                data = json.loads(body) if body else None
            except _TooBig:
                return await _refuse(send, 413, "too_large", "That is too large.")
            except (ValueError, RecursionError):
                return await _refuse(send, 400, "invalid_request", "The request could not be read.")
            if _pc_only_part(data):
                return await self._pc_only(send)
            receive = _replay(body, receive)
        await self._pass(scope, receive, send)

    def _token(self, scope: Scope) -> str:
        return _cookie(scope, self.cookie)

    async def _entrance(self, scope: Scope, receive: Receive, send: Send) -> bool:
        """Answers everybody who may not come in. False when this phone may."""
        path, method = scope["path"], scope["method"]
        if path == "/phone/pair" and method == "POST":
            await self._pair(scope, receive, send)
            return True
        if self.door.devices.knows(self._token(scope)):
            return False
        if method == "GET" and path == "/":
            await _answer(send, 200, PAIR_PAGE, "text/html; charset=utf-8", [(b"content-security-policy", PAIR_CSP)])
        else:
            await _refuse(send, 401, "phone_not_paired", "This phone is not connected to TwistClip any more.")
        return True

    async def _pass(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app({**scope, FLAG: True}, receive, send)

    @staticmethod
    async def _pc_only(send: Send) -> None:
        await _refuse(send, 403, "pc_only", "This part works on your computer only. Open TwistClip there to use it.")

    async def _pair(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            data = json.loads(await _read_body(receive, 1024))
            code = data["code"]
            if not isinstance(code, str):
                raise ValueError
        except (_TooBig, ValueError, KeyError, TypeError, RecursionError):
            return await _refuse(send, 400, "invalid_request", "Type the code shown on your computer.")
        if not self.door.use_code(code):
            return await _refuse(send, 403, "wrong_code", "That code is wrong or too old. Check it, or get a new code on your computer.")
        name = device_name(_header(scope, "user-agent"))
        token = self.door.devices.add(name)
        logs.get_logger().info("A phone was connected: %s", name)
        cookie = f"{COOKIE}={token}; Path=/; Max-Age={DEVICE_LIFE}; HttpOnly; SameSite=Lax"
        await _answer(send, 200, b'{"ok": true}', "application/json", [(b"set-cookie", cookie.encode())])


def _replay(body: bytes, receive: Receive) -> Receive:
    sent = False

    async def again() -> dict[str, Any]:
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return again


# --------------------------------------------------------------------------- #
# The page a new phone sees


_PAIR_SCRIPT = """
const form = document.querySelector("form"), box = document.querySelector("input"),
  says = document.getElementById("says"), go = document.querySelector("button");
async function pair(code) {
  go.disabled = true; says.textContent = "Connecting...";
  try {
    const res = await fetch("/phone/pair", { method: "POST", body: JSON.stringify({ code }),
      headers: { "content-type": "application/json", "x-twistclip": "1" } });
    if (res.ok) { location.replace("/"); return; }
    says.textContent = (await res.json()).message;
  } catch { says.textContent = "TwistClip did not answer. Check that it is open on your computer and that you are on the same Wi-Fi."; }
  go.disabled = false;
}
form.addEventListener("submit", (e) => { e.preventDefault(); if (box.value.trim()) pair(box.value); });
const scanned = /^#pair=([A-Za-z0-9]{8})$/.exec(location.hash);
if (location.hash) history.replaceState(null, "", "/");
if (scanned) { box.value = scanned[1]; pair(scanned[1]); }
"""

_PAIR_STYLE = """
*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;display:flex;align-items:center;justify-content:center;
padding:20px;background:#000;color:#fff;font-family:-apple-system,'Segoe UI',Roboto,sans-serif}
main{width:100%;max-width:380px;text-align:center}svg{display:block;margin:0 auto 20px}
h1{margin:0 0 8px;font-size:22px;font-weight:650}p{margin:0 0 22px;color:#a3a3a3;font-size:15px;line-height:1.5}
label{display:block;margin-bottom:8px;font-size:14px;color:#a3a3a3}
input{width:100%;height:56px;border:1px solid #3a3a3a;border-radius:12px;background:#0d0d0d;color:#fff;text-align:center;
font-size:24px;letter-spacing:.18em;text-transform:uppercase}
button{width:100%;height:50px;margin-top:12px;border:0;border-radius:12px;background:#fff;color:#0a0a0a;font-size:16px;font-weight:600}
button:disabled{opacity:.6}input:focus-visible,button:focus-visible{outline:2px solid #fff;outline-offset:3px}
#says{min-height:44px;margin:16px 0 0;color:#fff}
"""

LOGO = (
    "<svg viewBox='0 0 64 64' width='64' height='64' aria-hidden='true'><circle cx='32' cy='32' r='28' fill='#fff'/>"
    "<path d='M25 23L43 32L25 41Z' fill='#0a0a0a' stroke='#0a0a0a' stroke-width='3' stroke-linejoin='round'/>"
    "<path d='M2 41C22 58 40 6 62 23' fill='none' stroke='#0a0a0a' stroke-width='4'/></svg>"
)

PAIR_PAGE = (
    "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'><title>TwistClip</title>"
    f"<style>{_PAIR_STYLE}</style></head><body><main>"
    f"{LOGO}"
    "<h1>Connect this phone</h1><p>On your computer, open TwistClip and choose Use on your phone. Type the code you see there.</p>"
    "<form><label for='code'>Code from your computer</label>"
    "<input id='code' autocomplete='off' autocapitalize='characters' autocorrect='off' spellcheck='false' maxlength='9'>"
    "<button type='submit'>Connect</button></form><p id='says' role='status'></p></main>"
    f"<script>{_PAIR_SCRIPT}</script></body></html>"
).encode()


def _csp_hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


PAIR_CSP = (
    f"default-src 'none'; script-src {_csp_hash(_PAIR_SCRIPT)}; style-src {_csp_hash(_PAIR_STYLE)}; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
).encode()
