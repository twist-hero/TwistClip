"""Uploads from this computer, and the intro and outro built from them."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from tests.conftest import FFMPEG, needs_ffmpeg
from tests.test_plans import clip, source, transcript
from twistclip import settings
from twistclip.domain.models import BrandKit, ClipState, Project, ProjectOptions
from twistclip.media import branding, ffmpeg, probe
from twistclip.media.plans import compile_plan, to_ffmpeg
from twistclip.pipeline import ingest, package, render
from twistclip.store import db, repo

HEADERS = {"x-twistclip": "1"}


def make_video(path: Path, seconds: float, *, size: str = "320x240", color: str = "red", audio: bool = True, noise: bool = False) -> Path:
    look = f"nullsrc=s={size}:d={seconds}:r=25,geq=random(1)*255:128:128" if noise else f"color=c={color}:s={size}:d={seconds}:r=25"
    args = [FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", look]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:d={seconds}"]
    ffmpeg.run([*args, "-pix_fmt", "yuv420p", str(path)], timeout=120)
    return path


@pytest.fixture()
def client():
    with TestClient(app, headers=HEADERS) as c:
        yield c


@pytest.fixture()
def clean_brand(client):
    ws = app.state.workspace_id
    before = repo.get_brand_kit(ws) or BrandKit(workspace_id=ws)
    repo.upsert_brand_kit(before.model_copy(update={"extras": {}}))
    yield ws
    repo.upsert_brand_kit(before)


def bumper_kit(ws: str, **files: Path) -> BrandKit:
    extras = {}
    for kind, path in files.items():
        meta = probe.probe(path)
        extras[kind] = {"file": path.name, "duration_ms": meta["duration_ms"], "has_audio": meta["has_audio"]}
    return BrandKit(workspace_id=ws, extras=extras)


# --- uploads


def test_a_large_asset_is_stored_whole(client):
    data = os.urandom(3 * 1024 * 1024 + 17)
    res = client.post("/api/v1/assets", files={"file": ("big.bin", data)})
    assert res.status_code == 201
    assert res.json()["bytes"] == len(data)
    assert Path(res.json()["path"]).read_bytes() == data


@needs_ffmpeg
def test_a_video_over_one_megabyte_becomes_a_source(client, tmp_path):
    video = make_video(tmp_path / "Holiday.MOV", 3, noise=True)
    assert video.stat().st_size > 2 * 1024 * 1024
    with open(video, "rb") as fh:
        res = client.post("/api/v1/uploads", files={"file": (video.name, fh)})
    assert res.status_code == 201, res.text
    saved = res.json()["source"]
    assert saved["size_bytes"] == video.stat().st_size
    assert saved["duration_ms"] == pytest.approx(3000, abs=100)
    assert repo.get_source(app.state.workspace_id, saved["id"])


def test_an_upload_over_the_limit_leaves_nothing_behind(client, monkeypatch):
    monkeypatch.setattr(ingest, "MAX_BYTES", 1_500_000)
    folders = [settings.get().work_dir, settings.get().assets_dir]
    before = [set(f.glob("*")) for f in folders]
    for route in ("uploads", "assets"):
        res = client.post(f"/api/v1/{route}", files={"file": ("big.mp4", b"x" * 2_000_000)})
        assert res.json()["code"] == "source_too_large"
    assert [set(f.glob("*")) for f in folders] == before


# --- saving an intro


@needs_ffmpeg
def test_intro_is_saved_kept_and_removed(client, clean_brand, tmp_path):
    video = make_video(tmp_path / "my intro.mp4", 1)
    kit = client.post("/api/v1/brand/intro", files={"file": (video.name, video.read_bytes())}).json()
    saved = kit["extras"]["intro"]
    assert saved["name"] == "my_intro.mp4"
    assert saved["has_audio"] is True

    # Saving the rest of the form does not lose it, and its file is protected.
    client.put("/api/v1/brand", json={"extras": {"handle": "@me"}})
    assert client.get("/api/v1/brand").json()["extras"]["intro"] == saved
    assert client.delete(f"/api/v1/assets/{saved['file']}").json()["code"] == "asset_in_use"

    assert "intro" not in client.delete("/api/v1/brand/intro").json()["extras"]
    assert client.get("/api/v1/brand").json()["extras"]["handle"] == "@me"


@needs_ffmpeg
def test_bad_intros_are_refused_and_not_kept(client, clean_brand, tmp_path):
    before = set(settings.get().assets_dir.glob("*"))
    text = client.post("/api/v1/brand/intro", files={"file": ("notes.txt", b"hello there")})
    assert text.json()["code"] == "bad_bumper"
    long = make_video(tmp_path / "long.mp4", 31, size="64x64")
    assert client.post("/api/v1/brand/outro", files={"file": ("long.mp4", long.read_bytes())}).json()["code"] == "bumper_too_long"
    assert client.post("/api/v1/brand/middle", files={"file": ("a.mp4", b"x")}).status_code == 404
    assert set(settings.get().assets_dir.glob("*")) == before
    assert not {"intro", "outro"} & set(client.get("/api/v1/brand").json()["extras"])


def test_a_saved_intro_cannot_point_outside_the_assets_folder(tmp_path):
    outside = tmp_path / "secret.mp4"
    outside.write_bytes(b"x")
    kit = BrandKit(workspace_id="w", extras={"intro": {"file": str(outside), "duration_ms": 1000}})
    assert branding.bumper(kit, "intro") is None
    assert branding.bumper(BrandKit(workspace_id="w", extras={"intro": "nonsense"}), "intro") is None


# --- the plan


def test_plans_without_an_intro_are_unchanged():
    plan = compile_plan(clip=clip(), source=source(), state=ClipState(), transcript=transcript(), short_side=720)
    assert "concat" not in " ".join(to_ffmpeg(plan, "in.mp4", "out.mp4", workdir="."))
    # What a clip does not use is not part of the cache identity.
    from twistclip.domain.models import short_hash

    data = plan.model_dump(mode="json")
    for unused in ("intro", "outro", "keep", "zooms", "motion"):
        del data[unused]
    assert plan.plan_hash() == short_hash(data, length=40)


# --- real files


@pytest.fixture()
def rendered(clean_brand, tmp_path):
    ws = clean_brand
    assets = settings.get().assets_dir
    assets.mkdir(parents=True, exist_ok=True)
    # A wide intro with sound and a square outro without any.
    intro = make_video(assets / f"{tmp_path.name}-intro.mp4", 1.0, size="640x360", color="red")
    outro = make_video(assets / f"{tmp_path.name}-outro.mp4", 1.5, size="200x200", color="blue", audio=False)
    src = ingest.ingest_local(ws, make_video(tmp_path / "main.mp4", 9, size="640x360", color="lime"), kind="upload")
    project = repo.insert_project(Project(workspace_id=ws, title="Bumpers", options=ProjectOptions(), source_id=src.id, created_at=db.now_ms(), updated_at=db.now_ms()))
    clips = repo.replace_clips(
        project.id,
        [clip(0, 3000).model_copy(update={"project_id": project.id}), clip(4000, 8000).model_copy(update={"project_id": project.id, "idx": 1})],
    )
    kit = bumper_kit(ws, intro=intro, outro=outro)
    out = [render.render_clip(clip=c, source=src, transcript=None, project=project, brand=kit, short_side=360)[0] for c in clips]
    return project, clips, out, kit


def color_at(path: str, seconds: float) -> str:
    raw = ffmpeg.run(
        [FFMPEG, "-v", "error", "-ss", f"{seconds}", "-i", path, "-frames:v", "1", "-vf", "crop=20:20,scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
        timeout=60,
    ).stdout
    return ("red", "lime", "blue")[max(range(3), key=lambda i: raw[i])]


@needs_ffmpeg
def test_clip_is_exported_between_its_intro_and_outro(rendered):
    _, _, renders, _ = rendered
    meta = probe.probe(renders[0].path)
    assert (meta["width"], meta["height"]) == (360, 640)
    assert meta["duration_ms"] == pytest.approx(5500, abs=120)
    assert [color_at(renders[0].path, t) for t in (0.5, 0.9, 1.1, 3.9, 4.1, 5.2)] == ["red", "red", "lime", "lime", "blue", "blue"]
    assert (renders[0].intro_ms, renders[0].outro_ms) == pytest.approx((1000, 1500), abs=60)
    assert repo.list_renders(renders[0].clip_id)[0].intro_ms == renders[0].intro_ms


@needs_ffmpeg
def test_joined_video_has_one_intro_and_one_outro(rendered):
    project, _, renders, _ = rendered
    path = str(package.join_renders(project, renders))
    assert probe.probe(path)["duration_ms"] == pytest.approx(1000 + 3000 + 4000 + 1500, abs=200)
    assert [color_at(path, t) for t in (0.5, 1.2, 3.8, 4.2, 7.8, 8.3)] == ["red", "lime", "lime", "lime", "lime", "blue"]


@needs_ffmpeg
def test_subtitle_download_allows_for_the_intro(client, rendered):
    project, clips, _, kit = rendered
    from twistclip.domain.models import Segment, Transcript, Word

    word = Word(text="hello", start_ms=500, end_ms=900)
    repo.upsert_transcript(project.source_id, Transcript(language="en", provider="t", model="t", words=[word], segments=[Segment(start_ms=500, end_ms=900, text="hello")]))
    url = f"/api/v1/clips/{clips[0].id}/captions"
    assert "00:00:00,500 -->" in client.get(url, params={"fmt": "srt"}).text
    repo.upsert_brand_kit(kit)
    late = kit.extras["intro"]["duration_ms"] + 500
    assert f"00:00:01,{late - 1000:03d} -->" in client.get(url, params={"fmt": "srt"}).text
    # The editor works in clip time, where the intro does not exist.
    assert client.get(url).json()["editable_cues"][0]["start_ms"] == 500
