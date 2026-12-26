"""Quitting from the page, and how the page notices that TwistClip was closed."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api import leave
from apps.api.main import app
from twistclip import logs

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "apps" / "api" / "static"
PC = "http://localhost:8080"


@pytest.fixture
def left(monkeypatch):
    """Notes the request instead of ending the tests."""
    calls = []
    monkeypatch.setattr(leave, "leave", lambda: calls.append(1))
    return calls


@pytest.fixture
def pc(left):
    with TestClient(app, base_url=PC, headers={"x-twistclip": "1"}) as client:
        yield client


def test_the_page_can_quit(pc, left):
    reply = pc.post("/api/v1/quit", headers={"origin": PC})
    assert (reply.status_code, reply.json()) == (202, {"quitting": True})
    assert left == [1]


def test_another_website_or_computer_cannot_quit_it(pc, left):
    assert pc.post("/api/v1/quit", headers={"origin": "https://example.com"}).status_code == 403
    assert pc.post("/api/v1/quit", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    away = TestClient(app, base_url=PC, client=("192.168.1.77", 5000), headers={"x-twistclip": "1"})
    assert away.post("/api/v1/quit").json()["code"] == "local_only"
    assert TestClient(app, base_url=PC).post("/api/v1/quit", headers={"origin": PC}).status_code == 403
    assert left == []


def test_the_page_sees_which_start_it_talks_to_without_filling_the_log(pc):
    first = pc.get("/api/v1/running").json()["run"]
    assert first and first == pc.get("/api/v1/running").json()["run"]
    assert not [row for row in logs.items() if "/api/v1/running" in str(row)]


def test_the_window_is_found_by_the_name_it_gives_itself():
    """Copy.Tag in setup/src/Copy.cs, also in the copies people already have."""
    source = (ROOT / "setup" / "src" / "Copy.cs").read_text(encoding="utf-8")
    assert '"Local\\\\TwistClip-" + BitConverter' in source and "0, 8)" in source and "ToLowerInvariant()" in source
    assert leave.tag(Path("C:\\Apps\\TwistClip")) == leave.tag(Path("c:\\apps\\twistclip\\"))
    assert re.fullmatch(r"Local\\TwistClip-[0-9A-F]{16}", leave.tag(ROOT))


@pytest.mark.skipif(os.name != "nt", reason="the Windows window")
def test_the_windows_window_is_asked_to_close(monkeypatch):
    import ctypes
    from ctypes import wintypes

    monkeypatch.setenv("TWISTCLIP_WINDOW", "1")
    assert leave.tell_window() is False  # there is none
    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    event = kernel.CreateEventW(None, False, False, leave.tag(leave.ROOT) + "-quit")
    try:
        assert leave.tell_window() is True
        assert kernel.WaitForSingleObject(event, 0) == 0
        monkeypatch.delenv("TWISTCLIP_WINDOW")
        assert leave.tell_window() is False  # started from a console: that one ends by itself
    finally:
        kernel.CloseHandle(event)


def test_without_a_window_it_ends_itself_and_what_it_started(tmp_path):
    note = tmp_path / "child.txt"
    script = (
        "import subprocess, sys, time, pathlib\n"
        "from apps.api import leave\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"pathlib.Path({str(note)!r}).write_text(str(child.pid))\n"
        "leave.leave()\n"
        "time.sleep(60)\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "TWISTCLIP_WINDOW"}
    began = time.monotonic()
    done = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, timeout=40, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert time.monotonic() - began < 30
    child = int(note.read_text())
    for _ in range(50):
        if not _runs(child):
            break
        time.sleep(0.1)
    assert not _runs(child)


def _runs(pid: int) -> bool:
    if os.name == "nt":
        seen = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in seen
    seen = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(seen) and not seen.startswith("Z")


def test_the_button_is_there_on_this_computer_only():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert re.search(r'rail-quit" data-action="quit"[^>]*hidden', page)
    script = (STATIC / "closed.js").read_text(encoding="utf-8")
    assert "if (!onThisComputer()) return;" in script
    assert 'case "quit": closed.quit(); return;' in (STATIC / "app.js").read_text(encoding="utf-8")
