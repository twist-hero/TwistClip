"""Transcript tests: cue parsing, word spreading, sidecar discovery."""

from __future__ import annotations

import json

import pytest
from twistclip.domain.models import Word
from twistclip.pipeline.transcribe import (
    cue_to_words,
    parse_cues,
    segment_words,
    transcribe,
    words_from_cues,
)

SRT = """1
00:00:01,000 --> 00:00:03,500
First line of speech.

2
00:00:04,000 --> 00:00:06,250
Second <i>line</i> with markup.
"""

VTT = """WEBVTT

00:01.000 --> 00:03.500
First line of speech.

00:04.000 --> 00:06.250
Second line.
"""


def test_srt_cues_parse():
    cues = parse_cues(SRT)
    assert len(cues) == 2
    assert cues[0].start_ms == 1_000
    assert cues[0].end_ms == 3_500
    assert cues[1].text.startswith("Second")


def test_vtt_cues_parse_with_short_timestamps():
    cues = parse_cues(VTT)
    assert len(cues) == 2
    assert cues[0].start_ms == 1_000
    assert cues[1].end_ms == 6_250


def test_markup_is_stripped():
    cues = parse_cues(SRT)
    assert "<i>" not in cues[1].text
    assert "line" in cues[1].text


def test_crlf_input_parses():
    assert len(parse_cues(SRT.replace("\n", "\r\n"))) == 2


def test_words_span_the_cue():
    cue = parse_cues(SRT)[0]
    words = cue_to_words(cue)
    assert words[0].start_ms == cue.start_ms
    assert words[-1].end_ms == cue.end_ms
    assert all(w.end_ms > w.start_ms for w in words)


def test_words_are_monotonic():
    cue = parse_cues(SRT)[0]
    words = cue_to_words(cue)
    for a, b in zip(words, words[1:]):
        assert b.start_ms >= a.start_ms


def test_word_times_cover_the_whole_cue():
    cue = parse_cues(SRT)[1]
    words = cue_to_words(cue)
    covered = sum(w.duration_ms for w in words)
    assert covered >= int((cue.end_ms - cue.start_ms) * 0.9)


def test_long_words_get_more_time():
    from twistclip.pipeline.transcribe import Cue

    words = cue_to_words(Cue(0, 2_000, "a extraordinarily"))
    assert words[1].duration_ms > words[0].duration_ms


def test_segments_break_on_gap():
    spoken = [
        Word(text="one", start_ms=0, end_ms=300),
        Word(text="two", start_ms=320, end_ms=600),
        Word(text="three", start_ms=5_000, end_ms=5_400),
    ]
    segments = segment_words(spoken)
    assert len(segments) == 2
    assert segments[1].start_ms == 5_000


def test_segments_break_on_sentence_end():
    spoken = [
        Word(text="Done.", start_ms=0, end_ms=300),
        Word(text="Next", start_ms=320, end_ms=600),
        Word(text="idea", start_ms=620, end_ms=900),
        Word(text="here", start_ms=920, end_ms=1_200),
    ]
    segments = segment_words(spoken)
    assert segments[0].text == "Done."
    assert segments[1].text.startswith("Next")


def test_words_and_segments_from_cues():
    words, segments = words_from_cues(parse_cues(SRT))
    assert len(segments) == 2
    assert len(words) >= 5


def test_sidecar_srt_is_discovered(tmp_path):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00" * 2048)
    media.with_suffix(".srt").write_text(SRT, encoding="utf-8")
    transcript = transcribe(media)
    assert transcript.provider == "sidecar-srt"
    assert len(transcript.words) >= 5


def test_sidecar_vtt_is_discovered(tmp_path):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00" * 2048)
    media.with_suffix(".vtt").write_text(VTT, encoding="utf-8")
    assert transcribe(media).provider == "sidecar-vtt"


def test_sidecar_json_accepts_the_word_shape(tmp_path):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00" * 2048)
    media.with_suffix(".json").write_text(
        json.dumps({"words": [{"w": "hello", "s": 0.0, "e": 0.4}, {"w": "there", "s": 0.4, "e": 0.9}]}),
        encoding="utf-8",
    )
    transcript = transcribe(media)
    assert transcript.words[0].text == "hello"
    assert transcript.words[1].start_ms == 400


def test_sidecar_json_accepts_whisper_shape(tmp_path):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00" * 2048)
    media.with_suffix(".json").write_text(
        json.dumps([{"word": "alpha", "start": 1.5, "end": 2.0}]),
        encoding="utf-8",
    )
    transcript = transcribe(media)
    assert transcript.words[0].start_ms == 1_500


def test_missing_everything_yields_an_empty_transcript(tmp_path):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"\x00" * 2048)
    transcript = transcribe(media, backend="none")
    assert transcript.words == []
    assert transcript.provider == "none"


def test_decode_audio_preprocess_filter(monkeypatch):
    import subprocess
    import numpy as np
    from twistclip.pipeline import transcribe as T

    calls = []

    def fake_run(cmd, stdout=None, stderr=None, **kwargs):
        calls.append(list(cmd))
        # return enough bytes for 1 sample
        return subprocess.CompletedProcess(cmd, 0, stdout=b"\x00\x00", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setenv("TWISTCLIP_ASR_PREPROCESS", "loudnorm")
    # bypass ffmpeg binary resolution
    monkeypatch.setattr("twistclip.media.ffmpeg.MediaBinaries", lambda: type("M", (), {"require_ffmpeg": lambda self: "ffmpeg"})())
    try:
        T._decode_audio_to_array(__import__("pathlib").Path("dummy.mp4"))
    except Exception:
        pass
    assert any("-af" in c and "loudnorm" in c for c in calls)


def test_decode_audio_default_has_no_expensive_filter(monkeypatch):
    import subprocess
    from pathlib import Path
    from twistclip.pipeline import transcribe as T

    calls = []

    def fake_run(cmd, stdout=None, stderr=None, **kwargs):
        calls.append((list(cmd), kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout=b"\x00\x00", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.delenv("TWISTCLIP_ASR_PREPROCESS", raising=False)
    monkeypatch.setattr("twistclip.media.ffmpeg.MediaBinaries", lambda: type("M", (), {"require_ffmpeg": lambda self: "ffmpeg"})())
    T._decode_audio_to_array(Path("dummy.mp4"))
    assert calls
    cmd, kwargs = calls[0]
    assert "-af" not in cmd
    assert "loudnorm" not in cmd and "afftdn" not in cmd
    assert kwargs.get("timeout") == T.DEFAULT_ASR_DECODE_TIMEOUT_S


def test_decode_audio_times_out_instead_of_hanging(monkeypatch):
    import subprocess
    from pathlib import Path
    from twistclip.pipeline import transcribe as T

    seen = {}

    def fake_run(cmd, stdout=None, stderr=None, **kwargs):
        seen["timeout"] = kwargs.get("timeout")
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout") or 1)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr("twistclip.media.ffmpeg.MediaBinaries", lambda: type("M", (), {"require_ffmpeg": lambda self: "ffmpeg"})())
    with pytest.raises(RuntimeError) as info:
        T._decode_audio_to_array(Path("dummy.mp4"), timeout_s=1.5)
    assert seen["timeout"] == 1.5
    assert "longer than" in str(info.value)


def test_local_transcribe_defaults_to_fast_model_and_beam(monkeypatch, tmp_path):
    from pathlib import Path
    from twistclip.domain.models import Segment, Word
    from twistclip.pipeline import transcribe as T

    captured: list[dict] = []

    def fake_local(path, **kwargs):
        captured.append(kwargs)
        return (
            [Word(text="hello", start_ms=0, end_ms=400)],
            [Segment(text="hello", start_ms=0, end_ms=400, index=0)],
            "en",
        )

    monkeypatch.setattr(T, "faster_whisper_available", lambda: True)
    monkeypatch.setattr(T, "_transcribe_local", fake_local)
    monkeypatch.delenv("TWISTCLIP_ASR_MODEL", raising=False)

    media = Path(tmp_path) / "default_model.mp4"
    media.write_bytes(b"unique-bytes-for-default-model-test")
    result = T.transcribe(media, backend="faster-whisper")
    assert result.provider == "faster-whisper"
    assert captured[-1]["model_size"] == T.DEFAULT_ASR_MODEL == "base"

    monkeypatch.setenv("TWISTCLIP_ASR_MODEL", "tiny")
    other = Path(tmp_path) / "override_model.mp4"
    other.write_bytes(b"unique-bytes-for-override-model-test")
    T.transcribe(other, backend="faster-whisper")
    assert captured[-1]["model_size"] == "tiny"


def test_local_timeout_returns_empty_transcript_without_retry(monkeypatch, tmp_path):
    from pathlib import Path
    from twistclip.pipeline import transcribe as T

    calls = []

    def fake_local(path, **kwargs):
        calls.append(kwargs)
        raise T._AsrTimeout("too slow")

    monkeypatch.setattr(T, "faster_whisper_available", lambda: True)
    monkeypatch.setattr(T, "_transcribe_local", fake_local)
    media = Path(tmp_path) / "slow.mp4"
    media.write_bytes(b"unique-bytes-for-timeout-test")
    result = T.transcribe(media, backend="faster-whisper")
    assert result.provider == "none" and result.words == []
    assert len(calls) == 1


def test_model_load_timeout_raises_instead_of_hanging(monkeypatch):
    import threading
    from twistclip.pipeline import transcribe as T

    stop = threading.Event()
    monkeypatch.setattr(T, "_load_whisper_model", lambda *a, **k: stop.wait(0.25))
    with pytest.raises(RuntimeError) as info:
        T._load_whisper_model_with_timeout("base", "cpu", "int8", 0, 0.05)
    assert "did not finish loading" in str(info.value)


def test_local_transcribe_reports_progress_phases(monkeypatch):
    import types
    from pathlib import Path
    from twistclip.pipeline import transcribe as T

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            FakeModel.kwargs = kwargs
            seg = types.SimpleNamespace(
                text="hello world",
                start=0.0,
                end=1.0,
                no_speech_prob=0.0,
                compression_ratio=1.0,
                words=[
                    types.SimpleNamespace(word="hello", start=0.0, end=0.5, probability=0.9),
                    types.SimpleNamespace(word="world", start=0.5, end=1.0, probability=0.9),
                ],
            )
            return iter([seg]), types.SimpleNamespace(language="en")

    fake_model = FakeModel()
    monkeypatch.setattr(T, "_configure_hf_download_timeouts", lambda: None)
    monkeypatch.setattr(T, "_load_whisper_model_with_timeout", lambda *a: fake_model)
    monkeypatch.setattr(T, "_decode_audio_to_array", lambda path: [0.0])
    monkeypatch.setattr(T, "_duration_ms", lambda path: 1000)
    monkeypatch.delenv("TWISTCLIP_ASR_BEAM", raising=False)
    messages: list[str] = []
    words, segments, _ = T._transcribe_local(
        Path("clip.mp4"),
        language=None,
        model_size="base",
        device="cpu",
        compute_type="int8",
        on_progress=lambda frac, msg: messages.append(msg),
    )
    assert len(words) == 2 and len(segments) == 1
    assert any("Loading speech model" in m for m in messages)
    assert any("Preparing audio" in m for m in messages)
    assert any("Transcribing" in m for m in messages)
    assert messages[-1] == "Speech transcribed"
    assert FakeModel.kwargs["beam_size"] == 1
    assert FakeModel.kwargs["best_of"] == 1


def test_hf_download_timeout_is_bounded(monkeypatch):
    import os

    from twistclip.pipeline import transcribe as T

    monkeypatch.delenv("HF_HUB_DOWNLOAD_TIMEOUT", raising=False)
    try:
        T._configure_hf_download_timeouts()
        assert float(os.environ["HF_HUB_DOWNLOAD_TIMEOUT"]) == 20.0
    finally:
        os.environ.pop("HF_HUB_DOWNLOAD_TIMEOUT", None)


def test_a_graphics_card_without_its_library_is_not_used(monkeypatch):
    import ctypes
    import sys
    import types

    from twistclip.pipeline import transcribe as T

    def missing(*args, **kwargs):
        raise OSError("cublas64_12.dll not found")

    monkeypatch.setitem(sys.modules, "ctranslate2", types.SimpleNamespace(get_cuda_device_count=lambda: 1))
    monkeypatch.setattr(ctypes, "WinDLL", missing, raising=False)
    monkeypatch.setattr(ctypes, "CDLL", missing)
    T.cuda_ready.cache_clear()
    try:
        assert T.cuda_ready() is False
    finally:
        T.cuda_ready.cache_clear()


def test_a_failing_graphics_card_is_retried_on_the_processor(monkeypatch, tmp_path):
    from twistclip.domain.models import Segment
    from twistclip.pipeline import transcribe as T

    tried = []

    def fake_local(path, *, language, model_size, device, compute_type, on_progress=None):
        tried.append((device, compute_type))
        if device == "cuda":
            raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
        return [Word(text="hello", start_ms=0, end_ms=400)], [Segment(text="hello", start_ms=0, end_ms=400, index=0)], "en"

    media = tmp_path / "clip.mp4"
    media.write_bytes(b"graphics card test")
    monkeypatch.setenv("TWISTCLIP_ASR_DEVICE", "cuda")
    monkeypatch.setenv("TWISTCLIP_ASR_COMPUTE", "int8")
    monkeypatch.setattr(T, "faster_whisper_available", lambda: True)
    monkeypatch.setattr(T, "_transcribe_local", fake_local)
    assert T.transcribe(media, language="en", backend="faster-whisper").words[0].text == "hello"
    assert tried == [("cuda", "int8"), ("cpu", "int8")]
