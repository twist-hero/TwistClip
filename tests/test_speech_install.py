"""Local faster-whisper installer and its Settings endpoints."""

from __future__ import annotations

import sys
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from apps.api import routes
from apps.api.main import app
from twistclip.pipeline import speech_install


class FakeProc:
    def __init__(self, lines: list[str], code: int):
        self.stdout = iter(lines)
        self._code = code
        self.killed = False

    def poll(self):
        return -9 if self.killed else self._code

    def wait(self, timeout=None):
        return -9 if self.killed else self._code

    def kill(self):
        self.killed = True


@pytest.fixture()
def fresh_installer(monkeypatch):
    saved = {
        key: (list(value) if isinstance(value, list) else value)
        for key, value in speech_install._state.items()
    }
    speech_install._state.update(
        state="idle", detail="", returncode=None, started_at=None, finished_at=None, log=[]
    )
    speech_install._proc = None
    yield speech_install
    speech_install._proc = None
    speech_install._state.clear()
    speech_install._state.update(saved)


def _wait_done(timeout: float = 3.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = speech_install.status()
        if not snap["running"]:
            return snap
        time.sleep(0.01)
    raise AssertionError("installer did not finish in time")


def test_installer_uses_fixed_command_without_a_shell(fresh_installer, monkeypatch):
    calls: list[dict] = []
    looked = threading.Event()

    def fake_popen(cmd, **kwargs):
        looked.wait(5)  # an install never ends before the page has seen it start
        calls.append({"cmd": cmd, "kwargs": kwargs})
        return FakeProc(["Collecting faster-whisper", "Successfully installed faster-whisper-1.1.0"], 0)

    checks = {"n": 0}

    def fake_installed():
        checks["n"] += 1
        return checks["n"] > 1

    monkeypatch.setattr(speech_install.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(speech_install, "_installed", fake_installed)

    started = fresh_installer.start()
    looked.set()
    assert started["running"] is True
    snap = _wait_done()

    assert snap["state"] == "succeeded"
    assert snap["installed"] is True
    assert snap["returncode"] == 0
    assert len(calls) == 1
    argv = calls[0]["cmd"]
    assert argv == [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--progress-bar",
        "off",
        "faster-whisper",
        "av>=11,<19",
    ]
    assert calls[0]["kwargs"]["shell"] is False
    assert calls[0]["kwargs"]["stdin"] is speech_install.subprocess.DEVNULL
    assert any("Successfully installed faster-whisper" in line for line in snap["log"])


def test_installer_reports_pip_failure(fresh_installer, monkeypatch):
    monkeypatch.setattr(speech_install.subprocess, "Popen", lambda *a, **k: FakeProc(["ERROR: no matching distribution"], 1))
    monkeypatch.setattr(speech_install, "_installed", lambda: False)

    fresh_installer.start()
    snap = _wait_done()

    assert snap["state"] == "failed"
    assert snap["installed"] is False
    assert snap["returncode"] == 1
    assert "code 1" in snap["detail"]
    assert any("no matching distribution" in line for line in snap["log"])


def test_installer_skips_pip_when_already_installed(fresh_installer, monkeypatch):
    monkeypatch.setattr(speech_install, "_installed", lambda: True)

    def fail_popen(*args, **kwargs):
        raise AssertionError("Popen must not be called when installed")

    monkeypatch.setattr(speech_install.subprocess, "Popen", fail_popen)

    snap = fresh_installer.start()
    assert snap["state"] == "succeeded"
    assert snap["installed"] is True
    assert snap["running"] is False


def test_installer_start_is_idempotent_while_running(fresh_installer, monkeypatch):
    monkeypatch.setattr(speech_install, "_installed", lambda: False)

    def fail_popen(*args, **kwargs):
        raise AssertionError("Popen must not be called while an install is running")

    monkeypatch.setattr(speech_install.subprocess, "Popen", fail_popen)
    fresh_installer._state.update(
        state="running",
        detail="Installing faster-whisper…",
        started_at=1,
        finished_at=None,
        log=["Collecting faster-whisper"],
    )

    snap = fresh_installer.start()
    assert snap["running"] is True
    assert snap["state"] == "running"


def test_speech_install_routes(fresh_installer, monkeypatch):
    monkeypatch.setattr(speech_install, "_installed", lambda: False)
    called: list[bool] = []

    def fake_start():
        called.append(True)
        return {
            "installed": False,
            "running": True,
            "state": "running",
            "detail": "Installing faster-whisper…",
            "returncode": None,
            "started_at": 1,
            "finished_at": None,
            "log": ["Collecting faster-whisper"],
        }

    monkeypatch.setattr(speech_install, "start", fake_start)

    with TestClient(app) as client:
        status = client.get("/api/v1/speech/install")
        started = client.post("/api/v1/speech/install", headers={"x-twistclip": "1"})

    assert status.status_code == 200
    assert status.json()["installed"] is False
    assert started.status_code == 200
    assert started.json()["running"] is True
    assert called == [True]


def test_only_local_direct_clients_may_install():
    local = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={}, scope={})
    local6 = SimpleNamespace(client=SimpleNamespace(host="::1"), headers={}, scope={})
    remote = SimpleNamespace(client=SimpleNamespace(host="192.168.1.20"), headers={}, scope={})
    forwarded = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"), headers={"x-forwarded-for": "203.0.113.9"}, scope={}
    )
    paired_phone = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={}, scope={"twistclip.phone": True})
    assert routes._is_local_client(local) is True
    assert routes._is_local_client(paired_phone) is False
    assert routes._is_local_client(local6) is True
    assert routes._is_local_client(remote) is False
    assert routes._is_local_client(forwarded) is False

def test_av_19_is_treated_as_incompatible(monkeypatch):
    from twistclip.pipeline import transcribe

    monkeypatch.setattr(transcribe, "_av_version", lambda: "19.1.0")
    assert transcribe._av_compatible() is False
    monkeypatch.setattr(transcribe, "_av_version", lambda: "18.1.1")
    assert transcribe._av_compatible() is True
    monkeypatch.setattr(transcribe, "_av_version", lambda: "dev")
    assert transcribe._av_compatible() is True
    monkeypatch.setattr(transcribe, "_av_version", lambda: "")
    assert transcribe._av_compatible() is False


def test_concurrent_installed_checks_serialize(monkeypatch):
    from twistclip.pipeline import transcribe

    monkeypatch.setattr(transcribe, "faster_whisper_available", lambda: True)
    active = 0
    peak = 0
    guard = threading.Lock()
    both = threading.Barrier(2)

    def fake_invalidate():
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with guard:
            active -= 1

    monkeypatch.setattr(speech_install.importlib, "invalidate_caches", fake_invalidate)
    results: list[bool] = []

    def worker():
        both.wait()
        results.append(speech_install._installed())

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == [True, True]
    assert peak == 1
