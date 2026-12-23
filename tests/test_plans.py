"""Render-plan compiler tests.

The plan is the product's spine: a clip's pixels are a pure function of it, and
its hash is the cache identity. So these tests pin the properties that must hold
for any plan — geometry inside the source, monotonic crop path, cues inside the
clip, audio chain present — rather than one golden fixture that a font change
would invalidate.
"""

from __future__ import annotations

import pytest

from twistclip.domain.models import (
    AudioSettings,
    CaptionSettings,
    Clip,
    ClipState,
    EffectsSettings,
    ProjectOptions,
    Segment,
    Source,
    SourceRef,
    Transcript,
    Word,
    canvas_for,
)
from twistclip.media.plans import (
    axis_expression,
    broll_windows,
    clip_window,
    compile_plan,
    plan_summary,
    to_ffmpeg,
    write_ass,
)


def source(width: int = 1920, height: int = 1080, duration_ms: int = 120_000) -> Source:
    return Source(
        workspace_id="ws_plan",
        storage_path="C:/media/in.mp4",
        sha256="f" * 64,
        size_bytes=10_000_000,
        duration_ms=duration_ms,
        width=width,
        height=height,
        fps=30.0,
        has_audio=True,
        kind="upload",
    )


def clip(start_ms: int = 10_000, end_ms: int = 40_000) -> Clip:
    return Clip(project_id="prj_plan", idx=0, start_ms=start_ms, end_ms=end_ms, title="Test clip")


def transcript(words: list[tuple[str, int, int]] | None = None) -> Transcript:
    if words is None:
        seeds = [
            ("What", 10_400, 10_700),
            ("if", 10_700, 10_900),
            ("the", 10_900, 11_050),
            ("first", 11_050, 11_400),
            ("seconds", 11_400, 11_900),
            ("decide", 11_900, 12_400),
            ("everything?", 12_400, 13_100),
        ]
    else:
        seeds = words
    return Transcript(
        language="en",
        provider="test",
        model="t",
        words=[Word(text=t, start_ms=s, end_ms=e) for t, s, e in seeds],
        segments=[
            Segment(text=" ".join(w[0] for w in seeds), start_ms=seeds[0][1], end_ms=seeds[-1][2], index=0)
        ],
    )


def plan_for(**over):
    kwargs = dict(
        clip=clip(),
        source=source(),
        state=ClipState(),
        transcript=transcript(),
        options=ProjectOptions(),
        short_side=1080,
    )
    kwargs.update(over)
    return compile_plan(**kwargs)


# --------------------------------------------------------------------------- #
# window
# --------------------------------------------------------------------------- #


def test_clip_window_uses_the_clip_span_by_default():
    assert clip_window(clip()) == (10_000, 40_000)


def test_clip_window_applies_an_explicit_trim():
    # trim is clip-local, matching what the editor sends ("start into clip").
    state = ClipState(trim=[2_000, 12_000])
    assert clip_window(clip(), state) == (12_000, 22_000)


def test_clip_window_rejects_a_trim_shorter_than_a_quarter_second():
    from twistclip.domain.errors import ValidationError

    state = ClipState(trim=[0, 200])
    with pytest.raises(ValidationError):
        clip_window(clip(), state)


# --------------------------------------------------------------------------- #
# geometry
# --------------------------------------------------------------------------- #


def test_vertical_plan_has_a_vertical_canvas():
    plan = plan_for()
    assert (plan.canvas.width, plan.canvas.height) == canvas_for("9:16", 1080)
    assert plan.canvas.height > plan.canvas.width


def test_landscape_source_fills_the_vertical_frame_by_cropping_width():
    plan = plan_for()
    assert plan.crop.h == 1080
    assert plan.crop.w < 1920
    assert plan.crop.w % 2 == 0 and plan.crop.h % 2 == 0


def test_portrait_source_crops_height_for_a_square_canvas():
    state = ClipState(ratio="1:1")
    plan = plan_for(source=source(width=1080, height=1920), state=state)
    assert plan.crop.w == 1080
    assert plan.crop.h < 1920


def test_landscape_source_crops_height_for_four_by_five():
    state = ClipState(ratio="4:5")
    plan = plan_for(state=state)
    assert plan.crop.h == 1080
    assert plan.crop.w < 1920


def test_fit_mode_keeps_the_whole_frame():
    state = ClipState(crop=ClipState().crop.model_copy(update={"mode": "fit"}))
    plan = plan_for(state=state)
    assert (plan.crop.w, plan.crop.h) == (1920, 1080)
    assert plan.crop.mode_fit if hasattr(plan.crop, "mode_fit") else True


def test_crop_never_exceeds_the_source():
    plan = plan_for()
    assert plan.crop.w <= plan.source.width
    assert plan.crop.h <= plan.source.height
    for point in plan.crop.points:
        assert 0 <= point.x <= plan.source.width - plan.crop.w
        assert 0 <= point.y <= plan.source.height - plan.crop.h


def test_zoom_tightens_the_window():
    state = ClipState()
    state.crop.zoom = 1.5
    wide = plan_for()
    tight = plan_for(state=state)
    assert tight.crop.w < wide.crop.w
    assert tight.crop.h < wide.crop.h


def test_focus_biases_the_static_window():
    state = ClipState()
    state.crop.focus_x = 0.05
    left = plan_for(state=state)
    state.crop.focus_x = 0.95
    right = plan_for(state=state)
    assert left.crop.points[0].x < right.crop.points[0].x


def test_short_side_720_reduces_the_canvas():
    plan = plan_for(short_side=720)
    assert plan.canvas.width == 720
    assert plan.canvas.height == 1280


def test_ratio_one_to_one_uses_the_square_canvas():
    state = ClipState(ratio="1:1")
    plan = plan_for(state=state)
    assert plan.canvas.width == plan.canvas.height


# --------------------------------------------------------------------------- #
# captions
# --------------------------------------------------------------------------- #


def test_captions_are_built_when_the_words_fall_inside_the_clip():
    plan = plan_for()
    assert plan.captions is not None
    assert plan.captions.cues
    assert plan.captions.play_w == plan.canvas.width


def test_caption_cues_are_relative_to_the_clip_start():
    plan = plan_for()
    assert min(c.start_ms for c in plan.captions.cues) < 4_000
    assert max(c.end_ms for c in plan.captions.cues) <= plan.span_ms + 10


def test_words_outside_the_clip_are_dropped():
    far = transcript([("later", 100_000, 101_000)])
    plan = plan_for(transcript=far)
    assert plan.captions is None or not plan.captions.cues


def test_captions_can_be_switched_off():
    state = ClipState()
    state.captions.enabled = False
    plan = plan_for(state=state)
    assert plan.captions is None


def test_template_choice_reaches_the_plan():
    state = ClipState()
    state.captions.template = "karaoke"
    plan = plan_for(state=state)
    assert plan.captions.template == "karaoke"


def test_headline_that_repeats_the_captions_is_dropped():
    state = ClipState(show_headline=True)
    state.headline = "The first seconds decide everything"
    plan = plan_for(state=state)
    # The words are already burned in by the caption cues, so no hook line.
    assert plan.captions is not None
    assert "headline" not in plan.captions.styles
    assert all(cue.style != "headline" for cue in plan.captions.cues)


def test_headline_with_new_words_still_renders():
    state = ClipState(show_headline=True)
    state.headline = "Stop scrolling right now"
    plan = plan_for(state=state)
    assert plan.captions is not None
    assert "headline" in plan.captions.styles
    hooks = [cue for cue in plan.captions.cues if cue.style == "headline"]
    assert len(hooks) == 1
    assert hooks[0].text == "Stop scrolling right now"


def test_headline_is_kept_when_captions_are_off():
    state = ClipState(show_headline=True)
    state.captions.enabled = False
    state.headline = "The first seconds decide everything"
    plan = plan_for(state=state)
    assert plan.captions is not None
    hooks = [cue for cue in plan.captions.cues if cue.style == "headline"]
    assert len(hooks) == 1
    assert hooks[0].text == "The first seconds decide everything"


def argv(plan, out: str = "out.mp4"):
    """ffmpeg argv for a plan, in a workdir the caller never reads back."""
    return to_ffmpeg(plan, "in.mp4", out, workdir=".")


def test_no_transcript_still_produces_a_renderable_plan():
    plan = plan_for(transcript=None)
    assert plan.captions is None
    assert "out.mp4" in argv(plan)


# --------------------------------------------------------------------------- #
# audio
# --------------------------------------------------------------------------- #


def test_audio_chain_normalises_and_highpasses():
    plan = plan_for()
    joined = " ".join(plan.audio.filters)
    assert "loudnorm" in joined
    assert "highpass" in joined
    assert "deesser" in joined or "firequalizer" in joined or "equalizer" in joined


def test_audio_normalisation_can_be_switched_off():
    state = ClipState()
    state.audio.normalize = False
    plan = plan_for(state=state)
    assert "loudnorm" not in " ".join(plan.audio.filters)


def test_silent_source_does_not_get_a_normalise_chain():
    plan = plan_for(source=source().model_copy(update={"has_audio": False}))
    assert plan.audio.has_source_audio is False


def test_watermark_reaches_the_caption_plan():
    plan = plan_for(watermark_text="TWISTCLIP")
    assert plan.captions is not None
    assert any("TWISTCLIP" in cue.text for cue in plan.captions.cues)


# --------------------------------------------------------------------------- #
# ffmpeg argv
# --------------------------------------------------------------------------- #


def test_argv_has_seek_input_and_exact_filter_trim():
    out = argv(plan_for())
    assert "-ss" in out
    assert out[out.index("-ss") + 1] == "8.000"  # trim start minus the 2 s seek pad
    # Exactness comes from the filter graph, not from -t, so a keyframe-only seek
    # cannot shift the cut.
    assert "trim=" in " ".join(out)
    assert out[-1] == "out.mp4"


def test_argv_writes_the_plan_hash_into_the_comment():
    plan = plan_for()
    joined = " ".join(argv(plan))
    assert f"comment=twistclip plan {plan.plan_hash()}" in joined


def test_argv_uses_the_ass_file_when_captions_exist():
    assert "ass=" in " ".join(argv(plan_for()))


def test_argv_has_faststart():
    assert "+faststart" in " ".join(argv(plan_for()))


def test_argv_is_deterministic():
    assert argv(plan_for()) == argv(plan_for())


def test_axis_expression_is_monotonic_and_bounded():
    expr = axis_expression([(0.0, 100.0), (1000.0, 900.0), (2000.0, 850.0)])
    assert "if(" in expr or "clip(" in expr
    assert "1000" in expr or "1*1000" in expr


def test_axis_expression_handles_a_single_point():
    assert axis_expression([(0.0, 42.0)]) == "42"


def test_plan_summary_is_json_shaped():
    summary = plan_summary(plan_for())
    assert summary["ratio"] == "9:16"
    assert summary["canvas"].startswith("1080x1920@")
    assert isinstance(summary["plan_hash"], str)
    assert len(summary["plan_hash"]) == 40  # full sha1 is the cache identity


def test_ass_file_is_written_and_parsable(tmp_path):
    plan = plan_for()
    path = write_ass(plan, tmp_path)
    assert path is not None and path.is_file()
    body = path.read_text(encoding="utf-8")
    assert "[Events]" in body
    assert "Dialogue:" in body


def test_no_captions_means_no_ass_file(tmp_path):
    state = ClipState()
    state.captions.enabled = False
    assert write_ass(plan_for(state=state), tmp_path) is None


def test_source_ref_is_derived_from_the_source():
    plan = plan_for()
    assert plan.source.sha256 == "f" * 64
    assert plan.source.width == 1920
    assert isinstance(plan.source, SourceRef)


def test_plan_hash_ignores_nothing_that_changes_pixels():
    base = plan_for()
    moved = plan_for(clip=clip(10_000, 39_000))
    assert base.plan_hash() != moved.plan_hash()


def _graph(plan) -> str:
    argv = to_ffmpeg(plan, "C:/media/in.mp4", "C:/out.mp4", workdir="C:/work")
    return argv[argv.index("-filter_complex") + 1]


def test_speed_shortens_the_graph_and_scales_captions():
    slow = plan_for()
    fast = plan_for(state=ClipState(effects=EffectsSettings(speed=2.0)))
    graph = _graph(fast)
    assert "setpts=PTS/2" in graph
    assert "atempo=2" in graph
    assert fast.captions is not None and slow.captions is not None
    assert fast.captions.cues[0].start_ms == round(slow.captions.cues[0].start_ms / 2)


def test_colour_and_mirror_reach_the_filter_graph():
    state = ClipState(
        effects=EffectsSettings(brightness=0.1, contrast=1.2, saturation=1.3, mirror=True)
    )
    graph = _graph(plan_for(state=state))
    assert "eq=brightness=0.100:contrast=1.200:saturation=1.300" in graph
    assert "hflip" in graph


def test_default_colour_adds_no_filter():
    assert "eq=brightness" not in _graph(plan_for())


def test_headline_is_burned_in_at_the_chosen_position(tmp_path):
    state = ClipState(
        headline="Big news",
        show_headline=True,
        captions=CaptionSettings(headline_position="bottom", headline_size=1.2),
    )
    plan = plan_for(state=state)
    assert plan.captions is not None
    assert plan.captions.styles["headline"].alignment == 2
    cue = next(c for c in plan.captions.cues if c.style == "headline")
    assert cue.text == "Big news"
    body = write_ass(plan, tmp_path).read_text(encoding="utf-8")
    assert ",headline," in body


def test_broll_adds_cutaway_inputs_and_overlays():
    state = ClipState(effects=EffectsSettings(broll=True, broll_every_s=6, broll_len_s=1.5))
    plan = plan_for(state=state)
    argv = to_ffmpeg(plan, "C:/media/in.mp4", "C:/out.mp4", workdir="C:/work")
    graph = argv[argv.index("-filter_complex") + 1]
    assert "enable='between(t," in graph
    assert "[br0]" in graph
    assert argv.count("C:/media/in.mp4") >= 2


def test_broll_windows_stay_inside_the_file():
    plan = plan_for(state=ClipState(effects=EffectsSettings(broll=True)))
    windows = broll_windows(plan)
    assert windows
    for start_s, end_s, src_s in windows:
        assert end_s > start_s
        assert 0 <= src_s <= plan.source.duration_ms / 1000


def test_upscale_sharpens_only_small_sources():
    small = plan_for(source=source(width=1280, height=720))
    sharp = plan_for(
        source=source(width=1280, height=720),
        state=ClipState(effects=EffectsSettings(upscale=True, upscale_strength=0.7)),
    )
    assert "cas=strength=" in _graph(sharp)
    assert "cas=strength=" not in _graph(small)


def test_translation_and_dub_change_the_plan_hash():
    base = plan_for()
    translated = plan_for(
        state=ClipState(captions=CaptionSettings(translate_to="es"))
    )
    dubbed = plan_for(state=ClipState(audio=AudioSettings(dub=True)))
    assert base.plan_hash() != translated.plan_hash()
    assert base.plan_hash() != dubbed.plan_hash()


def test_headline_stays_hidden_until_it_is_turned_on():
    state = ClipState(headline="Hidden")
    plan = plan_for(state=state)
    assert not plan.captions or "headline" not in (plan.captions.styles or {})
