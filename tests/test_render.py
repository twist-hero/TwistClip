"""End-to-end pipeline tests.

This is the file that decides whether the product is real. It ingests a real
file, runs the real analysis, compiles the real plan and asks ffmpeg for pixels,
then probes what came out. No mocks of the render path anywhere.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from twistclip.domain.errors import MediaError
from twistclip.domain.models import BrandKit, ClipState, Project, ProjectOptions, ProjectStatus
from twistclip.media import ffmpeg, probe
from twistclip.pipeline import package, render, runner
from twistclip.publish import direct
from twistclip.store import db, repo
from tests.conftest import needs_ffmpeg


def _project(workspace: str, title: str, options: ProjectOptions | None = None) -> Project:
    return repo.insert_project(
        Project(
            workspace_id=workspace,
            title=title,
            options=options or ProjectOptions(clip_count=3, min_duration_ms=5_000, max_duration_ms=12_000),
            created_at=db.now_ms(),
            updated_at=db.now_ms(),
        )
    )


@pytest.fixture()
def analysed(clean_workspace: str, spoken_video: Path):
    stages: list[tuple[str, float, str]] = []
    project = _project(clean_workspace, "Pipeline")
    result = runner.analyse(
        project,
        {"path": str(spoken_video)},
        on_stage=lambda stage, value, message: stages.append((stage, value, message)),
    )
    fresh = repo.get_project_any(project.id)
    assert fresh is not None
    return fresh, repo.list_clips(project.id), stages, result


@needs_ffmpeg
def test_analysis_reaches_ready_and_makes_clips(analysed):
    project, clips, stages, result = analysed
    assert project.status == ProjectStatus.READY
    assert project.source_id
    assert clips
    assert result["transcript_provider"].startswith("sidecar")
    names = [stage for stage, _, _ in stages]
    assert names[0] == "import"
    assert "score" in names
    assert names[-1] == "done"
    assert all(0.0 <= value <= 1.0 for _, value, _ in stages)
    # progress must be non-decreasing; compare with a float tolerance because the
    # stage weights are summed in Python and 0.1+0.2 != 0.3 exactly.
    values = [value for _, value, _ in stages]
    assert all(later >= earlier - 1e-9 for earlier, later in zip(values, values[1:]))


@needs_ffmpeg
def test_clips_are_inside_the_source_and_ordered(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    assert source is not None
    assert [c.idx for c in clips] == list(range(len(clips)))
    for clip in clips:
        assert 0 <= clip.start_ms < clip.end_ms <= source.duration_ms
        assert clip.duration_ms >= 5_000
        assert 0 <= clip.score <= 99
        assert clip.title


@needs_ffmpeg
def test_captions_reach_the_transcript_words(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    assert transcript is not None and transcript.words
    clip = clips[0]
    inside = [w for w in transcript.words if w.start_ms < clip.end_ms and w.end_ms > clip.start_ms]
    assert inside


@needs_ffmpeg
def test_render_writes_a_vertical_file(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    clip = clips[0]

    result, plan = render.render_clip(
        clip=clip,
        source=source,
        transcript=transcript,
        project=project,
        short_side=480,
        preview=True,
    )
    out = Path(result.path)
    assert out.is_file()
    meta = probe.probe(out)
    assert meta["width"] == 480
    assert meta["height"] == 854
    assert meta["video_codec"] == "h264"
    assert meta["has_audio"] is True
    assert meta["duration_ms"] == pytest.approx(plan.span_ms, abs=350)
    assert result.plan_hash == plan.plan_hash()


@needs_ffmpeg
def test_render_is_cached_by_plan_hash(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    clip = clips[0]

    first, plan = render.render_clip(
        clip=clip, source=source, transcript=transcript, project=project, short_side=480, preview=True
    )
    stamp = Path(first.path).stat().st_mtime_ns
    time.sleep(0.01)
    second, plan_again = render.render_clip(
        clip=clip, source=source, transcript=transcript, project=project, short_side=480, preview=True
    )
    assert second.plan_hash == plan.plan_hash() == plan_again.plan_hash()
    assert second.path == first.path
    assert Path(second.path).stat().st_mtime_ns == stamp  # not re-encoded


@needs_ffmpeg
def test_editing_state_produces_a_new_plan_and_a_new_file(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    clip = clips[0]

    base, base_plan = render.render_clip(
        clip=clip, source=source, transcript=transcript, project=project, short_side=480, preview=True
    )
    state = ClipState(trim=[0, min(6_000, clip.duration_ms)], ratio="1:1")
    edited, edited_plan = render.render_clip(
        clip=clip,
        source=source,
        transcript=transcript,
        project=project,
        state=state,
        short_side=480,
        preview=True,
    )
    assert edited_plan.plan_hash() != base_plan.plan_hash()
    assert edited.path != base.path
    meta = probe.probe(edited.path)
    assert meta["width"] == meta["height"]
    assert meta["duration_ms"] == pytest.approx(edited_plan.span_ms, abs=350)
    # Both files survive: the cache is additive, not destructive.
    assert Path(base.path).is_file() and Path(edited.path).is_file()


@needs_ffmpeg
def test_render_declares_its_plan_in_the_container_comment(analysed):
    from twistclip.media import ffmpeg

    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    result, plan = render.render_clip(
        clip=clips[0],
        source=source,
        transcript=transcript,
        project=project,
        short_side=480,
        preview=True,
    )
    probe_out = ffmpeg.run(
        [
            ffmpeg.MediaBinaries().require_ffprobe(),
            "-v",
            "error",
            "-show_entries",
            "format_tags=comment",
            "-of",
            "default=nw=1:nk=1",
            str(result.path),
        ],
        timeout=60,
    ).stdout.decode("utf-8", "replace")
    assert plan.plan_hash()[:12] in probe_out


@needs_ffmpeg
def test_zip_export_contains_every_render(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    renders = [
        render.render_clip(
            clip=clip,
            source=source,
            transcript=transcript,
            project=project,
            short_side=480,
            preview=True,
        )[0]
        for clip in clips[:2]
    ]
    archive = package.zip_renders(project, renders, name="pipeline test")
    assert archive.is_file()
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        assert len(names) == len(renders)
        assert names == sorted(names)
        assert all(name.lower().endswith(".mp4") for name in names)
        assert all(info.file_size > 10_000 for info in bundle.infolist())


@needs_ffmpeg
def test_join_produces_one_continuous_file(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    renders = [
        render.render_clip(
            clip=clip,
            source=source,
            transcript=transcript,
            project=project,
            short_side=480,
            preview=True,
        )[0]
        for clip in clips[:2]
    ]
    joined = package.join_renders(project, renders, name="joined")
    meta = probe.probe(joined)
    expected = sum(probe.probe(r.path)["duration_ms"] for r in renders)
    assert meta["duration_ms"] == pytest.approx(expected, abs=800)
    assert meta["width"] == 480


@needs_ffmpeg
def test_cache_stats_report_hits(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    render.render_clip(
        clip=clips[0], source=source, transcript=transcript, project=project, short_side=480, preview=True
    )
    stats = render.cache_stats([c.id for c in clips])
    assert stats["renders"] >= 1
    assert stats["present"] >= 1
    assert stats["present"] <= stats["renders"]


@needs_ffmpeg
def test_reanalysis_preserves_clip_ids_when_spans_match(analysed):
    project, clips, _, _ = analysed
    before = [(c.id, c.start_ms, c.end_ms) for c in clips]
    runner.analyse(project, {}, on_stage=lambda *_: None)
    after = [(c.id, c.start_ms, c.end_ms) for c in repo.list_clips(project.id)]
    assert after == before


@needs_ffmpeg
def test_reanalysis_creates_a_project_without_a_source_error(clean_workspace: str):
    from twistclip.domain.errors import NotFound

    project = _project(clean_workspace, "Empty")
    with pytest.raises(NotFound):
        runner.analyse(project, {}, on_stage=lambda *_: None)


@needs_ffmpeg
def test_a_source_longer_than_the_plan_is_refused(clean_workspace: str, spoken_video: Path, monkeypatch):
    from dataclasses import replace

    from twistclip.domain.entitlements import ENTITLEMENTS
    from twistclip.domain.errors import EntitlementError

    project = _project(clean_workspace, "Free plan")
    repo.set_workspace_plan(clean_workspace, "free")
    monkeypatch.setitem(ENTITLEMENTS, "free", replace(ENTITLEMENTS["free"], max_input_seconds=1))
    with pytest.raises(EntitlementError):
        runner.analyse(project, {"path": str(spoken_video)}, on_stage=lambda *_: None)


@needs_ffmpeg
def test_render_of_a_deleted_source_fails_cleanly(analysed, tmp_path: Path):
    from twistclip.domain.errors import MediaError

    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    ghost = source.model_copy(update={"storage_path": str(tmp_path / "gone.mp4")})
    transcript = repo.get_transcript(source.id)
    with pytest.raises(MediaError):
        render.render_clip(
            clip=clips[0], source=ghost, transcript=transcript, project=project, short_side=480
        )


@needs_ffmpeg
def test_export_filename_is_sanitised(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    result, _ = render.render_clip(
        clip=clips[0], source=source, transcript=transcript, project=project, short_side=480, preview=True
    )
    archive = package.zip_renders(project, [result], name="../../evil/../name")
    assert archive.parent == package.exports_dir(project)
    assert ".." not in archive.name
    assert "/" not in archive.name and "\\" not in archive.name


@needs_ffmpeg
def test_zip_bytes_are_the_bytes_on_disk(analysed):
    project, clips, _, _ = analysed
    source = repo.get_source(project.workspace_id, project.source_id)
    transcript = repo.get_transcript(source.id)
    result, _ = render.render_clip(
        clip=clips[0], source=source, transcript=transcript, project=project, short_side=480, preview=True
    )
    archive = package.zip_renders(project, [result])
    with zipfile.ZipFile(archive) as bundle:
        name = bundle.namelist()[0]
        inside = bundle.read(name)
    on_disk = Path(result.path).read_bytes()
    assert hashlib.sha256(inside).hexdigest() == hashlib.sha256(on_disk).hexdigest()


@needs_ffmpeg
def test_a_good_export_clears_an_earlier_error(analysed):
    project, clips, _, _ = analysed
    quiet = lambda stage, value, message: None  # noqa: E731

    def break_it():
        repo.update_project(project.id, status=ProjectStatus.FAILED, error_code="internal", error_message="It broke.")

    break_it()
    runner.render_job(project, {"clip_ids": [clips[0].id], "short_side": 360}, on_stage=quiet)
    after = repo.get_project_any(project.id)
    assert (after.status, after.error_code, after.error_message) == (ProjectStatus.EXPORTED, None, None)

    break_it()
    runner.package_job(project, {"mode": "zip"}, on_stage=quiet)
    after = repo.get_project_any(project.id)
    assert (after.status, after.error_code) == (ProjectStatus.EXPORTED, None)


def _frame(path: str | Path) -> bytes:
    """One small grey picture from the middle of the clip."""
    return subprocess.run(
        [ffmpeg.MediaBinaries().require_ffmpeg(), "-v", "error", "-ss", "2", "-i", str(path), "-frames:v", "1",
         "-vf", "format=gray", "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    ).stdout


@needs_ffmpeg
def test_only_tiktok_gets_a_copy_without_the_app_logo(analysed, monkeypatch):
    project, clips, _, _ = analysed
    clip = clips[0]
    quiet = lambda *a: None  # noqa: E731
    runner.render_job(project, {"clip_ids": [clip.id], "short_side": 360}, on_stage=quiet)
    shown = repo.list_renders(clip.id)[0]
    sent = {}

    def post(platform, path, **kw):
        sent[platform] = (Path(path), _frame(path))
        return {"note": "ok"}

    monkeypatch.setattr(direct, "post", post)
    monkeypatch.setattr(direct, "connected", lambda platform: True)
    ask = {"clip_id": clip.id, "integration_ids": ["direct:youtube", "direct:tiktok"], "content": "x", "type": "now"}
    runner.publish_job(project, ask, on_stage=quiet)

    assert sent["youtube"][0] == Path(shown.path)
    copy, clean = sent["tiktok"]
    with_logo = sent["youtube"][1]
    assert copy != Path(shown.path) and not copy.exists()  # the copy is gone afterwards
    width, height = 360, 640
    corner = [y * width + x for y in range(int(height * 0.8), height) for x in range(int(width * 0.75), width)]
    in_corner = sum(abs(with_logo[i] - clean[i]) > 40 for i in corner)
    anywhere = sum(abs(a - b) > 40 for a, b in zip(with_logo, clean))
    # The logo is gone, and the rest of the picture is the same but for encoding noise.
    assert in_corner > 300 and in_corner > anywhere * 0.8
    # The copy is not an export: YouTube and the page keep the one with the logo.
    assert [r.id for r in repo.list_renders(clip.id)] == [shown.id]

    # The person's own text replaces the logo, so the export itself is sent.
    repo.upsert_brand_kit(BrandKit(workspace_id=project.workspace_id, watermark_text="@me"))
    with pytest.raises(MediaError, match="out of date"):
        runner.tiktok_video(project, clip, shown, Path("."), quiet)
    runner.render_job(project, {"clip_ids": [clip.id], "short_side": 360}, on_stage=quiet)
    mine = repo.list_renders(clip.id)[0]
    assert runner.tiktok_video(project, clip, mine, Path("."), quiet) == Path(mine.path)
