"""Domain contract tests: geometry, validation, entitlements, hashing."""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from twistclip.domain.entitlements import ENTITLEMENTS, for_plan
from twistclip.domain.models import (
    Canvas,
    CropPlan,
    CropPoint,
    OutputPlan,
    RenderPlan,
    SourceRef,
    canvas_for,
    canonical_json,
    even,
    short_hash,
)


def make_plan(**over):
    payload = dict(
        source=SourceRef(
            sha256="a" * 64, duration_ms=60_000, width=1920, height=1080, fps=30.0, has_audio=True
        ),
        ratio="9:16",
        canvas=Canvas(width=1080, height=1920),
        trim_start_ms=1_000,
        trim_end_ms=31_000,
        crop=CropPlan(src_w=1920, src_h=1080, w=608, h=1080, points=[CropPoint(t_ms=0, x=600, y=0)]),
        output=OutputPlan(short_side=1080),
    )
    payload.update(over)
    return RenderPlan(**payload)


def test_vertical_canvas_is_1080_by_1920():
    assert canvas_for("9:16", 1080) == (1080, 1920)


def test_landscape_canvas_flips_the_short_side():
    assert canvas_for("16:9", 1080) == (1920, 1080)


def test_four_by_five_canvas():
    assert canvas_for("4:5", 1080) == (1080, 1350)


def test_square_canvas():
    assert canvas_for("1:1", 720) == (720, 720)


def test_unknown_ratio_rejected():
    with pytest.raises(ValueError):
        canvas_for("21:9", 1080)


def test_even_rounds_to_h264_safe_dimensions():
    assert even(3) == 4
    assert even(4) == 4
    assert even(0) == 2
    assert even(1019) % 2 == 0


def test_plan_hash_is_stable_across_calls():
    assert make_plan().plan_hash() == make_plan().plan_hash()


def test_plan_hash_changes_with_trim():
    a = make_plan()
    b = make_plan(trim_end_ms=29_000)
    assert a.plan_hash() != b.plan_hash()


def test_plan_hash_changes_with_crop_path():
    a = make_plan()
    b = make_plan(crop=CropPlan(src_w=1920, src_h=1080, w=608, h=1080, points=[CropPoint(t_ms=0, x=10, y=0)]))
    assert a.plan_hash() != b.plan_hash()


def test_plan_rejects_canvas_that_does_not_match_output():
    with pytest.raises(PydanticValidationError):
        make_plan(canvas=Canvas(width=720, height=720))


def test_plan_rejects_trim_past_the_source():
    with pytest.raises(PydanticValidationError):
        make_plan(trim_end_ms=90_000)


def test_plan_rejects_inverted_trim():
    with pytest.raises(PydanticValidationError):
        make_plan(trim_start_ms=20_000, trim_end_ms=10_000)


def test_crop_larger_than_source_rejected():
    with pytest.raises(PydanticValidationError):
        CropPlan(src_w=100, src_h=100, w=200, h=50)


def test_crop_clamp_keeps_window_inside_source():
    crop = CropPlan(src_w=1000, src_h=1000, w=400, h=400)
    assert crop.clamp(-50, -50) == (0, 0)
    assert crop.clamp(5000, 5000) == (600, 600)


def test_canonical_json_ignores_key_order():
    assert canonical_json({"b": 1, "a": 2}) == canonical_json({"a": 2, "b": 1})


def test_short_hash_is_deterministic_and_bounded():
    first = short_hash({"a": 1}, length=12)
    assert first == short_hash({"a": 1}, length=12)
    assert len(first) == 12


def test_entitlements_are_monotonic():
    order = ["free", "creator", "studio", "enterprise"]
    for lower, higher in zip(order, order[1:]):
        assert ENTITLEMENTS[higher].max_input_seconds > ENTITLEMENTS[lower].max_input_seconds
        assert ENTITLEMENTS[higher].max_output_height >= ENTITLEMENTS[lower].max_output_height
        assert ENTITLEMENTS[higher].batch_size >= ENTITLEMENTS[lower].batch_size


def test_unknown_plan_falls_back_to_free():
    assert for_plan("nonsense").plan == "free"
    assert for_plan(None).plan == "free"


def test_free_plan_watermarks():
    assert ENTITLEMENTS["free"].watermark is True
    assert ENTITLEMENTS["studio"].watermark is False


def test_duration_and_height_guards():
    free = ENTITLEMENTS["free"]
    assert free.allows_duration(1800)
    assert not free.allows_duration(1801)
    assert free.allows_height(720)
    assert not free.allows_height(1080)
