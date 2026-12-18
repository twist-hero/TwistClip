from twistclip.pipeline.export import to_edl, to_json, to_srt, write_exports


def _clip():
    class C:
        idx = 1
        title = "Hello"
        start_ms = 1_000
        end_ms = 4_000
        duration_ms = 3_000
        score = 80.0
        hook = 70.0
        flow = 60.0
        value = 50.0
        trend = 40.0
        rationale = "r"
    return C()


def test_to_json():
    out = to_json([_clip()], source_name="src")
    assert '"clips"' in out
    assert "Hello" in out


def test_to_srt():
    out = to_srt([_clip()])
    assert "00:00:01,000 --> 00:00:04,000" in out


def test_to_edl_timecode():
    out = to_edl([_clip()])
    assert "00:00:01:00" in out or "00:00:01:0" in out
    assert "CMX" not in out


from pathlib import Path

from fastapi.testclient import TestClient


def test_write_exports(tmp_path):
    paths = write_exports([_clip()], tmp_path / "out")
    assert set(paths) == {"json", "srt", "edl"}
    for p in paths.values():
        assert p.is_file()


def _playable_render(workspace, path: Path):
    from twistclip import settings
    from twistclip.domain.models import Clip, Project, Render
    from twistclip.store import repo

    project = repo.insert_project(Project(workspace_id=workspace, title="Exported playback"))
    repo.replace_clips(
        project.id,
        [
            Clip(
                project_id=project.id,
                idx=0,
                start_ms=0,
                end_ms=1000,
                title="Playable clip",
            )
        ],
    )
    clip = repo.list_clips(project.id)[0]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 4096)
    render = repo.insert_render(
        Render(
            clip_id=clip.id,
            plan_hash="playable-plan",
            path=str(path),
            bytes=path.stat().st_size,
            short_side=1080,
        )
    )
    return render


def test_exported_render_file_is_playable_and_listed(workspace):
    from apps.api.main import app
    from twistclip import settings

    render = _playable_render(
        workspace, settings.get().renders_dir / "prj_playback_test" / "playable.mp4"
    )
    assert Path(render.path).resolve().is_relative_to(settings.get().renders_dir.resolve())
    url = f"/api/v1/files/{render.id}"
    with TestClient(app) as client:
        listed = client.get("/api/v1/exports")
        assert listed.status_code == 200
        item = next((it for it in listed.json()["items"] if it["id"] == render.id), None)
        assert item is not None and item["url"] == url

        played = client.get(url)
        assert played.status_code == 200
        assert played.headers["content-type"].startswith("video/mp4")
        assert played.headers["content-disposition"].startswith("inline")
        assert played.content.startswith(b"\x00\x00\x00\x18ftypmp42")

        partial = client.get(url, headers={"Range": "bytes=0-9"})
        assert partial.status_code == 206
        assert len(partial.content) == 10


def test_render_file_route_rejects_file_outside_allowed_dirs(workspace, tmp_path):
    from apps.api.main import app

    outside = tmp_path / "outside.mp4"
    render = _playable_render(workspace, outside)
    with TestClient(app) as client:
        denied = client.get(f"/api/v1/files/{render.id}")
    assert denied.status_code == 404
    assert denied.json()["code"] == "file_not_found"