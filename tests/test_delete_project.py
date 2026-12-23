"""Deleting a project from My projects: everything it made goes, nothing else does."""

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings
from twistclip.domain.models import Clip, Project, ProjectOptions, Render, Source
from twistclip.pipeline import runner
from twistclip.store import repo


@pytest.fixture
def client():
    with TestClient(app, headers={"x-twistclip": "1"}) as c:
        yield c


def _project(title: str) -> tuple[Project, Path]:
    source = repo.insert_source(
        Source(workspace_id="ws_test", storage_path=f"/tmp/{title}.mp4", sha256=title.ljust(64, "0"), size_bytes=1,
               duration_ms=1000, width=10, height=10, fps=30.0, has_audio=True)
    )
    project = repo.insert_project(Project(workspace_id="ws_test", title=title, source_id=source.id, options=ProjectOptions()))
    clip = repo.replace_clips(project.id, [Clip(project_id=project.id, idx=0, start_ms=0, end_ms=1000)])[0]
    folder = settings.get().renders_dir / project.id
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / "clip.mp4"
    video.write_bytes(b"video")
    (folder / "clips.zip").write_bytes(b"zip")
    repo.insert_render(Render(clip_id=clip.id, plan_hash="h", path=str(video), bytes=5))
    return project, folder


def test_delete_takes_the_files_and_leaves_other_projects_alone(client):
    gone, gone_folder = _project("a")
    kept, kept_folder = _project("b")

    assert client.delete(f"/api/v1/projects/{gone.id}").json() == {"deleted": gone.id}

    assert client.get(f"/api/v1/projects/{gone.id}").status_code == 404
    assert repo.list_clips(gone.id) == []
    assert not gone_folder.exists()
    assert client.get(f"/api/v1/projects/{kept.id}").status_code == 200
    assert (kept_folder / "clip.mp4").is_file() and (kept_folder / "clips.zip").is_file()


def test_a_video_that_is_open_elsewhere_does_not_leave_half_a_project(client, monkeypatch):
    project, _ = _project("c")

    def refuse(self, missing_ok=False):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "unlink", refuse)
    assert client.delete(f"/api/v1/projects/{project.id}").status_code == 200
    assert client.get(f"/api/v1/projects/{project.id}").status_code == 404


def test_deleting_while_it_is_being_worked_on_stops_the_work(client, monkeypatch):
    project, folder = _project("d")
    working, deleted, ended = threading.Event(), threading.Event(), threading.Event()
    steps = []

    def slow(project, payload, *, on_stage):
        working.set()
        assert deleted.wait(20)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "half.mp4").write_bytes(b"half")
            for step in range(100):
                on_stage("render", step / 100, "")
                steps.append(step)
        finally:
            ended.set()

    monkeypatch.setattr(runner, "auto_edit_job", slow)
    job = client.post(f"/api/v1/projects/{project.id}/auto-edit", json={}).json()
    assert working.wait(20)
    assert client.delete(f"/api/v1/projects/{project.id}").status_code == 200
    deleted.set()
    assert ended.wait(20)

    until = time.monotonic() + 10
    while folder.exists() and time.monotonic() < until:
        time.sleep(0.05)
    assert steps == []
    assert not folder.exists()
    assert str(repo.get_job(job["id"]).status) == "cancelled"
