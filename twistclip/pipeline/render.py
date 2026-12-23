"""Executing a render plan.

The plan is compiled first and hashed; the hash is the cache key. Identical
inputs therefore never re-encode, which is what makes "re-export after a caption
tweak" cheap and what makes a support ticket reproducible.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable

from twistclip import settings
from twistclip.domain.errors import MediaError, RenderFailed
from twistclip.domain.models import (
    BrandKit,
    Clip,
    ClipState,
    OutputPlan,
    Project,
    Render,
    RenderPlan,
    Source,
    Transcript,
    canvas_for,
)
from twistclip.media import branding, ffmpeg, motion, plans, probe
from twistclip.store import db, repo

PREVIEW = OutputPlan(short_side=480, crf=26, preset="veryfast", audio_bitrate="128k")
FINAL_PRESETS = ("ultrafast", "veryfast", "fast", "medium", "slow")


def output_path(project: Project, clip: Clip, plan_hash: str) -> Path:
    folder = settings.get().renders_dir / project.id
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{clip.idx:02d}-{clip.id}-{plan_hash[:8]}.mp4"


def compile_for(
    *,
    clip: Clip,
    source: Source,
    transcript: Transcript | None,
    project: Project,
    brand: BrandKit | None = None,
    state: ClipState | None = None,
    short_side: int = 1080,
    watermark_text: str | None = None,
    output_profile: OutputPlan | None = None,
) -> RenderPlan:
    return plans.compile_plan(
        clip=clip,
        source=source,
        state=state,
        transcript=transcript,
        options=project.options,
        brand=brand,
        short_side=short_side,
        watermark_text=watermark_text,
        output_profile=output_profile,
    )


def render_clip(
    *,
    clip: Clip,
    source: Source,
    transcript: Transcript | None,
    project: Project,
    brand: BrandKit | None = None,
    state: ClipState | None = None,
    short_side: int = 1080,
    watermark_text: str | None = None,
    force: bool = False,
    preview: bool = False,
    clean_copy: Path | None = None,
    on_progress: Any = None,
) -> tuple[Render, RenderPlan]:
    """Render one clip. Returns the stored render plus the plan that produced it.

    With ``clean_copy`` the video goes to that file without TwistClip's own logo,
    and it is not kept among the clip's exports.
    """
    plan = compile_for(
        clip=clip,
        source=source,
        transcript=transcript,
        project=project,
        brand=brand,
        state=state,
        short_side=PREVIEW.short_side if preview else short_side,
        watermark_text=watermark_text,
        output_profile=PREVIEW if preview else None,
    )

    if clean_copy is not None:
        plan = plans.without_app_logo(plan)
    digest = plan.plan_hash()
    if not force and clean_copy is None:
        cached = repo.find_render(clip.id, digest)
        if cached is not None and Path(cached.path).is_file() and Path(cached.path).stat().st_size > 0:
            if on_progress is not None:
                try:
                    on_progress(1.0, "Cached render")
                except Exception:  # noqa: BLE001
                    pass
            return cached, plan

    target = clean_copy or output_path(project, clip, digest)
    work = Path(tempfile.mkdtemp(prefix="tc-render-", dir=str(settings.get().work_dir)))
    try:
        st = state or clip.state
        hidden = branding.captions_hidden(brand)
        if hidden and not st.audio.dub:
            plan = plans.without_captions(plan)
        if plan.captions and plan.captions.cues:
            if st.captions.translate_to:
                from twistclip.media import translate

                plan = translate.translate_plan(plan, st.captions.translate_to)
            if st.audio.dub:
                from twistclip.media import dubbing

                plan = dubbing.dub_plan(plan, work)
        if hidden:
            # A dub reads the captions aloud, so they are only dropped after it.
            plan = plans.without_captions(plan)
        plans.write_ass(plan, work)
        films = []
        encoding = on_progress
        if plan.motion:
            # Drawing comes first and takes about as long as encoding half a minute.
            share = 0.5 if on_progress is not None else 0.0
            drew = False

            def drawing(done: float) -> None:
                nonlocal drew
                drew = True
                on_progress(done * share, "Drawing the moving graphics")

            # Always drawn at the full size, so every export size shares one film.
            films = motion.films(
                plan.motion, *canvas_for(plan.ratio, 1080), on_progress=drawing if on_progress is not None else None
            )
            if drew:
                encoding = lambda done, message: on_progress(share + done * (1 - share), message)  # noqa: E731
        argv = plans.to_ffmpeg(plan, source.storage_path, target, workdir=work, films=films)

        # Speed changes the output length, so the check follows the plan, not the trim.
        intro_ms = plan.intro.duration_ms if plan.intro else 0
        outro_ms = plan.outro.duration_ms if plan.outro else 0
        out_ms = plan.body_ms + intro_ms + outro_ms
        span_s = max(1.0, out_ms / 1000.0)
        timeout = max(300.0, span_s * 6.0 + 120.0)
        try:
            ffmpeg.run_with_progress(
                [ffmpeg.MediaBinaries().require_ffmpeg(), *argv],
                total_ms=out_ms,
                on_progress=encoding,
                timeout=timeout,
                cwd=work,
            )
        except MediaError as exc:
            raise RenderFailed(f"Render failed: {exc.message}", detail=exc.detail) from exc

        if not target.is_file() or target.stat().st_size == 0:
            raise RenderFailed("ffmpeg finished without producing a file.")

        meta = probe.probe(target)
        if meta["duration_ms"] <= 0:
            raise RenderFailed("The rendered file has no duration; the encode is unusable.")
        if abs(meta["duration_ms"] - out_ms) > max(4000, out_ms * 0.35):
            raise RenderFailed(
                f"The render is {meta['duration_ms'] / 1000:.1f}s but the plan asked for "
                f"{out_ms / 1000:.1f}s.",
                detail={"expected_ms": out_ms, "actual_ms": meta["duration_ms"]},
            )

        render = Render(
            clip_id=clip.id,
            plan_hash=digest,
            path=str(target),
            bytes=target.stat().st_size,
            short_side=plan.output.short_side,
            intro_ms=intro_ms,
            outro_ms=outro_ms,
            created_at=db.now_ms(),
        )
        return (render if clean_copy is not None else repo.insert_render(render)), plan
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cache_stats(clip_ids: list[str]) -> dict[str, int]:
    hits = 0
    files = 0
    for clip_id in clip_ids:
        for render in repo.list_renders(clip_id):
            files += 1
            if Path(render.path).is_file():
                hits += 1
    return {"renders": files, "present": hits}


def plan_argv(
    *,
    clip: Clip,
    source: Source,
    transcript: Transcript | None,
    project: Project,
    short_side: int = 1080,
    watermark_text: str | None = None,
) -> tuple[RenderPlan, list[str]]:
    """Compile a plan and return the argv without running it. Used by ``cli plan``."""
    plan = compile_for(
        clip=clip,
        source=source,
        transcript=transcript,
        project=project,
        short_side=short_side,
        watermark_text=watermark_text,
    )
    argv = plans.to_ffmpeg(plan, source.storage_path, "<output.mp4>", workdir="<workdir>")
    return plan, argv
