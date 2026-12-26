"""Scoring tests.

The property that matters: the heuristic path must produce a sensible ranking
with no keys, no model and no network, because that is the whole difference from
a product that refuses to work when a provider is down.
"""

from __future__ import annotations

import pytest

from twistclip.domain.models import ProjectOptions, Segment, Transcript, Word
from twistclip.media.audio import Envelope
from twistclip.pipeline import score
from twistclip.pipeline.score import (
    Candidate,
    _select,
    _title_from,
    _words_of,
    dedup_candidates,
    score_flow,
    score_hook,
    score_trend,
    score_value,
    select_clips,
)


def flat_envelope(seconds: int = 60, db: float = -22.0, hop_ms: int = 250) -> Envelope:
    return Envelope(values=[db] * (seconds * 1000 // hop_ms), hop_ms=hop_ms, start_ms=0)


def quiet_envelope(seconds: int = 60) -> Envelope:
    values = []
    for i in range(seconds * 4):
        values.append(-70.0 if 20 <= i < 40 else -22.0)
    return Envelope(values=values, hop_ms=250, start_ms=0)


def make_transcript(cues: list[tuple[str, int, int]]) -> Transcript:
    words: list[Word] = []
    segments: list[Segment] = []
    for idx, (text, start, end) in enumerate(cues):
        tokens = text.split()
        step = max(60, (end - start) // max(1, len(tokens)))
        cursor = start
        for token in tokens:
            words.append(Word(text=token, start_ms=cursor, end_ms=min(end, cursor + step)))
            cursor += step
        segments.append(Segment(text=text, start_ms=start, end_ms=end, index=idx))
    return Transcript(language="en", provider="test", model="t", words=words, segments=segments)


SPEECH = [
    ("What if the first four seconds decide the whole video?", 0, 5_000),
    ("I spent three years learning that the hard way.", 5_400, 10_000),
    ("Here is the part nobody tells you about editing.", 11_000, 16_000),
    ("You do not need a better camera.", 16_500, 20_000),
    ("You need a better opening, and that is the whole trick.", 20_500, 26_000),
    ("Most people never test it, so they never find out.", 26_500, 32_000),
]


def test_hook_rewards_a_question():
    question = score_hook("What if the first four seconds decide everything?", None, 0, 4_000)
    flat = score_hook("The video was recorded on a Tuesday afternoon.", None, 0, 4_000)
    assert question > flat


def test_hook_rewards_a_strong_opener():
    strong = score_hook("Nobody tells you this about editing.", None, 0, 4_000)
    weak = score_hook("Editing takes a certain amount of practice.", None, 0, 4_000)
    assert strong > weak


def test_hook_rewards_digits_in_the_opening():
    with_number = score_hook("Exactly 300 dollars vanished from the account.", None, 0, 4_000)
    without = score_hook("Exactly some dollars vanished from the account.", None, 0, 4_000)
    assert with_number > without


def test_title_keeps_numbers():
    assert _title_from("300 dollars vanished today").startswith("300 dollars")


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("Вот почему большинство людей терпят неудачу", 6),
        ("هذا هو السبب الذي يجعل معظم الناس يفشلون", 8),
        ("यही कारण है कि ज्यादातर लोग असफल होते हैं", 9),
        ("c'est très créé", 3),
        ("这就是原因", 5),
        ("don't stop well-known things", 4),
    ],
)
def test_words_are_counted_in_every_script(text, count):
    assert len(_words_of(text)) == count


@pytest.mark.parametrize(
    "sentence",
    [
        "Вот почему большинство людей терпят неудачу когда начинают новый бизнес.",
        "هذا هو السبب الذي يجعل معظم الناس يفشلون عندما يبدأون مشروعا جديدا.",
        "यही कारण है कि ज्यादातर लोग नया काम शुरू करते समय असफल होते हैं।",
    ],
)
def test_other_languages_get_clips_from_the_words(sentence):
    span = 5_000
    transcript = make_transcript([(sentence, i * span, i * span + 4_800) for i in range(40)])
    clips = select_clips(transcript=transcript, env=None, options=ProjectOptions(), count=3)
    assert len(clips) == 3
    assert all(c.text for c in clips)


def test_hook_uses_early_energy():
    env = flat_envelope()
    values = list(env.values)
    values[:20] = [-10.0] * 20
    loud = Envelope(values=values, hop_ms=env.hop_ms, start_ms=0)
    assert score_hook("Some opening line here", loud, 0, 4_000) > score_hook(
        "Some opening line here", env, 0, 4_000
    )


def test_value_penalises_filler():
    clean = score_value(
        "The render pipeline writes one plan per clip and hashes it.", 11, 6_000
    )
    filler = score_value(
        "Um, so, like, basically, you know, it is, um, kind of, like, basically, fine.", 11, 6_000
    )
    assert clean > filler


def test_value_rewards_numbers():
    with_number = score_value("We cut the render from 41 minutes to 9 minutes.", 10, 6_000)
    without = score_value("We cut the render from quite a while to much less.", 10, 6_000)
    assert with_number > without


def test_flow_penalises_dead_air():
    env = flat_envelope()
    noisy = quiet_envelope()
    text = "This is a normal sentence with a reasonable number of words in it."
    assert score_flow(text, 13, 8_000, 3, env, 0, 8_000) > score_flow(
        text, 13, 8_000, 3, noisy, 0, 8_000
    )


def test_flow_rewards_a_complete_sentence():
    complete = score_flow("This is a full sentence.", 5, 3_000, 1, None, 0, 3_000)
    trailing = score_flow("This is not a full sentence,", 5, 3_000, 1, None, 0, 3_000)
    assert complete > trailing


def test_trend_rewards_punch_and_second_person():
    punchy = score_trend("You will never guess the massive mistake everyone makes.")
    dry = score_trend("The file is located in the directory that was selected earlier.")
    assert punchy > dry


def test_select_respects_the_overlap_rule():
    candidates = [
        Candidate(0, 20_000, 80, 80, 80, 80, "a", "A", "r"),
        Candidate(2_000, 22_000, 79, 79, 79, 79, "b", "B", "r"),
        Candidate(30_000, 50_000, 70, 70, 70, 70, "c", "C", "r"),
    ]
    chosen = _select(candidates, count=5)
    assert [c.title for c in chosen] == ["a", "c"]


def test_select_is_capped_at_count():
    candidates = [
        Candidate(i * 40_000, i * 40_000 + 20_000, 60, 60, 60, 60, f"t{i}", "H", "r")
        for i in range(6)
    ]
    assert len(_select(candidates, count=3)) == 3


def test_select_orders_by_score_then_start():
    a = Candidate(0, 10_000, 50, 50, 50, 50, "low", "H", "r")
    b = Candidate(100_000, 110_000, 90, 90, 90, 90, "high", "H", "r")
    assert [c.title for c in _select([a, b], count=2)] == ["low", "high"]


def test_transcript_path_produces_ranked_clips():
    transcript = make_transcript(SPEECH)
    options = ProjectOptions(clip_count=3, min_duration_ms=5_000, max_duration_ms=16_000)
    clips = select_clips(transcript=transcript, env=flat_envelope(), options=options, count=3)
    assert clips
    assert len(clips) <= 3
    assert all(c.duration_ms >= 5_000 for c in clips)
    assert all(c.duration_ms <= 16_000 for c in clips)
    assert clips == sorted(clips, key=lambda c: c.start_ms)
    assert all(c.title for c in clips)
    assert all(c.rationale for c in clips)


def test_energy_only_path_works_without_words():
    options = ProjectOptions(clip_count=2, min_duration_ms=5_000, max_duration_ms=12_000)
    clips = select_clips(
        transcript=Transcript(), env=flat_envelope(30), options=options, count=2
    )
    assert clips
    assert "no speech was found" in clips[0].rationale.lower()


def test_no_words_and_no_energy_returns_nothing():
    options = ProjectOptions()
    assert select_clips(transcript=Transcript(), env=None, options=options, count=3) == []


def test_empty_transcript_with_empty_envelope_returns_nothing():
    options = ProjectOptions()
    empty = Envelope(values=[], hop_ms=250, start_ms=0)
    assert select_clips(transcript=Transcript(), env=empty, options=options, count=3) == []


def test_scorer_mode_model_is_ignored_without_a_gateway():
    transcript = make_transcript(SPEECH)
    options = ProjectOptions(clip_count=2, min_duration_ms=5_000, max_duration_ms=14_000, scorer="model")
    assert select_clips(transcript=transcript, env=None, options=options, count=2, gateway=None)


def test_scores_stay_in_range():
    transcript = make_transcript(SPEECH)
    options = ProjectOptions(clip_count=4, min_duration_ms=5_000, max_duration_ms=20_000)
    for clip in select_clips(transcript=transcript, env=flat_envelope(), options=options, count=4):
        for axis in (clip.hook, clip.flow, clip.value, clip.trend, clip.score):
            assert 0 <= axis <= 99


def _cand(start, end, score=50.0, text="hello world foo bar baz"):
    return Candidate(
        start_ms=start,
        end_ms=end,
        hook=score,
        flow=score,
        value=score,
        trend=score,
        title="title",
        headline="",
        rationale="",
        text=text,
    )


def test_dedup_time_overlap_keeps_higher_score():
    a = _cand(0, 10_000, score=90.0)
    b = _cand(1_000, 9_000, score=50.0)  # high IoU
    out = dedup_candidates([a, b])
    assert len(out) == 1
    assert out[0].start_ms == 0


def test_dedup_keeps_distinct_clips():
    a = _cand(0, 10_000, text="alpha beta gamma delta")
    b = _cand(20_000, 30_000, text="epsilon zeta eta theta")
    out = dedup_candidates([a, b])
    assert len(out) == 2


def test_dedup_count_guarantee_when_all_unique():
    cands = [_cand(i * 20_000, i * 20_000 + 10_000, text=f"word{i}a word{i}b word{i}c") for i in range(5)]
    out = dedup_candidates(cands)
    assert len(out) == 5


def test_heuristic_prefilter_limits_candidates(monkeypatch):
    import twistclip.pipeline.score as S
    seen = {}

    def fake_refine(candidates, gateway, *, count, genre):
        seen["n"] = len(candidates)
        return list(candidates)

    monkeypatch.setattr(S, "refine_with_model", fake_refine)
    gw = type("G", (), {"available": True})()
    opts = ProjectOptions(scorer="auto", clip_count=2, min_duration_ms=5_000, max_duration_ms=60_000)
    env = flat_envelope(60)
    transcript = make_transcript(SPEECH * 3)
    S.select_clips(transcript=transcript, env=env, options=opts, count=2, gateway=gw)
    assert seen.get("n", 0) <= 6


def test_a_window_never_ends_after_the_video():
    """Sound is measured in steps, so the last step can stick out past the last picture."""
    env = Envelope(values=[-20.0] * 25, hop_ms=250, start_ms=0)
    options = ProjectOptions(clip_count=1, min_duration_ms=5000, max_duration_ms=10_000)
    found = score._from_energy(env, options, 1)
    assert found[0].end_ms == 6250
    assert [(c.start_ms, c.end_ms) for c in score.inside_source(found, 6000)] == [(0, 6000)]
    assert score.inside_source(found, 0) == found, "an unknown length changes nothing"
    assert score.inside_source(found, 100) == [], "too short to export"
