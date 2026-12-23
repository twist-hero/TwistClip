"""The watermark's text and size, and hiding captions from the brand kit."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from tests.test_plans import clip, source, transcript
from twistclip.domain.models import BrandKit, ClipState
from twistclip.media import branding
from twistclip.media.plans import compile_plan, to_ffmpeg, without_captions, write_ass


def kit(**extras) -> BrandKit:
    fields = {k: extras.pop(k) for k in ("watermark_text", "logo_path", "logo_position") if k in extras}
    return BrandKit(workspace_id="ws_wm", extras=extras, **fields)


def plan_for(brand: BrandKit | None, state: ClipState | None = None, *, plan_watermark: bool = False):
    return compile_plan(
        clip=clip(),
        source=source(),
        state=state or ClipState(),
        transcript=transcript(),
        brand=brand,
        short_side=720,
        watermark_text=branding.watermark_text(brand, plan_watermark=plan_watermark),
    )


@pytest.fixture()
def own_logo(tmp_path):
    path = tmp_path / "mine.png"
    path.write_bytes(b"png")
    return str(path)


def test_own_text_shows_on_every_plan_and_replaces_the_bundled_logo():
    plan = plan_for(kit(watermark_text="@me"))
    assert [c.text for c in plan.captions.cues if c.style == "wm"] == ["@me"]
    assert plan.overlays == []


def test_without_own_text_the_bundled_logo_stays():
    for text in (None, "", "   "):
        plan = plan_for(kit(watermark_text=text), plan_watermark=True)
        assert [o.kind for o in plan.overlays] == ["logo"]
        assert not [c for c in plan.captions.cues if c.style == "wm"]


def test_an_uploaded_logo_and_own_text_both_show(own_logo):
    plan = plan_for(kit(watermark_text="@me", logo_path=own_logo, logo_position="top-left"))
    assert plan.overlays[0].asset == own_logo
    assert plan.overlays[0].position == "top-left"
    assert [c for c in plan.captions.cues if c.style == "wm"]


def test_text_clears_a_logo_in_the_same_corner(own_logo):
    def margin(position):
        brand = kit(watermark_text="@me", logo_path=own_logo, logo_position=position, wm_position="bottom-right")
        return plan_for(brand).captions.styles["wm"].margin_v

    assert margin("bottom-right") > margin("top-left")


def test_logo_as_watermark_replaces_the_text(own_logo):
    plan = plan_for(kit(watermark_text="@me", logo_path=own_logo, wm_use_logo=True))
    assert plan.overlays[0].position == "bottom-right"
    assert not [c for c in plan.captions.cues if c.style == "wm"]


def test_text_keeps_the_same_gap_on_both_sides():
    style = plan_for(kit(watermark_text="@me", wm_position="top-left")).captions.styles["wm"]
    assert style.margin_l == style.margin_r == 29


def test_size_scales_the_text_only():
    def styles(size):
        return plan_for(kit(watermark_text="@me", handle="@handle", wm_size=size)).captions.styles

    normal, big = styles(1), styles(2)
    assert big["wm"].size == pytest.approx(normal["wm"].size * 2, abs=1)
    assert big["tag"] == normal["tag"]
    assert big["base"] == normal["base"]


def test_size_scales_a_logo_used_as_the_watermark(own_logo):
    # TwistClip's own picture is wider, because of the address under the mark.
    assert plan_for(kit(wm_size=2)).overlays[0].scale == pytest.approx(0.24 * branding.DEFAULT_LOGO_WIDTH)
    assert plan_for(kit(wm_size=2, wm_use_logo=True, logo_path=own_logo)).overlays[0].scale == pytest.approx(0.24)
    # A plain uploaded logo has its own size setting.
    assert plan_for(kit(wm_size=2, logo_path=own_logo)).overlays[0].scale == pytest.approx(0.12)


@pytest.mark.parametrize("value, expected", [(None, 1), ("bad", 1), (float("nan"), 1), (0.01, 0.5), (99, 4), ("2", 2)])
def test_size_is_kept_in_range(value, expected):
    assert branding.wm_size({"wm_size": value}) == expected


def test_long_text_shrinks_to_fit_the_frame():
    from twistclip.media.captions import estimate_text_width

    text = "@a_really_long_channel_name_here"
    plan = plan_for(kit(watermark_text=text, wm_size=4))
    assert estimate_text_width(text, plan.captions.styles["wm"].size, bold=True) <= plan.canvas.width * 0.92


def test_without_captions_keeps_the_watermark(tmp_path):
    plan = without_captions(plan_for(kit(watermark_text="@me")))
    assert {c.style for c in plan.captions.cues} == {"wm"}
    assert "@me" in write_ass(plan, tmp_path).read_text(encoding="utf-8")


def test_without_captions_and_nothing_else_burns_no_text(tmp_path):
    plan = without_captions(plan_for(kit()))
    assert write_ass(plan, tmp_path) is None
    assert "auto.ass" not in " ".join(to_ffmpeg(plan, "in.mp4", "out.mp4", workdir=tmp_path))
    assert without_captions(plan.model_copy(update={"captions": None})).captions is None


def test_brand_api_saves_and_clears_the_watermark():
    with TestClient(app) as client:
        before = client.get("/api/v1/brand").json()
        try:
            saved = client.put(
                "/api/v1/brand",
                json={"watermark_text": "@me", "logo_position": "center", "extras": {"wm_size": 2.5, "hide_captions": True}},
            ).json()
            assert saved["watermark_text"] == "@me"
            assert saved["logo_position"] == "center"
            assert saved["extras"]["wm_size"] == 2.5
            assert branding.captions_hidden(BrandKit(**saved))

            # Fields that are left out, or null where null has no meaning, do not change.
            kept = client.put("/api/v1/brand", json={"name": None}).json()
            assert (kept["watermark_text"], kept["name"]) == ("@me", saved["name"])

            assert client.put("/api/v1/brand", json={"watermark_text": None}).json()["watermark_text"] is None
        finally:
            client.put(
                "/api/v1/brand",
                json={
                    "watermark_text": before["watermark_text"],
                    "logo_position": before["logo_position"],
                    "extras": {"wm_size": 1, "hide_captions": False},
                },
            )
