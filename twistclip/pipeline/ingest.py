"""Getting media onto the box: uploads, local paths, and remote URLs.

Every path funnels into one function, so a source row looks identical whether it
arrived as a multipart upload, a CLI argument or a yt-dlp download. That matters
because everything downstream — hashing, dedupe, the render plan's source
identity — is keyed on the source row, not on how it got there.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from twistclip import net, settings
from twistclip.domain.errors import MediaError, SourceUnavailable, ValidationError
from twistclip.domain.models import Source
from twistclip.media import ffmpeg, probe
from twistclip.store import db, repo

CHUNK = 1 << 20
MIN_BYTES = 1024
MAX_BYTES = 12 * 1024**3


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _safe_name(name: str) -> str:
    keep = [c if (c.isalnum() or c in "-_.") else "_" for c in name]
    out = "".join(keep).strip("._") or "media"
    return out[:96]


def storage_path_for(sha256: str, suffix: str) -> Path:
    suffix = suffix if suffix and len(suffix) <= 8 else ".mp4"
    return settings.get().uploads_dir / f"{sha256[:32]}{suffix.lower()}"


def ingest_local(
    workspace_id: str,
    path: str | Path,
    *,
    kind: str = "upload",
    origin_url: str | None = None,
    language_hint: str | None = None,
    title: str | None = None,
    move: bool = False,
    on_progress: Any = None,
) -> Source:
    """Probe, hash, store and register one local file."""
    src = Path(path)
    if not src.is_file():
        raise MediaError(f"No file at {src}", code="source_missing")

    size = src.stat().st_size
    if size < MIN_BYTES:
        raise ValidationError("That file is too small to be a video.", code="source_too_small")
    if size > MAX_BYTES:
        raise ValidationError(
            f"That file is {size / 1024**3:.1f} GB. The limit is {MAX_BYTES / 1024**3:.0f} GB.",
            code="source_too_large",
        )

    digest = sha256_file(src)
    existing = repo.find_source_by_sha(workspace_id, digest)
    if existing is not None and Path(existing.storage_path).is_file():
        return existing

    meta = probe.probe(src)
    if meta["duration_ms"] <= 0:
        raise MediaError("That file reports no duration, so it cannot be cut.", code="source_no_duration")

    dest = storage_path_for(digest, src.suffix or ".mp4")
    if src.resolve() != dest.resolve():
        free = ffmpeg.disk_free_bytes(dest.parent)
        if free < size * 1.2:
            raise MediaError(
                f"Not enough free space: {free / 1024**3:.1f} GB available, "
                f"{size * 1.2 / 1024**3:.1f} GB needed.",
                code="insufficient_storage",
            )
        if move:
            try:
                src.replace(dest)
            except OSError:
                shutil.copyfile(src, dest)
        else:
            shutil.copyfile(src, dest)
        _carry_sidecars(src, dest)

    if on_progress is not None:
        try:
            on_progress(1.0, "Media ready")
        except Exception:  # noqa: BLE001
            pass

    source = Source(
        workspace_id=workspace_id,
        kind=kind,  # type: ignore[arg-type]
        origin_url=origin_url,
        storage_path=str(dest),
        sha256=digest,
        size_bytes=size,
        duration_ms=meta["duration_ms"],
        width=meta["width"],
        height=meta["height"],
        fps=meta["fps"],
        has_audio=meta["has_audio"],
        language_hint=language_hint,
        probe={k: v for k, v in meta.items() if k != "raw"},
        created_at=db.now_ms(),
    )
    if title:
        source.probe["title"] = title
    return repo.insert_source(source)


def _carry_sidecars(src: Path, dest: Path) -> None:
    """Copy a transcript that sits next to the original media alongside the stored copy.

    Without this, an ``.srt`` dropped next to a video would be lost the moment the
    upload is content-addressed into the store, which is exactly the workflow a
    studio with existing subtitles has.
    """
    for suffix in (".srt", ".vtt", ".json"):
        candidate = src.with_suffix(suffix)
        if candidate.is_file():
            try:
                shutil.copyfile(candidate, dest.with_suffix(suffix))
            except OSError:
                pass


def ingest_bytes(
    workspace_id: str,
    filename: str,
    data: bytes,
    *,
    language_hint: str | None = None,
) -> Source:
    """Persist an upload to the work area, then ingest it like any other file."""
    if len(data) < MIN_BYTES:
        raise ValidationError("That upload was empty.", code="source_too_small")
    if len(data) > MAX_BYTES:
        raise ValidationError(
            f"That upload is {len(data) / 1024**3:.1f} GB. The limit is {MAX_BYTES / 1024**3:.0f} GB.",
            code="source_too_large",
        )
    stage = settings.get().work_dir / f"upload-{os.urandom(6).hex()}-{_safe_name(filename)}"
    stage.write_bytes(data)
    try:
        return ingest_local(workspace_id, stage, kind="upload", language_hint=language_hint, move=True)
    finally:
        if stage.exists():
            stage.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Remote ingest
# ---------------------------------------------------------------------------


def find_ytdlp() -> str | None:
    env = os.environ.get("TWISTCLIP_YTDLP")
    if env and Path(env).is_file():
        return env
    found = shutil.which("yt-dlp")
    if found:
        return found
    exe = "yt-dlp.exe" if os.name == "nt" else "yt-dlp"
    for candidate in (
        Path(__file__).resolve().parent.parent.parent / "tools" / "yt-dlp" / exe,
        Path(__file__).resolve().parent.parent.parent / "tools" / exe,
    ):
        if candidate.is_file():
            return str(candidate)
    return None


# Environment keys that belong to the current Python/PyInstaller process and
# must not leak into child binaries.
_CHILD_ENV_DROP = frozenset(
    {
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "PYTHONUSERBASE",
        "PYTHONEXECUTABLE",
        "__PYVENV_LAUNCHER__",
    }
)


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build an environment for external tools such as yt-dlp.

    A PyInstaller-packaged engine exports ``_PYI_*``/``_MEIPASS`` variables.
    If another PyInstaller one-file binary (like the bundled ``yt-dlp.exe``)
    inherits them, its bootloader assumes it is already unpacked and imports
    fail with ``ModuleNotFoundError: No module named '_socket'``. Virtualenv
    ``PYTHON*`` variables can likewise shadow a frozen stdlib. Everything the
    tool actually needs (PATH, proxies, certificates, TEMP) is kept.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in _CHILD_ENV_DROP
        and not key.upper().startswith(("_PYI", "_MEIPASS"))
    }
    if extra:
        env.update(extra)
    return env


def _has_yt_dlp_module() -> bool:
    if getattr(sys, "frozen", False):
        return False
    try:
        return importlib.util.find_spec("yt_dlp") is not None
    except (ImportError, ValueError):
        return False


def ytdlp_command() -> list[str] | None:
    """Command prefix for yt-dlp, preferring the pip module when present.

    The Python module side-steps frozen-binary bootstrap problems and is
    updated with the rest of the virtualenv. The bundled executable remains
    the fallback for installs that do not have the module.
    """
    if _has_yt_dlp_module():
        return [sys.executable, "-m", "yt_dlp"]
    binary = find_ytdlp()
    return [binary] if binary else None


def ytdlp_available() -> bool:
    return ytdlp_command() is not None


def ytdlp_location() -> str | None:
    """Where the working yt-dlp lives, for doctor lines and diagnostics.

    The Python module is preferred by ``ytdlp_command`` even when no binary
    is on PATH, so diagnostics must report the module too instead of claiming
    link import is missing.
    """
    command = ytdlp_command()
    if not command:
        return None
    if len(command) == 3 and command[1] == "-m":
        return f"{command[0]} -m {command[2]}"
    return command[0]


_BROKEN_PATTERNS = (
    r"requested format is not available",
    r"only images are available",
    r"unable to extract",
    r"nsig",
    r"signature extraction",
    r"http error 403",
    r"player response",
)


def _is_broken(stderr: str) -> bool:
    return any(re.search(p, stderr, re.I) for p in _BROKEN_PATTERNS)


def _is_bootstrap_failure(text: str) -> bool:
    """True when a frozen yt-dlp could not start its own Python runtime."""
    return bool(
        re.search(r"pyi_rth_|\[PYI-\d+:ERROR\]", text)
        or re.search(r"No module named '_socket'", text)
    )


def _failure_line(tail: list[str], code: int) -> str:
    for line in reversed(tail):
        text = line.strip()
        if text and not text.startswith("[PYI-"):
            return text
    return tail[-1] if tail else f"yt-dlp exited with {code}"


def ingest_url(
    workspace_id: str,
    url: str,
    *,
    max_height: int = 1080,
    language_hint: str | None = None,
    timeout_s: int = 3600,
    part_ms: tuple[int, int] | None = None,
    on_progress: Any = None,
) -> Source:
    """Download with yt-dlp, then treat the result as a normal local source."""
    clean = _validate_url(url)
    command = ytdlp_command()
    if not command:
        raise SourceUnavailable(
            "URL import needs yt-dlp. Install it, or point TWISTCLIP_YTDLP at the binary.",
            code="ytdlp_missing",
        )

    ffmpeg_bin = settings.get().ffmpeg
    guard = net.DownloadGuard()
    env = child_env()

    work = settings.get().work_dir / f"dl-{os.urandom(6).hex()}"
    work.mkdir(parents=True, exist_ok=True)
    template = str(work / "%(title).80B.%(ext)s")

    def _argv(prefix: list[str]) -> list[str]:
        args = [
            *prefix,
            "--ignore-config",
            "--no-playlist",
            "--progress",
            "--newline",
            "--no-warnings",
            "-f",
            f"bv*[height<={max_height}][vcodec^=avc1]+ba/b[height<={max_height}]/bv*[height<={max_height}]+ba/b",
            "--merge-output-format",
            "mp4",
            "--recode-video",
            "mp4",
            "-o",
            template,
        ]
        if ffmpeg_bin:
            args += ["--ffmpeg-location", ffmpeg_bin]
        if part_ms:
            args += ["--download-sections", f"*{part_ms[0] / 1000:.3f}-{part_ms[1] / 1000:.3f}"]
        args += guard.args
        args.append(clean)
        return args

    def _run_once(prefix: list[str] | None = None) -> tuple[int, list[str]]:
        return _run_download_stream(_argv(prefix or command), timeout_s, on_progress, guard.env(env))

    guard.start()
    try:
        code, tail = _run_once()
        stderr = "\n".join(tail)
        if code != 0 and _is_bootstrap_failure(stderr):
            # The frozen exe could not boot inside this process environment.
            # Prefer the Python module when it is installed; otherwise report
            # the real cause instead of a cryptic bootloader line.
            module_cmd = [sys.executable, "-m", "yt_dlp"] if _has_yt_dlp_module() else None
            if module_cmd and command != module_cmd:
                code, tail = _run_once(module_cmd)
                stderr = "\n".join(tail)
            if code != 0 and _is_bootstrap_failure(stderr):
                raise SourceUnavailable(
                    "yt-dlp could not start on this computer. Install the yt-dlp Python package or replace tools/yt-dlp/yt-dlp.exe.",
                    code="download_failed",
                    detail="\n".join(tail[-8:]),
                )
        if code != 0:
            if _is_broken(stderr):
                try:
                    subprocess.run(
                        [*command, "--update-to", "nightly"],
                        capture_output=True,
                        timeout=180,
                        env=env,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass
                code, tail = _run_once()
                stderr = "\n".join(tail)
            if code != 0:
                _raise_if_blocked(guard)
                message = _failure_line(tail, code)
                raise SourceUnavailable(
                    f"That link could not be fetched: {message}",
                    code="download_failed",
                    detail="\n".join(tail[-8:]),
                )

        produced = sorted(work.glob("*.mp4"), key=lambda p: p.stat().st_size, reverse=True)
        if not produced:
            produced = sorted(work.glob("*.*"), key=lambda p: p.stat().st_size, reverse=True)
        if not produced:
            raise SourceUnavailable("yt-dlp reported success but produced no file.", code="download_empty")

        return ingest_local(
            workspace_id,
            produced[0],
            kind="url",
            origin_url=clean,
            language_hint=language_hint,
            title=produced[0].stem,
            move=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise SourceUnavailable(
            f"The download did not finish within {timeout_s // 60} minutes.", code="download_timeout"
        ) from exc
    except FileNotFoundError as exc:
        raise SourceUnavailable(f"yt-dlp could not be started: {exc}", code="ytdlp_missing") from exc
    finally:
        guard.stop()
        shutil.rmtree(work, ignore_errors=True)


def _run_download(argv: list[str], timeout_s: int) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(argv, capture_output=True, timeout=timeout_s, check=False)


def _run_download_stream(
    argv: list[str],
    timeout_s: int,
    on_progress: Any = None,
    env: dict[str, str] | None = None,
) -> tuple[int, list[str]]:
    """Run yt-dlp while streaming its output, reporting download progress."""
    tail: list[str] = []
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env if env is not None else child_env(),
        )
    except FileNotFoundError as exc:
        return 127, [str(exc)]
    import time as _time

    deadline = _time.monotonic() + timeout_s
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip("\r\n")
            if not line:
                continue
            tail.append(line)
            if len(tail) > 40:
                tail.pop(0)
            match = re.search(r"\[download\]\s+(\d+(?:\.\d+)?)%", line)
            if match and on_progress is not None:
                try:
                    pct = float(match.group(1)) / 100.0
                    on_progress(pct, f"Downloading {match.group(1)}%")
                except Exception:  # noqa: BLE001
                    pass
            if _time.monotonic() > deadline:
                proc.kill()
                return -1, tail + ["download timed out"]
        proc.wait(timeout=max(1, deadline - _time.monotonic()))
    except subprocess.TimeoutExpired:
        proc.kill()
        return -1, tail + ["download timed out"]
    return int(proc.returncode or 0), tail


def _raise_if_blocked(guard: net.DownloadGuard) -> None:
    if guard.blocked:
        raise ValidationError(
            "That link leads to a private network, so TwistClip stopped the download.", code="url_host"
        )


def _validate_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValidationError("Only http and https links can be imported.", code="url_scheme")
    if not parsed.netloc:
        raise ValidationError("That link has no host.", code="url_host")
    host = parsed.hostname or ""
    if host.lower() in {"localhost", "localhost."}:
        raise ValidationError("That link points at this computer.", code="url_host")
    import ipaddress
    import socket

    try:
        addr = ipaddress.ip_address(host)
        addresses = [str(addr)]
    except ValueError:
        addresses = []
        try:
            for info in socket.getaddrinfo(host, None):
                addresses.append(info[4][0])
        except socket.gaierror:
            raise ValidationError("That website could not be found. Check the link for typing mistakes and check your internet.", code="url_host")
    for raw in addresses:
        try:
            addr = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if not net.is_public_address(str(addr)):
            raise ValidationError("That link points at a private network.", code="url_host")
    return url.strip()


def _live_stream_urls(url: str, max_height: int, guard: net.DownloadGuard) -> tuple[list[str], str | None]:
    """Resolve a live page to stream URLs and its title."""
    command = ytdlp_command()
    if not command:
        return [url], None
    fmt = (
        f"bv*[height<={max_height}][vcodec^=avc1]+ba/"
        f"b[height<={max_height}]/bv*[height<={max_height}]+ba/b"
    )
    argv = [*command, "--ignore-config", "--no-playlist", "--no-warnings", "-g", "--print", "%(title)s", "-f", fmt]
    argv += [*guard.args, url]
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, timeout=120, check=False, env=guard.env(child_env())
        )
    except (OSError, subprocess.TimeoutExpired):
        return [url], None
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    urls = [line for line in lines if line.startswith("http")]
    title = next((line for line in lines if not line.startswith("http")), None)
    return (urls[:2], title) if proc.returncode == 0 and urls else ([url], title)


_LIVE_PROTOCOLS = "http,https,tls,tcp,crypto,httpproxy,data"


def ingest_live(
    workspace_id: str,
    url: str,
    *,
    seconds: int = 300,
    max_height: int = 720,
    language_hint: str | None = None,
    on_progress: Any = None,
) -> Source:
    """Record the next part of a live stream, then store it like any other source."""
    clean = _validate_url(url)
    seconds = max(10, min(3600, int(seconds)))
    ffmpeg_bin = ffmpeg.MediaBinaries().require_ffmpeg()
    guard = net.DownloadGuard()
    work = settings.get().work_dir / f"live-{os.urandom(6).hex()}"
    work.mkdir(parents=True, exist_ok=True)
    target = work / "live.mp4"

    input_args: list[str] = []
    maps: list[str] = []

    def _run(transcode: bool) -> None:
        argv = [ffmpeg_bin, "-hide_banner", "-nostdin", "-y", *input_args]
        if maps:
            argv += maps
        argv += ["-t", str(seconds)]
        if transcode:
            argv += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "128k"]
        else:
            argv += ["-c", "copy"]
        argv += ["-movflags", "+faststart", str(target)]
        ffmpeg.run_with_progress(
            argv,
            total_ms=seconds * 1000,
            on_progress=on_progress,
            timeout=seconds + 180,
            cwd=work,
            env=guard.env(dict(os.environ)),
        )

    guard.start()
    try:
        stream_urls, stream_title = _live_stream_urls(clean, max_height, guard)
        for stream in stream_urls:
            # A live playlist may only lead to more web addresses, never to files here.
            input_args += ["-protocol_whitelist", _LIVE_PROTOCOLS, "-i", stream]
        if len(stream_urls) >= 2:
            maps += ["-map", "0:v:0", "-map", "1:a:0"]
        try:
            _run(transcode=False)
        except MediaError:
            _raise_if_blocked(guard)
            _run(transcode=True)
        if not target.is_file() or target.stat().st_size < MIN_BYTES:
            raise SourceUnavailable("The live stream produced no usable video.", code="download_empty")
        return ingest_local(
            workspace_id,
            target,
            kind="url",
            origin_url=clean,
            language_hint=language_hint,
            title=stream_title,
            move=True,
        )
    finally:
        guard.stop()
        shutil.rmtree(work, ignore_errors=True)


def ingest_any(
    workspace_id: str,
    *,
    path: str | None = None,
    url: str | None = None,
    language_hint: str | None = None,
    live_seconds: int | None = None,
    part_ms: tuple[int, int] | None = None,
    on_progress: Any = None,
) -> Source:
    if path:
        return ingest_local(workspace_id, path, language_hint=language_hint, on_progress=on_progress)
    if url:
        if live_seconds:
            return ingest_live(
                workspace_id,
                url,
                seconds=live_seconds,
                language_hint=language_hint,
                on_progress=on_progress,
            )
        return ingest_url(workspace_id, url, language_hint=language_hint, part_ms=part_ms, on_progress=on_progress)
    raise ValidationError("Provide a file or a link.", code="source_required")
