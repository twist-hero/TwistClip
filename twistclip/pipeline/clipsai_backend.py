"""Optional ClipsAI backend (https://github.com/ClipsAI/clipsai).

ClipsAI finds engaging clips by detecting topic shifts in the transcript
(TextTiling over BERT embeddings). It is heavy (torch, pyannote, WhisperX) and
is therefore an optional dependency: the product runs without it.

This module is imported lazily. If ``clipsai`` is not installed, ``available``
is False and ``find_clips`` returns None; the caller falls back to the
heuristic scorer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    import clipsai as _clipsai  # noqa: F401

    available = True
except Exception:  # noqa: BLE001 - optional dependency
    _clipsai = None
    available = False


def find_clips(source_path: str | Path, *, min_duration: int = 15, max_duration: int = 900) -> list[tuple[int, int]] | None:
    """Return (start_ms, end_ms) pairs found by ClipsAI, or None if unavailable."""
    if not available or _clipsai is None:
        return None
    try:
        transcriber = _clipsai.Transcriber()
        transcription = transcriber.transcribe(audio_file_path=str(source_path))
        finder = _clipsai.ClipFinder(min_clip_duration=min_duration, max_clip_duration=max_duration)
        clips = finder.find_clips(transcription=transcription)
    except Exception:  # noqa: BLE001 - never block the pipeline
        return None
    out: list[tuple[int, int]] = []
    for c in clips or []:
        try:
            s = float(getattr(c, "start_time", 0))
            e = float(getattr(c, "end_time", 0))
        except (TypeError, ValueError):
            continue
        if e > s:
            out.append((int(s * 1000), int(e * 1000)))
    return out if out else None
