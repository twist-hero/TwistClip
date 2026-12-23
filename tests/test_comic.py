"""The comic looks: the stickman TwistClip draws itself, and the panels around him."""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from twistclip.media import comic, ffmpeg, probe
from twistclip.pipeline import faceless as F


def spec(**extra):
    return F.normalize_spec({"topic": "The deep sea", "look": "comic-stickman", **extra})


@pytest.mark.parametrize("name", list(comic.ACTS))
def test_every_move_stays_whole_and_on_the_ground(name):
    for i in range(0, 90, 3):
        t = i / 30
        fig = comic.figure(comic.ACTS[name].pose(t), t, 400, (500, 900), seed=i)
        points = [p for shape in [*fig.ink, fig.head, *fig.scarf] for p in shape]
        assert all(math.isfinite(v) for p in points for v in p)
        assert max(p[1] for p in points) <= 900 + 40  # never sinks into the floor
        assert 200 < 900 - fig.top[1] < 640  # never flat, never stretched


def test_he_is_the_same_size_and_colours_in_every_scene():
    heads = set()
    for name in comic.ACTS:
        fig = comic.figure(comic.ACTS[name].pose(0.5), 0.5, 400, (500, 900))
        heads.add(round(max(p[0] for p in fig.head) - min(p[0] for p in fig.head)))
    assert max(heads) - min(heads) <= 2


@pytest.mark.parametrize("seconds", [0.5, 2.0, 4.0, 7.6, 13.0, 45.0])
@pytest.mark.parametrize("tall", [True, False])
def test_shots_fill_the_scene_without_holes(seconds, tall):
    for index in range(6):
        shots = comic.plan_shots(seconds, index, tall=tall)
        assert shots[0].start == 0 and shots[-1].end == seconds
        assert all(a.end == b.start and a.end > a.start for a, b in zip(shots, shots[1:]))
        for shot in shots:
            for p in shot.panels:
                assert 0 <= p.x and 0 <= p.y and p.x + p.w <= 1.0001 and p.y + p.h <= 1.0001


def test_the_writers_move_is_used_only_when_it_is_a_real_one():
    assert comic.choose_act(" Shock! ", "a calm line", 0) == "shock"
    assert comic.choose_act("dance; rm -rf", "They run from the wave as fast as they can", 0) == "run"
    assert comic.choose_act(None, "xyz", 0) in comic.ACTS
    assert comic.choose_act(["run"], "xyz", 1) in comic.ACTS


def test_moves_change_from_scene_to_scene_when_the_words_say_nothing():
    scenes = [{"narration": "xyz"} for _ in range(6)]
    F.cast_scenes(scenes, spec(scenes=6))
    acts = [s["act"] for s in scenes]
    assert all(a != b for a, b in zip(acts, acts[1:]))


def test_only_the_stickman_look_gets_a_move():
    scenes = [{"narration": "run", "act": "run"}]
    F.cast_scenes(scenes, spec(look="anime"))
    assert "act" not in scenes[0]


def test_the_picture_model_is_not_asked_for_a_stickman():
    old = "A faceless stick figure stands at the trench edge, light beams fading downward, no visible face."
    prompt = F.scene_image_prompt(old, spec())
    assert "stick" not in prompt.lower() and "faceless" not in prompt.lower()
    assert "light beams fading downward" in prompt and "nobody in it" in prompt
    # Nothing left after taking him out: the topic says where we are.
    assert "The deep sea" in F.scene_image_prompt("faceless stick figure", spec())
    assert "no visible face" in F.scene_image_prompt("a hill", spec(look="anime"))


def test_the_script_writer_hears_about_the_moves():
    rules = F._picture_rules(F._entry(F.VISUAL_LOOKS, "comic-stickman"))
    assert all(name in rules for name in comic.ACTS) and "Never write a person" in rules
    assert "action" not in F._picture_rules(F._entry(F.VISUAL_LOOKS, "anime"))
    text = '{"title": "t", "scenes": [' + ",".join('{"narration": "n", "image_prompt": "p", "action": "fall"}' for _ in range(3)) + "]}"
    assert [s["act"] for s in F._script_from_text(text, spec(scenes=3))["scenes"]] == ["fall"] * 3


def test_the_drawing_file_is_clean():
    shots = comic.plan_shots(6.0, 0, tall=True)
    text = comic.build_page(shots, act="shock", width=360, height=640, fps=30, index=0)
    assert "nan" not in text and "inf" not in text
    for line in text.splitlines():
        if line.startswith("Dialogue"):
            a, b = re.match(r"Dialogue: \d+,([\d:.]+),([\d:.]+),", line).groups()
            assert a < b


def picture(tmp_path: Path) -> Path:
    target = tmp_path / "place.jpg"
    ffmpeg.run([ffmpeg.MediaBinaries().require_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=300x500", "-frames:v", "1", str(target)], timeout=60)
    return target


@pytest.mark.parametrize(
    ("size", "act", "creepy", "extras"),
    [((360, 640), "run", False, ["zoom-pan", "animated-scenes", "shake-glitch"]), ((640, 360), "shock", False, []), ((360, 360), None, True, ["zoom-pan"])],
)
def test_a_scene_is_filmed_at_the_right_size_and_length(tmp_path, size, act, creepy, extras):
    out = tmp_path / "scene 1.mp4"
    comic.render_scene(picture(tmp_path), out, width=size[0], height=size[1], duration_ms=4000, extras=extras, index=1, act=act, creepy=creepy)
    meta = probe.probe(out)
    assert (meta["width"], meta["height"]) == size and abs(meta["duration_ms"] - 4000) <= 40
    assert not list(tmp_path.glob("*.ass"))


def test_old_comic_videos_keep_their_own_way(monkeypatch, tmp_path):
    """Their pictures already have a stickman in them, so no second one is drawn on top."""
    calls = []
    monkeypatch.setattr(F, "render_scene_video", lambda *a, **k: calls.append("old"))
    monkeypatch.setattr(comic, "render_scene", lambda *a, **k: calls.append(("new", k["act"], k["creepy"])))
    monkeypatch.setattr(comic, "still", lambda *a, **k: None)
    cfg = type("Cfg", (), {"data_dir": tmp_path})
    how = dict(width=360, height=640, duration_ms=1000, index=0, fps=30, cfg=cfg)
    F.film_scene({"scene_path": "x"}, "i", spec(), **how)
    F.film_scene({"scene_path": "x", "act": "run"}, "i", spec(), **how)
    F.film_scene({"scene_path": "x"}, "i", spec(look="creepy-comic"), **how)
    F.film_scene({"scene_path": "x"}, "i", spec(look="lego"), **how)
    assert calls == ["old", ("new", "run", False), ("new", None, True), "old"]
