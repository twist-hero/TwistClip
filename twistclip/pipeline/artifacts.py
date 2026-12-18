"""Stored intermediates that let a job resume instead of restart.

The expensive analysis stages — decoding the audio into a loudness envelope, and
sampling the frame for faces — are deterministic functions of the source bytes.
They are stored per source with a version tag, so a retry after a crash, a second
analysis of the same project, or a second project on the same video all skip the
work that already exists. The reference recomputes both on every run; its queue
also drops the whole project when the process dies.

Three rules make this safe:

* the key is ``source_id``, never ``project_id`` — the bytes are the identity;
* the payload carries ``VERSION``, so a change to the producer invalidates old
  rows without a migration;
* an empty result is *not* stored. An empty face track means "no model
  installed", and caching that would keep the static crop after the model was
  installed later.
"""

from __future__ import annotations

from typing import Any

from twistclip.domain.models import Source
from twistclip.media.audio import Envelope
from twistclip.media.tracking import FaceSample, FaceTrack
from twistclip.store import repo

# Bump when the shape or the meaning of a stored payload changes.
VERSION = "1"
ENVELOPE = "audio.envelope"
FACES = "faces.track"


def save_envelope(source: Source, env: Envelope) -> None:
    if not env.values:
        return
    repo.put_artifact(
        source.id,
        ENVELOPE,
        {
            "values": [round(float(v), 2) for v in env.values],
            "hop_ms": int(env.hop_ms),
            "start_ms": int(env.start_ms),
        },
        version=VERSION,
    )


def load_envelope(source: Source) -> Envelope | None:
    """The stored envelope, or None when absent or unreadable."""
    doc: dict[str, Any] | None = repo.get_artifact(source.id, ENVELOPE, version=VERSION)
    if not doc:
        return None
    try:
        values = [float(v) for v in doc["values"]]
        hop_ms = int(doc["hop_ms"])
        start_ms = int(doc["start_ms"])
    except (KeyError, TypeError, ValueError):
        return None
    if not values or hop_ms <= 0:
        return None
    return Envelope(values=values, hop_ms=hop_ms, start_ms=start_ms)


def save_face_track(source: Source, track: FaceTrack) -> None:
    if not track.samples:
        return
    repo.put_artifact(
        source.id,
        FACES,
        {
            "fps": float(track.fps),
            # [t_ms, cx, cy, w, h, score] per sample: short keys, readable JSON.
            "samples": [
                [
                    int(s.t_ms),
                    round(float(s.cx), 4),
                    round(float(s.cy), 4),
                    round(float(s.w), 4),
                    round(float(s.h), 4),
                    round(float(s.score), 3),
                ]
                for s in track.samples
            ],
        },
        version=VERSION,
    )


def load_face_track(source: Source) -> FaceTrack | None:
    """The stored track, or None when absent, unreadable or empty."""
    doc: dict[str, Any] | None = repo.get_artifact(source.id, FACES, version=VERSION)
    if not doc:
        return None
    try:
        fps = float(doc.get("fps", 10.0))
        samples = [
            FaceSample(
                t_ms=int(row[0]),
                cx=float(row[1]),
                cy=float(row[2]),
                w=float(row[3]),
                h=float(row[4]),
                score=float(row[5]) if len(row) > 5 else 1.0,
            )
            for row in doc["samples"]
        ]
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if not samples:
        return None
    return FaceTrack(samples=samples, fps=fps or 10.0)


def forget(source: Source, kind: str | None = None) -> int:
    """Drop stored artifacts for one source. Returns how many rows went."""
    return repo.delete_artifacts(source.id, kind=kind)
