"""Fake videos, links that turn private, and keys that follow a redirect."""

from __future__ import annotations

import http.client
import socket
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from twistclip import net
from twistclip.domain.errors import MediaError, ValidationError
from twistclip.media import probe
from twistclip.pipeline import faceless, ingest


@pytest.fixture
def serve():
    """Start small web servers on this computer and stop them afterwards."""
    servers = []

    def start(reply):
        seen: list[dict] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                seen.append({"path": self.path, **{k.lower(): v for k, v in self.headers.items()}})
                code, headers, body = reply(self)
                self.send_response(code)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_GET  # noqa: N815

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_address[1], seen

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _ok(handler):
    return 200, {}, b"hello"


# --------------------------------------------------------------------------- #
# fake videos
# --------------------------------------------------------------------------- #
ID3 = b"ID3\x04\x00\x00\x00\x00\x00\x0a" + b"\x00" * 10


@pytest.mark.parametrize(
    "body",
    [
        b"#EXTM3U\n#EXTINF:2,\nC:/Users/me/private.ts\n#EXT-X-ENDLIST\n",
        b"\xef\xbb\xbf#EXTM3U\nhttp://192.168.1.1/\n",
        ID3 + b"#EXTM3U\nsecret.ts\n",
        ID3 + ID3 + b"#EXTM3U\nsecret.ts\n",
        b"#EXTM3U\n" + b"\x00" * 4000,
        b"ffconcat version 1.0\nfile secret.mp4\n",
        b"<?xml version='1.0'?><MPD></MPD>",
        b"v=0\no=- 0 0 IN IP4 10.0.0.1\nc=IN IP4 10.0.0.1\nm=video 5004 RTP/AVP 96\n",
        b'DirectShowSource("C:\\private.avi")\n',
    ],
)
def test_text_files_that_point_elsewhere_are_not_media(tmp_path, monkeypatch, body):
    monkeypatch.setattr(probe.ffmpeg, "ffprobe", lambda *a, **k: pytest.fail("the file was opened"))
    monkeypatch.setattr(ingest.repo, "find_source_by_sha", lambda *a: None)
    fake = tmp_path / "clip.m3u8"
    fake.write_bytes(body.ljust(2048, b"\n"))
    for check in (probe.probe, faceless.probe_audio_ms, lambda p: ingest.ingest_local("ws", p)):
        with pytest.raises(MediaError) as info:
            check(fake)
        assert info.value.code == "not_media"
    assert "not a real video" in info.value.message


@pytest.mark.parametrize(
    "body",
    [
        b"\x00\x00\x00\x20ftypisom" + bytes(range(256)) * 8,
        b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 2000,
        ID3 + b"\xff\xfb\x90\x64" + bytes(range(256)) * 8,
        b"\x1a\x45\xdf\xa3" + bytes(range(256)) * 8,
    ],
)
def test_real_recordings_pass(tmp_path, body):
    path = tmp_path / "clip.bin"
    path.write_bytes(body)
    probe.require_media(path)


# --------------------------------------------------------------------------- #
# links that turn private
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "address, public",
    [
        ("8.8.8.8", True),
        ("2606:4700::1111", True),
        ("64:ff9b::808:808", True),
        ("100.64.0.1", False),
        ("127.0.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("0.0.0.0", False),
        ("::1", False),
        ("::ffff:10.0.0.1", False),
        ("64:ff9b::a00:1", False),
        ("fe80::1%3", False),
        ("not an address", False),
    ],
)
def test_only_open_internet_addresses_are_public(address, public):
    assert net.is_public_address(address) is public


def test_shared_carrier_address_is_refused_when_pasted():
    with pytest.raises(ValidationError):
        ingest._validate_url("http://100.64.0.1/video.mp4")


@pytest.fixture
def no_system_proxy(monkeypatch):
    monkeypatch.setattr(net.urllib.request, "getproxies", lambda: {})


def _via(guard, method, target):
    host, port = guard.url.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    conn.request(method, target, headers={"Host": "good.test"})
    reply = conn.getresponse()
    return reply.status, reply.read()


def test_guard_refuses_private_servers_and_never_contacts_them(serve, no_system_proxy):
    port, seen = serve(_ok)
    with net.DownloadGuard() as guard:
        assert _via(guard, "GET", f"http://127.0.0.1:{port}/")[0] == 403
        assert _via(guard, "GET", f"http://localhost:{port}/")[0] == 403
        assert _via(guard, "CONNECT", f"127.0.0.1:{port}")[0] == 403
        assert guard.blocked == ["127.0.0.1", "localhost", "127.0.0.1"]
    assert seen == []


def test_guard_passes_public_servers_through(serve, no_system_proxy, monkeypatch):
    port, seen = serve(lambda h: (200, {}, b"x" * 300_000))
    real = net.public_addresses

    def fake(host, port_=None):
        if host == "good.test":
            return socket.getaddrinfo("127.0.0.1", port_, type=socket.SOCK_STREAM)
        return real(host, port_)

    monkeypatch.setattr(net, "public_addresses", fake)
    with net.DownloadGuard() as guard:
        assert _via(guard, "GET", f"http://good.test:{port}/a?b=1") == (200, b"x" * 300_000)
        host, gport = guard.url.removeprefix("http://").split(":")
        conn = http.client.HTTPConnection(host, int(gport), timeout=10)
        conn.set_tunnel("good.test", port)
        conn.request("GET", "/tunnel")
        assert len(conn.getresponse().read()) == 300_000
        conn.close()
    assert [item["path"] for item in seen] == ["/a?b=1", "/tunnel"]
    assert not guard.blocked


def test_guard_leaves_an_existing_proxy_in_charge(monkeypatch):
    monkeypatch.setattr(net.urllib.request, "getproxies", lambda: {"https": "http://proxy.test:8080"})
    with net.DownloadGuard() as guard:
        assert guard.args == []
        assert guard.env({"HTTPS_PROXY": "http://proxy.test:8080"}) == {"HTTPS_PROXY": "http://proxy.test:8080"}


def test_downloads_run_behind_the_guard(no_system_proxy, monkeypatch):
    seen = {}

    def fake_stream(argv, timeout_s, on_progress=None, env=None):
        proxy = argv[argv.index("--proxy") + 1]
        seen.update(proxy=proxy, env=env)
        host, port = proxy.removeprefix("http://").split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=10)
        conn.request("GET", "http://192.168.0.1/admin")
        assert conn.getresponse().status == 403
        return 1, ["ERROR: Forbidden"]

    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setattr(ingest, "ytdlp_command", lambda: ["yt-dlp"])
    monkeypatch.setattr(ingest, "_run_download_stream", fake_stream)
    with pytest.raises(ValidationError) as info:
        ingest.ingest_url("ws_test", "https://8.8.8.8/v")
    assert "private network" in info.value.message
    assert seen["env"]["http_proxy"] == seen["env"]["https_proxy"] == seen["proxy"]
    assert [v for k, v in seen["env"].items() if k.lower() == "no_proxy"] == [""]


def test_live_recording_runs_behind_the_guard(no_system_proxy, monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs["env"]))
        Path(argv[-1]).write_bytes(b"\x00" * 4096)

    monkeypatch.setattr(ingest, "ytdlp_command", lambda: [])
    monkeypatch.setattr(ingest.ffmpeg, "run_with_progress", fake_run)
    monkeypatch.setattr(ingest, "ingest_local", lambda *a, **k: "stored")
    monkeypatch.setattr(ingest.ffmpeg.MediaBinaries, "require_ffmpeg", lambda self: "ffmpeg")
    assert ingest.ingest_live("ws_test", "https://8.8.8.8/live", seconds=10) == "stored"
    argv, env = calls[0]
    assert env["http_proxy"].startswith("http://127.0.0.1:")
    assert "file" not in argv[argv.index("-protocol_whitelist") + 1].split(",")
    assert argv[argv.index("-i") + 1] == "https://8.8.8.8/live"


# --------------------------------------------------------------------------- #
# keys and redirects
# --------------------------------------------------------------------------- #
KEYS = {"Authorization": "Bearer secret", "x-api-key": "secret", "Cookie": "a=secret", "User-Agent": "TwistClip"}


def test_keys_stay_behind_when_a_redirect_changes_server(serve):
    other, seen_other = serve(_ok)
    first, seen_first = serve(lambda h: (302, {"Location": f"http://127.0.0.1:{other}/next"}, b""))
    request = urllib.request.Request(f"http://127.0.0.1:{first}/", headers=KEYS)
    with urllib.request.urlopen(request, timeout=10) as reply:
        assert reply.read() == b"hello"
    assert seen_first[0]["authorization"] == "Bearer secret"
    assert "secret" not in str(seen_other)
    assert seen_other[0]["user-agent"] == "TwistClip"


def test_keys_are_kept_on_the_same_server(serve):
    port, seen = serve(lambda h: _ok(h) if h.path == "/next" else (302, {"Location": "/next"}, b""))
    request = urllib.request.Request(f"http://127.0.0.1:{port}/", headers=KEYS)
    with urllib.request.urlopen(request, timeout=10) as reply:
        assert reply.read() == b"hello"
    assert seen[1]["authorization"] == "Bearer secret"


# --------------------------------------------------------------------------- #
# the ffmpeg download
# --------------------------------------------------------------------------- #
def test_launcher_checks_the_ffmpeg_download_before_using_it():
    text = (Path(__file__).resolve().parents[1] / "scripts" / "start.ps1").read_text(encoding="ascii")
    body = text[text.index("function Install-Ffmpeg") :]
    body = body[: body.index("Unpacking ffmpeg")]
    assert "ffmpeg-release-essentials.zip.sha256" in body and "checksums.sha256" in body
    assert body.count("$downloaded = $true") == 1
    assert body.index("Test-PublishedDownload $zip") < body.index("$downloaded = $true")
