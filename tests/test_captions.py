"""Caption tests: timing, grouping, safe areas, and the ASS document."""

from __future__ import annotations

import re

from twistclip.domain.models import Word
from twistclip.media.captions import (
    CAPTION_WIDTH_FRACTION,
    SAFE_BOTTOM,
    TEMPLATES,
    ass_color,
    ass_time,
    build_ass,
    build_caption_plan,
    escape_ass_text,
    estimate_text_width,
    group_words,
    parse_ass_time,
    plain_text,
    resolve_template,
)


def words(*spec: tuple[str, int, int]) -> list[Word]:
    return [Word(text=t, start_ms=s, end_ms=e) for t, s, e in spec]


def test_ass_time_roundtrip():
    for ms in (0, 1, 999, 1_000, 59_999, 3_600_000, 5_432_190):
        assert parse_ass_time(ass_time(ms)) == ms - (ms % 10)


def test_ass_time_format_is_centisecond():
    assert ass_time(1_500) == "0:00:01.50"
    assert ass_time(3_723_450) == "1:02:03.45"


def test_colour_from_hex():
    assert ass_color("#FFD400") == "&H0000D4FF"


def test_colour_passthrough_for_ass_form():
    assert ass_color("&H00FFFFFF") == "&H00FFFFFF"


def test_colour_rejects_garbage():
    try:
        ass_color("nope")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_braces_are_neutralised():
    assert "{" not in escape_ass_text("a{b}c")


def test_template_alias_resolves():
    assert resolve_template("Word Cut").name == "word-cut"
    assert resolve_template("negative keywords").name == "marker"
    assert resolve_template("mozi").name == "bold"


def test_unknown_template_falls_back():
    assert resolve_template("does-not-exist").name == "word-cut"


def test_grouping_breaks_on_a_long_gap():
    spoken = words(("one", 0, 300), ("two", 350, 700), ("three", 4_000, 4_400))
    groups = group_words(spoken, TEMPLATES["word-cut"])
    assert len(groups) == 2
    assert [w.text for w in groups[0]] == ["one", "two"]


def test_grouping_respects_the_line_budget():
    spoken = words(*[(f"w{i}", i * 200, i * 200 + 180) for i in range(20)])
    groups = group_words(spoken, TEMPLATES["word-cut"])
    assert all(len(g) <= TEMPLATES["word-cut"].max_words for g in groups)
    assert sum(len(g) for g in groups) == 20


def test_karaoke_uses_per_word_timing():
    spoken = words(("hello", 0, 400), ("world", 400, 900))
    plan = build_caption_plan(spoken, template="karaoke", play_w=1080, play_h=1920)
    assert "\\kf" in plan.cues[0].text


def test_word_cut_uppercases_and_highlights():
    spoken = words(("stop", 0, 300), ("doing", 320, 600), ("that", 620, 900))
    plan = build_caption_plan(spoken, template="word-cut", play_w=1080, play_h=1920)
    text = plan.cues[0].text
    assert "STOP" in text
    assert "\\1c" in text  # the emphasis override


def test_cues_start_at_the_clip_zero():
    spoken = words(("late", 10_000, 10_400), ("line", 10_400, 10_900))
    plan = build_caption_plan(
        spoken, template="simple", play_w=1080, play_h=1920, relative_start_ms=10_000, relative_end_ms=20_000
    )
    assert plan.cues[0].start_ms == 0


def test_safe_area_pushes_caption_up():
    spoken = words(("hello", 0, 500))
    plain = build_caption_plan(spoken, play_w=1080, play_h=1920, safe_areas=[])
    tiktok = build_caption_plan(spoken, play_w=1080, play_h=1920, safe_areas=["tiktok"])
    assert tiktok.styles["base"].margin_v > plain.styles["base"].margin_v


def test_tiktok_is_the_tallest_safe_area():
    assert SAFE_BOTTOM["tiktok"] > SAFE_BOTTOM["shorts"]
    assert SAFE_BOTTOM["shorts"] > SAFE_BOTTOM["none"]


def test_font_size_scales_with_the_canvas():
    spoken = words(("hello", 0, 500))
    small = build_caption_plan(spoken, play_w=540, play_h=960)
    large = build_caption_plan(spoken, play_w=1080, play_h=1920)
    assert large.styles["base"].size > small.styles["base"].size


def test_ass_document_has_the_required_sections():
    spoken = words(("a", 0, 300), ("b", 320, 600))
    plan = build_caption_plan(spoken, play_w=1080, play_h=1920)
    doc = build_ass(plan)
    for section in ("[Script Info]", "[V4+ Styles]", "[Events]", "Format: Layer"):
        assert section in doc
    assert "PlayResX: 1080" in doc
    assert doc.count("Dialogue:") == len(plan.cues)


def test_watermark_is_a_style_and_a_line():
    spoken = words(("hello", 0, 500))
    plan = build_caption_plan(spoken, play_w=1080, play_h=1920, watermark_text="TWISTCLIP", watermark_span_ms=5_000)
    assert "wm" in plan.styles
    assert any(cue.style == "wm" and "TWISTCLIP" in cue.text for cue in plan.cues)


def test_plan_can_carry_a_watermark_without_captions():
    plan = build_caption_plan([], play_w=1080, play_h=1920, watermark_text="WM", watermark_span_ms=4_000)
    assert plan is not None
    assert len(plan.cues) == 1


def test_plain_text_strips_override_blocks():
    spoken = words(("stop", 0, 300), ("now", 320, 600))
    plan = build_caption_plan(spoken, template="word-cut", play_w=1080, play_h=1920)
    text = plain_text(plan)
    assert "{" not in text
    assert "STOP" in text


def test_same_words_same_bytes():
    spoken = words(("alpha", 0, 300), ("beta", 320, 700))
    a = build_ass(build_caption_plan(spoken, play_w=720, play_h=1280))
    b = build_ass(build_caption_plan(spoken, play_w=720, play_h=1280))
    assert a == b


def test_one_line_template_never_auto_wraps_by_width():
    # lime-pop at 1080x1920: 119px bold uppercase. "TALKS ABOUT. WHAT" is
    # within max_chars=18 but wider than the canvas, so libass used to wrap
    # it onto two lines. The cue must split before WHAT instead.
    spoken = words(("talks", 0, 400), ("about.", 400, 800), ("what", 800, 1200))
    plan = build_caption_plan(spoken, template="lime-pop", play_w=1080, play_h=1920)
    assert all("\\N" not in cue.text for cue in plan.cues)
    assert plain_text(plan).splitlines() == ["TALKS ABOUT.", "WHAT"]
    size = plan.styles["base"].size
    for line in plain_text(plan).splitlines():
        assert estimate_text_width(line, size, bold=True) <= 1080 * CAPTION_WIDTH_FRACTION


def test_multiline_template_wraps_by_width_without_losing_words():
    raw = "the quick brown fox jumps over the lazy dog again and again".split()
    spoken = words(*[(token, i * 500, i * 500 + 420) for i, token in enumerate(raw)])
    plan = build_caption_plan(spoken, template="simple", play_w=1080, play_h=1920)
    size = plan.styles["base"].size
    max_width = 1080 * CAPTION_WIDTH_FRACTION
    for cue in plan.cues:
        lines = cue.text.split("\\N")
        assert len(lines) <= 2
        for line in lines:
            bare = re.sub(r"\{[^}]*\}", "", line)
            if len(bare.split()) > 1:
                assert estimate_text_width(bare, size, bold=False) <= max_width
    assert plain_text(plan).replace(" / ", " ").split() == raw
