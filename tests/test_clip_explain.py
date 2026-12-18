"""Focused tests for GET /clips/{clip_id}/explain."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip.domain.models import Clip, Project, ProjectOptions, Source, Transcript, Word
from twistclip.store import db, repo


def _source(workspace: str, sha: str) -> Source:
    return Source(
        workspace_id=workspace,
        storage_path="C:/media/in.mp4",
        sha256=sha,
        size_bytes=10_000_000,
        duration_ms=120_000,
        width=1920,
        height=1080,
        fps=30.0,
        has_audio=True,
        created_at=db.now_ms(),
    )


def _clip(rationale: str = "because hook") -> Clip:
    return Clip(
        project_id="prj_explain",
        idx=0,
        start_ms=10_000,
        end_ms=40_000,
        title="Explain me",
        score=80.0,
        hook=70.0,
        flow=60.0,
        value=50.0,
        trend=40.0,
        rationale=rationale,
    )


def _transcript() -> Transcript:
    seeds = [("What", 10_400, 10_700), ("if", 10_700, 10_900), ("everything?", 10_900, 11_100)]
    return Transcript(
        language="en",
        provider="test",
        model="t",
        words=[Word(text=t, start_ms=s, end_ms=e) for t, s, e in seeds],
    )


@pytest.fixture()
def explain_clip():
    with TestClient(app) as client:
        ws = app.state.workspace_id
        source = repo.insert_source(_source(ws, "e" * 64))
        project = repo.insert_project(
            Project(
                workspace_id=ws,
                title="Explain API",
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


@pytest.fixture()
def explain_clip_no_transcript():
    with TestClient(app) as client:
        ws = app.state.workspace_id
        source = repo.insert_source(_source(ws, "f" * 64))
        project = repo.insert_project(
            Project(
                workspace_id=ws,
                title="Explain no transcript",
                options=ProjectOptions(),
                source_id=source.id,
                created_at=db.now_ms(),
                updated_at=db.now_ms(),
            )
        )
        clip = _clip(rationale="no transcript here")
        clip.project_id = project.id
        repo.replace_clips(project.id, [clip])
        stored = repo.list_clips(project.id)[0]
        yield client, stored, project
        db.execute("DELETE FROM projects WHERE id = ?", (project.id,))
        db.execute("DELETE FROM sources WHERE id = ?", (source.id,))


def test_explain_success_payload_shape(explain_clip):
    client, clip, project = explain_clip
    r = client.get(f"/api/v1/clips/{clip.id}/explain")
    assert r.status_code == 200
    data = r.json()

    assert data["clip_id"] == clip.id
    assert data["score"] == 80.0
    assert data["rationale"] == "because hook"
    assert data["scorer"] == "auto"
    assert data["rank"] == 1
    assert data["total_clips"] == 1

    assert set(data["weights"]) == {"hook", "flow", "value", "trend"}
    assert data["weights"]["hook"] == 0.34
    assert data["weights"]["flow"] == 0.20
    assert data["weights"]["value"] == 0.30
    assert data["weights"]["trend"] == 0.16

    assert len(data["axes"]) == 4
    for axis in data["axes"]:
        assert set(axis) == {"key", "label", "value", "weight", "contribution"}
        assert axis["key"] in {"hook", "flow", "value", "trend"}
        assert isinstance(axis["contribution"], (int, float))

    assert data["transcript"] != ""
    assert data["word_count"] == 3

    # contribution = value * weight, rounded
    by_key = {a["key"]: a for a in data["axes"]}
    assert by_key["hook"]["value"] == 70.0
    assert by_key["hook"]["contribution"] == round(70.0 * 0.34, 2)


def test_explain_missing_clip_returns_404():
    with TestClient(app) as client:
        r = client.get("/api/v1/clips/clp_does_not_exist/explain")
        assert r.status_code == 404


def test_explain_no_transcript(explain_clip_no_transcript):
    client, clip, project = explain_clip_no_transcript
    r = client.get(f"/api/v1/clips/{clip.id}/explain")
    assert r.status_code == 200
    data = r.json()
    assert data["transcript"] == ""
    assert data["word_count"] == 0
    # score/axes still present
    assert "score" in data
    assert "axes" in data
    assert "weights" in data
    assert "rank" in data
    assert "rationale" in data
    assert "scorer" in data
