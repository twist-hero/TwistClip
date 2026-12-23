"""Subprocess execution for ffmpeg and ffprobe.

Two rules, both learned from watching the reference do it right:

* argv is always a list — never a shell string — so a filename can never be
  interpreted as a flag.
* a failure carries the last line of stderr, because "exited with 1" is not a
  diagnosis and the person reading the error is not going to open a terminal.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from twistclip import settings
from twistclip.domain.errors import MediaError

WINDOWS_AV_KILL_CODES = {3221225786, -1073741510}


class MediaBinaries:
    def __init__(self) -> None:
        cfg = settings.get()
        self.ffmpeg = cfg.ffmpeg
        self.ffprobe = cfg.ffprobe

    def require_ffmpeg(self) -> str:
        if not self.ffmpeg:
            raise MediaError(
                "ffmpeg was not found. Install ffmpeg or set TWISTCLIP_FFMPEG to its full path.",
                code="ffmpeg_missing",
            )
        return self.ffmpeg

    def require_ffprobe(self) -> str:
        if not self.ffprobe:
            raise MediaError(
                "ffprobe was not found. Install ffmpeg (it ships with ffprobe) or set TWISTCLIP_FFPROBE.",
                code="ffprobe_missing",
            )
        return self.ffprobe


def run(
    args: list[str],
    *,
    timeout: float | None = 1800,
    cwd: str | Path | None = None,
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a media binary and translate failure into a MediaError with a real message."""
    binary = Path(args[0]).name if args else "media"
    try:
        proc = subprocess.run(  # noqa: S603 - argv list, no shell
            args,
            capture_output=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
            input=input_bytes,
            check=False,
        )
    except FileNotFoundError as exc:
        raise MediaError(f"{binary} could not be started: {exc}", code="binary_missing") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaError(
            f"{binary} did not finish within {int(timeout or 0)} seconds.",
            code="media_timeout",
            retryable=True,
        ) from exc

    if proc.returncode != 0:
        if proc.returncode in WINDOWS_AV_KILL_CODES:
            raise MediaError(
                "Windows or antivirus stopped the video tool. Add the TWISTCLIP data folder to your "
                "antivirus exclusions and try again.",
                code="media_blocked",
                detail=proc.stderr.decode("utf-8", "replace")[-800:],
            )
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise MediaError(
            f"{binary} exited with code {proc.returncode}: {tail[-1] if tail else 'no output'}",
            code="media_failed",
            detail="\n".join(tail[-12:]),
        )
    return proc


def ffmpeg(args: list[str], **kwargs) -> subprocess.CompletedProcess[bytes]:
    b = MediaBinaries()
    return run([b.require_ffmpeg(), "-hide_banner", "-nostdin", *args], **kwargs)


def run_with_progress(
    args: list[str],
    *,
    total_ms: int = 0,
    on_progress: Any = None,
    timeout: float | None = 1800,
    cwd: str | Path | None = None,
    input_bytes: bytes | None = None,
    env: dict[str, str] | None = None,
) -> None:
    """Run ffmpeg while reading its progress pipe and reporting real encode progress."""
    import threading

    binary = Path(args[0]).name if args else "media"
    argv = list(args)
    if "-progress" not in argv:
        argv = argv + ["-progress", "pipe:1", "-nostats"]
    total_us = max(1, int(total_ms) * 1000)
    stderr_chunks: list[bytes] = []

    def _read_stderr(pipe) -> None:
        for chunk in iter(pipe.readline, b""):
            stderr_chunks.append(chunk)

    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(cwd) if cwd else None,
            env=env,
            bufsize=0,
        )
    except FileNotFoundError as exc:
        raise MediaError(f"{binary} could not be started: {exc}", code="binary_missing") from exc

    assert proc.stdout is not None and proc.stderr is not None
    err_thread = threading.Thread(target=_read_stderr, args=(proc.stderr,), daemon=True)
    err_thread.start()

    import time as _time

    deadline = _time.monotonic() + (timeout or 1800)
    try:
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if not line or "=" not in line:
                if _time.monotonic() > deadline:
                    proc.kill()
                    raise MediaError(f"{binary} did not finish within {int(timeout or 0)} seconds.", code="media_timeout", retryable=True)
                continue
            key, _, value = line.partition("=")
            if key == "out_time_ms" and on_progress is not None:
                try:
                    us = int(value.strip())
                    frac = max(0.0, min(1.0, us / total_us))
                    on_progress(frac, f"Encoding {int(frac * 100)}%")
                except (TypeError, ValueError):
                    pass
            if key == "progress" and value.strip() == "end":
                if on_progress is not None:
                    try:
                        on_progress(1.0, "Encoding 100%")
                    except Exception:  # noqa: BLE001
                        pass
            if _time.monotonic() > deadline:
                proc.kill()
                raise MediaError(f"{binary} did not finish within {int(timeout or 0)} seconds.", code="media_timeout", retryable=True)
        proc.wait(timeout=max(1, deadline - _time.monotonic()))
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        raise MediaError(f"{binary} did not finish within {int(timeout or 0)} seconds.", code="media_timeout", retryable=True) from exc
    finally:
        try:
            proc.stdout.close()
        except Exception:  # noqa: BLE001
            pass
        err_thread.join(timeout=2)

    if proc.returncode != 0:
        tail = b"".join(stderr_chunks).decode("utf-8", "replace").strip().splitlines()
        if proc.returncode in WINDOWS_AV_KILL_CODES:
            raise MediaError(
                "Windows or antivirus stopped the video tool. Add the TWISTCLIP data folder to your "
                "antivirus exclusions and try again.",
                code="media_blocked",
                detail="\n".join(tail[-12:]),
            )
        raise MediaError(
            f"{binary} exited with code {proc.returncode}: {tail[-1] if tail else 'no output'}",
            code="media_failed",
            detail="\n".join(tail[-12:]),
        )


def ffprobe(args: list[str], **kwargs) -> subprocess.CompletedProcess[bytes]:
    b = MediaBinaries()
    return run([b.require_ffprobe(), *args], **kwargs)


def temp_path(suffix: str = "") -> Path:
    fd, name = tempfile.mkstemp(suffix=suffix, dir=str(settings.get().work_dir))
    import os

    os.close(fd)
    return Path(name)


def which_encoder(name: str) -> bool:
    """True when the ffmpeg build advertises an encoder."""
    try:
        proc = ffmpeg(["-hide_banner", "-encoders"], timeout=30)
    except MediaError:
        return False
    return name in proc.stdout.decode("utf-8", "replace")


def has_filter(name: str) -> bool:
    """True when the ffmpeg build advertises a filter (``ass``, ``loudnorm`` …)."""
    try:
        proc = ffmpeg(["-hide_banner", "-filters"], timeout=30)
    except MediaError:
        return False
    out = proc.stdout.decode("utf-8", "replace")
    return any(line.split()[1:2] == [name] for line in out.splitlines() if line.strip())


def encoders_matching(fragment: str) -> list[str]:
    """Encoder names containing ``fragment`` — used to detect NVENC/QSV/VideoToolbox."""
    try:
        proc = ffmpeg(["-hide_banner", "-encoders"], timeout=30)
    except MediaError:
        return []
    names: list[str] = []
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V") and fragment in parts[1]:
            names.append(parts[1])
    return names


def version_line() -> str:
    try:
        proc = ffmpeg(["-hide_banner", "-version"], timeout=30)
    except MediaError:
        return "unavailable"
    first = proc.stdout.decode("utf-8", "replace").splitlines()
    return first[0].strip() if first else "unavailable"


def disk_free_bytes(path: str | Path) -> int:
    return shutil.disk_usage(str(path)).free
