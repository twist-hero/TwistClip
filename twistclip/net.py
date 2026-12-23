"""Safety rules for everything TwistClip fetches from the internet.

Two things live here:

* A redirect handler that never carries a key to a different server. Python's
  own handler copies every header, ``Authorization`` included, to wherever the
  first server points.
* A small guard that yt-dlp and ffmpeg download through. A link is checked when
  it is pasted, but the page behind it can redirect somewhere else, or its name
  can start resolving to another address a second later. The guard looks at the
  address that is really being connected to, every time, and refuses anything
  that is not on the public internet.
"""

from __future__ import annotations

import ipaddress
import select
import socket
import socketserver
import threading
import urllib.request
from urllib.parse import urlsplit

_NAT64 = ipaddress.ip_network("64:ff9b::/96")

# --------------------------------------------------------------------------- #
# addresses
# --------------------------------------------------------------------------- #


def is_public_address(raw: str) -> bool:
    """True only for addresses on the open internet."""
    try:
        addr = ipaddress.ip_address(str(raw).partition("%")[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address):
        inner = addr.ipv4_mapped or addr.sixtofour
        if inner is None and addr in _NAT64:
            inner = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
        if inner is not None:
            addr = inner
    return addr.is_global and not addr.is_multicast and not addr.is_reserved


class PrivateAddress(OSError):
    """The host leads to this computer or to a private network."""


def public_addresses(host: str, port: int | None = None) -> list[tuple]:
    """Resolve a host. Raises PrivateAddress if any of its addresses is private."""
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not found or any(not is_public_address(info[4][0]) for info in found):
        raise PrivateAddress(f"{host} is on a private network")
    return found


# --------------------------------------------------------------------------- #
# redirects
# --------------------------------------------------------------------------- #

# Everything else (Authorization, x-api-key, cookies, ...) stays behind when a
# redirect leaves the server the request was meant for.
_HEADERS_THAT_MAY_TRAVEL = {"user-agent", "accept", "accept-language", "accept-encoding", "range"}


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    return scheme, (parts.hostname or "").lower(), parts.port or {"http": 80, "https": 443}.get(scheme)


class KeySafeRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and _origin(req.full_url) != _origin(newurl):
            new.headers = {k: v for k, v in new.headers.items() if k.lower() in _HEADERS_THAT_MAY_TRAVEL}
        return new


def install() -> None:
    """Make every ``urllib.request.urlopen`` in the app follow the rule above."""
    urllib.request.install_opener(urllib.request.build_opener(KeySafeRedirects()))


# --------------------------------------------------------------------------- #
# the download guard
# --------------------------------------------------------------------------- #

_CONNECT_TIMEOUT_S = 20
_IDLE_TIMEOUT_S = 180
_MAX_HEAD = 256 * 1024


class _GuardHandler(socketserver.BaseRequestHandler):
    server: "_GuardServer"

    def handle(self) -> None:
        client: socket.socket = self.request
        try:
            client.settimeout(_IDLE_TIMEOUT_S)
            head, rest = self._read_head(client)
            if head is None:
                return
            lines = head.split(b"\r\n")
            method, target, version = lines[0].decode("latin-1").split(" ", 2)
            tunnel = method.upper() == "CONNECT"
            parts = urlsplit(f"//{target}" if tunnel else target)
            host, port = parts.hostname, parts.port or (443 if tunnel else 80)
            if not host or not (tunnel or parts.scheme.lower() == "http"):
                self._refuse(client, 400, "Bad Request")
                return
        except (OSError, ValueError):
            return

        try:
            upstream = self.server.guard.connect(host, port)
        except PrivateAddress:
            self.server.guard.blocked.append(host)
            self._refuse(client, 403, "Forbidden")
            return
        except OSError:
            self._refuse(client, 502, "Bad Gateway")
            return

        with upstream:
            try:
                if tunnel:
                    client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                    if rest:
                        upstream.sendall(rest)
                else:
                    path = parts._replace(scheme="", netloc="", fragment="").geturl() or "/"
                    if not path.startswith("/"):
                        path = f"/{path}"
                    kept = [
                        line
                        for line in lines[1:]
                        if line.split(b":", 1)[0].strip().lower()
                        not in {b"connection", b"proxy-connection", b"proxy-authorization", b"keep-alive"}
                    ]
                    first = f"{method} {path} {version}".encode("latin-1")
                    # One request per connection, so a second request can never
                    # ride along to a server that was not checked for it.
                    upstream.sendall(b"\r\n".join([first, *kept, b"Connection: close"]) + b"\r\n\r\n" + rest)
                self._relay(client, upstream)
            except OSError:
                return

    @staticmethod
    def _read_head(client: socket.socket) -> tuple[bytes | None, bytes]:
        data = b""
        while b"\r\n\r\n" not in data:
            block = client.recv(65536)
            if not block or len(data) > _MAX_HEAD:
                return None, b""
            data += block
        head, _, rest = data.partition(b"\r\n\r\n")
        return head, rest

    @staticmethod
    def _refuse(client: socket.socket, code: int, reason: str) -> None:
        try:
            client.sendall(f"HTTP/1.1 {code} {reason}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        except OSError:
            pass

    @staticmethod
    def _relay(client: socket.socket, upstream: socket.socket) -> None:
        upstream.settimeout(_IDLE_TIMEOUT_S)
        open_ends = [client, upstream]
        while True:
            ready, _, _ = select.select(open_ends, [], [], _IDLE_TIMEOUT_S)
            if not ready:
                return
            for end in ready:
                block = end.recv(65536)
                if end is upstream:
                    if not block:
                        return
                    client.sendall(block)
                elif block:
                    upstream.sendall(block)
                else:
                    open_ends = [upstream]
                    upstream.shutdown(socket.SHUT_WR)


class _GuardServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False
    guard: "DownloadGuard"

    def handle_error(self, request, client_address) -> None:  # noqa: ANN001
        """A dropped connection is normal here, not something to print."""


class DownloadGuard:
    """``with DownloadGuard() as guard:`` then hand ``guard.args`` and ``guard.env(...)`` to the tool."""

    def __init__(self) -> None:
        self.blocked: list[str] = []
        self.url: str | None = None
        self._server: _GuardServer | None = None

    def connect(self, host: str, port: int) -> socket.socket:
        """Connect to the exact address that was checked, not to the name again."""
        last: OSError | None = None
        for family, kind, proto, _, address in public_addresses(host, port):
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(_CONNECT_TIMEOUT_S)
                sock.connect(address)
                return sock
            except OSError as exc:
                sock.close()
                last = exc
        raise last or OSError(f"could not reach {host}")

    def start(self) -> "DownloadGuard":
        # Someone who already goes online through a proxy cannot reach the
        # internet without it, so theirs is left in charge.
        if any(urllib.request.getproxies().get(kind) for kind in ("http", "https", "all")):
            return self
        self._server = _GuardServer(("127.0.0.1", 0), _GuardHandler)
        self._server.guard = self
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, name="download-guard", daemon=True).start()
        return self

    __enter__ = start

    def stop(self, *exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    __exit__ = stop

    @property
    def args(self) -> list[str]:
        """Extra yt-dlp arguments."""
        return ["--proxy", self.url] if self.url else []

    def env(self, base: dict[str, str]) -> dict[str, str]:
        """``base`` plus what makes ffmpeg (and helpers yt-dlp starts) use the guard."""
        if not self.url:
            return base
        extra = {**dict.fromkeys(("http_proxy", "https_proxy", "all_proxy"), self.url), "no_proxy": ""}
        return {**{k: v for k, v in base.items() if k.lower() not in extra}, **extra}
