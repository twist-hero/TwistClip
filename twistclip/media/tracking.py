"""Face tracking: samples, smoothing, and a solved crop path.

The reference samples faces at 5 fps and switches layout between spans, which is
why its crops jump. The approach here is a continuous path: sample at 10 fps,
smooth, then emit a small number of keyframes that the renderer interpolates
linearly. Fewer pixels moved per frame, no visible step, and the path stays
editable as data.

Nothing in this module imports a model. ``detect_faces`` is the only function
that needs one, and it reports absence instead of raising so the pipeline can
degrade to a static crop.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from twistclip.domain.models import CropPlan, CropPoint


@dataclass(frozen=True, slots=True)
class FaceSample:
    t_ms: int
    cx: float  # normalised centre, 0..1
    cy: float
    w: float  # normalised width
    h: float
    score: float = 1.0


@dataclass(slots=True)
class FaceTrack:
    samples: list[FaceSample]
    fps: float = 10.0

    def between(self, start_ms: int, end_ms: int) -> list[FaceSample]:
        return [s for s in self.samples if start_ms <= s.t_ms <= end_ms]

    def dominant(self, start_ms: int, end_ms: int) -> FaceSample | None:
        window = self.between(start_ms, end_ms)
        if not window:
            return None
        return max(window, key=lambda s: (s.w * s.h) * s.score)


def smoothed(track: FaceTrack, window: int = 5) -> FaceTrack:
    """Moving average over the sample sequence. Kills detector jitter."""
    if window <= 1 or len(track.samples) < 3:
        return track
    out: list[FaceSample] = []
    half = window // 2
    for i, s in enumerate(track.samples):
        lo = max(0, i - half)
        hi = min(len(track.samples), i + half + 1)
        chunk = track.samples[lo:hi]
        out.append(
            FaceSample(
                t_ms=s.t_ms,
                cx=sum(c.cx for c in chunk) / len(chunk),
                cy=sum(c.cy for c in chunk) / len(chunk),
                w=sum(c.w for c in chunk) / len(chunk),
                h=sum(c.h for c in chunk) / len(chunk),
                score=s.score,
            )
        )
    return FaceTrack(samples=out, fps=track.fps)


def find_overlay(track: FaceTrack) -> FaceSample | None:
    """Detect a webcam bubble: small, high-confidence, parked in a corner.

    A screen recording's talking head must not drag the crop away from the
    content. This is a geometric judgement, not a model call — it is cheap,
    explainable, and it fails loudly (returns None) rather than silently
    cropping to the wrong thing.
    """
    if not track.samples:
        return None

    def corner(s: FaceSample) -> bool:
        return s.h < 0.30 and s.score >= 0.6 and (s.cx < 0.30 or s.cx > 0.70) and (s.cy < 0.35 or s.cy > 0.65)

    candidates = [s for s in track.samples if corner(s)]
    if len(candidates) < 5 or len(candidates) < len(track.samples) * 0.3:
        return None

    cx = _median([c.cx for c in candidates])
    cy = _median([c.cy for c in candidates])
    h = _median([c.h for c in candidates])
    near = lambda s: abs(s.cx - cx) < max(0.04, h * 0.6) and abs(s.cy - cy) < max(0.04, h * 0.6)  # noqa: E731
    persistent = sum(1 for s in track.samples if corner(s) and near(s))
    if persistent < len(track.samples) * 0.3:
        return None
    return FaceSample(t_ms=0, cx=cx, cy=cy, w=h, h=h, score=1.0)


def subject_path(
    track: FaceTrack,
    *,
    start_ms: int,
    end_ms: int,
    source_w: int,
    source_h: int,
    canvas_w: int,
    canvas_h: int,
    zoom: float = 1.0,
    fallback: tuple[float, float] = (0.5, 0.5),
    keyframe_ms: int = 400,
    deadband: float = 0.035,
) -> tuple[CropPlan, list[CropPoint]]:
    """Solve a crop window and its path across a clip.

    Returns the geometry plus the keyframes in absolute source time. The caller
    shifts them to clip-relative time when it compiles the plan.
    """
    crop_w, crop_h = crop_size(source_w, source_h, canvas_w, canvas_h, zoom)
    max_x = max(0, source_w - crop_w)
    max_y = max(0, source_h - crop_h)

    def to_left(cx: float, cy: float) -> tuple[int, int]:
        left = int(round(cx * source_w - crop_w / 2))
        top = int(round(cy * source_h - crop_h / 2))
        return min(max(0, left), max_x), min(max(0, top), max_y)

    window = smoothed(track).between(start_ms, end_ms) if track.samples else []
    if not window:
        x, y = to_left(*fallback)
        base = CropPlan(src_w=source_w, src_h=source_h, w=crop_w, h=crop_h)
        return base, [CropPoint(t_ms=start_ms, x=x, y=y)]

    # Collapse to one point per keyframe window, using the dominant face.
    buckets: dict[int, list[FaceSample]] = {}
    for s in window:
        buckets.setdefault((s.t_ms - start_ms) // keyframe_ms, []).append(s)

    points: list[CropPoint] = []
    last_xy: tuple[int, int] | None = None
    for key in sorted(buckets):
        chunk = buckets[key]
        cx = sum(c.cx for c in chunk) / len(chunk)
        cy = sum(c.cy for c in chunk) / len(chunk)
        x, y = to_left(cx, cy)
        if last_xy is not None:
            # Deadband: ignore movement smaller than the threshold so the frame
            # does not drift for no reason.
            if abs(x - last_xy[0]) < max(2, deadband * crop_w) and abs(y - last_xy[1]) < max(2, deadband * crop_h):
                continue
        points.append(CropPoint(t_ms=start_ms + key * keyframe_ms, x=x, y=y))
        last_xy = (x, y)

    if not points:
        x, y = to_left(*fallback)
        points = [CropPoint(t_ms=start_ms, x=x, y=y)]

    plan = CropPlan(src_w=source_w, src_h=source_h, w=crop_w, h=crop_h, points=points)
    return plan, points


def crop_size(
    source_w: int, source_h: int, canvas_w: int, canvas_h: int, zoom: float = 1.0
) -> tuple[int, int]:
    """Largest source region with the canvas aspect ratio, divided by zoom."""
    target_ar = canvas_w / canvas_h
    source_ar = source_w / source_h
    if source_ar > target_ar:
        h = float(source_h)
        w = h * target_ar
    else:
        w = float(source_w)
        h = w / target_ar
    w /= max(1.0, zoom)
    h /= max(1.0, zoom)
    cw = max(2, int(round(w / 2)) * 2)
    ch = max(2, int(round(h / 2)) * 2)
    return min(cw, source_w - (source_w % 2)), min(ch, source_h - (source_h % 2))


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def detect_faces(
    video_path: str,
    *,
    fps: float = 10.0,
    max_ms: int | None = None,
) -> FaceTrack:
    """Detect faces with InsightFace when it is installed.

    Returns an empty track rather than raising: a missing model is a quality
    degradation, not a failed job. That distinction is the difference between a
    product that always works and one that refuses to start.
    """
    try:
        import cv2  # type: ignore[import-not-found]
        import insightface  # type: ignore[import-not-found]
    except Exception:
        return FaceTrack(samples=[], fps=fps)

    import tempfile
    from pathlib import Path

    from twistclip.media import ffmpeg

    try:
        app = insightface.app.FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
        app.prepare(ctx_id=-1, det_size=(640, 640))
    except Exception:
        return FaceTrack(samples=[], fps=fps)

    tmp = Path(tempfile.mkdtemp(prefix="tc-faces-"))
    pattern = str(tmp / "f%06d.jpg")
    args = ["-v", "error", "-nostdin", "-i", video_path, "-vf", f"fps={fps},scale=640:-2"]
    if max_ms:
        args += ["-t", f"{max_ms / 1000:.3f}"]
    args += [pattern]
    try:
        ffmpeg.run([ffmpeg.MediaBinaries().require_ffmpeg(), *args], timeout=1800)
    except Exception:
        return FaceTrack(samples=[], fps=fps)

    samples: list[FaceSample] = []
    step = 1000.0 / fps
    for idx, frame_path in enumerate(sorted(tmp.glob("f*.jpg"))):
        frame = cv2.imread(str(frame_path))
        if frame is None:
            continue
        h, w = frame.shape[:2]
        try:
            faces = app.get(frame)
        except Exception:
            continue
        for face in faces or []:
            x1, y1, x2, y2 = [float(v) for v in face.bbox]
            samples.append(
                FaceSample(
                    t_ms=int(round(idx * step)),
                    cx=((x1 + x2) / 2) / w,
                    cy=((y1 + y2) / 2) / h,
                    w=(x2 - x1) / w,
                    h=(y2 - y1) / h,
                    score=float(getattr(face, "det_score", 1.0)),
                )
            )
    for f in tmp.glob("*"):
        try:
            f.unlink()
        except OSError:
            pass
    try:
        tmp.rmdir()
    except OSError:
        pass
    return FaceTrack(samples=samples, fps=fps)


def path_variance(points: Sequence[CropPoint]) -> float:
    """Mean absolute movement per keyframe. Used by tests and diagnostics."""
    if len(points) < 2:
        return 0.0
    total = 0.0
    for a, b in zip(points, points[1:]):
        total += math.hypot(b.x - a.x, b.y - a.y)
    return total / (len(points) - 1)
