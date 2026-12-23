"""Focused tests for single-scene faceless image/voiceover regeneration.

Regeneration runs as a background job, so tests poll the returned job until it
finishes. Covers the happy path plus missing-work-file and invalid-index cases.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings
from twistclip.pipeline import faceless as F
from twistclip.store import db, repo


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def no_filming(monkeypatch):
    """The default look is filmed by the comic engine. Here only the steps around it matter."""
    monkeypatch.setattr(F.comic, "render_scene", lambda image, out, **kw: Path(out).write_bytes(b"x"))
    monkeypatch.setattr(F.comic, "still", lambda video, out, at_s=0.9: Path(out).write_bytes(b"x"))


def _poll_job(client, job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}", headers={"x-twistclip": "1"})
        assert r.status_code == 200, r.text
        body = r.json()
        if body["status"] in ("done", "failed", "cancelled"):
            return body
        time.sleep(0.5)
    raise TimeoutError(f"job {job_id} did not finish")


def _setup_video(monkeypatch, tmp_path, scene_count=3):
    cfg = settings.get()
    cfg.ensure_dirs()
    video_id = f"fv_{uuid.uuid4().hex[:10]}"
    workdir = cfg.renders_dir / "faceless" / video_id / "work"
    workdir.mkdir(parents=True, exist_ok=True)

    ws = "ws_test"
    repo.ensure_workspace(ws, "Test", "studio")
    now = db.now_ms()
    from twistclip.domain.models import FacelessVideo

    spec = F.normalize_spec({"topic": "t", "scenes": scene_count})
    video = FacelessVideo(
        id=video_id,
        workspace_id=ws,
        title="t",
        topic="t",
        status="queued",
        spec=spec,
        schedule_mode="draft",
        created_at=now,
        updated_at=now,
    )
    repo.insert_faceless_video(video)

    monkeypatch.setattr(
        F, "generate_script", lambda spec, cfg: {"title": "t", "scenes": [{"narration": "narration words here", "image_prompt": "p"} for _ in range(scene_count)], "source": "test"}
    )

    def fake_img(prompt, *, width, height, cfg):
        images = cfg.data_dir / "images"
        images.mkdir(parents=True, exist_ok=True)
        p = images / f"img-{uuid.uuid4().hex[:6]}.png"
        p.write_bytes(b"x")
        return {"filename": p.name, "path": str(p), "url": f"/x/{p.name}", "bytes": 1, "mime": "image/png"}

    monkeypatch.setattr(F, "generate_scene_image", fake_img)
    monkeypatch.setattr(F, "generate_voiceover", lambda text, *, voice, workdir, index, cfg: (workdir / f"voice-{index}.wav", "fake"))
    monkeypatch.setattr(F, "audio_duration_ms", lambda p: 1000)

    def fake_render(image_path, out_path, *, width, height, duration_ms, extras, index, fps=30):
        Path(out_path).write_bytes(b"x")

    monkeypatch.setattr(F, "render_scene_video", fake_render)

    class _Cue:
        text = "hello"

    class CP:
        template = "t"
        cues = [_Cue(), _Cue()]

    monkeypatch.setattr(F, "build_caption_file", lambda words, **kw: (workdir / "captions.ass", CP()))
    monkeypatch.setattr(F, "make_soundtrack", lambda *a, **k: None)

    _captured = {"total_ms": 0}

    def fake_assemble(*, workdir, scene_files, voice_files, ass_file, music_file, total_ms, out_path, fps=30, on_progress=None):
        _captured["total_ms"] = total_ms
        Path(out_path).write_bytes(b"x")

    monkeypatch.setattr(F, "assemble_video", fake_assemble)

    def fake_probe(path):
        return {"duration_ms": _captured["total_ms"] or 3000, "width": 100, "height": 100, "fps": 30}

    monkeypatch.setattr(F.probe, "probe", fake_probe)
    monkeypatch.setattr(F, "schedule_video", lambda spec, out_path, cfg: {})

    result = F._produce(video_id, spec, cfg, workdir, lambda *a: None)
    repo.update_faceless_video(
        video_id,
        status="done",
        title=result["title"],
        video_path=result["video_path"],
        result=result,
        updated_at=db.now_ms(),
    )
    return video_id, workdir


def test_regen_image_ok(client, monkeypatch, tmp_path):
    video_id, workdir = _setup_video(monkeypatch, tmp_path)

    def fake_img(prompt, *, width, height, cfg):
        p = workdir / "regen.png"
        p.write_bytes(b"x")
        return {"filename": p.name, "path": str(p), "url": f"/x/{p.name}", "bytes": 1, "mime": "image/png"}

    monkeypatch.setattr(F, "generate_scene_image", fake_img)

    def fake_render(image_path, out_path, *, width, height, duration_ms, extras, index, fps=30):
        Path(out_path).write_bytes(b"x")

    monkeypatch.setattr(F, "render_scene_video", fake_render)

    def fake_assemble(*, workdir, scene_files, voice_files, ass_file, music_file, total_ms, out_path, fps=30, on_progress=None):
        Path(out_path).write_bytes(b"x")

    monkeypatch.setattr(F, "assemble_video", fake_assemble)

    def fake_probe(path):
        return {"duration_ms": 3000, "width": 100, "height": 100, "fps": 30}

    monkeypatch.setattr(F.probe, "probe", fake_probe)

    r = client.post(
        f"/api/v1/faceless/videos/{video_id}/scenes/0/image",
        headers={"x-twistclip": "1"},
        json={"prompt": "a robot"},
    )
    assert r.status_code == 202, r.text
    job_id = r.json()["job"]["id"]
    job = _poll_job(client, job_id)
    assert job["status"] == "done", job
    # The cover and the scene list show the finished scene, not the empty place behind him.
    result = client.get(f"/api/v1/faceless/videos/{video_id}").json()["result"]
    assert result["scenes"][0]["act"] in F.comic.ACTS
    assert "comic-still-" in result["scenes"][0]["image_url"] and result["poster_url"] == result["scenes"][0]["image_url"]
    assert client.get(result["poster_url"]).status_code == 200
    assert result["scenes"][0]["image_filename"] == "regen.png"


def test_regen_voice_ok(client, monkeypatch, tmp_path):
    video_id, workdir = _setup_video(monkeypatch, tmp_path)

    for i in range(3):
        (workdir / f"voice-{i}.wav").write_bytes(b"x")
    monkeypatch.setattr(F, "generate_voiceover", lambda text, *, voice, workdir, index, cfg: (workdir / f"voice-{index}.wav", "fake"))
    monkeypatch.setattr(F, "audio_duration_ms", lambda p: 1000)

    def fake_render(image_path, out_path, *, width, height, duration_ms, extras, index, fps=30):
        Path(out_path).write_bytes(b"x")

    monkeypatch.setattr(F, "render_scene_video", fake_render)

    def fake_assemble(*, workdir, scene_files, voice_files, ass_file, music_file, total_ms, out_path, fps=30, on_progress=None):
        Path(out_path).write_bytes(b"x")

    monkeypatch.setattr(F, "assemble_video", fake_assemble)

    def fake_probe(path):
        return {"duration_ms": 3000, "width": 100, "height": 100, "fps": 30}

    monkeypatch.setattr(F.probe, "probe", fake_probe)

    r = client.post(
        f"/api/v1/faceless/videos/{video_id}/scenes/1/voice",
        headers={"x-twistclip": "1"},
    )
    assert r.status_code == 202, r.text
    job_id = r.json()["job"]["id"]
    job = _poll_job(client, job_id)
    assert job["status"] == "done", job


def test_regen_invalid_index(client, monkeypatch, tmp_path):
    video_id, workdir = _setup_video(monkeypatch, tmp_path)
    r = client.post(
        f"/api/v1/faceless/videos/{video_id}/scenes/99/image",
        headers={"x-twistclip": "1"},
        json={},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "bad_scene_index"

    r2 = client.post(
        f"/api/v1/faceless/videos/{video_id}/scenes/99/voice",
        headers={"x-twistclip": "1"},
    )
    assert r2.status_code == 400
    assert r2.json()["code"] == "bad_scene_index"


def test_regen_voice_missing_image(client, monkeypatch, tmp_path):
    video_id, workdir = _setup_video(monkeypatch, tmp_path)
    v = repo.get_faceless_video(video_id)
    img_name = v.result["scenes"][0]["image_filename"]
    img_path = settings.get().data_dir / "images" / img_name
    if img_path.is_file():
        img_path.unlink()

    for i in range(3):
        (workdir / f"voice-{i}.wav").write_bytes(b"x")
    monkeypatch.setattr(F, "generate_voiceover", lambda text, *, voice, workdir, index, cfg: (workdir / f"voice-{index}.wav", "fake"))
    monkeypatch.setattr(F, "audio_duration_ms", lambda p: 1000)

    r = client.post(
        f"/api/v1/faceless/videos/{video_id}/scenes/0/voice",
        headers={"x-twistclip": "1"},
    )
    assert r.status_code == 202, r.text
    job_id = r.json()["job"]["id"]
    job = _poll_job(client, job_id)
    assert job["status"] == "failed", job
