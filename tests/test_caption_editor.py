"""Caption and transcript editor: cue overrides, keywords, presets and API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip.domain.models import (
    CaptionCue,
    CaptionSettings,
    Clip,
    ClipState,
    Project,
    ProjectOptions,
    Segment,
    Source,
    Transcript,
    Word,
)
from twistclip.media import captions
from twistclip.media.plans import compile_plan
from twistclip.store import db, repo


def _source(workspace: str = "ws_caption") -> Source:
    return Source(
        workspace_id=workspace,
        storage_path="C:/media/in.mp4",
        sha256="a" * 64,
        size_bytes=10_000_000,
        duration_ms=120_000,
        width=1920,
        height=1080,
        fps=30.0,
        has_audio=True,
        kind="upload",
        created_at=db.now_ms(),
    )


def _clip() -> Clip:
    return Clip(project_id="prj_caption", idx=0, start_ms=10_000, end_ms=40_000, title="Edit me")


def _transcript() -> Transcript:
    seeds = [
        ("What", 10_400, 10_700),
        ("if", 10_700, 10_900),
        ("the", 10_900, 11_050),
        ("first", 11_050, 11_400),
        ("seconds", 11_400, 11_900),
        ("decide", 11_900, 12_400),
        ("everything?", 12_400, 13_100),
    ]
    return Transcript(
        language="en",
        provider="test",
        model="t",
        words=[Word(text=t, start_ms=s, end_ms=e) for t, s, e in seeds],
        segments=[
            Segment(text=" ".join(w[0] for w in seeds), start_ms=seeds[0][1], end_ms=seeds[-1][2], index=0)
        ],
    )


def _plan(state: ClipState | None = None, *, transcript: Transcript | None = None, clip: Clip | None = None):
    return compile_plan(
        clip=clip or _clip(),
        source=_source(),
        state=state or ClipState(),
        transcript=transcript if transcript is not None else _transcript(),
        options=ProjectOptions(),
        short_side=1080,
    )


# --------------------------------------------------------------------------- #
# presets and keywords
# --------------------------------------------------------------------------- #


def test_new_caption_presets_exist_and_resolve():
    assert {"podcast", "impact"} <= set(captions.TEMPLATES)
    assert captions.resolve_template("subtitle").name == "podcast"
    assert captions.resolve_template("minimal").name == "simple"
    assert captions.resolve_template("huge").name == "impact"


def test_keyword_highlight_is_case_and_punctuation_insensitive():
    spoken = [
        Word(text="Stop", start_ms=0, end_ms=300),
        Word(text="doing,", start_ms=320, end_ms=600),
        Word(text="that", start_ms=620, end_ms=900),
    ]
    plain = captions.build_caption_plan(spoken, template="simple", play_w=1080, play_h=1920)
    marked = captions.build_caption_plan(
        spoken, template="simple", play_w=1080, play_h=1920, keywords=["STOP", "that!"]
    )
    # Template simple has no default emphasis; keywords add the colour.
    assert "\\1c" not in plain.cues[0].text
    assert marked.cues[0].text.count("\\1c") == 4  # two coloured words, open + reset each
    assert "doing," in marked.cues[0].text
    assert "Stop" in marked.cues[0].text


def test_keyword_highlight_replaces_template_emphasis():
    spoken = [
        Word(text="one", start_ms=0, end_ms=300),
        Word(text="two", start_ms=320, end_ms=600),
        Word(text="three", start_ms=620, end_ms=900),
    ]
    default = captions.build_caption_plan(spoken, template="word-cut", play_w=1080, play_h=1920)
    marked = captions.build_caption_plan(
        spoken, template="word-cut", play_w=1080, play_h=1920, keywords=["two"]
    )
    # Default word-cut colours the last word; with a keyword list only the
    # matching word is coloured (so "THREE" loses its highlight, "TWO" gains it).
    assert default.cues[0].text.index("\\1c") < default.cues[0].text.index("THREE")
    assert marked.cues[0].text.index("\\1c") < marked.cues[0].text.index("TWO")
    assert marked.cues[0].text.index("TWO") < marked.cues[0].text.index("THREE")
    assert "\\1c" not in marked.cues[0].text.split("THREE")[1]


def test_karaoke_keyword_keeps_word_timing():
    spoken = [
        Word(text="hello", start_ms=0, end_ms=400),
        Word(text="world", start_ms=400, end_ms=900),
    ]
    plan = captions.build_caption_plan(
        spoken, template="karaoke", play_w=1080, play_h=1920, keywords=["world"]
    )
    text = plan.cues[0].text
    assert text.count("\\kf") == 2
    assert "\\1c" in text and "hello" in text


def test_format_cue_text_sanitises_hand_edits():
    styled = captions.format_cue_text(
        "Hi {\\pos(0,0)} there\\Nevil",
        template="word-cut",
        keywords=["hi"],
    )
    plain = captions.plain_text(
        captions.CaptionPlan(
            play_w=1080,
            play_h=1920,
            styles={"base": captions.CaptionStyle()},
            cues=[CaptionCue(start_ms=0, end_ms=1000, text=styled)],
        )
    )
    assert "(" in plain and "{" not in plain and "}" not in plain
    assert "\\pos" not in plain
    assert "\\N" not in plain
    assert "HI" in plain
    assert "NEVIL" in plain
    # Braces from user text are neutralised before colouring.
    assert captions.format_cue_text("a{b}c", template="simple") == "a(b)c"


# --------------------------------------------------------------------------- #
# compile
# --------------------------------------------------------------------------- #


def test_edited_cues_replace_transcript_cues_and_keep_headline():
    clip = _clip()
    state = ClipState(
        headline="Watch this",
        show_headline=True,
        caption_cues=[CaptionCue(start_ms=10_500, end_ms=12_000, text="My edited line")],
    )
    plan = _plan(state, clip=clip)
    assert plan.captions is not None
    base = [cue for cue in plan.captions.cues if cue.style == "base"]
    assert len(base) == 1
    # Default trim starts at the clip start, so clip-local times pass through.
    assert base[0].start_ms == 10_500 and base[0].end_ms == 12_000
    assert captions.cue_line(base[0]) == "MY EDITED LINE"
    assert any(cue.style == "headline" and "Watch this" in cue.text for cue in plan.captions.cues)


def test_edited_cues_are_shifted_by_trim_and_clipped_to_the_window():
    # trim [5000, 15000] relative to clip start 10_000 -> absolute [15_000, 25_000]
    state = ClipState(
        trim=[5_000, 15_000],
        caption_cues=[
            CaptionCue(start_ms=3_000, end_ms=5_000, text="cut off before"),
            CaptionCue(start_ms=6_000, end_ms=8_000, text="visible"),
            CaptionCue(start_ms=16_000, end_ms=18_000, text="cut off after"),
        ],
    )
    plan = _plan(state)
    assert plan.captions is not None
    base = [cue for cue in plan.captions.cues if cue.style == "base"]
    assert len(base) == 1
    # clip-local 6000..8000 minus trim offset 5000 -> 1000..3000
    assert (base[0].start_ms, base[0].end_ms) == (1_000, 3_000)
    assert captions.cue_line(base[0]) == "VISIBLE"


def test_edited_cues_work_without_any_transcript():
    state = ClipState(caption_cues=[CaptionCue(start_ms=1_000, end_ms=2_000, text="Manual")])
    plan = _plan(state, transcript=Transcript())
    assert plan.captions is not None
    base = [c for c in plan.captions.cues if c.style == "base"]
    assert len(base) == 1 and captions.cue_line(base[0]) == "MANUAL"


def test_edited_cues_respect_captions_off_and_speed():
    cues = [CaptionCue(start_ms=1_000, end_ms=2_500, text="Zoom")]
    off = _plan(ClipState(captions=CaptionSettings(enabled=False), caption_cues=cues, headline="Head", show_headline=True))
    assert off.captions is not None
    assert all(cue.style != "base" for cue in off.captions.cues)
    assert any(cue.style == "headline" for cue in off.captions.cues)

    fast_cues = [CaptionCue(start_ms=1_000, end_ms=2_500, text="Zoom")]
    fast_state = ClipState(caption_cues=fast_cues)
    fast_state.effects.speed = 2.0
    fast = _plan(fast_state)
    assert fast.captions is not None
    base = [cue for cue in fast.captions.cues if cue.style == "base"][0]
    assert (base.start_ms, base.end_ms) == (500, 1_250)
    assert captions.cue_line(base) == "ZOOM"


def test_editing_a_cue_changes_the_plan_hash_and_keeps_compilation_pure():
    first = _plan(ClipState(caption_cues=[CaptionCue(start_ms=500, end_ms=1_500, text="One")]))
    second = _plan(ClipState(caption_cues=[CaptionCue(start_ms=500, end_ms=1_500, text="Two")]))
    again = _plan(ClipState(caption_cues=[CaptionCue(start_ms=500, end_ms=1_500, text="One")]))
    assert first.plan_hash() != second.plan_hash()
    assert first.plan_hash() == again.plan_hash()


def test_keywords_reach_compile_plan():
    state = ClipState(captions=CaptionSettings(keywords=["first", "seconds"]))
    plan = _plan(state)
    assert plan.captions is not None
    cue = [c for c in plan.captions.cues if c.style == "base" and "FIRST" in c.text][0]
    assert cue.text.count("\\1c") >= 2
    assert "FIRST" in cue.text
    assert "SECONDS" in cue.text or any(
        "SECONDS" in c.text and "\\1c" in c.text for c in plan.captions.cues if c.style == "base"
    )


def test_model_cleans_keywords_and_rejects_bad_cue_text():
    cleaned = CaptionSettings(keywords=["  AI  ", "ai", "", "price", "x" * 80]).keywords
    assert cleaned[:2] == ["AI", "price"]
    assert len(cleaned[2]) == 40
    with pytest.raises(ValueError):
        ClipState(caption_cues=[CaptionCue(start_ms=0, end_ms=100, text="   ")])
    with pytest.raises(ValueError):
        ClipState(caption_cues=[CaptionCue(start_ms=0, end_ms=100, text="x" * 301)])


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #


@pytest.fixture()
def editor_clip():
    with TestClient(app) as client:
        ws = app.state.workspace_id
        source = repo.insert_source(_source(ws))
        project = repo.insert_project(
            Project(
                workspace_id=ws,
                title="Caption API",
                options=ProjectOptions(),
                source_id=source.id,
                created_at=db.now_ms(),
                updated_at=db.now_ms(),
            )
        )
        repo.upsert_transcript(source.id, _transcript())
        clip = _clip()
        clip.project_id = project.id
        repo.replace_clips(project.id, [clip])
        stored = repo.list_clips(project.id)[0]
        yield client, stored, project
        db.execute("DELETE FROM projects WHERE id = ?", (project.id,))
        db.execute("DELETE FROM sources WHERE id = ?", (source.id,))


def test_captions_get_exposes_editable_cues(editor_clip):
    client, clip, _ = editor_clip
    r = client.get(f"/api/v1/clips/{clip.id}/captions")
    assert r.status_code == 200
    data = r.json()
    assert data["edited"] is False
    assert data["editable_cues"]
    first = data["editable_cues"][0]
    # Auto cues are returned clip-local (trim offset 0 here) so the editor edits
    # on the same timeline as the clip.
    assert first["start_ms"] == 400
    assert "WHAT" in first["text"].upper()
    assert data["cues"][0]["style"] == "base"
    assert "00:00:00,400" in data["srt"]


def test_captions_put_saves_edits_and_get_reflects_them(editor_clip):
    client, clip, _ = editor_clip
    body = {
        "cues": [
            {"start_ms": 10_500, "end_ms": 12_000, "text": "  First   edited   line  "},
            {"start_ms": 12_500, "end_ms": 14_000, "text": "Second {line}"},
        ]
    }
    r = client.put(f"/api/v1/clips/{clip.id}/captions", json=body, headers={"x-twistclip": "1"})
    assert r.status_code == 200
    data = r.json()
    assert data["edited"] is True
    assert [c["text"] for c in data["editable_cues"]] == ["First edited line", "Second {line}"]
    assert [c["start_ms"] for c in data["editable_cues"]] == [10_500, 12_500]
    base = [c for c in data["cues"] if c["style"] == "base"]
    assert len(base) == 2
    assert base[0]["start_ms"] == 10_500 and base[1]["end_ms"] == 14_000
    assert "FIRST EDITED LINE" in base[0]["text"]
    assert "SECOND (LINE)" in base[1]["text"]
    assert "FIRST EDITED LINE" in data["srt"]
    assert "FIRST EDITED LINE" in data["vtt"]

    fresh = client.get(f"/api/v1/clips/{clip.id}/captions").json()
    assert fresh["edited"] is True
    assert [c["text"] for c in fresh["editable_cues"]] == ["First edited line", "Second {line}"]
    assert fresh["plan_hash"] == data["plan_hash"]
    srt = client.get(f"/api/v1/clips/{clip.id}/captions?fmt=srt")
    assert srt.status_code == 200
    assert "FIRST EDITED LINE" in srt.text
    # Persisted in clip state, visible to other readers.
    stored = repo.get_clip(clip.id)
    assert stored is not None and stored.state.caption_cues is not None
    assert len(stored.state.caption_cues) == 2


def test_captions_put_null_resets_to_the_transcript(editor_clip):
    client, clip, _ = editor_clip
    edited = client.put(
        f"/api/v1/clips/{clip.id}/captions",
        json={"cues": [{"start_ms": 1_000, "end_ms": 2_000, "text": "Only mine"}]},
        headers={"x-twistclip": "1"},
    )
    assert edited.json()["edited"] is True
    reset = client.put(
        f"/api/v1/clips/{clip.id}/captions", json={"cues": None}, headers={"x-twistclip": "1"}
    )
    assert reset.status_code == 200
    data = reset.json()
    assert data["edited"] is False
    assert len(data["editable_cues"]) > 1
    assert all("Only mine" not in c["text"] for c in data["editable_cues"])
    stored = repo.get_clip(clip.id)
    assert stored is not None and stored.state.caption_cues is None


def test_captions_put_rejects_out_of_range_and_empty_cues(editor_clip):
    client, clip, _ = editor_clip
    too_late = client.put(
        f"/api/v1/clips/{clip.id}/captions",
        json={"cues": [{"start_ms": 35_000, "end_ms": 40_000, "text": "Past the clip"}]},
        headers={"x-twistclip": "1"},
    )
    assert too_late.status_code == 400
    assert too_late.json()["code"] == "caption_time_out_of_range"

    backwards = client.put(
        f"/api/v1/clips/{clip.id}/captions",
        json={"cues": [{"start_ms": 2_000, "end_ms": 1_000, "text": "Backwards"}]},
        headers={"x-twistclip": "1"},
    )
    assert backwards.status_code == 400
    assert backwards.json()["code"] == "invalid_request"

    # Whitespace-only text passes the schema's length check then is refused.
    blank = client.put(
        f"/api/v1/clips/{clip.id}/captions",
        json={"cues": [{"start_ms": 1_000, "end_ms": 2_000, "text": "     "}]},
        headers={"x-twistclip": "1"},
    )
    assert blank.status_code == 400
    assert blank.json()["code"] in {"caption_text_empty", "invalid_request"}

    stored = repo.get_clip(clip.id)
    assert stored is not None and stored.state.caption_cues is None


def test_captions_put_cannot_inject_ass_rows(editor_clip):
    client, clip, _ = editor_clip
    payload = {
        "cues": [
            {
                "start_ms": 500,
                "end_ms": 2_000,
                "text": "Hi\\NDialogue: 0,0:00:00.00,0:00:05.00,base,,0,0,0,,evil{\\pos(0,0)}",
            }
        ]
    }
    r = client.put(f"/api/v1/clips/{clip.id}/captions", json=payload, headers={"x-twistclip": "1"})
    assert r.status_code == 200
    base = [c for c in r.json()["cues"] if c["style"] == "base"]
    assert len(base) == 1
    assert "\n" not in base[0]["text"]
    assert "{" not in base[0]["text"] and "}" not in base[0]["text"]
    assert "\\N" not in base[0]["text"]
    assert "Dialogue:" in base[0]["text"] or "DIALOGUE:" in base[0]["text"]

def test_editable_auto_cues_undo_trim_and_speed_roundtrip(editor_clip):
    client, clip, _ = editor_clip
    r = client.patch(
        f"/api/v1/clips/{clip.id}",
        json={"state": {"trim": [500, 5000], "effects": {"speed": 2.0}}},
        headers={"x-twistclip": "1"},
    )
    assert r.status_code == 200, r.text
    first = client.get(f"/api/v1/clips/{clip.id}/captions").json()
    base = [c for c in first["cues"] if c["style"] == "base"]
    editable = first["editable_cues"]
    assert base and editable and len(base) == len(editable)
    # GET reports clip-local milliseconds before speed scaling, so the editor
    # timeline matches the source clip regardless of playback speed.
    for shown, edit in zip(base, editable):
        assert edit["start_ms"] == 500 + int(round(shown["start_ms"] * 2.0))
        assert edit["end_ms"] == 500 + int(round(shown["end_ms"] * 2.0))
        assert edit["end_ms"] <= clip.duration_ms
    assert editable[0]["start_ms"] == 500  # first word is 400 ms into the clip

    # Saving the loaded cues unchanged must not speed them up a second time.
    saved = client.put(
        f"/api/v1/clips/{clip.id}/captions",
        json={"cues": [{k: c[k] for k in ("start_ms", "end_ms", "text")} for c in editable]},
        headers={"x-twistclip": "1"},
    )
    assert saved.status_code == 200, saved.text
    after = [c for c in saved.json()["cues"] if c["style"] == "base"]
    assert len(after) == len(base)
    for before_cue, after_cue in zip(base, after):
        assert abs(after_cue["start_ms"] - before_cue["start_ms"]) <= 2
        assert abs(after_cue["end_ms"] - before_cue["end_ms"]) <= 2
