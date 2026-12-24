"""Moving graphics, the part of a link that is downloaded, and names to spell right."""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError as SchemaError

from apps.api.main import app
from tests.conftest import FFMPEG, needs_ffmpeg
from tests.test_editor_engine import HEADERS, plan_for, rgb_project, three_colours  # noqa: F401
from tests.test_plans import source
from twistclip.domain.errors import MediaError
from twistclip.domain.models import (
    ClipState,
    EffectsSettings,
    MotionGraphic,
    Project,
    ProjectOptions,
    Transcript,
    Word,
    canvas_for,
)
from twistclip.llm import listeners
from twistclip.media import ffmpeg, motion, motion_engine
from twistclip.media.plans import to_ffmpeg
from twistclip.pipeline import ingest, render, runner, transcribe
from twistclip.store import repo


def graphic(kind="title", text="Three habits", start=1000, end=5000, **more) -> MotionGraphic:
    return MotionGraphic(kind=kind, text=text, start_ms=start, end_ms=end, **more)


# --- the model


def test_a_graphic_needs_words_a_colour_and_an_end_after_its_start():
    for bad in ({"text": "  "}, {"end": 1000}, {"color": "red"}, {"color": '#FFF"><script>'}, {"y": 1.4}, {"kind": "movie"}):
        with pytest.raises(SchemaError):
            graphic(**bad)
    assert graphic(color="#ffd400").color == "#FFD400"
    with pytest.raises(SchemaError):
        ClipState(motion=[graphic()] * 13)


def test_a_clip_without_graphics_keeps_its_old_plan_hash():
    plain = plan_for(ClipState())
    assert plain.motion == []
    assert "motion" not in json.dumps(plain.model_dump(mode="json", exclude_defaults=True))
    assert plain.plan_hash() != plan_for(ClipState(motion=[graphic()])).plan_hash()


# --- the drawings


@pytest.mark.parametrize("kind", list(motion.KINDS))
@pytest.mark.parametrize("ratio", ["9:16", "16:9", "1:1", "4:5"])
def test_every_kind_fits_every_shape(kind, ratio):
    w, h = canvas_for(ratio, 1080)
    draw = motion.drawing(graphic(kind, "A long line of words that goes on and on " * 4, detail="One\nTwo\nThree"), w, h)
    assert draw["width"] == w and 0 < draw["height"] <= h and draw["height"] % 2 == 0
    assert draw["in_ms"] == motion.KINDS[kind].in_ms


def test_typed_words_never_become_code():
    for kind in motion.KINDS:
        draw = motion.drawing(graphic(kind, "<img src=x onerror=alert(1)>", detail='"><script>x</script>'), 1080, 1920)
        assert "<img" not in draw["html"] and "<script" not in draw["html"]


def test_a_number_ends_on_the_digits_that_were_typed():
    html = motion.drawing(graphic("number", "$12,480"), 1080, 1920)["html"]
    stops = [int(n) for n in re.findall(r"--to:(\d+)", html)]
    assert [n % 10 for n in stops] == [1, 2, 4, 8, 0]
    assert "$<span" in html and "</span>,<span" in html


def test_words_stay_readable_on_any_colour():
    assert motion._ink("#FFD400") == "#0B0B0C"
    assert motion._ink("#000000") == motion._ink("#FF3B30") == "#FFFFFF"
    # A number is written on a dark card, so a dark colour turns white there.
    assert "--on-dark:#FFFFFF" in motion.drawing(graphic("number", "5", color="#101010"), 1080, 1920)["html"]


def test_languages_without_spaces_still_wrap():
    assert len(motion._wrap("今日はとても良い天気ですね皆さん" * 2, 10)) >= 3


def test_graphics_drawn_together_do_not_change_each_other():
    draws = [motion.drawing(graphic(k), 1080, 1920) for k in motion.KINDS]
    page = motion._page(draws)
    assert page.count(motion._BASE) == 1, "a second copy would undo the rules of the graphics before it"
    names = re.findall(r"@keyframes (\w+)", page)
    assert len(names) == len(set(names)), "two graphics must not share the name of a move"
    # Any rule on a shared class has to name its own graphic.
    for kind, css in motion._CSS.items():
        for rule in re.findall(r"^(\.m\b[^{]*)\{", css, re.M):
            assert rule.startswith(f".m-{kind}")


# --- where time goes


def test_graphics_follow_trims_cuts_and_speed():
    plan = plan_for(
        ClipState(trim=[1000, 10_000], cuts=[[2000, 4000]], effects=EffectsSettings(speed=2.0), motion=[graphic(start=5000, end=9000)])
    )
    (item,) = plan.motion
    assert (item.start_ms, item.end_ms) == (1000, 3000)
    gone = plan_for(ClipState(cuts=[[1000, 5000]], motion=[graphic()]))
    assert gone.motion == []


def test_a_long_graphic_is_held_not_filmed_longer():
    plan = plan_for(ClipState(motion=[graphic()]))
    draw = motion.drawing(plan.motion[0], 1080, 1920)
    argv = to_ffmpeg(plan, "in.mp4", "out.mp4", workdir=".", films=[("film.mov", draw)])
    graph = argv[argv.index("-filter_complex") + 1]
    fps = plan.canvas.fps
    held = 4 * fps - round(1.4 * fps)
    assert f"loop=loop={held}:size=1:start={fps - 1}" in graph
    assert "film.mov" in argv and "[vmotion0]" in graph


# --- drawing and exporting, with a stand-in for the drawing program


def paint(height_of_first: int, top: str = "blue", below: str = "red"):
    """Films a sheet whose graphics are solid blocks on nothing."""

    def fake(argv, env, cwd, on_progress=None):
        page = (Path(cwd) / "index.html").read_text(encoding="utf-8")
        w, h = (int(re.search(rf'data-{side}="(\d+)"', page)[1]) for side in ("width", "height"))
        seconds = re.search(r'data-duration="([\d.]+)"', page)[1]
        fake.calls += 1
        ffmpeg.ffmpeg([
            "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=black@0:s={w}x{h}:r=30:d={seconds},format=yuva444p10le",
            "-vf", f"drawbox=x=300:y=0:w=480:h={height_of_first}:color={top}@1:t=fill:replace=1,"
            f"drawbox=x=300:y={height_of_first}:w=480:h={h}:color={below}@1:t=fill:replace=1",
            "-c:v", "prores_ks", "-profile:v", "4444", argv[argv.index("--output") + 1],
        ])
        if on_progress:
            on_progress(1.0)

    fake.calls = 0
    return fake


@pytest.fixture
def stand_in(monkeypatch, data_dir):
    monkeypatch.setattr(motion_engine, "require", lambda: motion_engine.Engine(["draw"], {}))
    monkeypatch.setattr(motion_engine, "ready", lambda: True)
    for old in motion.cache_dir().glob("*.mov"):
        old.unlink()


def middle_at(path: Path, seconds: float) -> tuple[int, int, int]:
    argv = [FFMPEG, "-v", "error", "-ss", f"{seconds:.3f}", "-i", str(path), "-frames:v", "1"]
    look = ["-vf", "crop=20:20,scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    return tuple(ffmpeg.run([*argv, *look], timeout=60).stdout[:3])


@needs_ffmpeg
def test_a_real_export_shows_each_graphic_at_its_time_and_only_draws_once(rgb_project, stand_in, monkeypatch):  # noqa: F811
    project, item = rgb_project
    src = repo.get_source(project.workspace_id, project.source_id)
    item = item.model_copy(update={"start_ms": 0, "end_ms": 6000})
    state = ClipState(
        motion=[graphic("title", start=2200, end=3700, y=0.5), graphic("name", "Ama", start=300, end=1700, y=0.5)],
        effects=EffectsSettings(look="none"),
    )
    # Drawn in the order they play: the name first.
    name_high = motion.drawing(state.motion[1], 1080, 1920)["height"]
    fake = paint(name_high)
    monkeypatch.setattr(motion, "_run", fake)
    seen: list[tuple[float, str]] = []
    made, plan = render.render_clip(
        clip=item, source=src, transcript=None, project=project, state=state, short_side=360,
        on_progress=lambda f, m: seen.append((f, m)),
    )
    # The video itself is red until 2 s, then green until 4 s, then blue.
    middle = Path(made.path)
    r, g, b = middle_at(middle, 2.1)
    assert g > 200 and r < 60, "not a moment too early"
    r, g, b = middle_at(middle, 2.5)
    assert r > 180 and g < 70 and b < 70, "the first graphic is on the picture"
    r, g, b = middle_at(middle, 3.6)
    assert r > 180 and g < 70, "it is held until its end"
    r, g, b = middle_at(middle, 3.8)
    assert g > 200 and r < 60, "and gone after it"
    r, g, b = middle_at(middle, 1.0)
    assert b > 180 and r < 70, "the second one was cut out of the right place"
    assert fake.calls == 1, "both are drawn in one go"
    assert [f for f, _ in seen] == sorted(f for f, _ in seen), "progress never goes back"
    # The same graphics at another size need no new drawing.
    render.render_clip(clip=item, source=src, transcript=None, project=project, state=state, short_side=480)
    assert fake.calls == 1


@needs_ffmpeg
def test_a_failed_drawing_leaves_nothing_behind(stand_in, monkeypatch):
    def broken(argv, env, cwd, on_progress=None):
        raise MediaError("no", code="motion_failed")

    monkeypatch.setattr(motion, "_run", broken)
    with pytest.raises(MediaError):
        motion.films([graphic()], 1080, 1920)
    assert not list(motion.cache_dir().glob("*.mov"))
    assert not list(motion.settings.get().work_dir.glob("motion-*"))


def test_the_drawing_program_never_sees_a_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "x")
    env = motion._quiet_env()
    assert "gsk_secret" not in env.values() and "AWS_SESSION_TOKEN" not in env
    assert env["HYPERFRAMES_NO_TELEMETRY"] == "1"


# --- the one-time download


def test_every_package_is_pinned_to_its_hash_and_to_the_npm_site():
    folder = motion_engine._LOCK_FILES
    wanted = json.loads((folder / "package.json").read_text(encoding="utf-8"))["dependencies"]
    assert wanted == {"hyperframes": motion_engine.VERSION}
    packages = json.loads((folder / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    for name, row in packages.items():
        if name:
            assert row["integrity"].startswith("sha512-"), name
            assert row["resolved"].startswith("https://registry.npmjs.org/"), name


def test_the_download_never_runs_scripts_from_packages(monkeypatch, tmp_path):
    ran: list[list[str]] = []
    monkeypatch.setattr(motion_engine, "folder", lambda: tmp_path)
    monkeypatch.setattr(motion_engine, "find_node", lambda: Path("node"))
    monkeypatch.setattr(motion_engine, "_npm_for", lambda node: Path("npm-cli.js"))
    monkeypatch.setattr(motion_engine, "system_browser", lambda: "edge")

    def call(argv, cwd, env):
        ran.append(argv)
        motion_engine._script().parent.mkdir(parents=True)
        motion_engine._script().write_text("", encoding="utf-8")

    monkeypatch.setattr(motion_engine, "_call", call)
    motion_engine.install()
    assert len(ran) == 1 and "ci" in ran[0] and "--ignore-scripts" in ran[0]
    assert json.loads((tmp_path / "ready.json").read_text(encoding="utf-8"))["version"] == motion_engine.VERSION


def test_a_wrong_node_download_is_deleted(monkeypatch, tmp_path):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as doc:
        doc.writestr("evil.exe", "x")
    monkeypatch.setattr(motion_engine.sys, "platform", "win32")
    monkeypatch.setattr(motion_engine, "folder", lambda: tmp_path)
    monkeypatch.setattr(motion_engine.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(packed.getvalue()))
    assert hashlib.sha256(packed.getvalue()).hexdigest() != motion_engine.NODE_SHA256
    with pytest.raises(MediaError) as err:
        motion_engine._get_node()
    assert err.value.code == "motion_install_failed"
    assert not list(tmp_path.rglob("*.exe")) and not list(tmp_path.rglob("*.zip"))


def test_a_half_finished_download_does_not_count(monkeypatch, tmp_path):
    monkeypatch.setattr(motion_engine, "folder", lambda: tmp_path)
    motion_engine._script().parent.mkdir(parents=True)
    motion_engine._script().write_text("", encoding="utf-8")
    assert not motion_engine.ready()
    with pytest.raises(MediaError) as err:
        motion_engine.require()
    assert err.value.code == "motion_not_ready"


# --- the API


def test_the_editor_gets_the_drawings_an_export_films(rgb_project):  # noqa: F811
    _, item = rgb_project
    state = ClipState(motion=[graphic("quote", "Say less."), graphic("follow", "@me")]).model_dump(mode="json")
    with TestClient(app) as client:
        body = client.post(f"/api/v1/clips/{item.id}/captions/draft", json={"state": state}, headers=HEADERS).json()
    want = [motion.drawing(MotionGraphic.model_validate(m), 1080, 1920) for m in state["motion"]]
    assert body["motion"] == json.loads(json.dumps(want))


def test_an_export_says_at_once_when_the_download_is_missing(rgb_project, monkeypatch):  # noqa: F811
    project, item = rgb_project
    monkeypatch.setattr(motion_engine, "ready", lambda: False)
    repo.update_clip_state(item.id, ClipState(motion=[graphic()]))
    with TestClient(app) as client:
        for url in (f"/api/v1/clips/{item.id}/render", f"/api/v1/projects/{project.id}/render"):
            answer = client.post(url, json={}, headers=HEADERS)
            assert answer.status_code == 422 or answer.status_code == 400
            assert "motion_not_ready" in answer.text
    repo.update_clip_state(item.id, ClipState())


def test_only_this_computer_can_start_the_download(monkeypatch):
    started = []
    monkeypatch.setattr(motion_engine, "start", lambda: started.append(1) or {"running": True})
    with TestClient(app) as client:
        away = client.post("/api/v1/motion/engine", headers={**HEADERS, "x-forwarded-for": "8.8.8.8"})
        assert "local_only" in away.text and not started
        assert client.post("/api/v1/motion/engine", headers={**HEADERS, "sec-fetch-site": "cross-site"}).status_code == 403 and not started
        assert client.post("/api/v1/motion/engine", headers=HEADERS).json()["running"] and started


# --- only a part of a link


def test_a_part_must_end_after_it_starts():
    assert ProjectOptions(source_range=(60_000, 90_000)).source_range == (60_000, 90_000)
    for bad in ((5, 5), (9, 3), (-1, 5)):
        with pytest.raises(SchemaError):
            ProjectOptions(source_range=bad)


def test_only_the_chosen_part_is_asked_for(monkeypatch, data_dir):
    asked: list[list[str]] = []

    class Stop(Exception):
        pass

    def fake_run(argv, *a, **k):
        asked.append(list(argv))
        raise Stop

    monkeypatch.setattr(ingest, "_validate_url", lambda url: url)
    monkeypatch.setattr(ingest.ffmpeg, "run", fake_run, raising=False)
    monkeypatch.setattr(ingest.ffmpeg, "run_with_progress", fake_run, raising=False)
    monkeypatch.setattr(ingest.subprocess, "run", fake_run, raising=False)
    monkeypatch.setattr(ingest.subprocess, "Popen", fake_run, raising=False)
    for part, want in (((61_500, 120_000), "*61.500-120.000"), (None, None)):
        asked.clear()
        with pytest.raises(Exception):  # noqa: B017 - the fake stops it
            ingest.ingest_url("ws_test", "https://example.com/v", part_ms=part)
        argv = next(a for a in asked if any("example.com" in str(x) for x in a))
        assert ("--download-sections" in argv) == bool(part)
        if want:
            assert argv[argv.index("--download-sections") + 1] == want


# --- names


def test_names_reach_groq_and_the_local_model(monkeypatch, tmp_path):
    sent: dict[str, bytes] = {}

    class Answer(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(request, timeout=0):
        sent["body"] = request.data
        return Answer(b'{"words": []}')

    monkeypatch.setattr("urllib.request.urlopen", fake_open)
    groq = listeners.BY_ID["groq"]
    listeners.ask(groq, b"x", "en", "Ama Mensah")
    assert b'name="prompt"' in sent["body"] and b"Ama Mensah" in sent["body"]
    listeners.ask(groq, b"x", "en")
    assert b'name="prompt"' not in sent["body"]


def test_names_make_a_new_cache_entry_but_no_names_keep_the_old_one(tmp_path):
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x" * 3000)
    plain = transcribe._transcript_cache_key(f)
    assert transcribe._transcript_cache_key(f, spell_words="") == plain
    assert transcribe._transcript_cache_key(f, spell_words="Ama") != plain


def test_a_video_is_heard_again_only_for_new_names(monkeypatch, workspace):
    src = repo.insert_source(source().model_copy(update={"id": "src_names", "workspace_id": workspace, "sha256": "names"}))
    calls: list[str] = []

    def hear(path, *, spell_words="", **k):
        calls.append(spell_words)
        return Transcript(provider="groq", words=[Word(text=spell_words or "Mensa", start_ms=0, end_ms=100)])

    monkeypatch.setattr(runner.transcribe, "transcribe", hear)
    project = repo.insert_project(Project(workspace_id=workspace, title="t"))

    def words(names: str) -> str:
        p = project.model_copy(update={"options": ProjectOptions(spell_words=names)})
        return runner._hear(p, src, on_stage=lambda *a: None)[0].words[0].text

    assert words("") == "Mensa"
    assert words("") == "Mensa" and calls == [""]
    assert words("Mensah") == "Mensah" and words(" Mensah ") == "Mensah" and calls == ["", "Mensah"]
    assert words("") == "Mensah" and len(calls) == 2, "the better words are kept"
    monkeypatch.setattr(runner.transcribe, "transcribe", lambda *a, **k: Transcript())
    assert words("Kumasi") == "Mensah", "a failed try must not lose the words"


def test_numbers_stay_in_one_piece():
    def said(*rows):
        return [w.text for w in transcribe.join_numbers([Word(text=t, start_ms=i * 100, end_ms=i * 100 + 90) for i, t in enumerate(rows)])]

    assert said("saved", "$12", ",480", "or", "85", "%", "of", "3", ".5") == ["saved", "$12,480", "or", "85%", "of", "3.5"]
    assert said("in", "2024", ",", "then", "5", "people") == ["in", "2024", ",", "then", "5", "people"]
