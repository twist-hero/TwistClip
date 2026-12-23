"""The Make clips screen: the genre choice counts, and the picture matches the export."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from conftest import needs_ffmpeg
from twistclip import settings
from twistclip.domain.models import BrandKit, ProjectOptions, Segment, Transcript, Word
from twistclip.media import captions as cap
from twistclip.pipeline import ingest, score

HEADERS = {"x-twistclip": "1"}

QUESTION = "Why do most people quit in the first month? The answer is simple, they start too big and then they stop doing it."
STORY = "I remember one time my dad told me a true story, and honestly I felt scared but we were happy in the end of it."
DRIVE = "Never give up on your dream, you can beat fear and failure, believe it and keep going until your life looks new."
STEPS = "First open the settings page, next click the save button, then you make sure the light on the front is green."
TALKS = {"qa": QUESTION, "podcast": STORY, "motivational": DRIVE, "tutorial": STEPS}


def talk() -> Transcript:
    words, segments, at = [], [], 0
    for i, text in enumerate(TALKS.values()):
        start = at
        for token in text.split():
            words.append(Word(text=token, start_ms=at, end_ms=at + 500))
            at += 500
        segments.append(Segment(text=text, start_ms=start, end_ms=at, index=i))
        at += 2000
    return Transcript(language="en", provider="test", model="t", words=words, segments=segments)


def picks(genre: str, count: int = 4):
    options = ProjectOptions(clip_count=count, min_duration_ms=9000, max_duration_ms=13_500, genre=genre)
    return score.select_clips(transcript=talk(), env=None, options=options, count=count)


@pytest.mark.parametrize("genre", list(TALKS))
def test_a_genre_lifts_the_part_that_fits_it(genre):
    def points(chosen: str) -> dict[str, float]:
        return {next(k for k, v in TALKS.items() if v[:20] in c.text): c.score for c in picks(chosen)}

    plain, tuned = points("auto"), points(genre)
    gain = {k: tuned[k] - plain[k] for k in plain}
    assert gain[genre] > 0
    assert gain[genre] == max(gain.values())


def test_any_genre_changes_nothing():
    cand = score.Candidate(0, 10_000, 50, 50, 50, 50, "t", "h", "r", text=QUESTION)
    assert score.for_genre(cand, "auto") is cand


def test_a_question_without_an_answer_is_not_a_good_qa_clip():
    base = score.Candidate(0, 10_000, 50, 50, 50, 50, "t", "h", "r", text=QUESTION)
    alone = score.Candidate(0, 10_000, 50, 50, 50, 50, "t", "h", "r", text="So tell me, why do people quit?")
    assert score.for_genre(base, "qa").score > score.for_genre(alone, "qa").score


def test_the_model_is_told_the_genre():
    asked = []

    class Gateway:
        available = True

        def __getattr__(self, name):
            def call(*args, **kwargs):
                asked.append(f"{args} {kwargs}")
                raise RuntimeError("offline")
            return call

    shortlist = picks("tutorial")
    assert score.refine_with_model(shortlist, Gateway(), count=2, genre="tutorial") == shortlist
    assert "This is a tutorial." in asked[0]


@pytest.mark.parametrize(("ratio", "shape"), [("9:16", 9 / 16), ("4:5", 4 / 5), ("1:1", 1), ("16:9", 16 / 9)])
def test_look_has_the_shape_of_the_export(ratio, shape):
    with TestClient(app, headers=HEADERS) as client:
        res = client.post("/api/v1/look", json={"options": {"ratio": ratio}, "mode": "clips"})
    assert res.status_code == 200
    look = res.json()["look"]
    assert look["play_w"] / look["play_h"] == pytest.approx(shape, rel=0.01)


def test_look_never_shows_a_made_up_headline(monkeypatch):
    def styles(**options):
        look = client.post("/api/v1/look", json={"options": options, "mode": "clips"}).json()["look"]
        return {cue["style"] for cue in look["cues"]} if look else set()

    with TestClient(app, headers=HEADERS) as client:
        for key in ("", "test-key"):
            monkeypatch.setattr(settings.get(), "llm_api_key", key)
            assert "base" in styles()
            assert "headline" not in styles()
            assert "headline" not in styles(captions=False)


def test_look_follows_the_mode_and_the_caption_switch():
    def styles(**body):
        look = client.post("/api/v1/look", json=body).json()["look"]
        return {cue["style"] for cue in look["cues"]} if look else set()

    with TestClient(app, headers=HEADERS) as client:
        assert "headline" not in styles(mode="split")
        assert "headline" not in styles(mode="shorten")
        assert styles(mode="clips", options={"captions": False}) == set()
        assert client.post("/api/v1/look", json={"mode": "other"}).status_code == 400


def test_brand_colours_reach_the_captions():
    words = [Word(text=w, start_ms=i * 300, end_ms=(i + 1) * 300) for i, w in enumerate("make it stand out".split())]

    def style(template="word-cut", highlight=cap.STANDARD_HIGHLIGHT, **kit):
        plan = cap.build_caption_plan(words, template=template, play_w=1080, play_h=1920, highlight=highlight, brand=BrandKit(workspace_id="w", **kit))
        return plan.styles["base"].primary, plan.styles["base"].secondary

    green, blue, red = (cap.ass_color(c) for c in ("#00FF00", "#0000FF", "#FF0000"))
    assert style(primary="#00FF00", accent="#0000FF") == (green, blue)
    assert style(accent="#0000FF", highlight="#FF0000")[1] == red  # one clip's own colour wins
    assert style("neon")[0] == cap.ass_color(cap.resolve_template("neon").primary)  # a new kit changes nothing
    edited = cap.format_cue_text("stand out", keywords=["out"], highlight=cap.STANDARD_HIGHLIGHT, brand=BrandKit(workspace_id="w", primary="#00FF00", accent="#0000FF"))
    assert green in edited and blue in edited


def test_brand_style_can_be_seen_before_it_is_saved():
    with TestClient(app, headers=HEADERS) as client:
        before = client.get("/api/v1/brand").json()
        draft = {"primary": "#00FF00", "watermark_text": "@me", "logo_path": "C:/secret.png", "extras": {"cap_align": "top"}}
        got = client.post("/api/v1/look", json={"options": {}, "brand": draft}).json()
        assert got["look"]["styles"]["base"]["primary"] == cap.ass_color("#00FF00")
        assert got["look"]["styles"]["base"]["alignment"] == 8
        assert any("@me" in cue["text"] for cue in got["look"]["cues"])
        assert got["logo"] is None  # your text stands in for the standard logo
        assert client.get("/api/v1/brand").json() == before


@needs_ffmpeg
def test_a_new_upload_has_stills_before_a_project(workspace, spoken_video):
    source = ingest.ingest_local(workspace, spoken_video)
    with TestClient(app, headers=HEADERS) as client:
        first = client.get(f"/api/v1/sources/{source.id}/frames/2")
        assert first.status_code == 200 and first.headers["content-type"] == "image/jpeg"
        assert client.get("/api/v1/sources/src_none/frames/2").status_code == 404


@pytest.mark.parametrize(("cores", "ram", "tier"), [(16, 32.0, "strong"), (8, None, "strong"), (8, 8.0, "medium"), (4, 8.0, "medium"), (4, None, "medium"), (8, 4.0, "weak"), (2, 16.0, "weak")])
def test_every_kind_of_computer_gets_a_speed(monkeypatch, cores, ram, tier):
    """A computer with fewer than 8 cores used to crash the Your PC page."""
    from apps.api import routes

    monkeypatch.setattr(routes.os, "cpu_count", lambda: cores)
    monkeypatch.setattr(routes, "_ram_gb", lambda: ram)
    answer = TestClient(app).get("/api/v1/system")
    assert answer.status_code == 200
    assert answer.json()["tier"] == tier
