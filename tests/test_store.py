"""Store tests: round-trips, atomic claims, tenancy, durability."""

from __future__ import annotations

import os

import pytest

from twistclip.domain.models import (
    Clip,
    ClipState,
    Job,
    JobStatus,
    Project,
    ProjectOptions,
    ProjectStatus,
    Render,
    Source,
    Transcript,
    Word,
)
from twistclip.store import db, repo


def make_source(workspace: str, sha: str = "b" * 64) -> Source:
    return repo.insert_source(
        Source(
            workspace_id=workspace,
            storage_path=f"/tmp/{sha[:8]}.mp4",
            sha256=sha,
            size_bytes=1024,
            duration_ms=60_000,
            width=1920,
            height=1080,
            fps=30.0,
            has_audio=True,
        )
    )


def make_project(workspace: str, source_id: str | None = None) -> Project:
    return repo.insert_project(
        Project(workspace_id=workspace, title="T", source_id=source_id, options=ProjectOptions())
    )


def test_source_roundtrip(workspace):
    source = make_source(workspace, "c" * 64)
    loaded = repo.get_source(workspace, source.id)
    assert loaded is not None
    assert loaded.sha256 == source.sha256
    assert loaded.width == 1920


def test_source_dedupe_by_hash(workspace):
    first = make_source(workspace, "d" * 64)
    found = repo.find_source_by_sha(workspace, first.sha256)
    assert found is not None and found.id == first.id


def test_project_roundtrip(workspace):
    project = make_project(workspace)
    loaded = repo.get_project(workspace, project.id)
    assert loaded is not None
    assert loaded.status == ProjectStatus.CREATED
    assert loaded.options.clip_count == 6


def test_project_is_invisible_from_another_workspace(workspace, clean_workspace):
    project = make_project(workspace)
    assert repo.get_project(clean_workspace, project.id) is None


def test_project_status_update(workspace):
    project = make_project(workspace)
    repo.update_project(project.id, status=ProjectStatus.FAILED, error_code="x", error_message="boom")
    loaded = repo.get_project(workspace, project.id)
    assert loaded is not None
    assert loaded.status == ProjectStatus.FAILED
    assert loaded.error_code == "x"
    repo.update_project(project.id, status=ProjectStatus.READY, clear_error=True)
    loaded = repo.get_project(workspace, project.id)
    assert loaded.error_code is None


def test_clips_are_replaced_atomically(workspace):
    project = make_project(workspace)
    first = [
        Clip(project_id=project.id, idx=0, start_ms=0, end_ms=10_000, title="a"),
        Clip(project_id=project.id, idx=1, start_ms=20_000, end_ms=30_000, title="b"),
    ]
    repo.replace_clips(project.id, first)
    assert len(repo.list_clips(project.id)) == 2

    second = [Clip(project_id=project.id, idx=0, start_ms=5_000, end_ms=25_000, title="c")]
    repo.replace_clips(project.id, second)
    remaining = repo.list_clips(project.id)
    assert len(remaining) == 1
    assert remaining[0].title == "c"


def test_clip_state_roundtrip(workspace):
    project = make_project(workspace)
    clip = repo.replace_clips(
        project.id, [Clip(project_id=project.id, idx=0, start_ms=0, end_ms=10_000)]
    )[0]
    state = ClipState(ratio="1:1")
    state.captions.template = "karaoke"
    state.trim = [1_000, 9_000]
    repo.update_clip_state(clip.id, state)
    loaded = repo.get_clip(clip.id)
    assert loaded is not None
    assert loaded.state.ratio == "1:1"
    assert loaded.state.captions.template == "karaoke"
    assert tuple(loaded.state.trim or ()) == (1_000, 9_000)


def test_transcript_roundtrip(workspace):
    source = make_source(workspace, "e" * 64)
    transcript = Transcript(
        language="en",
        provider="test",
        model="m",
        words=[Word(text="hello", start_ms=0, end_ms=400)],
    )
    repo.upsert_transcript(source.id, transcript)
    loaded = repo.get_transcript(source.id)
    assert loaded is not None
    assert loaded.words[0].text == "hello"


def test_job_claim_is_exclusive(workspace):
    first = repo.insert_job(Job(workspace_id=workspace, kind="analyze"), {})
    repo.insert_job(Job(workspace_id=workspace, kind="render"), {})

    claim_a = repo.claim_next_job()
    claim_b = repo.claim_next_job()
    assert claim_a is not None and claim_b is not None
    assert claim_a[0].id != claim_b[0].id
    assert repo.claim_next_job() is None
    assert repo.get_job(first.id).status in {JobStatus.RUNNING, JobStatus.QUEUED}


def test_requeue_running_returns_interrupted_work(workspace):
    job = repo.insert_job(Job(workspace_id=workspace, kind="analyze"), {})
    repo.claim_next_job()
    assert repo.get_job(job.id).status == JobStatus.RUNNING
    repo.requeue_running()
    assert repo.get_job(job.id).status == JobStatus.QUEUED


@pytest.fixture()
def empty_jobs():
    db.execute("DELETE FROM jobs")
    yield
    db.execute("DELETE FROM jobs")


def test_a_live_owner_job_is_not_requeued_by_another_runner(workspace, empty_jobs):
    job = repo.insert_job(Job(workspace_id=workspace, kind="analyze"), {})
    claimed = repo.claim_next_job("runner-a", os.getpid())
    assert claimed is not None and claimed[0].id == job.id

    assert repo.requeue_running(owner_alive=lambda pid: True) == 0
    assert repo.get_job(job.id).status == JobStatus.RUNNING
    assert repo.heartbeat_job(job.id, "runner-b") is False
    assert repo.heartbeat_job(job.id, "runner-a") is True


def test_requeue_running_recovers_dead_owner_and_stale_heartbeat(workspace, empty_jobs):
    dead = repo.insert_job(Job(workspace_id=workspace, kind="analyze"), {})
    repo.claim_next_job("runner-dead", 999_999)
    assert repo.requeue_running(owner_alive=lambda pid: pid == 12345) == 1
    assert repo.get_job(dead.id).status == JobStatus.QUEUED

    stale = repo.insert_job(Job(workspace_id=workspace, kind="analyze"), {})
    now = db.now_ms()
    db.execute(
        "UPDATE jobs SET status='running', owner_id='runner-stale', owner_pid=?, "
        "started_at=?, heartbeat_at=? WHERE id=?",
        (12345, now - 10_000, now - 50_000, stale.id),
    )
    assert repo.requeue_running(now=now, stale_after_ms=45_000, owner_alive=lambda pid: True) == 1
    assert repo.get_job(stale.id).status == JobStatus.QUEUED


def test_progress_and_finish_are_fenced_on_job_ownership(workspace, empty_jobs):
    job = repo.insert_job(Job(workspace_id=workspace, kind="analyze"), {})
    repo.claim_next_job("runner-a", os.getpid())

    assert repo.update_job_progress(
        job.id, "runner-b", stage="transcribe", progress=0.5, message="stale"
    ) is False
    assert repo.finish_job(job.id, "runner-b", status=JobStatus.FAILED, message="stale") is False

    assert repo.update_job_progress(
        job.id, "runner-a", stage="transcribe", progress=0.5, message="mine"
    ) is True
    assert repo.finish_job(
        job.id, "runner-a", status=JobStatus.DONE, message="Done", progress=1.0, result={"ok": True}
    ) is True
    assert repo.get_job(job.id).status == JobStatus.DONE
    assert repo.job_payload(job.id)["result"] == {"ok": True}
    assert repo.finish_job(job.id, "runner-a", status=JobStatus.FAILED, message="late") is False


def test_pid_alive_knows_this_process(empty_jobs):
    assert repo.pid_alive(os.getpid()) is True
    assert repo.pid_alive(0) is False
    assert repo.pid_alive(None) is False


def test_job_payload_roundtrip(workspace):
    job = repo.insert_job(Job(workspace_id=workspace, kind="render"), {"clip_ids": ["a", "b"]})
    assert repo.job_payload(job.id)["clip_ids"] == ["a", "b"]
    stored = repo.job_payload(job.id)
    stored["result"] = {"renders": ["x.mp4"]}
    repo.set_payload(job.id, stored)
    assert repo.job_payload(job.id)["result"]["renders"] == ["x.mp4"]


def test_events_are_ordered_and_replayable(workspace):
    job = repo.insert_job(Job(workspace_id=workspace, kind="analyze"), {})
    first = repo.append_event(job.id, "import", 0.1, "a")
    second = repo.append_event(job.id, "score", 0.6, "b")
    events = repo.events_since(job.id, 0)
    assert [e["stage"] for e in events] == ["import", "score"]
    assert repo.events_since(job.id, first) == [e for e in events if e["seq"] == second]


def test_active_job_count(workspace):
    before = repo.active_jobs(workspace)
    repo.insert_job(Job(workspace_id=workspace, kind="analyze"), {})
    assert repo.active_jobs(workspace) == before + 1


def test_render_cache_lookup(workspace):
    project = make_project(workspace)
    clip = repo.replace_clips(
        project.id, [Clip(project_id=project.id, idx=0, start_ms=0, end_ms=5_000)]
    )[0]
    assert repo.find_render(clip.id, "deadbeef") is None
    repo.insert_render(Render(clip_id=clip.id, plan_hash="deadbeef", path="/tmp/x.mp4", bytes=10))
    found = repo.find_render(clip.id, "deadbeef")
    assert found is not None and found.bytes == 10


def test_render_insert_is_idempotent_on_plan(workspace):
    project = make_project(workspace)
    clip = repo.replace_clips(
        project.id, [Clip(project_id=project.id, idx=0, start_ms=0, end_ms=5_000)]
    )[0]
    repo.insert_render(Render(clip_id=clip.id, plan_hash="abc", path="/tmp/1.mp4", bytes=1))
    repo.insert_render(Render(clip_id=clip.id, plan_hash="abc", path="/tmp/2.mp4", bytes=2))
    renders = repo.list_renders(clip.id)
    assert len(renders) == 1
    assert renders[0].path.endswith("2.mp4")


def test_llm_cache_roundtrip():
    repo.cache_put("k1", "model", "response")
    assert repo.cache_get("k1") == "response"
    repo.cache_put("k1", "model", "updated")
    assert repo.cache_get("k1") == "updated"
    assert repo.cache_get("missing") is None


def test_decode_survives_a_corrupt_json_column(workspace):
    project = make_project(workspace)
    db.execute("UPDATE projects SET options_json = ? WHERE id = ?", ("{not json", project.id))
    loaded = repo.get_project(workspace, project.id)
    assert loaded is not None
    assert loaded.options.clip_count == 6  # fell back to defaults rather than raising
