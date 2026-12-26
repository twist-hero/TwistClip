"""Use TwistClip from a phone when you are not at home.

This is a second door next to the Wi-Fi one in ``phone.py``. It listens on this
computer only. Tailscale Funnel carries an https address to it, so nothing has to be
opened on the router, and the relay in between cannot read what passes.

Because that address can be reached by anybody, getting in takes more than at home:

* it stays off until the owner sets a password and switches it on;
* a phone is added with a one-time link shown on the computer, plus the password.
  A device that was never added is not even asked for a password;
* an added phone gives the password again every 30 days, and after a password change;
* a phone may use the same short list of pages and actions as at home, nothing else.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool

from apps.api import phone
from apps.api.phone import Receive, Scope, Send
from twistclip import logs, settings
from twistclip.domain.errors import ValidationError

COOKIE = "__Host-twistclip"
PORTS = range(8100, 8110)
LINK_LIFE = 600
LINK_TRIES = 8
SIGNED_IN = 30 * 24 * 3600
DEVICE_LIFE = 365 * 24 * 3600
PASSWORD_MIN = 10
PASSWORD_MAX = 200
PASSWORD_TRIES = 5
PASSWORD_WAIT = 15 * 60
RETRY_AFTER = 15
_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.ts\.net")
_ALLOW_LINK = re.compile(r"https://login\.tailscale\.com/[\w./?=&%-]+")


# --------------------------------------------------------------------------- #
# The password. Only a salted scrypt hash is stored.


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=1, maxmem=2**26, dklen=32)


class Config:
    """What the owner chose: the password hash, and whether the door should be open."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    @staticmethod
    def _path() -> Path:
        return settings.get().data_dir / "away.json"

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self._path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _change(self, **values: Any) -> None:
        with self._lock:
            data = {**self._read(), **values}
            path = self._path()
            path.parent.mkdir(parents=True, exist_ok=True)
            draft = path.with_suffix(".tmp")
            draft.write_text(json.dumps(data), encoding="utf-8")
            os.replace(draft, path)

    @property
    def wanted(self) -> bool:
        return self._read().get("on") is True

    def want(self, on: bool) -> None:
        self._change(on=on)

    def has_password(self) -> bool:
        data = self._read()
        return isinstance(data.get("salt"), str) and isinstance(data.get("hash"), str)

    def set_password(self, password: str) -> None:
        if not isinstance(password, str) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
            raise ValidationError(f"Use a password of at least {PASSWORD_MIN} characters.", code="weak_password")
        if len(set(password)) < 5:
            raise ValidationError("That password is too easy to guess. Mix different letters or words.", code="weak_password")
        salt = secrets.token_bytes(16)
        self._change(salt=salt.hex(), hash=_scrypt(password, salt).hex())

    def is_password(self, password: str) -> bool:
        data = self._read()
        try:
            salt, right = bytes.fromhex(data["salt"]), bytes.fromhex(data["hash"])
        except (KeyError, TypeError, ValueError):
            return False
        if not password or len(password) > PASSWORD_MAX:
            return False
        return secrets.compare_digest(_scrypt(password, salt), right)


# --------------------------------------------------------------------------- #
# Phones that were added


class AwayDevices(phone.Devices):
    FILE = "away-phones.json"
    LIFE = DEVICE_LIFE

    def _find(self, rows: list[dict[str, Any]], token: str) -> dict[str, Any] | None:
        given = phone._hash(token)
        return next((r for r in rows if secrets.compare_digest(r["key"], given)), None)

    def signed_in(self, token: str) -> bool:
        with self._lock:
            row = self._find(self._read(), token)
        return row is not None and time.time() - float(row.get("signed_in") or 0) < SIGNED_IN

    def sign_in(self, token: str) -> None:
        with self._lock:
            rows = self._read()
            if row := self._find(rows, token):
                row.update(signed_in=time.time(), tries=0, blocked_until=0)
                self._write(rows)

    def may_try(self, token: str) -> bool:
        """Counts one password try for this phone. False while it has to wait."""
        now = time.time()
        with self._lock:
            rows = self._read()
            row = self._find(rows, token)
            if row is None or float(row.get("blocked_until") or 0) > now:
                return False
            row["tries"] = int(row.get("tries") or 0) + 1
            if row["tries"] >= PASSWORD_TRIES:
                row.update(tries=0, blocked_until=now + PASSWORD_WAIT)
            self._write(rows)
        return True

    def sign_out_all(self) -> None:
        with self._lock:
            rows = self._read()
            for row in rows:
                row["signed_in"] = 0
            self._write(rows)


# --------------------------------------------------------------------------- #
# Tailscale


def find_tailscale() -> str:
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
        if base and (exe := Path(base) / "Tailscale" / "tailscale.exe").is_file():
            return str(exe)
    on_mac = Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale")
    return shutil.which("tailscale") or (str(on_mac) if on_mac.is_file() else "")


def _quiet() -> dict[str, Any]:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def tailscale_state() -> tuple[str, str]:
    """("missing" | "signed_out" | "ready", this computer's https name)."""
    exe = find_tailscale()
    if not exe:
        return "missing", ""
    try:
        done = subprocess.run([exe, "status", "--json"], capture_output=True, timeout=10, stdin=subprocess.DEVNULL, **_quiet())
        data = json.loads(done.stdout)
        name = str((data.get("Self") or {}).get("DNSName") or "").rstrip(".").lower()
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return "signed_out", ""
    if data.get("BackendState") != "Running" or not _HOST.fullmatch(name):
        return "signed_out", ""
    return "ready", name


def _tie_to_us(process: subprocess.Popen[str]) -> Any:
    """Windows ends the helper when TwistClip ends, even after a crash, so the address never outlives the app."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", wintypes.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD),
                    ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel32.CreateJobObjectW(None, None)
    info = Extended()
    info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = (job and kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
          and kernel32.AssignProcessToJobObject(job, int(process._handle)))  # type: ignore[attr-defined]
    if not ok:
        if job:
            kernel32.CloseHandle(job)
        raise OSError("The connection helper could not be tied to TwistClip.")
    return lambda: kernel32.CloseHandle(job)


class Funnel:
    """Runs ``tailscale funnel`` in the foreground: when that process ends, the address closes."""

    def __init__(self) -> None:
        self.state = "off"  # off, starting, allow, on, waiting
        self.allow_url = ""
        self.message = ""
        self._stop = threading.Event()
        self._process: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None

    def start(self, exe: str, port: int) -> None:
        self.stop()
        self._stop = threading.Event()
        self.state, self.message, self.allow_url = "starting", "", ""
        self._thread = threading.Thread(target=self._keep, args=(exe, port, self._stop), name="away-funnel", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        process, thread = self._process, self._thread
        if process and process.poll() is None:
            process.terminate()
        if thread and thread is not threading.current_thread():
            thread.join(8)
        self._process = self._thread = None
        self.state, self.allow_url = "off", ""

    def _keep(self, exe: str, port: int, stop: threading.Event) -> None:
        while not stop.is_set():
            self._once(exe, port, stop)
            if stop.is_set():
                return
            # The internet went away or Tailscale restarted. Try again by itself.
            self.state, self.allow_url = "waiting", ""
            stop.wait(RETRY_AFTER)

    def _once(self, exe: str, port: int, stop: threading.Event) -> None:
        release = None
        last = ""
        process = None
        try:
            process = subprocess.Popen(
                [exe, "funnel", f"http://127.0.0.1:{port}"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **_quiet())
            self._process = process
            release = _tie_to_us(process)
            if stop.is_set():
                return
            assert process.stdout is not None
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                last = line
                if link := _ALLOW_LINK.search(line):
                    self.state, self.allow_url = "allow", link.group(0)
                elif "available on the internet" in line.lower():
                    self.state, self.allow_url, self.message = "on", "", ""
                    logs.get_logger().info("Away access is on")
        except OSError as exc:
            last = str(exc)
        finally:
            if process is not None:
                if process.poll() is None:
                    process.kill()
                process.wait(5)
                if process.stdout:
                    process.stdout.close()
            if release:
                release()
        if not stop.is_set():
            self.message = last[:300]
            logs.get_logger().warning("Away access stopped: %s", last[:300])


# --------------------------------------------------------------------------- #
# The door


class AwayDoor:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._link_lock = threading.Lock()
        self.config = Config()
        self.devices = AwayDevices()
        self.funnel = Funnel()
        self.host = ""
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._link = ""
        self._link_ends = 0.0
        self._tries = 0
        self._ended = threading.Event()
        self._seen: tuple[float, tuple[str, str]] = (0.0, ("missing", ""))

    @property
    def netloc(self) -> str:
        return self.host

    @property
    def origin(self) -> str:
        return f"https://{self.host}"

    def is_open(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and self._server is not None)

    def _tailscale(self, fresh: bool = False) -> tuple[str, str]:
        at, state = self._seen
        if fresh or time.monotonic() - at > 5 or not at:
            state = tailscale_state()
            self._seen = (time.monotonic(), state)
        return state

    # ---- the one-time link ------------------------------------------------

    def new_link(self) -> None:
        with self._link_lock:
            self._link = secrets.token_urlsafe(32)
            self._link_ends = time.time() + LINK_LIFE
            self._tries = 0

    def _live_link(self) -> str:
        if self._link and time.time() > self._link_ends:
            self._link = ""
        return self._link

    def link_works(self, given: str) -> bool:
        """Counts one try. Checked before the password, so a stranger learns nothing about it."""
        with self._link_lock:
            live = self._live_link()
            if not live or not secrets.compare_digest(given.encode("utf-8"), live.encode("utf-8")):
                return False
            self._tries += 1
            if self._tries > LINK_TRIES:
                self._link = ""
                logs.get_logger().warning("Adding a phone stopped after %d wrong passwords", LINK_TRIES)
                return False
            return True

    def use_link(self, given: str) -> bool:
        with self._link_lock:
            live = self._live_link()
            if not live or not secrets.compare_digest(given.encode("utf-8"), live.encode("utf-8")):
                return False
            self._link = ""
            return True

    # ---- on the computer ---------------------------------------------------

    def status(self) -> dict[str, Any]:
        tool, name = self._tailscale()
        with self._lock:
            on = self.is_open()
            with self._link_lock:
                link = self._live_link() if on and self.funnel.state == "on" else ""
                left = max(0, int(self._link_ends - time.time())) if link else 0
            return {
                "tool": tool,
                "has_password": self.config.has_password(),
                "state": self.funnel.state if on else "off",
                "allow_url": self.funnel.allow_url if on else "",
                "message": self.funnel.message if on else "",
                "url": f"{self.origin}/" if on else "",
                "moved": bool(on and name and name != self.host),
                "link": f"{self.origin}/#add={link}" if link else "",
                "link_seconds": left,
                "phones": self.devices.list(),
            }

    def set_password(self, password: str) -> None:
        self.config.set_password(password)
        self.devices.sign_out_all()
        with self._link_lock:
            self._link = ""

    def start(self, app: Any) -> None:
        with self._lock:
            if not self.config.has_password():
                raise ValidationError("Choose a password first.", code="no_password")
            tool, name = self._tailscale(fresh=True)
            if tool == "missing":
                raise ValidationError("Install Tailscale on this computer first.", code="no_tailscale")
            if tool != "ready":
                raise ValidationError("Open Tailscale on this computer and sign in first.", code="tailscale_signed_out")
            self._close()
            sock = phone.bind("127.0.0.1", PORTS)
            port = sock.getsockname()[1]
            self.host = name
            self._server, self._thread = phone.serve(AwayGate(app, self), sock, "away-door")
            self.funnel.start(find_tailscale(), port)
            self.config.want(True)

    def resume(self, app: Any) -> None:
        """Open again after a restart, when the owner left it on."""
        if not self.config.wanted:
            return
        self._ended.clear()
        for wait in (0, 10, 30, 60, 120):
            if self._ended.wait(wait) or not self.config.wanted or self.is_open():
                return
            try:
                return self.start(app)
            except ValidationError as exc:
                # Right after Windows starts, Tailscale can need a moment.
                logs.get_logger().warning("Away access is not back yet: %s", exc)

    def _close(self) -> None:
        self.funnel.stop()
        server, thread = self._server, self._thread
        self._server = self._thread = None
        with self._link_lock:
            self._link = ""
        phone.halt(server, thread)

    def stop(self, *, forget: bool = True) -> None:
        self._ended.set()
        with self._lock:
            if forget:
                self.config.want(False)
            self._close()


door = AwayDoor()


# --------------------------------------------------------------------------- #
# The gate


class AwayGate(phone.PhoneGate):
    door: AwayDoor
    cookie = COOKIE

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        keep = b"private, no-cache" if scope.get("path", "").startswith("/static/") else b"private, no-store"

        async def private(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                # Nothing on this address may be stored by a server on the way, or listed by a search engine.
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                message = {**message, "headers": [
                    *headers, (b"cache-control", keep), (b"x-robots-tag", b"noindex, nofollow"),
                    (b"strict-transport-security", b"max-age=31536000"),
                ]}
            await send(message)

        await super().__call__(scope, receive, private)

    async def _entrance(self, scope: Scope, receive: Receive, send: Send) -> bool:
        path, method = scope["path"], scope["method"]
        token = self._token(scope)
        known = self.door.devices.knows(token)
        if method == "POST" and path == "/phone/pair":
            await self._add(scope, receive, send)
            return True
        if method == "POST" and path == "/phone/login" and known:
            await self._login(token, receive, send)
            return True
        if known and self.door.devices.signed_in(token):
            return False
        if method == "GET" and path == "/":
            page = LOGIN_PAGE if known else ADD_PAGE
            await phone._answer(send, 200, page, "text/html; charset=utf-8", [(b"content-security-policy", PAGE_CSP)])
        else:
            await phone._refuse(send, 401, "phone_not_paired", "Sign in to TwistClip again.")
        return True

    @staticmethod
    async def _fields(receive: Receive, *names: str) -> list[str] | None:
        try:
            data = json.loads(await phone._read_body(receive, 4096))
            values = [data[n] for n in names]
        except (phone._TooBig, ValueError, KeyError, TypeError, RecursionError):
            return None
        return values if all(isinstance(v, str) for v in values) else None

    async def _add(self, scope: Scope, receive: Receive, send: Send) -> None:
        fields = await self._fields(receive, "link", "password")
        if fields is None:
            return await phone._refuse(send, 400, "invalid_request", "Type your password.")
        link, password = fields
        if not self.door.link_works(link):
            return await phone._refuse(send, 403, "old_link", "This code is used or too old. Make a new one on your computer and scan it again.")
        if not await run_in_threadpool(self.door.config.is_password, password):
            return await phone._refuse(send, 403, "wrong_password", "That password is not right. It is the one you chose on your computer.")
        if not self.door.use_link(link):
            return await phone._refuse(send, 403, "old_link", "This code is used or too old. Make a new one on your computer and scan it again.")
        name = phone.device_name(phone._header(scope, "user-agent"))
        token = self.door.devices.add(name)
        self.door.devices.sign_in(token)
        logs.get_logger().info("A phone was added for away use: %s", name)
        cookie = f"{COOKIE}={token}; Path=/; Max-Age={DEVICE_LIFE}; Secure; HttpOnly; SameSite=Lax"
        await phone._answer(send, 200, b'{"ok": true}', "application/json", [(b"set-cookie", cookie.encode())])

    async def _login(self, token: str, receive: Receive, send: Send) -> None:
        fields = await self._fields(receive, "password")
        if fields is None:
            return await phone._refuse(send, 400, "invalid_request", "Type your password.")
        if not self.door.devices.may_try(token):
            return await phone._refuse(send, 429, "wait", "Too many wrong passwords. Wait 15 minutes, then try again.")
        if not await run_in_threadpool(self.door.config.is_password, fields[0]):
            return await phone._refuse(send, 403, "wrong_password", "That password is not right. It is the one you chose on your computer.")
        self.door.devices.sign_in(token)
        await phone._answer(send, 200, b'{"ok": true}', "application/json")


# --------------------------------------------------------------------------- #
# The page before the app


_SCRIPT = """
const form = document.querySelector("form"), box = document.querySelector("input"), go = document.querySelector("button"),
  says = document.getElementById("says"), adding = document.body.dataset.mode === "add";
const link = (/^#add=([\\w-]{20,100})$/.exec(location.hash) || [])[1];
if (location.hash) history.replaceState(null, "", "/");
if (adding && !link) { form.hidden = true; document.getElementById("none").hidden = false; document.getElementById("lead").hidden = true; }
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!box.value) return;
  go.disabled = true; says.textContent = "Signing in...";
  try {
    const res = await fetch(adding ? "/phone/pair" : "/phone/login", { method: "POST",
      body: JSON.stringify(adding ? { link, password: box.value } : { password: box.value }),
      headers: { "content-type": "application/json", "x-twistclip": "1" } });
    if (res.ok) { location.replace("/"); return; }
    says.textContent = (await res.json()).message;
  } catch { says.textContent = "Your computer did not answer. Check that it is on, online and has TwistClip open."; }
  go.disabled = false;
});
"""

_STYLE = phone._PAIR_STYLE.replace("text-align:center;\nfont-size:24px;letter-spacing:.18em;text-transform:uppercase", "padding:0 16px;font-size:18px")


def _page(mode: str, title: str, lead: str) -> bytes:
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'><meta name='robots' content='noindex'><title>TwistClip</title>"
        f"<style>{_STYLE}</style></head><body data-mode='{mode}'><main>{phone.LOGO}"
        f"<h1>{title}</h1><p id='lead'>{lead}</p>"
        "<p id='none' hidden>This phone is not added yet. On your computer, open TwistClip, choose Use on your phone, then Add a phone, and scan the code you see.</p>"
        "<form><label for='password'>Password</label>"
        "<input id='password' type='password' autocomplete='current-password' maxlength='200'>"
        "<button type='submit'>Sign in</button></form><p id='says' role='status'></p></main>"
        f"<script>{_SCRIPT}</script></body></html>"
    ).encode()


ADD_PAGE = _page("add", "Add this phone", "Type the password you chose for TwistClip on your computer.")
LOGIN_PAGE = _page("login", "Welcome back", "Type your TwistClip password to sign in.")
PAGE_CSP = (
    f"default-src 'none'; script-src {phone._csp_hash(_SCRIPT)}; style-src {phone._csp_hash(_STYLE)}; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
).encode()
