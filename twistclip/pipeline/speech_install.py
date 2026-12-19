"""Install the optional local speech backend into this Python environment.

The Settings page offers one button for when Groq is unavailable. The command
is fixed here (``python -m pip install faster-whisper``); no package name or
arguments come from the request, and the child runs without a shell.
"""

from __future__ import annotations

import atexit
import importlib
import os
import subprocess
import sys
import threading
import time
from typing import Any

PACKAGE = "faster-whisper"
# faster-whisper 1.2.1 decodes through ``av.open(..., metadata_errors=...)``,
# which PyAV 19 removed. Without the cap a fresh install pulls av 19 and every
# local transcription silently fails with "unexpected keyword argument
# 'metadata_errors'". Keep the requirement in step with pyproject.toml.
PACKAGES = (PACKAGE, "av>=11,<19")
INSTALL_TIMEOUT_S = 30 * 60
LOG_LIMIT = 400
LOG_TAIL = 60

_lock = threading.Lock()
_import_lock = threading.Lock()
_proc: subprocess.Popen[str] | None = None
_state: dict[str, Any] = {
    "state": "idle",
    "detail": "",
    "returncode": None,
    "started_at": None,
    "finished_at": None,
    "log": [],
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _installed() -> bool:
    # importlib.invalidate_caches() mutates a shared cache and is not safe to
    # call concurrently from the API thread pool (two polls can raise KeyError).
    with _import_lock:
        importlib.invalidate_caches()
        from twistclip.pipeline import transcribe

        return transcribe.faster_whisper_available()


def _snapshot_locked(installed: bool | None = None) -> dict[str, Any]:
    if installed is None:
        installed = _installed()
    return {
        "installed": bool(installed),
        "running": _state["state"] == "running",
        "state": _state["state"],
        "detail": _state["detail"],
        "returncode": _state["returncode"],
        "started_at": _state["started_at"],
        "finished_at": _state["finished_at"],
        "log": list(_state["log"][-LOG_TAIL:]),
    }


def status() -> dict[str, Any]:
    """Current install state plus whether faster-whisper can be imported."""
    with _lock:
        running = _state["state"] == "running"
    # Do not import while pip is writing packages into site-packages.
    installed = False if running else _installed()
    with _lock:
        snap = _snapshot_locked(installed)
        if installed and snap["state"] == "idle":
            snap["detail"] = "faster-whisper is installed, so speech can become words on this computer."
    return snap


def _append_log(line: str) -> None:
    clean = line.replace("\r", " ").strip()
    if not clean:
        return
    if len(clean) > 500:
        clean = clean[:500] + "…"
    with _lock:
        log: list[str] = _state["log"]
        log.append(clean)
        if len(log) > LOG_LIMIT:
            del log[: len(log) - LOG_LIMIT]


def _terminate() -> None:
    proc = _proc
    if proc is not None and proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


atexit.register(_terminate)


def _run() -> None:
    global _proc

    cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--progress-bar",
        "off",
        *PACKAGES,
    ]
    env = dict(os.environ)
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PIP_NO_INPUT"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    timed_out = threading.Event()

    def _timeout(proc: subprocess.Popen[str]) -> None:
        if proc.poll() is None:
            timed_out.set()
            try:
                proc.kill()
            except OSError:
                pass

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
            env=env,
            **kwargs,
        )
    except OSError as exc:
        with _lock:
            _state["state"] = "failed"
            _state["detail"] = f"Could not start pip: {exc}"
            _state["returncode"] = None
            _state["finished_at"] = _now_ms()
            _state["log"].append(str(exc))
        return

    _proc = proc
    timer = threading.Timer(INSTALL_TIMEOUT_S, _timeout, args=(proc,))
    timer.daemon = True
    timer.start()

    returncode: int | None = None
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            _append_log(line)
        returncode = proc.wait()
    except Exception as exc:  # noqa: BLE001 - report the failure in status
        _append_log(f"Installer error: {exc}")
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        try:
            returncode = proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            returncode = None
    finally:
        timer.cancel()
        _proc = None

    installed = _installed() if returncode == 0 else False
    with _lock:
        _state["returncode"] = returncode
        _state["finished_at"] = _now_ms()
        if timed_out.is_set():
            _state["state"] = "failed"
            _state["detail"] = "Installing faster-whisper timed out. Check the connection and try again."
        elif returncode == 0 and installed:
            _state["state"] = "succeeded"
            _state["detail"] = (
                "faster-whisper is installed. New jobs transcribe on this computer when Groq is not used."
            )
        elif returncode == 0:
            _state["state"] = "failed"
            _state["detail"] = (
                "pip finished, but faster-whisper could not be imported. Check the log below."
            )
        else:
            _state["state"] = "failed"
            _state["detail"] = (
                f"pip exited with code {returncode}. Check the log below."
            )


def start() -> dict[str, Any]:
    """Start the install in a background thread. Safe to call twice."""
    global _proc

    with _lock:
        if _state["state"] == "running":
            return _snapshot_locked(False)

    if _installed():
        with _lock:
            _state["state"] = "succeeded"
            _state["detail"] = "faster-whisper is already installed."
            _state["returncode"] = 0
            _state["finished_at"] = _now_ms()
            _state["log"] = []
            return _snapshot_locked(True)

    with _lock:
        if _state["state"] == "running":
            return _snapshot_locked(False)
        _state["state"] = "running"
        _state["detail"] = "Installing faster-whisper…"
        _state["returncode"] = None
        _state["started_at"] = _now_ms()
        _state["finished_at"] = None
        _state["log"] = [f"$ {sys.executable} -m pip install {' '.join(PACKAGES)}"]

    thread = threading.Thread(target=_run, name="faster-whisper-install", daemon=True)
    thread.start()
    with _lock:
        return _snapshot_locked(False)
