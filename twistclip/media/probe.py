"""ffprobe wrapper producing one normalised metadata shape.

The reference calls ffprobe ad hoc and reads whatever field happens to be there.
Here every consumer sees the same dict, including the two fields that actually
cause downstream bugs when ignored: rotation and sample aspect ratio.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from twistclip.domain.errors import MediaError
from twistclip.media import ffmpeg

_VIDEO_CODECS = {"h264", "hevc", "vp9", "av1", "mpeg4", "prores", "dnxhd", "theora", "mjpeg"}
_AUDIO_CODECS = {"aac", "mp3", "opus", "vorbis", "pcm_s16le", "pcm_s24le", "flac", "ac3", "eac3", "alac"}


def _ratio(value: str | None, default: float = 1.0) -> float:
    if not value or value in {"0/0", "N/A"}:
        return default
    if "/" in value:
        num, _, den = value.partition("/")
        try:
            d = float(den)
            return float(num) / d if d else default
        except ValueError:
            return default
    try:
        return float(value)
    except ValueError:
        return default


def _rotation(stream: dict[str, Any]) -> int:
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            try:
                return int(float(side["rotation"])) % 360
            except (TypeError, ValueError):
                pass
    tags = stream.get("tags") or {}
    try:
        return int(float(tags.get("rotate", 0))) % 360
    except (TypeError, ValueError):
        return 0


_HEAD_BYTES = 4096
_TEXT_BYTES = frozenset(range(0x20, 0x7F)) | {0x09, 0x0A, 0x0D}


def _media_head(path: Path) -> bytes:
    """The first bytes ffmpeg judges a file by, which come after any ID3 tags."""
    with open(path, "rb") as fh:
        offset = 0
        head = fh.read(_HEAD_BYTES)
        for _ in range(16):
            if len(head) < 10 or head[:3] != b"ID3":
                break
            size = 0
            for byte in head[6:10]:
                size = (size << 7) | (byte & 0x7F)
            offset += 10 + size + (10 if head[5] & 0x10 else 0)
            fh.seek(offset)
            head = fh.read(_HEAD_BYTES)
    return head


def require_media(path: str | Path) -> None:
    """Refuse a "video" that is really a text file pointing at other files.

    Playlists (.m3u8), concat lists, DASH manifests, SDP files and AviSynth
    scripts hold no picture or sound of their own. ffmpeg follows what they
    point at, which could be any file on this computer or any device on the
    network. All of them are plain text, and no real recording is.
    """
    try:
        head = _media_head(Path(path))
    except OSError as exc:
        raise MediaError("That file could not be opened.", code="source_missing") from exc
    head = head.removeprefix(b"\xef\xbb\xbf")
    if not head:
        return
    if head.lstrip().startswith((b"#EXTM3U", b"ffconcat", b"<?xml", b"<MPD")):
        text = True
    else:
        text = sum(byte in _TEXT_BYTES for byte in head) >= len(head) * 0.95
    if text:
        raise MediaError(
            "That file is not a real video. It is a text file that points at other files. "
            "Choose the video itself, such as an MP4.",
            code="not_media",
        )


def probe(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise MediaError(f"No file at {p}", code="source_missing")
    if p.stat().st_size == 0:
        raise MediaError(f"{p.name} is empty.", code="source_empty")
    require_media(p)

    proc = ffmpeg.ffprobe(
        [
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(p),
        ],
        timeout=120,
    )
    try:
        doc = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError as exc:
        raise MediaError("ffprobe returned unreadable output.", code="probe_failed") from exc

    streams: list[dict[str, Any]] = doc.get("streams") or []
    fmt: dict[str, Any] = doc.get("format") or {}

    video = next((s for s in streams if s.get("codec_type") == "video" and s.get("codec_name") in _VIDEO_CODECS), None)
    if video is None:
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if video is None:
        raise MediaError(f"{p.name} has no video stream.", code="no_video_stream")

    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    rot = _rotation(video)
    if rot in (90, 270):
        width, height = height, width

    duration_s = 0.0
    for candidate in (fmt.get("duration"), video.get("duration"), audio.get("duration") if audio else None):
        try:
            v = float(candidate)
        except (TypeError, ValueError):
            continue
        if v > 0:
            duration_s = v
            break

    fps = _ratio(video.get("avg_frame_rate")) or _ratio(video.get("r_frame_rate"), 30.0) or 30.0
    if fps <= 0 or fps > 240:
        fps = 30.0

    return {
        "path": str(p),
        "size_bytes": p.stat().st_size,
        "duration_ms": int(round(duration_s * 1000)),
        "width": width,
        "height": height,
        "fps": round(fps, 3),
        "rotation": rot,
        "sar": _ratio(video.get("sample_aspect_ratio")),
        "has_audio": audio is not None,
        "video_codec": video.get("codec_name"),
        "audio_codec": (audio or {}).get("codec_name"),
        "audio_channels": int((audio or {}).get("channels") or 0),
        "audio_sample_rate": int((audio or {}).get("sample_rate") or 0),
        "bitrate": int(fmt.get("bit_rate") or 0),
        "container": fmt.get("format_name"),
        "nb_streams": len(streams),
        "raw": {"format": fmt, "streams": streams},
    }


def summarise(meta: dict[str, Any]) -> str:
    """One line for logs and CLI output."""
    return (
        f"{meta['width']}x{meta['height']} @ {meta['fps']:g}fps · "
        f"{meta['duration_ms'] / 1000:.1f}s · "
        f"{'audio ' + str(meta['audio_codec']) if meta['has_audio'] else 'no audio'} · "
        f"{(meta['video_codec'] or 'unknown')}"
    )
