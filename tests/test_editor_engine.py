"""Cuts, text layers, zooms and the quick preview behind the editor."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError as SchemaError

from apps.api.main import app
from tests.conftest import FFMPEG, needs_ffmpeg
from tests.test_plans import clip, source, transcript
from twistclip.domain.errors import ValidationError
from twistclip.domain.models import (
    AudioSettings,
    CaptionCue,
    ClipState,
    EffectsSettings,
    Project,
    ProjectOptions,
    TextLayer,
    Word,
    ZoomSpan,
)
from twistclip.media import ffmpeg, probe
from twistclip.media.captions import to_srt
from twistclip.media.plans import after_cuts, before_cuts, compile_plan, keep_parts, to_ffmpeg
from twistclip.pipeline import render, runner
from twistclip.store import db, repo

HEADERS = {"x-twistclip": "1"}


def spoken(*rows: tuple[str, int, int]):
    base = transcript()
    return base.model_copy(update={"words": [Word(text=t, start_ms=a, end_ms=b) for t, a, b in rows]})


def plan_for(state: ClipState, words=None):
    return compile_plan(
        clip=clip(10_000, 20_000), source=source(), state=state, transcript=words, options=ProjectOptions(), short_side=360
    )


def graph(plan) -> str:
    argv = to_ffmpeg(plan, "in.mp4", "out.mp4", workdir=".")
    return argv[argv.index("-filter_complex") + 1]


# --- where time goes


def test_cuts_are_sorted_and_joined():
    assert ClipState(cuts=[[5000, 6000], [1000, 2000], [1500, 3000]]).cuts == [[1000, 3000], [5000, 6000]]
    with pytest.raises(SchemaError):
        ClipState(cuts=[[2000, 1000]])


def test_no_cuts_leave_the_plan_as_it_was():
    plan = plan_for(ClipState())
    assert plan.keep is None and plan.zooms == []
    assert "select=" not in graph(plan) and "zoompan" not in graph(plan)
    assert plan.body_ms == plan.span_ms == 10_000


def test_a_cut_outside_the_trim_changes_nothing():
    assert keep_parts(ClipState(cuts=[[0, 900]]), clip_start=0, trim_start=1000, trim_end=5000) is None


def test_times_go_through_the_cuts_and_back():
    keep = keep_parts(ClipState(cuts=[[2000, 4000], [6000, 7000]]), clip_start=0, trim_start=1000, trim_end=9000)
    assert keep == [[0, 1000], [3000, 5000], [6000, 8000]]
    assert [after_cuts(t, keep) for t in (0, 999, 2000, 3000, 5500, 6500, 8000)] == [0, 999, 1000, 1000, 3000, 3500, 5000]
    assert before_cuts(1000, keep) == 3000
    assert before_cuts(1000, keep, is_end=True) == 1000
    assert before_cuts(5000, keep, is_end=True) == 8000


def test_cutting_everything_is_refused_in_plain_words():
    with pytest.raises(ValidationError) as err:
        plan_for(ClipState(cuts=[[0, 9900]]))
    assert err.value.code == "nothing_left"


def test_speed_and_cuts_set_the_length():
    plan = plan_for(ClipState(cuts=[[2000, 4000]], effects=EffectsSettings(speed=2.0)))
    assert plan.kept_ms == 8000 and plan.body_ms == 4000


# --- captions follow


WORDS = (("Hello", 10_000, 10_400), ("um", 10_500, 11_500), ("friends", 11_600, 12_200), ("again", 15_000, 15_400))


def test_cut_words_leave_the_captions_and_the_rest_moves_up():
    plan = plan_for(ClipState(cuts=[[500, 1500], [2500, 4500]]), spoken(*WORDS))
    cues = [c for c in plan.captions.cues if c.style == "base"]
    text = to_srt(plan.captions).lower()
    assert "um" not in text.split() and "friends" in text and "again" in text
    assert max(c.end_ms for c in cues) <= plan.body_ms
    assert min(c.start_ms for c in cues if "again" in c.text.lower()) <= 2000


def test_hand_edited_captions_lose_the_cut_word_too():
    state = ClipState(cuts=[[500, 1500]], caption_cues=[CaptionCue(start_ms=0, end_ms=2200, text="Hello, um friends!")])
    plan = plan_for(state, spoken(*WORDS))
    line = to_srt(plan.captions).lower()
    assert "um" not in line.split() and "friends!" in line
    assert plan.captions.cues[0].end_ms == 1200


# --- text layers and zooms


def test_a_text_layer_has_its_place_and_time_and_cannot_break_out():
    layer = TextLayer(text="Buy {\\b1}now", start_ms=5000, end_ms=8000, x=0.25, y=0.75, color="#ff8800", box=True)
    plan = plan_for(ClipState(cuts=[[1000, 3000]], texts=[layer], captions=ClipState().captions.model_copy(update={"enabled": False})))
    cue = next(c for c in plan.captions.cues if c.style == "textbox")
    assert (cue.start_ms, cue.end_ms) == (3000, 6000)
    assert f"\\pos({round(0.25 * 360)},{round(0.75 * 640)})" in cue.text
    assert "&H000088FF&" in cue.text
    assert cue.text.count("{") == 1
    assert "now" not in to_srt(plan.captions)
    with pytest.raises(SchemaError):
        TextLayer(text="x", start_ms=0, end_ms=10, color="red}")


def test_the_boxed_caption_style_really_has_a_box():
    """libass draws a box of zero width as no box at all."""
    state = ClipState(captions={"template": "boxed"})
    base = plan_for(state, spoken(("hello", 10_500, 11_000))).captions.styles["base"]
    assert base.border_style == 3
    assert base.outline_w > 1
    assert int(base.outline[2:4], 16) < 0x80  # mostly solid, so the words stay readable


def test_zooms_move_with_cuts_and_speed_and_never_overlap():
    state = ClipState(
        cuts=[[0, 2000]],
        effects=EffectsSettings(speed=2.0),
        zooms=[ZoomSpan(start_ms=4000, end_ms=8000), ZoomSpan(start_ms=6000, end_ms=9000, style="slow"), ZoomSpan(start_ms=100, end_ms=1900)],
    )
    plan = plan_for(state)
    assert [(z.start_ms, z.end_ms) for z in plan.zooms] == [(1000, 3000), (3000, 3500)]
    assert "zoompan" in graph(plan)


def test_noise_cleaning_comes_first_in_the_sound_chain():
    plan = plan_for(ClipState(audio=AudioSettings(denoise=True)))
    assert plan.audio.filters[0].startswith("afftdn")


# --- real files


@pytest.fixture(scope="module")
def three_colours(tmp_path_factory) -> Path:
    """Two seconds each of red, green and blue, with a tone for each."""
    path = tmp_path_factory.mktemp("cuts") / "rgb.mp4"
    args = [FFMPEG, "-y", "-v", "error"]
    for color in ("red", "lime", "blue"):
        args += ["-f", "lavfi", "-i", f"color=c={color}:s=640x360:d=2:r=25"]
    for tone in (300, 1200, 5000):
        args += ["-f", "lavfi", "-i", f"sine=frequency={tone}:d=2"]
    joined = "[0:v][3:a][1:v][4:a][2:v][5:a]concat=n=3:v=1:a=1[v][a]"
    ffmpeg.run([*args, "-filter_complex", joined, "-map", "[v]", "-map", "[a]", "-pix_fmt", "yuv420p", str(path)], timeout=60)
    return path


def colour_at(path: Path, seconds: float) -> tuple[int, int, int]:
    raw = ffmpeg.run(
        [FFMPEG, "-v", "error", "-ss", f"{seconds:.3f}", "-i", str(path), "-frames:v", "1", "-vf", "crop=20:20:20:20,scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        timeout=60,
    ).stdout
    return tuple(raw[:3])


@pytest.fixture()
def rgb_project(workspace, three_colours):
    project = repo.insert_project(
        Project(workspace_id=workspace, title="RGB", options=ProjectOptions(clip_count=1, min_duration_ms=5000, max_duration_ms=10_000), created_at=db.now_ms(), updated_at=db.now_ms())
    )
    runner.analyse(project, {"path": str(three_colours)}, on_stage=lambda *a: None)
    fresh = repo.get_project_any(project.id)
    return fresh, repo.list_clips(project.id)[0]


@needs_ffmpeg
def test_a_real_export_drops_the_middle_and_stays_in_time(rgb_project):
    project, item = rgb_project
    src = repo.get_source(project.workspace_id, project.source_id)
    item = item.model_copy(update={"start_ms": 0, "end_ms": 6000})
    state = ClipState(
        cuts=[[2000, 4000], [5000, 5100]],
        texts=[TextLayer(text="My own words", start_ms=0, end_ms=1500, y=0.8, animation="pop")],
        zooms=[ZoomSpan(start_ms=4200, end_ms=4900, style="slow")],
        audio=AudioSettings(denoise=True),
        effects=EffectsSettings(look="none"),
    )
    made, plan = render.render_clip(clip=item, source=src, transcript=None, project=project, state=state, short_side=360)
    meta = probe.probe(Path(made.path))
    assert plan.body_ms == 3900
    assert abs(meta["duration_ms"] - 3900) < 80
    r, g, b = colour_at(Path(made.path), 1.8)
    assert r > 200 and g < 60
    r, g, b = colour_at(Path(made.path), 2.2)
    assert b > 200 and g < 60, "the green part must be gone"


@needs_ffmpeg
def test_many_cuts_keep_sound_and_picture_the_same_length(rgb_project):
    project, item = rgb_project
    src = repo.get_source(project.workspace_id, project.source_id)
    item = item.model_copy(update={"start_ms": 0, "end_ms": 6000})
    state = ClipState(cuts=[[i * 137, i * 137 + 61] for i in range(1, 42)], audio=AudioSettings(normalize=False))
    made, plan = render.render_clip(clip=item, source=src, transcript=None, project=project, state=state, short_side=360)
    out = ffmpeg.run(
        [str(Path(FFMPEG).with_name(Path(FFMPEG).name.replace("ffmpeg", "ffprobe"))), "-v", "error", "-show_entries", "stream=duration", "-of", "csv=p=0", made.path], timeout=60
    ).stdout.decode().split()
    video, audio = (float(v) for v in out[:2])
    assert abs(video - plan.body_ms / 1000) < 0.05
    assert abs(video - audio) < 0.05


@needs_ffmpeg
def test_the_editor_can_play_an_unexported_clip(rgb_project):
    project, item = rgb_project
    with TestClient(app, headers=HEADERS) as client:
        first = client.get(f"/api/v1/clips/{item.id}/preview")
        assert first.status_code == 200 and first.headers["content-type"] == "video/mp4"
        part = client.get(f"/api/v1/clips/{item.id}/preview", headers={"range": "bytes=0-99"})
        assert part.status_code == 206 and len(part.content) == 100
        assert client.get(f"/api/v1/projects/{project.id}/frames/3").headers["content-type"] == "image/jpeg"
        assert client.get("/api/v1/clips/clp_none/preview").status_code == 404


@needs_ffmpeg
def test_the_editor_gets_the_logo_the_export_stamps(rgb_project):
    _, item = rgb_project
    with TestClient(app, headers=HEADERS) as client:
        logo = client.get(f"/api/v1/clips/{item.id}/captions").json()["logo"]
        picture = client.get("/api/v1" + logo["url"])
    assert logo["position"] == "bottom-right" and 0 < logo["scale"] <= 1
    assert picture.status_code == 200 and picture.headers["content-type"].startswith("image/")


@needs_ffmpeg
def test_words_and_unsaved_captions(workspace, spoken_video):
    project = repo.insert_project(
        Project(workspace_id=workspace, title="Words", options=ProjectOptions(clip_count=1, min_duration_ms=5000, max_duration_ms=12_000), created_at=db.now_ms(), updated_at=db.now_ms())
    )
    runner.analyse(project, {"path": str(spoken_video)}, on_stage=lambda *a: None)
    item = repo.list_clips(project.id)[0]
    with TestClient(app, headers=HEADERS) as client:
        words = client.get(f"/api/v1/clips/{item.id}/words").json()["words"]
        assert len(words) > 5 and words[0]["start_ms"] >= 0
        state = item.state.model_dump(mode="json")
        gone = words[1]
        state["cuts"] = [[gone["start_ms"], gone["end_ms"]]]
        res = client.post(f"/api/v1/clips/{item.id}/captions/draft", json={"state": state}).json()
        assert res["body_ms"] < item.duration_ms
        assert res["look"]["styles"]["base"]["size"] > 0
        # Nothing was saved.
        assert repo.get_clip(item.id).state.cuts == []
        state["cuts"] = [[0, item.duration_ms]]
        bad = client.post(f"/api/v1/clips/{item.id}/captions/draft", json={"state": state})
        assert bad.status_code == 400 and bad.json()["code"] == "nothing_left"


@needs_ffmpeg
def test_auto_edit_writes_its_own_transcript(workspace, spoken_video, monkeypatch):
    """It used to stop with a name error on any video that had no transcript yet."""
    project = repo.insert_project(Project(workspace_id=workspace, title="Auto", options=ProjectOptions(), created_at=db.now_ms(), updated_at=db.now_ms()))
    monkeypatch.setattr(runner.repo, "get_transcript", lambda source_id: None)
    result = runner.auto_edit_job(project, {"path": str(spoken_video), "headline": False}, on_stage=lambda *a: None)
    assert Path(result["path"]).is_file()
