"""Export helpers for clip lists.

Writes a project's clips to JSON, SRT, and CMX 3600 EDL files so they can be
moved into an editor or shared.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _srt_time(ms: int) -> str:
    s, msr = divmod(max(0, ms), 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{msr:03d}"


def to_json(clips: list[Any], source_name: str = "") -> str:
    rows = []
    for c in clips:
        rows.append(
            {
                "index": getattr(c, "idx", None),
                "title": getattr(c, "title", ""),
                "start_ms": getattr(c, "start_ms", 0),
                "end_ms": getattr(c, "end_ms", 0),
                "duration_ms": getattr(c, "duration_ms", 0),
                "score": getattr(c, "score", 0.0),
                "hook": getattr(c, "hook", 0.0),
                "flow": getattr(c, "flow", 0.0),
                "value": getattr(c, "value", 0.0),
                "trend": getattr(c, "trend", 0.0),
                "rationale": getattr(c, "rationale", ""),
            }
        )
    return json.dumps({"source": source_name, "clips": rows}, indent=2, ensure_ascii=False)


def to_srt(clips: list[Any]) -> str:
    lines: list[str] = []
    for i, c in enumerate(clips, 1):
        start = _srt_time(getattr(c, "start_ms", 0))
        end = _srt_time(getattr(c, "end_ms", 0))
        title = getattr(c, "title", "") or f"Clip {i}"
        lines.append(str(i))
        lines.append(f"{start} --> {end}")
        lines.append(title)
        lines.append("")
    return "\n".join(lines)


def _edl_tc(ms: int, fps: int = 30) -> str:
    """CMX 3600 timecode: HH:MM:SS:FF (frames)."""
    total_frames = int(round(max(0, ms) / 1000.0 * fps))
    frames = total_frames % fps
    seconds = (total_frames // fps) % 60
    minutes = (total_frames // (fps * 60)) % 60
    hours = total_frames // (fps * 3600)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frames:02d}"


def to_edl(clips: list[Any], source_name: str = "SOURCE") -> str:
    lines = ["TITLE: TwistClip", "FCM: NON-DROP FRAME", ""]
    for i, c in enumerate(clips, 1):
        start_tc = _edl_tc(getattr(c, "start_ms", 0))
        end_tc = _edl_tc(getattr(c, "end_ms", 0))
        lines.append(
            f"{i:03d}  {source_name[:8].upper():<8} V     C        "
            f"{start_tc} {end_tc} {start_tc} {end_tc}"
        )
        title = getattr(c, "title", "") or f"Clip {i}"
        lines.append(f"     * {title}")
    return "\n".join(lines) + "\n"


def write_exports(clips: list[Any], out_dir: Path, source_name: str = "") -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    (out_dir / "clips.json").write_text(to_json(clips, source_name), encoding="utf-8")
    paths["json"] = out_dir / "clips.json"
    (out_dir / "clips.srt").write_text(to_srt(clips), encoding="utf-8")
    paths["srt"] = out_dir / "clips.srt"
    (out_dir / "clips.edl").write_text(to_edl(clips, source_name), encoding="utf-8")
    paths["edl"] = out_dir / "clips.edl"
    return paths