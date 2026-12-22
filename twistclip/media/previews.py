"""Small, quick copies of the media for the screen. Never used for an export.

The editor plays a light copy of the clip's own part of the video, so a clip can
be watched and edited before it is ever exported. The analyse screen shows a few
stills from the video while the work runs.
"""

from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path

from twistclip import settings
from twistclip.domain.errors import MediaError, NotFound
from twistclip.domain.models import Clip, Source
from twistclip.media import ffmpeg

LONG_SIDE = 960
KEEP_PREVIEWS = 40
FRAMES = 8

_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _lock_for(key: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def _folder(name: str) -> Path:
    folder = settings.get().data_dir / "cache" / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _make(target: Path, args: list[str], *, timeout: float) -> Path:
    """Write to a side file first: a half-made file must never be served."""
    if not Path(args[args.index("-i") + 1]).is_file():
        raise NotFound("The source media is gone.", code="source_missing")
    part = target.with_name(f"{target.stem}.{uuid.uuid4().hex[:8]}.part{target.suffix}")
    try:
        ffmpeg.run(
            [ffmpeg.MediaBinaries().require_ffmpeg(), "-y", "-hide_banner", "-v", "error", *args, str(part)],
            timeout=timeout,
        )
        if not part.is_file() or part.stat().st_size == 0:
            raise MediaError("The preview could not be made.", code="preview_failed")
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


def clip_preview(clip: Clip, source: Source) -> Path:
    """The clip's part of the source, uncropped, with a picture you can seek quickly."""
    folder = _folder("previews")
    target = folder / f"{clip.id}-{source.sha256[:8]}-{clip.start_ms}-{clip.end_ms}.mp4"
    with _lock_for(target.name):
        if target.is_file():
            os.utime(target)
            return target
        _prune(folder)
        side = LONG_SIDE
        seconds = clip.duration_ms / 1000.0
        args = ["-ss", f"{clip.start_ms / 1000.0:.3f}", "-t", f"{seconds:.3f}", "-i", source.storage_path]
        args += ["-map", "0:v:0", "-map", "0:a:0?"]
        args += [
            "-vf",
            f"scale=w='if(gte(iw,ih),min({side},iw),-2)':h='if(gte(iw,ih),-2,min({side},ih))',"
            "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,fps=30",
        ]
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-g", "10", "-pix_fmt", "yuv420p"]
        args += ["-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart"]
        return _make(target, args, timeout=max(180.0, seconds * 6 + 60))


def source_frame(source: Source, index: int, *, height: int = 200) -> Path:
    """One of a few evenly spaced stills from the whole video."""
    index = max(0, min(FRAMES - 1, index))
    target = _folder("frames") / f"{source.id}-{index}{'' if height == 200 else f'-{height}'}.jpg"
    with _lock_for(target.name):
        if target.is_file():
            return target
        at = source.duration_ms / 1000.0 * (index + 0.5) / FRAMES
        args = ["-ss", f"{at:.3f}", "-i", source.storage_path, "-frames:v", "1"]
        args += ["-vf", f"scale=-2:{height}", "-q:v", "5"]
        return _make(target, args, timeout=60)


def _prune(folder: Path) -> None:
    """Keep the newest few. A dropped preview is simply made again."""
    files = sorted(folder.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[KEEP_PREVIEWS - 1 :]:
        try:
            old.unlink()
        except OSError:
            continue  # still being played
