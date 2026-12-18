"""Transcript tests: cue parsing, word spreading, sidecar discovery."""

from __future__ import annotations

import json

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

    def fake_run(cmd, stdout=None, stderr=None):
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
