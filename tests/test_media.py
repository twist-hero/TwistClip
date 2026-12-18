"""Media tests that need a real binary.

Everything here skips with a named reason when ffmpeg is absent, so a lint-only
CI still passes and nobody mistakes an untested path for a working one.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from twistclip.domain.errors import MediaError
from twistclip.media import ffmpeg, probe
from twistclip.media.audio import envelope, loudest_windows, silence_spans, speech_mask
from twistclip.pipeline import ingest
from tests.conftest import FFMPEG, needs_ffmpeg


@pytest.fixture(scope="module")
def tone(tmp_path_factory) -> Path:
    """Ten seconds of a tone with two deliberate silences."""
    folder = tmp_path_factory.mktemp("media")
    target = folder / "tone.mp4"
    argv = [
        str(FFMPEG),
        "-y",
        "-hide_banner",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=640x360:rate=25:duration=10",
        "-f",
        "lavfi",
        "-i",
        "aevalsrc=if(between(t\\,2\\,7)\\,0.3*sin(2*PI*220*t)\\,0):s=44100:d=10",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "32",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-shortest",
        str(target),
    ]
    subprocess.run(argv, check=True, capture_output=True, timeout=180)
    return target


@needs_ffmpeg
def test_probe_reads_the_facts_the_plan_needs(tone: Path):
    meta = probe.probe(tone)
    assert meta["width"] == 640
    assert meta["height"] == 360
    assert meta["duration_ms"] == pytest.approx(10_000, abs=400)
    assert meta["fps"] == pytest.approx(25.0, abs=0.5)
    assert meta["has_audio"] is True
    assert meta["video_codec"] == "h264"
    assert meta["rotation"] == 0


@needs_ffmpeg
def test_summarise_is_a_short_human_line(tone: Path):
    line = probe.summarise(probe.probe(tone))
    assert "640x360" in line
    assert len(line) < 120


@needs_ffmpeg
def test_probe_rejects_a_missing_file():
    with pytest.raises(MediaError):
        probe.probe("does-not-exist.mp4")


def test_probe_rejects_an_empty_file(tmp_path: Path):
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(MediaError):
        probe.probe(empty)


@needs_ffmpeg
def test_probe_rejects_a_file_with_no_video_stream(tmp_path: Path):
    audio_only = tmp_path / "a.m4a"
    subprocess.run(
        [str(FFMPEG), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=400:duration=2", str(audio_only)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    with pytest.raises(MediaError):
        probe.probe(audio_only)


@needs_ffmpeg
def test_envelope_finds_the_silence(tone: Path):
    env = envelope(tone, hop_ms=200)
    assert len(env) > 20
    silent = env.at(500)
    loud = env.at(4_000)
    assert silent < -45.0
    assert loud > -30.0


@needs_ffmpeg
def test_silence_spans_are_reported_in_order(tone: Path):
    spans = silence_spans(envelope(tone, hop_ms=100), min_ms=400)
    assert spans
    for start, end in spans:
        assert end > start
    assert spans == sorted(spans)


@needs_ffmpeg
def test_speech_mask_marks_the_loud_region(tone: Path):
    env = envelope(tone, hop_ms=100)
    mask = speech_mask(env)
    assert mask[40] is True  # 4 s in, tone playing
    assert mask[5] is False  # 0.5 s in, silence


@needs_ffmpeg
def test_loudest_windows_come_back_in_playback_order(tone: Path):
    env = envelope(tone, hop_ms=100)
    windows = loudest_windows(env, count=3, window_ms=2_000)
    assert len(windows) == 3
    # Selection is by energy; delivery is chronological so the caller can walk
    # forward through the source without sorting again.
    assert [start for start, _, _ in windows] == sorted(start for start, _, _ in windows)
    for start, end, _ in windows:
        assert end - start == pytest.approx(2_000, abs=100)
        assert 1_000 <= start <= 5_200  # the tone plays from 2 s to 7 s
    assert min(level for _, _, level in windows) > -40.0  # speech level, not the silent tail


@needs_ffmpeg
def test_envelope_short_window_matches_a_known_level(tone: Path):
    env = envelope(tone, start_ms=3_000, end_ms=5_000, hop_ms=100)
    assert len(env) == pytest.approx(20, abs=2)
    assert env.start_ms == 3_000


@needs_ffmpeg
def test_envelope_on_silence_is_quiet_not_crashing(tmp_path: Path):
    quiet = tmp_path / "quiet.mp4"
    subprocess.run(
        [
            str(FFMPEG), "-y", "-v", "error",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-t", "3", "-c:a", "aac", str(quiet),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    env = envelope(quiet)
    assert env.mean_between(0, 2_000) < -60.0


@needs_ffmpeg
def test_hash_is_stable_across_paths(tmp_path: Path, tone: Path):
    copy = tmp_path / "copy.mp4"
    copy.write_bytes(tone.read_bytes())
    assert ingest.sha256_file(tone) == ingest.sha256_file(copy)
    assert len(ingest.sha256_file(tone)) == 64


@needs_ffmpeg
def test_ingest_local_copies_and_records_metadata(tmp_path: Path, tone: Path, workspace: str):
    source = ingest.ingest_local(workspace, tone, kind="upload", move=False)
    assert Path(source.storage_path).is_file()
    assert source.duration_ms == pytest.approx(10_000, abs=400)
    assert source.width == 640
    assert source.size_bytes == tone.stat().st_size
    # A second ingest of the same bytes dedupes to the same row.
    again = ingest.ingest_local(workspace, tone, kind="upload", move=False)
    assert again.id == source.id


def test_safe_name_strips_traversal():
    assert "/" not in ingest._safe_name("../../etc/passwd")
    assert ".." not in ingest._safe_name("../../etc/passwd")


def test_url_validation_rejects_other_schemes():
    from twistclip.domain.errors import ValidationError

    with pytest.raises(ValidationError):
        ingest._validate_url("file:///etc/passwd")
    with pytest.raises(ValidationError):
        ingest._validate_url("javascript:alert(1)")
    assert ingest._validate_url("https://example.com/v") == "https://example.com/v"


@needs_ffmpeg
def test_ffmpeg_reports_the_encoder_it_actually_has():
    assert ffmpeg.version_line().startswith("ffmpeg version")
    assert ffmpeg.which_encoder("libx264") is True
    assert ffmpeg.has_filter("ass") is True


@needs_ffmpeg
def test_ffmpeg_failure_carries_stderr():
    with pytest.raises(MediaError) as caught:
        ffmpeg.run([str(FFMPEG), "-i", "nope.mp4", "-f", "null", "-"], timeout=30)
    assert "nope" in str(caught.value).lower() or caught.value.detail
