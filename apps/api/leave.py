"""Quitting TwistClip from its own page.

The small window that started TwistClip ends everything when it closes, so it is asked
to close first. Without one, TwistClip ends itself and the programs it started.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WAIT = 8.0  # seconds the window gets to end everything


def tag(folder: Path) -> str:
    """The name TwistClip.exe gives to the folder it is in (Copy.Tag in setup/src/Copy.cs)."""
    name = str(folder).rstrip("\\").lower().encode("utf-8")
    return "Local\\TwistClip-" + hashlib.sha256(name).hexdigest()[:16].upper()


def _tell_windows() -> bool:
    if os.environ.get("TWISTCLIP_WINDOW") != "1":
        return False
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.OpenEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    event = kernel.OpenEventW(0x0002, False, tag(ROOT) + "-quit")
    if not event:
        return False
    try:
        return bool(kernel.SetEvent(event))
    finally:
        kernel.CloseHandle(event)


def _tell_mac() -> bool:
    """The window is the program that started this one. TwistClip stops when it is gone."""
    import signal

    window = os.getppid()
    seen = subprocess.run(["ps", "-o", "command=", "-p", str(window)], capture_output=True, text=True, check=False)
    if window <= 1 or "Contents/MacOS/TwistClip" not in seen.stdout:
        return False
    os.kill(window, signal.SIGTERM)
    return True


def tell_window() -> bool:
    """Ask the window to close. False when TwistClip was started without one."""
    try:
        return _tell_windows() if os.name == "nt" else _tell_mac()
    except OSError:
        return False


def _started_here() -> list[int]:
    """The programs this one started and that still run."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Entry(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                        ("name", wintypes.WCHAR * 260)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        entry = Entry(size=ctypes.sizeof(Entry))
        shot = kernel.CreateToolhelp32Snapshot(0x2, 0)
        found = []
        more = kernel.Process32FirstW(shot, ctypes.byref(entry))
        while more:
            if entry.parent == os.getpid():
                found.append(entry.pid)
            more = kernel.Process32NextW(shot, ctypes.byref(entry))
        kernel.CloseHandle(shot)
        return found
    listed = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, check=False).stdout
    pairs = [line.split() for line in listed.splitlines()]
    return [int(p[0]) for p in pairs if len(p) == 2 and int(p[1]) == os.getpid()]


def stop_started() -> None:
    for pid in _started_here():
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
            else:
                import signal

                os.kill(pid, signal.SIGTERM)
        except OSError:
            pass  # it ended by itself


def _go() -> None:
    time.sleep(0.4)  # the page gets its answer first
    if tell_window():
        time.sleep(WAIT)
    try:
        stop_started()
    finally:
        os._exit(0)


def leave() -> None:
    threading.Thread(target=_go, name="leave", daemon=True).start()
