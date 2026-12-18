"""Durability tests: stored intermediates and resumed analysis.

These tests exist because the claim "a killed job resumes" is only true if the
expensive stages leave their output behind and a second run reads it. Each test
here fails if that reuse is removed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from twistclip.domain.models import Project, ProjectOptions, Source
from twistclip.media.audio import Envelope
from twistclip.media.tracking import FaceSample, FaceTrack
from twistclip.pipeline import artifacts, runner
from twistclip.store import db, repo
from tests.conftest import needs_ffmpeg


def _source(workspace: str, tmp_path: Path, name: str = "clip.mp4") -> Source:
    """A source row with real bytes on disk, but no ffmpeg work behind it."""
    media = tmp_path / name
    media.write_bytes(b"\x00" * 4096)
    return repo.insert_source(
        Source(
            workspace_id=workspace,
            kind="upload",
            storage_path=str(media),
            sha256=(name.encode().hex() * 4)[:64],
            size_bytes=4096,
            duration_ms=12_000,
            width=1280,
            height=720,
            fps=30.0,
            has_audio=True,
            created_at=db.now_ms(),
        )
    )


def _project(workspace: str, **options) -> Project:
    opts = ProjectOptions(
        clip_count=3,
        min_duration_ms=5_000,
        max_duration_ms=12_000,
        **options,
    )
    return repo.insert_project(
        Project(
            workspace_id=workspace,
            title="Resume",
            options=opts,
            created_at=db.now_ms(),
            updated_at=db.now_ms(),
        )
    )


def test_envelope_round_trips(clean_workspace: str, tmp_path: Path):
    source = _source(clean_workspace, tmp_path)
    env = Envelope(values=[-24.123, -18.5, -9.04], hop_ms=250, start_ms=0)
    artifacts.save_envelope(source, env)
    loaded = artifacts.load_envelope(source)
    assert loaded is not None
    assert loaded.hop_ms == env.hop_ms
    assert loaded.start_ms == env.start_ms
    assert loaded.values == pytest.approx(env.values, abs=0.01)


def test_empty_envelope_is_not_stored(clean_workspace: str, tmp_path: Path):
    source = _source(clean_workspace, tmp_path)
    artifacts.save_envelope(source, Envelope(values=[], hop_ms=250, start_ms=0))
    assert artifacts.load_envelope(source) is None


def test_face_track_round_trips(clean_workspace: str, tmp_path: Path):
    source = _source(clean_workspace, tmp_path)
    track = FaceTrack(
        samples=[FaceSample(t_ms=0, cx=0.5, cy=0.42, w=0.18, h=0.24, score=0.97)],
        fps=10.0,
    )
    artifacts.save_face_track(source, track)
    loaded = artifacts.load_face_track(source)
    assert loaded is not None
    assert loaded.fps == 10.0
    assert len(loaded.samples) == 1
    assert loaded.samples[0].cx == pytest.approx(0.5)
    assert loaded.samples[0].score == pytest.approx(0.97)


def test_missing_face_model_is_not_cached(clean_workspace: str, tmp_path: Path):
    """An empty track means "no model", not "no faces" — it must stay a miss."""
    source = _source(clean_workspace, tmp_path)
    artifacts.save_face_track(source, FaceTrack(samples=[], fps=10.0))
    assert artifacts.load_face_track(source) is None


def test_a_stored_artifact_of_another_version_is_ignored(clean_workspace: str, tmp_path: Path):
    source = _source(clean_workspace, tmp_path)
    repo.put_artifact(source.id, artifacts.ENVELOPE, {"values": [1.0], "hop_ms": 250, "start_ms": 0}, version="0")
    assert artifacts.load_envelope(source) is None


def test_a_corrupt_payload_reads_as_absent(clean_workspace: str, tmp_path: Path):
    source = _source(clean_workspace, tmp_path)
    repo.put_artifact(source.id, artifacts.ENVELOPE, {"values": "not a list", "hop_ms": 0}, version=artifacts.VERSION)
    assert artifacts.load_envelope(source) is None


@needs_ffmpeg
def test_reanalysis_reuses_the_envelope_and_the_face_track(
    clean_workspace: str, spoken_video: Path, monkeypatch
):
    project = _project(clean_workspace, crop_mode="subject")
    runner.analyse(project, {"path": str(spoken_video)}, on_stage=lambda *_: None)

    stored = repo.get_project_any(project.id)
    source = repo.get_source(clean_workspace, stored.source_id)
    assert artifacts.load_envelope(source) is not None

    # No face model is installed here, so the first run stored no track. Store
    # one to prove the reuse path, then make both producers explode.
    artifacts.save_face_track(
        source,
        FaceTrack(samples=[FaceSample(t_ms=0, cx=0.5, cy=0.45, w=0.2, h=0.25)], fps=10.0),
    )

    calls = {"faces": 0}

    def envelope_boom(*_args, **_kwargs):
        raise AssertionError("the stored envelope should have been reused")

    def faces_spy(*_args, **_kwargs):
        calls["faces"] += 1
        return FaceTrack(samples=[], fps=10.0)

    monkeypatch.setattr("twistclip.media.audio.envelope", envelope_boom)
    monkeypatch.setattr(runner, "detect_faces", faces_spy)

    stages: list[tuple[str, float, str]] = []
    # A resumed job starts from the row, not from the caller's stale object.
    runner.analyse(stored, {}, on_stage=lambda stage, pct, msg: stages.append((stage, pct, msg)))

    messages = [message for _, _, message in stages]
    assert any("Reusing the stored loudness envelope" in m for m in messages)
    assert any("Reusing the stored face track" in m for m in messages)
    assert calls["faces"] == 0  # the detector was never started


@needs_ffmpeg
def test_forgetting_an_artifact_forces_a_recompute(clean_workspace: str, spoken_video: Path, monkeypatch):
    project = _project(clean_workspace)
    runner.analyse(project, {"path": str(spoken_video)}, on_stage=lambda *_: None)
    source = repo.get_source(clean_workspace, repo.get_project_any(project.id).source_id)

    assert artifacts.forget(source, artifacts.ENVELOPE) == 1
    assert artifacts.load_envelope(source) is None
    resumed = repo.get_project_any(project.id)

    calls = {"n": 0}
    real = runner.audio_mod.envelope

    def counting(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr("twistclip.media.audio.envelope", counting)
    runner.analyse(resumed, {}, on_stage=lambda *_: None)
    assert calls["n"] == 1
    assert artifacts.load_envelope(source) is not None


@needs_ffmpeg
def test_a_second_project_on_one_file_shares_the_stored_work(clean_workspace: str, spoken_video: Path, monkeypatch):
    first = _project(clean_workspace)
    runner.analyse(first, {"path": str(spoken_video)}, on_stage=lambda *_: None)

    def envelope_boom(*_args, **_kwargs):
        raise AssertionError("the second project should share the stored envelope")

    monkeypatch.setattr("twistclip.media.audio.envelope", envelope_boom)
    second = _project(clean_workspace)
    result = runner.analyse(second, {"path": str(spoken_video)}, on_stage=lambda *_: None)
    assert result["clips"] >= 1
