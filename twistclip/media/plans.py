"""The compile step: editable state in, an explicit render plan out, argv last.

This is the module that makes the product reproducible. Nothing here reads a
clock, an environment variable or a random number — the same inputs produce the
same plan, the same hash, and therefore the same file.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Sequence

from twistclip.domain.models import (
    BumperSpec,
    AudioPlan,
    BrandKit,
    Canvas,
    Clip,
    ClipState,
    CropPlan,
    CropPoint,
    MotionGraphic,
    OutputPlan,
    OverlaySpec,
    ProjectOptions,
    RenderPlan,
    Source,
    Transcript,
    Word,
    ZoomSpan,
    canvas_for,
    short_hash,
)
from twistclip.domain.errors import ValidationError
from twistclip.media import branding
from twistclip.media import captions as cap
from twistclip.media import probe
from twistclip.media.tracking import FaceTrack, find_overlay, subject_path

# Where platform chrome lives, as a fraction of frame height. Used by the crop
# solver to keep a subject out from under the UI, not only by captions.
SAFE_TOP = 0.10


def clip_window(clip: Clip, state: ClipState | None = None) -> tuple[int, int]:
    """Absolute source span for a clip, honouring a trim override."""
    trim = state.trim if state is not None else getattr(clip.state, "trim", None)
    if trim and len(trim) == 2:
        start = clip.start_ms + int(trim[0])
        end = clip.start_ms + int(trim[1])
        if end - start < 250:
            raise ValidationError("A clip must be at least 250 ms long.", detail={"start_ms": start, "end_ms": end})
        return max(0, start), end
    return clip.start_ms, clip.end_ms


FPS = 30
# Shorter leftovers between two cuts would only flash on screen.
MIN_KEEP_FRAMES = 3


def keep_parts(state: ClipState, *, clip_start: int, trim_start: int, trim_end: int) -> list[list[int]] | None:
    """What stays after the cuts, in ms from the trim start. ``None`` keeps all of it.

    Edges sit on whole frames, so picture and sound are cut at the same instant
    and cannot drift apart over many cuts.
    """
    span = trim_end - trim_start
    last = int(round(span * FPS / 1000))
    keep: list[tuple[int, int]] = []
    at = 0
    cut_any = False
    for start, end in state.cuts:
        a = max(0, min(last, int(round((clip_start + start - trim_start) * FPS / 1000))))
        b = max(0, min(last, int(round((clip_start + end - trim_start) * FPS / 1000))))
        if b <= a:
            continue
        cut_any = True
        if a - at >= MIN_KEEP_FRAMES:
            keep.append((at, a))
        at = max(at, b)
    if not cut_any:
        return None
    if last - at >= MIN_KEEP_FRAMES:
        keep.append((at, last))
    if sum(b - a for a, b in keep) * 1000 < 500 * FPS:
        raise ValidationError(
            "Almost everything in this clip is cut. Put some of it back first.", code="nothing_left"
        )
    return [[int(round(a * 1000 / FPS)), int(round(b * 1000 / FPS))] for a, b in keep]


def after_cuts(ms: float, keep: Sequence[Sequence[int]] | None) -> int:
    """Where a moment lands once the cut parts are gone."""
    if keep is None:
        return int(round(ms))
    done = 0
    for start, end in keep:
        if ms <= start:
            return done
        if ms < end:
            return int(round(done + ms - start))
        done += end - start
    return done


def before_cuts(ms: float, keep: Sequence[Sequence[int]] | None, *, is_end: bool = False) -> int:
    """The other way round. At a join, an end belongs to the part before it."""
    if keep is None:
        return int(round(ms))
    done = 0
    for start, end in keep:
        size = end - start
        if ms < done + size or (is_end and ms <= done + size):
            return int(round(start + ms - done))
        done += size
    return keep[-1][1]


def _overlap(start: int, end: int, spans: Sequence[Sequence[int]]) -> int:
    return sum(max(0, min(end, b) - max(start, a)) for a, b in spans)


def _is_cut(start: int, end: int, cuts: Sequence[Sequence[int]]) -> bool:
    """A word goes when more than half of it is cut."""
    return _overlap(start, end, cuts) * 2 > max(1, end - start)


def compile_plan(
    *,
    clip: Clip,
    source: Source,
    state: ClipState | None = None,
    transcript: Transcript | None = None,
    options: ProjectOptions | None = None,
    brand: BrandKit | None = None,
    track: FaceTrack | None = None,
    short_side: int = 1080,
    watermark_text: str | None = None,
    output_profile: OutputPlan | None = None,
) -> RenderPlan:
    st = state or clip.state
    # The headline lives on the clip; copy it into the state the solver reads.
    if not st.headline and clip.headline:
        st = st.model_copy(update={"headline": clip.headline})
    opts = options or ProjectOptions()
    trim_start, trim_end = clip_window(clip, st)
    canvas_w, canvas_h = canvas_for(st.ratio, short_side)
    span_ms = trim_end - trim_start

    crop = _solve_crop(
        source=source,
        state=st,
        track=track,
        trim_start=trim_start,
        trim_end=trim_end,
        canvas_w=canvas_w,
        canvas_h=canvas_h,
    )

    keep = keep_parts(st, clip_start=clip.start_ms, trim_start=trim_start, trim_end=trim_end)
    words = _clip_words(transcript, trim_start, trim_end, st.deleted_words)
    caption_plan = _solve_captions(
        words=words,
        state=st,
        canvas_w=canvas_w,
        canvas_h=canvas_h,
        trim_start=trim_start,
        trim_end=trim_end,
        watermark_text=watermark_text,
        brand=brand,
        clip_start_ms=clip.start_ms,
        keep=keep,
    )

    overlays = list(st.overlays)
    extras = (brand.extras if brand is not None else None) or {}
    logo_asset = branding.stamped_logo(brand)
    if logo_asset:
        # With no uploaded logo, or when the person chose the logo as the
        # watermark, the mark sits where the watermark does and follows its size.
        as_watermark = branding.logo_is_watermark(brand)
        overlays.append(
            OverlaySpec(
                kind="logo",
                asset=logo_asset,
                position=branding.stamped_logo_position(brand),
                opacity=float(extras.get("wm_opacity", 0.85) if as_watermark else extras.get("logo_opacity", 1.0)),
                scale=branding.stamped_logo_scale(brand),
            )
        )

    audio = _solve_audio(source=source, state=st, trim_start=trim_start, trim_end=trim_end)

    output = output_profile or OutputPlan(short_side=short_side)
    if output.short_side != short_side:
        output = output.model_copy(update={"short_side": short_side})
    expected_w, expected_h = canvas_for(st.ratio, output.short_side)
    if (canvas_w, canvas_h) != (expected_w, expected_h):  # pragma: no cover - guarded by caller
        raise ValidationError("Canvas does not match the requested output size.")

    return RenderPlan(
        source=source.ref(),
        ratio=st.ratio,
        canvas=Canvas(width=canvas_w, height=canvas_h, fps=30),
        trim_start_ms=trim_start,
        trim_end_ms=trim_end,
        crop=crop,
        captions=caption_plan,
        audio=audio,
        effects=st.effects,
        overlays=overlays,
        output=output,
        brand_kit_version=brand.version_tag() if brand else None,
        translate_to=st.captions.translate_to,
        dub=st.audio.dub,
        intro=branding.bumper(brand, "intro"),
        outro=branding.bumper(brand, "outro"),
        keep=keep,
        zooms=_solve_zooms(st, keep=keep, offset=trim_start - clip.start_ms, span=trim_end - trim_start),
        motion=_solve_motion(st, keep=keep, offset=trim_start - clip.start_ms, span=trim_end - trim_start),
    )


def _solve_motion(
    state: ClipState, *, keep: list[list[int]] | None, offset: int, span: int
) -> list[MotionGraphic]:
    """Animated graphics moved to the finished clip's time. Later ones lie on top."""
    out: list[MotionGraphic] = []
    for item in sorted(state.motion, key=lambda m: m.start_ms):
        start = after_cuts(max(0, min(span, item.start_ms - offset)), keep) / state.effects.speed
        end = after_cuts(max(0, min(span, item.end_ms - offset)), keep) / state.effects.speed
        if end - start >= 200:
            out.append(item.model_copy(update={"start_ms": int(round(start)), "end_ms": int(round(end))}))
    return out


def _solve_zooms(
    state: ClipState, *, keep: list[list[int]] | None, offset: int, span: int
) -> list[ZoomSpan]:
    """Zooms moved to the finished clip's time. Two never overlap: the first wins."""
    out: list[ZoomSpan] = []
    speed = state.effects.speed
    free_from = 0
    for zoom in sorted(state.zooms, key=lambda z: z.start_ms):
        start = after_cuts(max(0, min(span, zoom.start_ms - offset)), keep)
        end = after_cuts(max(0, min(span, zoom.end_ms - offset)), keep)
        start, end = max(free_from, int(round(start / speed))), int(round(end / speed))
        if end - start < 200:
            continue
        out.append(zoom.model_copy(update={"start_ms": start, "end_ms": end}))
        free_from = end
    return out


# --------------------------------------------------------------------------- #
# Crop
# --------------------------------------------------------------------------- #


def _solve_crop(
    *,
    source: Source,
    state: ClipState,
    track: FaceTrack | None,
    trim_start: int,
    trim_end: int,
    canvas_w: int,
    canvas_h: int,
) -> CropPlan:
    mode = state.crop.mode
    focus = (state.crop.focus_x, state.crop.focus_y)

    if mode == "fit":
        # Fit keeps the whole frame and letterboxes; no subject solving needed.
        return CropPlan(src_w=source.width, src_h=source.height, w=source.width, h=source.height)

    if track and track.samples:
        overlay = find_overlay(track)
        usable = track
        if overlay is not None:
            # The bubble is the speaker, not the content: drop it from the path.
            keep = [
                s
                for s in track.samples
                if not (abs(s.cx - overlay.cx) < 0.12 and abs(s.cy - overlay.cy) < 0.12 and s.h < 0.32)
            ]
            if keep:
                usable = FaceTrack(samples=keep, fps=track.fps)

        plan, _points = subject_path(
            usable,
            start_ms=trim_start,
            end_ms=trim_end,
            source_w=source.width,
            source_h=source.height,
            canvas_w=canvas_w,
            canvas_h=canvas_h,
            zoom=state.crop.zoom,
            fallback=focus,
        )
        points = [
            CropPoint(t_ms=max(0, p.t_ms - trim_start), x=p.x, y=p.y) for p in plan.points if p.t_ms >= trim_start
        ]
        if not points:
            points = [CropPoint(t_ms=0, x=plan.points[0].x if plan.points else 0, y=plan.points[0].y if plan.points else 0)]
        # Manual keyframes win over the solver, so a user can fix one bad shot.
        if state.crop.keyframes:
            manual = []
            for kf in sorted(state.crop.keyframes, key=lambda k: k.get("t_ms", 0)):
                cx = float(kf.get("x", focus[0]))
                cy = float(kf.get("y", focus[1]))
                left = int(round(cx * source.width - plan.w / 2))
                top = int(round(cy * source.height - plan.h / 2))
                x, y = plan.clamp(left, top)
                manual.append(CropPoint(t_ms=int(kf.get("t_ms", 0)), x=x, y=y))
            if manual:
                points = manual
        return CropPlan(src_w=plan.src_w, src_h=plan.src_h, w=plan.w, h=plan.h, points=points)

    from twistclip.media.tracking import crop_size

    crop_w, crop_h = crop_size(source.width, source.height, canvas_w, canvas_h, state.crop.zoom)
    left = int(round(focus[0] * source.width - crop_w / 2))
    top = int(round(focus[1] * source.height - crop_h / 2))
    static = CropPlan(src_w=source.width, src_h=source.height, w=crop_w, h=crop_h)
    x, y = static.clamp(left, top)
    return CropPlan(src_w=source.width, src_h=source.height, w=crop_w, h=crop_h, points=[CropPoint(t_ms=0, x=x, y=y)])


# --------------------------------------------------------------------------- #
# Captions
# --------------------------------------------------------------------------- #


def _clip_words(
    transcript: Transcript | None,
    trim_start: int,
    trim_end: int,
    deleted: Sequence[int],
) -> list[Word]:
    if transcript is None:
        return []
    window = [w for w in transcript.words if w.start_ms < trim_end and w.end_ms > trim_start]
    # deleted_words indexes the clip-local word list, which is the window order.
    drop = set(int(i) for i in deleted)
    return [w for i, w in enumerate(window) if i not in drop]


_TOKEN = re.compile(r"[a-z0-9']+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def headline_is_redundant(headline: str, words: Sequence[Word]) -> bool:
    """True when the headline only repeats words the captions already show.

    The heuristic scorer fills a clip's headline from one of its own sentences,
    so without this guard the hook line and the burned-in captions print the same
    words twice on the same frame. A headline that adds new words (or any
    headline when captions are off) still renders.
    """
    head = _tokens(headline)
    if not head or not words:
        return False
    spoken = _tokens(" ".join(w.text for w in words))
    if len(head) > len(spoken):
        return False
    # Contiguous match anywhere in the clip's speech: the caption will print it.
    for i in range(len(spoken) - len(head) + 1):
        if spoken[i : i + len(head)] == head:
            return True
    return False


def _solve_captions(
    *,
    words: Sequence[Word],
    state: ClipState,
    canvas_w: int,
    canvas_h: int,
    trim_start: int,
    trim_end: int,
    watermark_text: str | None,
    brand: BrandKit | None = None,
    clip_start_ms: int = 0,
    keep: list[list[int]] | None = None,
) -> cap.CaptionPlan | None:
    offset = trim_start - clip_start_ms
    window = trim_end - trim_start
    cut_words: list[Word] = []
    if keep is not None:
        # Words in a cut are never shown; the rest move up to fill the gap.
        cuts = [[clip_start_ms + a, clip_start_ms + b] for a, b in state.cuts]
        kept_words = []
        for word in words:
            if _is_cut(word.start_ms, word.end_ms, cuts):
                cut_words.append(word)
                continue
            start = after_cuts(word.start_ms - trim_start, keep)
            end = max(start + 40, after_cuts(word.end_ms - trim_start, keep))
            kept_words.append(word.model_copy(update={"start_ms": trim_start + start, "end_ms": trim_start + end}))
        words = kept_words
        trim_end = trim_start + sum(b - a for a, b in keep)
    explicit = state.caption_cues if state.captions.enabled else None
    want_captions = state.captions.enabled and (bool(words) or state.caption_cues is not None)
    extras = (brand.extras if brand is not None else {}) or {}
    handle = extras.get("handle")
    cta = extras.get("cta")
    headline = (state.headline or "").strip() if state.show_headline else ""
    if want_captions and headline and headline_is_redundant(headline, words):
        headline = ""
    if not want_captions and not watermark_text and not handle and not cta and not headline and not state.texts:
        return None
    # Brand font fills in when the clip state does not override it.
    font = state.captions.font
    if not font and brand is not None:
        font = brand.caption_font
    plan = cap.build_caption_plan(
        words if want_captions else [],
        template=state.captions.template,
        play_w=canvas_w,
        play_h=canvas_h,
        safe_areas=state.captions.safe_areas,
        offset_y=state.captions.offset_y,
        uppercase=state.captions.uppercase or None,
        font=font,
        highlight=state.captions.highlight,
        relative_start_ms=trim_start,
        relative_end_ms=trim_end,
        watermark_text=watermark_text,
        watermark_span_ms=trim_end - trim_start,
        brand=brand,
        extras=extras,
        social_handle=handle,
        cta=cta,
        headline=headline,
        headline_position=state.captions.headline_position,
        headline_size=state.captions.headline_size,
        keywords=state.captions.keywords,
    )
    if explicit is not None:
        # Hand-edited cues live in clip-local milliseconds; the rendered
        # timeline starts at the trim window, so shift and clip them to it.
        edited: list[cap.CaptionCue] = []
        for cue in explicit:
            start = max(0, int(cue.start_ms) - offset)
            end = min(window, int(cue.end_ms) - offset)
            if end <= start:
                continue
            gone = [
                w.text
                for w in cut_words
                if w.start_ms - clip_start_ms < cue.end_ms and w.end_ms - clip_start_ms > cue.start_ms
            ]
            start, end = after_cuts(start, keep), after_cuts(end, keep)
            if end - start < 80:
                continue
            text = cap.format_cue_text(
                _without_words(cue.text, gone),
                template=state.captions.template,
                uppercase=state.captions.uppercase or None,
                highlight=state.captions.highlight,
                keywords=state.captions.keywords,
                brand=brand,
            )
            if not text:
                continue
            edited.append(cap.CaptionCue(start_ms=start, end_ms=end, text=text, style="base"))
        plan = plan.model_copy(
            update={"cues": edited + [cue for cue in plan.cues if cue.style != "base"]}
        )
    plan = _with_texts(plan, state, keep=keep, offset=offset, window=window, canvas_w=canvas_w, canvas_h=canvas_h, font=font)
    speed = state.effects.speed
    if speed != 1.0 and plan.cues:
        # A faster clip plays the same words sooner, so every cue moves with it.
        scaled = []
        for cue in plan.cues:
            start = int(round(cue.start_ms / speed))
            end = max(start + 120, int(round(cue.end_ms / speed)))
            scaled.append(cue.model_copy(update={"start_ms": start, "end_ms": end}))
        plan = plan.model_copy(update={"cues": scaled})
    return plan


def _without_words(text: str, gone: Sequence[str]) -> str:
    """Take the cut words out of a hand-edited line, one match for each."""
    tokens = text.split()
    for word in gone:
        target = _tokens(word)
        for i, token in enumerate(tokens):
            if target and _tokens(token) == target:
                del tokens[i]
                break
    return " ".join(tokens)


def _with_texts(
    plan: cap.CaptionPlan,
    state: ClipState,
    *,
    keep: list[list[int]] | None,
    offset: int,
    window: int,
    canvas_w: int,
    canvas_h: int,
    font: str | None,
) -> cap.CaptionPlan:
    """Add the person's own text layers as cues with an exact position."""
    cues: list[cap.CaptionCue] = []
    size = max(14, int(round(min(canvas_w, canvas_h * 9 / 16) * 0.085)))
    for layer in state.texts:
        start = after_cuts(max(0, min(window, layer.start_ms - offset)), keep)
        end = after_cuts(max(0, min(window, layer.end_ms - offset)), keep)
        if end - start < 80:
            continue
        px = max(8, int(round(size * layer.size)))
        lines = cap.wrap_text(" ".join(layer.text.split()), size=px, play_w=canvas_w)
        tags = [
            "\\an5",
            f"\\pos({int(round(layer.x * canvas_w))},{int(round(layer.y * canvas_h))})",
            f"\\fs{px}",
            f"\\1c{cap.ass_color(layer.color)}&",
        ]
        if layer.animation == "fade":
            tags.append("\\fad(200,200)")
        elif layer.animation == "pop":
            tags.append("\\fscx55\\fscy55\\t(0,140,\\fscx108\\fscy108)\\t(140,220,\\fscx100\\fscy100)")
        text = "{" + "".join(tags) + "}" + "\\N".join(cap.escape_ass_text(line) for line in lines)
        cues.append(cap.CaptionCue(start_ms=start, end_ms=end, text=text, style="textbox" if layer.box else "text"))
    if not cues:
        return plan
    look = cap.CaptionStyle(
        font=font or cap.DEFAULT_FONT, size=size, outline="&H00000000", bold=-1, outline_w=2.5, shadow=0.0, alignment=5
    )
    styles = {
        **plan.styles,
        "text": look,
        # Border style 3 draws a solid box; the outline width is its padding.
        "textbox": look.model_copy(update={"border_style": 3, "outline_w": round(size * 0.18, 1)}),
    }
    return plan.model_copy(update={"styles": styles, "cues": [*plan.cues, *cues]})


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #


def _solve_audio(*, source: Source, state: ClipState, trim_start: int, trim_end: int) -> AudioPlan:
    st = state.audio
    filters: list[str] = []
    if abs(st.original_gain_db) > 0.01:
        filters.append(f"volume={st.original_gain_db:g}dB")
    if st.denoise:
        filters.append("afftdn=nr=16:nf=-30:tn=1")
    if st.highpass_hz > 0:
        filters.append(f"highpass=f={int(st.highpass_hz)}")
    if st.deess:
        # A gentle 6.5 kHz shelf instead of a dedicated de-esser: universally
        # available in every ffmpeg build, so a plan stays portable.
        filters.append("equalizer=f=6500:t=q:w=1:g=-2")
    if st.normalize:
        filters.append(f"loudnorm=I={st.target_lufs:g}:TP={st.true_peak:g}:LRA=11")
    return AudioPlan(
        filters=filters,
        has_source_audio=source.has_audio,
        music_path=st.music_asset,
        music_gain_db=st.music_gain_db,
        duck=st.duck,
        dub=st.dub,
    )


# --------------------------------------------------------------------------- #
# ffmpeg argv
# --------------------------------------------------------------------------- #


def axis_expression(points: Sequence[tuple[float, float]]) -> str:
    """Piecewise-linear ffmpeg expression over ``t`` in seconds.

    Commas live inside single quotes when the argv is emitted, which is legal
    ffmpeg filter quoting and avoids escaping the whole graph.
    """
    if not points:
        return "0"
    if len(points) == 1:
        return str(int(round(points[0][1])))
    ordered = sorted(points, key=lambda p: p[0])
    expr = str(int(round(ordered[-1][1])))
    for i in range(len(ordered) - 1, 0, -1):
        t0, v0 = ordered[i - 1]
        t1, v1 = ordered[i]
        dt = max(1e-3, t1 - t0)
        lerp = f"({v0}+({v1}-{v0})*(t-{t0:.3f})/{dt:.3f})"
        expr = f"if(lt(t,{t1:.3f}),{lerp},{expr})"
    return expr


def broll_windows(plan: RenderPlan) -> list[tuple[float, float, float]]:
    """Cutaway windows from the same file: (out start s, out end s, source s).

    A cutaway shows another part of the upload, so it always looks like the same
    video. It never reads outside the file, so the render cannot fail on a link.
    """
    fx = plan.effects
    if not fx.broll or plan.source.duration_ms <= 0:
        return []
    out_span = plan.kept_ms / 1000.0 / fx.speed
    len_s = min(fx.broll_len_s, max(0.8, out_span / 4))
    src_total = plan.source.duration_ms / 1000.0
    trim_end = plan.trim_end_ms / 1000.0
    limit = max(0.0, src_total - len_s - 0.5)
    windows: list[tuple[float, float, float]] = []
    start = 2.0
    idx = 0
    while start + len_s < out_span - 0.5 and len(windows) < 5:
        # Prefer a part of the file the clip itself does not use.
        src = trim_end + 4.0 + idx * (len_s + 6.0)
        if src > limit:
            src = (start * 3.0) % limit if limit > 1.0 else 0.0
        windows.append((start, start + len_s, max(0.0, min(src, limit))))
        start += max(fx.broll_every_s, len_s + 2.0)
        idx += 1
    return windows


def _crop_filter(crop: CropPlan, fps: int, span_ms: int) -> str:
    if crop.points:
        if len(crop.points) == 1:
            p = crop.points[0]
            return f"crop={crop.w}:{crop.h}:{p.x}:{p.y}"
        xs = [(p.t_ms / 1000.0, float(p.x)) for p in crop.points]
        ys = [(p.t_ms / 1000.0, float(p.y)) for p in crop.points]
        max_x = max(0, crop.src_w - crop.w)
        max_y = max(0, crop.src_h - crop.h)
        x_expr = f"max(0,min({max_x},'{axis_expression(xs)}'))"
        y_expr = f"max(0,min({max_y},'{axis_expression(ys)}'))"
        return f"crop={crop.w}:{crop.h}:x='{x_expr}':y='{y_expr}'"
    return f"crop={crop.w}:{crop.h}:0:0"


def _zoom_filter(plan: RenderPlan) -> str:
    """Every zoom as one expression over the output time. No zoom means 1."""
    fps = plan.canvas.fps
    t = f"(on/{fps})"
    expr = "1"
    for zoom in reversed(plan.zooms):
        a, b, by = zoom.start_ms / 1000.0, zoom.end_ms / 1000.0, zoom.scale - 1.0
        if zoom.style == "slow":
            inside = f"1+{by:.3f}*({t}-{a:.3f})/{b - a:.3f}"
        else:
            ease = min(0.18, (b - a) / 3)
            inside = f"1+{by:.3f}*min(1,min(({t}-{a:.3f})/{ease:.3f},({b:.3f}-{t})/{ease:.3f}))"
        expr = f"if(between({t},{a:.3f},{b:.3f}),{inside},{expr})"
    # Slightly above the middle, where a face usually is.
    return (
        f"zoompan=z='{expr}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)*0.42'"
        f":d=1:s={plan.canvas.width}x{plan.canvas.height}:fps={fps}"
    )


AUDIO_FORMAT = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


def _bumper_filters(kind: str, idx: int, spec: BumperSpec, plan: RenderPlan) -> list[str]:
    """Fit an intro or outro to the clip's frame, with ``[v<kind>]`` and ``[a<kind>]`` out.

    The whole picture stays visible. A different shape is centred over a blurred
    copy of itself instead of black bars.
    """
    w, h, fps = plan.canvas.width, plan.canvas.height, plan.canvas.fps
    seconds = spec.duration_ms / 1000.0
    exact = f"tpad=stop_mode=clone:stop_duration=2,trim=duration={seconds:.3f},setpts=PTS-STARTPTS"
    parts = [
        f"[{idx}:v]fps={fps},{exact},split[{kind}a][{kind}b]",
        f"[{kind}a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=20:2[{kind}bg]",
        f"[{kind}b]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos[{kind}fg]",
        f"[{kind}bg][{kind}fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[v{kind}]",
    ]
    if spec.has_audio:
        # Match the clip's own loudness target so the join does not jump in volume.
        level = next((f + "," for f in plan.audio.filters if f.startswith("loudnorm")), "")
        parts.append(f"[{idx}:a]{level}{AUDIO_FORMAT},apad,atrim=duration={seconds:.3f},asetpts=PTS-STARTPTS[a{kind}]")
    else:
        parts.append(f"anullsrc=r=48000:cl=stereo,{AUDIO_FORMAT},atrim=duration={seconds:.3f}[a{kind}]")
    return parts


def _motion_filters(plan: RenderPlan, index: int, item: MotionGraphic, draw: dict, last: str, out: str) -> list[str]:
    """Lay one filmed graphic over the picture: in, stand still, out."""
    fps = plan.canvas.fps
    first = int(round(item.start_ms * fps / 1000))
    wanted = max(1, int(round((item.end_ms - item.start_ms) * fps / 1000)))
    moving_in = int(round(draw["in_ms"] * fps / 1000))
    filmed = moving_in + int(round(draw["out_ms"] * fps / 1000))
    hold = wanted - filmed
    chain = [f"fps={fps}"]
    if hold > 0:
        # Held on its last still frame, so any length needs the same short film.
        chain.append(f"loop=loop={hold}:size=1:start={moving_in - 1}")
    width = plan.canvas.width
    height = max(2, int(round(width * draw["height"] / draw["width"] / 2)) * 2)
    chain += [f"scale={width}:{height}:flags=lanczos", "format=yuva420p", f"setpts=(N+{first})/({fps}*TB)"]
    y = int(round(item.y * plan.canvas.height - height / 2))
    begin, end = (first - 0.5) / fps, (first + wanted - 0.5) / fps
    return [
        f"[{index}:v]{','.join(chain)}[mg{out}]",
        f"[{last}][mg{out}]overlay=0:{y}:eof_action=pass:enable='between(t,{begin:.4f},{end:.4f})'[{out}]",
    ]


def to_ffmpeg(
    plan: RenderPlan,
    source_path: str | Path,
    output_path: str | Path,
    *,
    workdir: str | Path,
    seek_pad_ms: int = 2000,
    films: Sequence[tuple[str | Path, dict]] = (),
) -> list[str]:
    """Translate a plan into a complete ffmpeg argv.

    Input seek is used for speed and a filter trim for exactness: seeking to a
    keyframe before the target and re-trimming inside the graph keeps byte output
    deterministic while avoiding a decode from zero on a two-hour source.
    """
    seek_ms = max(0, plan.trim_start_ms - seek_pad_ms)
    offset_ms = plan.trim_start_ms - seek_ms
    span_ms = plan.span_ms
    off_s = offset_ms / 1000.0
    end_s = (offset_ms + span_ms) / 1000.0
    out_w, out_h, fps = plan.canvas.width, plan.canvas.height, plan.canvas.fps

    args: list[str] = ["-y", "-ss", f"{seek_ms / 1000.0:.3f}", "-i", str(source_path)]

    next_index = 1
    logo_spec: OverlaySpec | None = None
    for overlay in plan.overlays:
        if overlay.kind in {"logo", "watermark"} and Path(overlay.asset).is_file():
            logo_spec = overlay
            args += ["-i", overlay.asset]
            break
    logo_idx = next_index if logo_spec else None
    if logo_spec:
        next_index += 1

    music_idx = None
    if plan.audio.music_path and Path(plan.audio.music_path).is_file():
        probe.require_media(plan.audio.music_path)
        args += ["-stream_loop", "-1", "-i", plan.audio.music_path]
        music_idx = next_index
        next_index += 1

    silent_idx = None
    if not plan.audio.has_source_audio:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        silent_idx = next_index
        next_index += 1

    broll_inputs: list[tuple[int, float, float]] = []
    for start_s, end_s, src_s in broll_windows(plan):
        args += ["-ss", f"{src_s:.3f}", "-t", f"{plan.effects.broll_len_s:.3f}", "-i", str(source_path)]
        broll_inputs.append((next_index, start_s, end_s))
        next_index += 1

    dub_inputs: list[tuple[int, int]] = []
    for dub in plan.audio.dub_files:
        if Path(dub.path).is_file():
            args += ["-i", dub.path]
            dub_inputs.append((next_index, dub.start_ms))
            next_index += 1

    bumper_inputs: dict[str, tuple[int, BumperSpec]] = {}
    for kind, spec in (("intro", plan.intro), ("outro", plan.outro)):
        if spec is not None:
            args += ["-i", spec.path]
            bumper_inputs[kind] = (next_index, spec)
            next_index += 1

    film_inputs: list[tuple[int, MotionGraphic, dict]] = []
    for item, (film, draw) in zip(plan.motion, films):
        args += ["-i", str(film)]
        film_inputs.append((next_index, item, draw))
        next_index += 1

    parts: list[str] = []

    fx = plan.effects
    speed = fx.speed
    out_span_s = plan.kept_ms / 1000.0 / speed
    # Whole frames, so the picture and the sound are cut at the same instant.
    keep = [(int(round(a * fps / 1000)), int(round(b * fps / 1000))) for a, b in plan.keep or []]
    video_chain = [
        f"trim=start={off_s:.3f}:end={end_s:.3f}",
        "setpts=PTS-STARTPTS",
    ]
    if plan.crop.w == plan.crop.src_w and plan.crop.h == plan.crop.src_h:
        pass  # fit mode: whole frame
    else:
        # Before the cuts and the speed: a moving crop is timed on the source.
        video_chain.append(_crop_filter(plan.crop, fps, span_ms))
    if keep:
        wanted = "+".join(f"between(n,{a},{b - 1})" for a, b in keep)
        video_chain += [f"fps={fps}", f"select='{wanted}'", f"setpts=N/({fps}*TB)"]
    if speed != 1.0:
        video_chain.append(f"setpts=PTS/{speed:g}")

    if plan.crop.w == plan.crop.src_w and plan.crop.h == plan.crop.src_h:
        video_chain += [
            f"scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=lanczos",
            f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color=black",
        ]
    else:
        video_chain.append(f"scale={out_w}:{out_h}:flags=lanczos")

    video_chain += ["setsar=1", f"fps={fps}"]

    if fx.upscale and (plan.source.height < out_h or plan.source.width < out_w):
        video_chain.append(f"cas=strength={0.3 + 0.6 * fx.upscale_strength:.2f}")
    if (
        abs(fx.brightness) > 0.001
        or abs(fx.contrast - 1.0) > 0.001
        or abs(fx.saturation - 1.0) > 0.001
    ):
        video_chain.append(
            f"eq=brightness={fx.brightness:.3f}:contrast={fx.contrast:.3f}:saturation={fx.saturation:.3f}"
        )
    if fx.mirror:
        video_chain.append("hflip")

    look = {
        "warm": "colorbalance=rs=.06:gs=.02:bs=-.06,eq=saturation=1.08",
        "cool": "colorbalance=rs=-.05:gs=.01:bs=.07",
        "mono": "hue=s=0",
        "vivid": "eq=saturation=1.28:contrast=1.06",
        "cinema": "colorbalance=rs=-.05:bs=.06:rh=.07:bh=-.06,eq=contrast=1.08:saturation=1.05",
        "vintage": "colorbalance=rs=.05:gs=.01:bs=-.03:rh=.04:bh=-.08,eq=contrast=.92:saturation=.78:brightness=.02",
        "noir": "hue=s=0,eq=contrast=1.32:brightness=-.02",
    }.get(plan.effects.look or "none")
    if look:
        video_chain.append(look)
    if plan.effects.sharpen > 0:
        video_chain.append(f"unsharp=5:5:{0.3 + 1.7 * plan.effects.sharpen:.2f}")
    if plan.effects.vignette:
        video_chain.append("vignette=PI/5")
    if plan.zooms:
        video_chain.append(_zoom_filter(plan))

    parts.append(f"[0:v]{','.join(video_chain)}[v0]")
    last = "v0"

    if logo_spec is not None and logo_idx is not None:
        target_w = max(16, int(round(out_w * logo_spec.scale)))
        pos = {
            "top-left": f"{int(out_w * 0.04)}:{int(out_h * 0.04)}",
            "top-right": f"W-w-{int(out_w * 0.04)}:{int(out_h * 0.04)}",
            "bottom-left": f"{int(out_w * 0.04)}:H-h-{int(out_h * 0.06)}",
            "bottom-right": f"W-w-{int(out_w * 0.04)}:H-h-{int(out_h * 0.06)}",
            "center": "(W-w)/2:(H-h)/2",
        }[logo_spec.position]
        parts.append(f"[{logo_idx}:v]scale={target_w}:-1,format=rgba,colorchannelmixer=aa={logo_spec.opacity:g}[logo]")
        parts.append(f"[{last}][logo]overlay={pos}:format=auto[vlogo]")
        last = "vlogo"

    for n, (idx, start_s, end_s) in enumerate(broll_inputs):
        parts.append(
            f"[{idx}:v]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},setsar=1,fps={fps}[br{n}]"
        )
        parts.append(
            f"[{last}][br{n}]overlay=0:0:enable='between(t,{start_s:.3f},{end_s:.3f})'[vbr{n}]"
        )
        last = f"vbr{n}"

    if plan.captions and plan.captions.cues:
        parts.append(f"[{last}]ass=auto.ass[vout]")
        last = "vout"

    for n, (idx, item, draw) in enumerate(film_inputs):
        parts += _motion_filters(plan, idx, item, draw, last, f"vmotion{n}")
        last = f"vmotion{n}"

    span_s = out_span_s
    fades: list[str] = []
    if plan.effects.fade_in > 0:
        fades.append(f"fade=t=in:st=0:d={plan.effects.fade_in:g}")
    if plan.effects.fade_out > 0:
        out_start = max(0.0, span_s - plan.effects.fade_out)
        fades.append(f"fade=t=out:st={out_start:.3f}:d={plan.effects.fade_out:g}")
    if fades:
        parts.append(f"[{last}]{','.join(fades)}[vfade]")
        last = "vfade"

    if plan.audio.has_source_audio:
        audio_chain = [f"atrim=start={off_s:.3f}:end={end_s:.3f}", "asetpts=PTS-STARTPTS"]
        audio_in = "0:a"
        if keep:
            # Pad first: a sound track that ends early must not shorten a part.
            heads = "".join(f"[ak{n}]" for n in range(len(keep)))
            parts.append(
                f"[0:a]{','.join(audio_chain)},{AUDIO_FORMAT},apad,atrim=duration={span_ms / 1000.0:.3f},"
                f"asplit={len(keep)}{heads}"
            )
            for n, (a, b) in enumerate(keep):
                size = (b - a) / fps
                # A few milliseconds of fade stop the join from clicking.
                parts.append(
                    f"[ak{n}]atrim=start={a / fps:.5f}:end={b / fps:.5f},asetpts=PTS-STARTPTS,"
                    f"afade=t=in:d=0.008,afade=t=out:st={max(0.0, size - 0.008):.4f}:d=0.008[ac{n}]"
                )
            parts.append(f"{''.join(f'[ac{n}]' for n in range(len(keep)))}concat=n={len(keep)}:v=0:a=1[ajoin]")
            audio_chain = []
            audio_in = "ajoin"
        if speed != 1.0:
            audio_chain.append(f"atempo={speed:g}")
        audio_chain += plan.audio.filters
        if plan.effects.fade_in > 0:
            audio_chain.append(f"afade=t=in:st=0:d={plan.effects.fade_in:g}")
        if plan.effects.fade_out > 0:
            audio_chain.append(
                f"afade=t=out:st={max(0.0, span_s - plan.effects.fade_out):.3f}:d={plan.effects.fade_out:g}"
            )
        audio_chain.append("aresample=48000")
        parts.append(f"[{audio_in}]{','.join(audio_chain)}[aout]")
        audio_label = "aout"
    else:
        assert silent_idx is not None
        parts.append(f"[{silent_idx}:a]atrim=duration={out_span_s:.3f}[aout]")
        audio_label = "aout"

    if music_idx is not None:
        parts.append(
            f"[{music_idx}:a]volume={plan.audio.music_gain_db:g}dB,atrim=duration={out_span_s:.3f},"
            f"asetpts=PTS-STARTPTS[bed]"
        )
        if plan.audio.duck:
            parts.append(f"[{audio_label}][bed]sidechaincompress=threshold=0.04:ratio=8:attack=20:release=350[bedduck]")
            parts.append(f"[{audio_label}][bedduck]amix=inputs=2:duration=first:dropout_transition=0[amixed]")
        else:
            parts.append(f"[{audio_label}][bed]amix=inputs=2:duration=first:dropout_transition=0[amixed]")
        audio_label = "amixed"

    if dub_inputs:
        labels = [f"[{audio_label}]"]
        for n, (idx, start_ms) in enumerate(dub_inputs):
            parts.append(f"[{idx}:a]aresample=48000,adelay={start_ms}|{start_ms}[dub{n}]")
            labels.append(f"[dub{n}]")
        parts.append(
            f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0[adub]"
        )
        audio_label = "adub"

    if bumper_inputs:
        # Every segment gets one exact length and format, so sound and picture
        # cannot drift apart where they join.
        parts.append(f"[{last}]setsar=1,format=yuv420p[vbody]")
        parts.append(f"[{audio_label}]{AUDIO_FORMAT},apad,atrim=duration={out_span_s:.3f}[abody]")
        order = ["body"]
        if "intro" in bumper_inputs:
            order.insert(0, "intro")
        if "outro" in bumper_inputs:
            order.append("outro")
        for kind, (idx, spec) in bumper_inputs.items():
            parts += _bumper_filters(kind, idx, spec, plan)
        labels = "".join(f"[v{name}][a{name}]" for name in order)
        parts.append(f"{labels}concat=n={len(order)}:v=1:a=1[vjoined][ajoined]")
        last, audio_label = "vjoined", "ajoined"

    args += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-map", f"[{audio_label}]"]

    if plan.output.codec == "h265":
        args += ["-c:v", "libx265", "-tag:v", "hvc1"]
    else:
        args += ["-c:v", "libx264"]
    args += [
        "-preset",
        plan.output.preset,
        "-crf",
        str(plan.output.crf),
        "-pix_fmt",
        plan.output.pix_fmt,
        "-c:a",
        plan.output.audio_codec,
        "-b:a",
        plan.output.audio_bitrate,
        "-ar",
        "48000",
        "-ac",
        "2",
        "-max_muxing_queue_size",
        "1024",
        "-shortest",
    ]
    if plan.output.faststart:
        args += ["-movflags", "+faststart"]
    args += ["-metadata", f"comment=twistclip plan {plan.plan_hash()}", str(output_path)]
    return args


def write_ass(plan: RenderPlan, workdir: str | Path) -> Path | None:
    """Write the caption file the argv refers to as ``auto.ass``."""
    if not plan.captions or not plan.captions.cues:
        return None
    target = Path(workdir) / "auto.ass"
    target.write_text(cap.build_ass(plan.captions), encoding="utf-8")
    return target


def without_captions(plan: RenderPlan) -> RenderPlan:
    """The same plan with the spoken-word captions left off the picture.

    The watermark, handle, call to action and headline stay.
    """
    if not plan.captions:
        return plan
    kept = [cue for cue in plan.captions.cues if cue.style != "base"]
    return plan.model_copy(update={"captions": plan.captions.model_copy(update={"cues": kept})})


def without_app_logo(plan: RenderPlan) -> RenderPlan:
    """The same plan without TwistClip's own logo. A logo the person added stays."""
    kept = [o for o in plan.overlays if o.asset != branding.default_logo()]
    return plan.model_copy(update={"overlays": kept})


def plan_summary(plan: RenderPlan) -> dict[str, object]:
    return {
        "plan_hash": plan.plan_hash(),
        "engine": plan.engine,
        "canvas": f"{plan.canvas.width}x{plan.canvas.height}@{plan.canvas.fps}",
        "ratio": plan.ratio,
        "span_ms": plan.span_ms,
        "trim": [plan.trim_start_ms, plan.trim_end_ms],
        "crop": f"{plan.crop.w}x{plan.crop.h} of {plan.crop.src_w}x{plan.crop.src_h} ({len(plan.crop.points)} kf)",
        "captions": f"{len(plan.captions.cues)} cues, {plan.captions.template}" if plan.captions else "none",
        "audio_filters": plan.audio.filters,
        "output": f"h264 crf{plan.output.crf} {plan.output.short_side}p",
        "source_sha": plan.source.sha256[:16],
    }
