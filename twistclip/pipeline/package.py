"""Packaging: zip a project's renders, or stitch them into one continuous video.

Both operations work on files that already exist on disk, so they are safe to
re-run and cheap to retry. The join normalises every input to the same canvas,
sample rate and frame rate first — without that, the concat filter produces a
file whose duration drifts and whose audio desynchronises after the second clip.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from twistclip import settings
from twistclip.domain.errors import MediaError, ValidationError
from twistclip.domain.models import RATIOS, Project, Render, canvas_for
from twistclip.media import ffmpeg, probe

JOIN_SR = 48000
JOIN_FPS = 30


def exports_dir(project: Project) -> Path:
    folder = settings.get().renders_dir / project.id / "export"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def zip_renders(project: Project, renders: list[Render], *, name: str | None = None) -> Path:
    usable = [r for r in renders if Path(r.path).is_file()]
    if not usable:
        raise ValidationError("There is nothing to zip yet — export at least one clip.", code="nothing_to_package")

    safe = (name or project.title or project.id).strip() or project.id
    safe = "".join(c if (c.isalnum() or c in "-_ ") else "_" for c in safe).strip()[:60] or project.id
    target = exports_dir(project) / f"{safe}.zip"

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for idx, render in enumerate(sorted(usable, key=lambda r: r.path), start=1):
            src = Path(render.path)
            zf.write(src, arcname=f"{idx:02d}-{src.name}")
    return target


def _closest_ratio(width: int, height: int) -> str:
    """Nearest supported ratio to the pixels we actually have."""
    ar = width / max(1, height)
    best = "9:16"
    best_delta = float("inf")
    for name, (w, h) in RATIOS.items():
        delta = abs(ar - (w / h))
        if delta < best_delta:
            best, best_delta = name, delta
    return best


def join_renders(
    project: Project,
    renders: list[Render],
    *,
    ratio: str | None = None,
    short_side: int | None = None,
    name: str | None = None,
) -> Path:
    """Concatenate renders into one file.

    Both geometry defaults come from the inputs, not from a fixed preset: a join
    must never upscale 480p previews to 1080p, and it must not letterbox a set of
    1:1 clips into a 9:16 frame. Pass either argument to force a canvas.
    """
    usable = [r for r in renders if Path(r.path).is_file()]
    if len(usable) < 2:
        raise ValidationError("Joining needs at least two exported clips.", code="nothing_to_join")

    if ratio is None:
        first = probe.probe(usable[0].path)
        ratio = _closest_ratio(int(first["width"]), int(first["height"]))
    if short_side is None:
        short_side = min((r.short_side or 0) for r in usable) or 1080

    width, height = canvas_for(ratio, short_side)
    safe = (name or project.title or project.id).strip() or project.id
    safe = "".join(c if (c.isalnum() or c in "-_ ") else "_" for c in safe).strip()[:60] or project.id
    target = exports_dir(project) / f"{safe}-joined.mp4"

    argv: list[str] = [ffmpeg.MediaBinaries().require_ffmpeg(), "-y"]
    for render in usable:
        argv += ["-i", str(render.path)]

    parts: list[str] = []
    labels: list[str] = []
    for i, render in enumerate(usable):
        # One video gets one intro and one outro, not one around every clip in it.
        skip_s = render.intro_ms / 1000.0 if i > 0 else 0.0
        cut_v = cut_a = ""
        if skip_s or (render.outro_ms and i < len(usable) - 1):
            end_ms = int(probe.probe(render.path)["duration_ms"])
            if i < len(usable) - 1:
                end_ms -= render.outro_ms
            span = f"start={skip_s:.3f}:end={end_ms / 1000.0:.3f}"
            cut_v = f"trim={span},setpts=PTS-STARTPTS,"
            cut_a = f"atrim={span},asetpts=PTS-STARTPTS,"
        parts.append(
            f"[{i}:v]{cut_v}scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={JOIN_FPS}[v{i}]"
        )
        parts.append(f"[{i}:a]{cut_a}aresample={JOIN_SR},aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
        labels.append(f"[v{i}][a{i}]")

    parts.append(f"{''.join(labels)}concat=n={len(usable)}:v=1:a=1[vout][aout]")

    argv += [
        "-filter_complex",
        ";".join(parts),
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        str(JOIN_SR),
        "-movflags",
        "+faststart",
        str(target),
    ]

    timeout = max(600.0, sum(r.bytes for r in usable) / 2_000_000 + 300.0)
    try:
        ffmpeg.run(argv, timeout=timeout)
    except MediaError as exc:
        raise MediaError(f"Joining failed: {exc.message}", detail=exc.detail) from exc

    if not target.is_file() or target.stat().st_size == 0:
        raise MediaError("Joining finished without producing a file.", code="join_failed")
    return target


def copy_export(render: Render, project: Project) -> Path:
    """Place a single render in the export folder under a friendly name."""
    src = Path(render.path)
    if not src.is_file():
        raise ValidationError("That render is missing from disk.", code="render_missing")
    target = exports_dir(project) / src.name
    if src.resolve() != target.resolve():
        shutil.copyfile(src, target)
    return target
