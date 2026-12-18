"""Regression tests for link import and failed-project retries.

Two failures motivated these checks:

* the bundled frozen yt-dlp inherited PyInstaller/Python environment variables
  from the engine and died in ``pyi_rth_multiprocessing`` with
  ``No module named '_socket'``;
* retrying a project whose import failed produced an analyse job with an empty
  payload, so it failed with ``source_missing`` even though the earlier job had
  the original link.
"""

from __future__ import annotations

import sys

import pytest
from fastapi.testclient import TestClient

from apps.api import routes
from apps.api.main import app
from twistclip.domain.errors import SourceUnavailable
from twistclip.domain.models import Job, JobStatus, Project, ProjectOptions, Source
from twistclip.pipeline import ingest
from twistclip.store import db, repo


# --------------------------------------------------------------------------- #
# child environment and yt-dlp command
# --------------------------------------------------------------------------- #


def test_child_env_strips_frozen_python_state(monkeypatch):
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "C:/engine/engine.exe")
    monkeypatch.setenv("_MEIPASS2", "C:/Temp/_MEI123")
    monkeypatch.setenv("PYTHONPATH", "C:/repo;C:/other")
    monkeypatch.setenv("PYTHONHOME", "C:/venv")
    monkeypatch.setenv("PATH", "C:/Windows/System32")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.local:8080")
    env = ingest.child_env()
    for key in ("_PYI_ARCHIVE_FILE", "_MEIPASS2", "PYTHONPATH", "PYTHONHOME"):
        assert key not in env
    assert env["PATH"] == "C:/Windows/System32"
    assert env["HTTPS_PROXY"] == "http://proxy.local:8080"
    assert ingest.child_env({"EXTRA": "1"})["EXTRA"] == "1"


def test_ytdlp_command_prefers_python_module(monkeypatch):
    monkeypatch.setattr(ingest, "_has_yt_dlp_module", lambda: True)
    assert ingest.ytdlp_command() == [sys.executable, "-m", "yt_dlp"]
    assert ingest.ytdlp_available() is True
    assert ingest.ytdlp_location() == f"{sys.executable} -m yt_dlp"

    monkeypatch.setattr(ingest, "_has_yt_dlp_module", lambda: False)
    monkeypatch.setattr(ingest, "find_ytdlp", lambda: "C:/tools/yt-dlp.exe")
    assert ingest.ytdlp_command() == ["C:/tools/yt-dlp.exe"]
    assert ingest.ytdlp_location() == "C:/tools/yt-dlp.exe"

    monkeypatch.setattr(ingest, "find_ytdlp", lambda: None)
    assert ingest.ytdlp_command() is None
    assert ingest.ytdlp_available() is False
    assert ingest.ytdlp_location() is None


def test_pyproject_ships_yt_dlp_for_fresh_installs():
    import tomllib
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    deps = tomllib.loads(text)["project"]["dependencies"]
    assert any(dep.startswith("yt-dlp") for dep in deps)


def test_diagnostics_reports_module_backed_ytdlp(monkeypatch):
    monkeypatch.setattr(ingest, "_has_yt_dlp_module", lambda: True)
    monkeypatch.setattr(ingest, "find_ytdlp", lambda: None)
    with TestClient(app) as client:
        r = client.get("/api/v1/diagnostics", headers={"x-twistclip": "1"})
    assert r.status_code == 200
    body = r.json()
    assert body["ytdlp"] == f"{sys.executable} -m yt_dlp"
    assert body["ytdlp_available"] is True


def test_download_stream_passes_scrubbed_env(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "C:/repo")
    monkeypatch.setenv("_MEIPASS2", "C:/Temp/_MEI123")
    captured: dict[str, object] = {}

    class FakeProc:
        returncode = 0

        def __init__(self, argv, **kwargs):
            captured["argv"] = argv
            captured["env"] = kwargs.get("env")
            self.stdout = iter([])

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(ingest.subprocess, "Popen", FakeProc)
    code, tail = ingest._run_download_stream(["yt-dlp", "--version"], 10)
    assert code == 0 and tail == []
    env = captured["env"]
    assert isinstance(env, dict)
    assert "PYTHONPATH" not in env and "_MEIPASS2" not in env


def test_ingest_url_reports_bootstrap_failure_clearly(monkeypatch):
    monkeypatch.setattr(ingest, "ytdlp_command", lambda: ["C:/tools/yt-dlp.exe"])
    monkeypatch.setattr(ingest, "_has_yt_dlp_module", lambda: False)
    monkeypatch.setattr(
        ingest,
        "_run_download_stream",
        lambda *args, **kwargs: (
            1,
            [
                "  File \"socket.py\", line 52, in <module>",
                "ModuleNotFoundError: No module named '_socket'",
                "[PYI-20908:ERROR] Failed to execute script 'pyi_rth_multiprocessing' due to unhandled exception!",
            ],
        ),
    )
    with pytest.raises(SourceUnavailable) as info:
        ingest.ingest_url("ws_test", "https://example.com/watch?v=1")
    assert info.value.code == "download_failed"
    assert "could not start" in info.value.message
    assert "pyi_rth_multiprocessing" in (info.value.detail or "")


def test_ingest_url_retries_bootstrap_failure_with_module(monkeypatch):
    calls: list[list[str]] = []

    def fake_stream(argv, timeout_s, on_progress, env=None):
        calls.append(list(argv))
        if argv[0] == "C:/tools/yt-dlp.exe":
            return 1, ["[PYI-1:ERROR] Failed to execute script 'pyi_rth_multiprocessing'"]
        produced = ingest.settings.get().work_dir
        # Pretend the module run succeeded without writing a real video; the
        # downstream ingest call is stubbed out.
        return 0, ["[download] 100%"]

    monkeypatch.setattr(ingest, "ytdlp_command", lambda: ["C:/tools/yt-dlp.exe"])
    monkeypatch.setattr(ingest, "_has_yt_dlp_module", lambda: True)
    monkeypatch.setattr(ingest, "_run_download_stream", fake_stream)

    def fake_ingest_local(workspace_id, path, **kwargs):
        return Source(
            workspace_id=workspace_id,
            storage_path=str(path),
            sha256="b" * 64,
            size_bytes=2048,
            duration_ms=5000,
            width=640,
            height=360,
            fps=30.0,
            has_audio=True,
            kind="url",
            origin_url=kwargs.get("origin_url"),
            created_at=db.now_ms(),
        )

    monkeypatch.setattr(ingest, "ingest_local", fake_ingest_local)
    # Make the retry produce a file in the work directory by intercepting
    # _run_download_stream's parent flow: emulate yt-dlp's output file via the
    # -o template that was passed.
    real_stream = fake_stream

    def stream_with_file(argv, timeout_s, on_progress, env=None):
        code, tail = real_stream(argv, timeout_s, on_progress, env=env)
        if code == 0:
            out_template = argv[argv.index("-o") + 1]
            from pathlib import Path

            out = Path(out_template.replace("%(title).80B", "clip").replace("%(ext)s", "mp4"))
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"0" * 4096)
        return code, tail

    monkeypatch.setattr(ingest, "_run_download_stream", stream_with_file)
    source = ingest.ingest_url("ws_test", "https://example.com/watch?v=1")
    assert source.kind == "url"
    assert calls and calls[0][0] == "C:/tools/yt-dlp.exe"
    assert calls[-1][:3] == [sys.executable, "-m", "yt_dlp"]
    assert "--ignore-config" in calls[-1]


# --------------------------------------------------------------------------- #
# reanalyse recovers the original import payload
# --------------------------------------------------------------------------- #


@pytest.fixture()
def failed_project():
    with TestClient(app) as client:
        ws = app.state.workspace_id
        project = repo.insert_project(
            Project(
                workspace_id=ws,
                title="Retry me",
                options=ProjectOptions(),
                created_at=db.now_ms(),
                updated_at=db.now_ms(),
            )
        )
        job = Job(
            workspace_id=ws,
            project_id=project.id,
            kind="analyze",
            status=JobStatus.FAILED,
            created_at=db.now_ms(),
            finished_at=db.now_ms(),
            error_code="download_failed",
        )
        repo.insert_job(job, {"url": "https://example.com/watch?v=abc"})
        yield client, project
        db.execute("DELETE FROM jobs WHERE project_id = ?", (project.id,))
        db.execute("DELETE FROM projects WHERE id = ?", (project.id,))


def test_reanalyse_retry_recovers_url_from_failed_job(failed_project, monkeypatch):
    client, project = failed_project
    captured: list[dict] = []

    def fake_enqueue(request, proj, kind, payload):
        captured.append({"project_id": proj.id, "kind": kind, "payload": payload})
        return {"id": "job_fake", "kind": kind, "status": "queued"}

    monkeypatch.setattr(routes, "_enqueue", fake_enqueue)
    r = client.post(
        f"/api/v1/projects/{project.id}/analyse",
        json={},
        headers={"x-twistclip": "1"},
    )
    assert r.status_code == 200
    assert captured[-1]["payload"] == {"url": "https://example.com/watch?v=abc"}


def test_reanalyse_accepts_a_link_in_the_request(failed_project, monkeypatch):
    client, project = failed_project
    captured: list[dict] = []
    monkeypatch.setattr(
        routes,
        "_enqueue",
        lambda request, proj, kind, payload: captured.append(payload) or {"id": "job_fake"},
    )
    r = client.post(
        f"/api/v1/projects/{project.id}/analyse",
        json={"url": "https://example.com/watch?v=new"},
        headers={"x-twistclip": "1"},
    )
    assert r.status_code == 200
    assert captured[-1] == {"url": "https://example.com/watch?v=new"}
    stored = repo.get_project(app.state.workspace_id, project.id)
    assert stored is not None and stored.status.value == "created" and stored.error_code is None


def test_reanalyse_without_media_or_payload_is_a_clear_refusal():
    with TestClient(app) as client:
        ws = app.state.workspace_id
        project = repo.insert_project(
            Project(
                workspace_id=ws,
                title="Nothing attached",
                options=ProjectOptions(),
                created_at=db.now_ms(),
                updated_at=db.now_ms(),
            )
        )
        try:
            r = client.post(
                f"/api/v1/projects/{project.id}/analyse",
                json={},
                headers={"x-twistclip": "1"},
            )
            assert r.status_code == 400
            body = r.json()
            assert body["code"] == "source_missing"
            assert "Start a new project" in body["message"]
        finally:
            db.execute("DELETE FROM projects WHERE id = ?", (project.id,))
