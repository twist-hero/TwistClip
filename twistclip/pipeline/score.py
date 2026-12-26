"""Clip selection.

Four layers, cheapest first, each one able to stand alone:

L0  audio energy — finds loud regions. Needs nothing but an audio track.
L1  segmentation — transcript words grouped into clause-sized units.
L2  heuristic scoring — four axes over the text and the energy envelope.
L3  model refinement — optional rescoring of the shortlist.

The important architectural point: L0–L2 always run and always produce a result.
L3 can only make the ordering better. That is the inversion of the reference,
where the model *is* the product and a provider outage means no clips at all.
"""

from __future__ import annotations

import bisect

import math
import re
from dataclasses import dataclass, replace
from typing import Any, Sequence

from twistclip.domain.models import ProjectOptions, Segment, Transcript, Word
from twistclip.media.audio import Envelope, loudest_windows
from twistclip.pipeline.transcribe import SENTENCE_END, segment_words

WEIGHTS = {"hook": 0.34, "flow": 0.20, "value": 0.30, "trend": 0.16}

QUESTION_OPENERS = (
    "what", "why", "how", "when", "who", "where", "which",
    "did you", "do you", "have you", "are you", "can you", "would you",
)
STRONG_OPENERS = (
    "stop", "nobody", "everyone", "everybody", "here's", "heres", "the truth",
    "the one thing", "i spent", "i lost", "i made", "i quit", "i failed",
    "you are", "you're", "this is why", "this is how", "most people",
    "let me tell you", "the reason", "turns out", "listen",
)
CONTRAST = (
    "but", "however", "actually", "instead", "except", "until", "then again",
    "the problem is", "the catch", "what nobody", "on the other hand",
)
PUNCH = (
    "never", "always", "impossible", "insane", "brutal", "huge", "massive",
    "free", "money", "million", "broke", "secret", "mistake", "wrong", "best",
    "worst", "fastest", "easiest", "stupid", "crazy", "wild", "shocking",
    "guaranteed", "nobody", "everyone", "proof", "truth", "lie",
)
FILLERS = {"um", "uh", "erm", "like", "basically", "literally", "actually", "sort", "kind", "y'know", "you know", "i mean", "right"}
# Words that occupy airtime without carrying information. Punished separately
# from fillers because "quite a while" is fluent speech and still says nothing.
VAGUE = {
    "quite", "much", "very", "really", "some", "several", "few", "lot", "lots",
    "stuff", "things", "something", "anything", "whatever", "basically", "pretty",
    "maybe", "probably", "somewhat", "kind", "sort", "generally", "usually",
}
STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "at", "for", "with",
    "is", "are", "was", "were", "be", "been", "being", "it", "this", "that", "these", "those",
    "i", "you", "he", "she", "we", "they", "me", "him", "her", "us", "them", "my", "your",
    "his", "its", "our", "their", "so", "as", "do", "does", "did", "have", "has", "had",
    "will", "would", "can", "could", "should", "not", "no", "yes", "just", "from", "by",
    "about", "into", "out", "up", "down", "there", "here", "when", "what", "how", "why",
    "who", "which", "than", "then", "too", "very", "really", "well", "okay", "ok", "got",
}

# Vowel signs and accents that ``\w`` leaves out; without them Hindi or Arabic
# words break into pieces.
_MARKS = r"\u0300-\u036f\u0591-\u05c7\u0610-\u061a\u064b-\u065f\u0670\u0900-\u0963\u0966-\u0dff\u0e31-\u0e4e\u200c\u200d"
# Chinese and Japanese have no spaces, so each character counts as a word.
_CJK = r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff"
_WORD = re.compile(rf"[{_CJK}]|[^\W\d_{_CJK}](?:[^\W\d_{_CJK}]|[{_MARKS}'-])*")
_NUMBER = re.compile(r"\b\d[\d,.]*\b")
_TITLE_WORD = re.compile(rf"{_NUMBER.pattern}|{_WORD.pattern}")


@dataclass(frozen=True, slots=True)
class Candidate:
    start_ms: int
    end_ms: int
    hook: float
    flow: float
    value: float
    trend: float
    title: str
    headline: str
    rationale: str
    text: str = ""

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms

    @property
    def score(self) -> float:
        total = (
            self.hook * WEIGHTS["hook"]
            + self.flow * WEIGHTS["flow"]
            + self.value * WEIGHTS["value"]
            + self.trend * WEIGHTS["trend"]
        )
        return round(max(0.0, min(99.0, total)), 2)

    def with_scores(self, **kw: float) -> "Candidate":
        return replace(self, **{k: float(v) for k, v in kw.items()})


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _words_of(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def _lower(text: str) -> str:
    return (text or "").lower()


def _pct(value: float, lo: float, hi: float) -> float:
    """Map ``value`` onto 0..1 across [lo, hi], clamped."""
    if hi <= lo:
        return 0.0
    return max(0.0, min(1.0, (value - lo) / (hi - lo)))


# --------------------------------------------------------------------------- #
# Axis scoring
# --------------------------------------------------------------------------- #


def score_hook(text: str, env: Envelope | None, start_ms: int, end_ms: int) -> float:
    head = _lower(" ".join(_words_of(text)[:14]))
    raw = text.strip()
    score = 42.0

    if head.startswith(QUESTION_OPENERS) or raw.endswith("?"):
        score += 15
    if any(head.startswith(op) for op in STRONG_OPENERS):
        score += 15
    if _NUMBER.search(" ".join(text.split()[:12])):
        score += 8
    if re.search(r"\b(you|your|you're)\b", head):
        score += 7
    if raw and raw[0].isupper() and " " in text:
        score += 2
    if len(_words_of(text)) and len(" ".join(_words_of(text)[:12])) < 120:
        score += 3  # a short opening line lands harder than a run-on

    if env is not None and len(env):
        opening = env.peak_between(start_ms, min(end_ms, start_ms + 3000))
        baseline = env.quantile(0.65)
        score += 10 * _pct(opening - baseline, -4.0, 8.0)

    return _clamp(score)


def score_flow(
    text: str,
    word_count: int,
    span_ms: int,
    segments: int,
    env: Envelope | None,
    start_ms: int,
    end_ms: int,
) -> float:
    seconds = max(0.5, span_ms / 1000.0)
    wps = word_count / seconds

    # Speech rate: 2.3–3.8 words per second reads as energetic but intelligible.
    if 2.3 <= wps <= 3.8:
        rate = 100.0
    elif wps < 2.3:
        rate = _clamp(100.0 - (2.3 - wps) * 46.0)
    else:
        rate = _clamp(100.0 - (wps - 3.8) * 30.0)

    score = 34.0 + rate * 0.42

    if segments <= 1:
        score -= 14  # a single unbroken blob is usually a false start
    elif segments > 26:
        score -= 10  # too many tiny clauses reads as rambling
    else:
        score += 4

    stripped = text.strip()
    if stripped.endswith(tuple(SENTENCE_END)):
        score += 9
    elif stripped.endswith((",", ";")):  # a cut landing mid-clause
        score -= 7

    if env is not None and len(env):
        silent = 0
        hop = env.hop_ms
        total_hops = max(1, (end_ms - start_ms) // hop)
        for i in range(total_hops):
            t = start_ms + i * hop
            if env.at(t) < -40.0:
                silent += 1
        score -= 26.0 * (silent / total_hops)

    return _clamp(score)


def score_value(text: str, word_count: int, span_ms: int) -> float:
    words = _words_of(text)
    if not words:
        return 10.0
    seconds = max(0.5, span_ms / 1000.0)

    content = [w for w in words if w not in STOPWORDS and len(w) > 2]
    density = len(set(content)) / max(1, len(content))

    # Lexical variety is a weak proxy: six distinct vague words score as high as
    # six distinct facts. So it contributes less than specificity does.
    score = 20.0 + density * 30.0
    numbers = _NUMBER.findall(text)
    score += min(18.0, len(numbers) * 6.0)

    vague = sum(1 for w in words if w in VAGUE)
    score -= min(12.0, (vague / max(1, len(words))) * 60.0)

    # Sentence-internal capitals are a cheap named-entity proxy.
    entities = len(re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b", text))
    score += min(8.0, entities * 1.6)

    filler = sum(1 for w in words if w in FILLERS)
    score -= min(18.0, (filler / max(1, len(words))) * 100.0 * 0.9)

    # Sweet spot: long enough to have a point, short enough to hold a feed.
    if 25 <= seconds <= 65:
        score += 10
    elif seconds < 15:
        score -= 12
    elif seconds > 110:
        score -= 12

    words_per_second = len(words) / seconds
    if words_per_second < 1.2:
        score -= 8  # mostly silence with a caption over it

    return _clamp(score)


def score_trend(text: str) -> float:
    words = _words_of(text)
    if not words:
        return 8.0
    lower = _lower(text)
    per_100 = 100.0 / max(1, len(words))

    punch = sum(1 for w in words if w in PUNCH)
    contrast = sum(1 for m in CONTRAST if m in lower)
    second_person = sum(1 for w in words if w in {"you", "your", "you're", "youve", "you've"})
    questions = text.count("?")

    score = 26.0
    score += min(30.0, punch * per_100 * 26.0)
    score += min(16.0, contrast * 5.0)
    score += min(16.0, second_person * per_100 * 18.0)
    score += min(8.0, questions * 4.0)
    if re.search(r"\b(how to|the secret|the mistake|why you|stop doing)\b", lower):
        score += 9
    return _clamp(score)


# What each genre listens for. The words are English; the question rules and the
# model's advice work in any language.
_STORY = ("i remember", "one time", "the first time", "back then", "honestly", "i think", "i felt",
          "i realized", "i realised", "we were", "he said", "she said", "they said", "my dad", "my mom",
          "true story", "to be honest", "never told")
_DRIVE = ("believe", "dream", "never give up", "keep going", "don't quit", "discipline", "fear",
          "failure", "your life", "you can", "work hard", "get up", "excuses", "no one is coming",
          "greatness", "success", "become", "start today")
_STEPS = ("first", "second", "next", "step", "then you", "how to", "make sure", "you need to", "click",
          "for example", "the trick", "all you have to", "you want to", "let me show", "here's how", "finally")
GENRE_ADVICE = {
    "qa": "This is a Q&A. Prefer clips that open with a question and contain its answer.",
    "podcast": "This is a podcast. Prefer complete stories, strong opinions and honest moments.",
    "motivational": "This is a motivational speech. Prefer punchy, emotional lines that stand alone.",
    "tutorial": "This is a tutorial. Prefer clips that teach one complete, usable step.",
}


def _hits(text: str, phrases: Sequence[str]) -> int:
    return sum(1 for p in phrases if re.search(rf"\b{re.escape(p)}\b", text))


def for_genre(cand: Candidate, genre: str) -> Candidate:
    """Lift the clips that fit the chosen genre. ``auto`` changes nothing."""
    lower = _lower(cand.text)
    hook, flow, value, trend = cand.hook, cand.flow, cand.value, cand.trend
    if genre == "qa":
        asked = re.search(r"[?\uff1f\u061f]", cand.text)
        if asked:
            opens = asked.start() <= 160
            answered = len(cand.text) - asked.end() >= 60
            hook += 16 if opens else 4
            value += 14 if answered else 0
            flow -= 0 if answered else 16
    elif genre == "podcast":
        value += min(18.0, 6.0 * _hits(lower, _STORY))
        flow += min(8.0, 4.0 * _hits(lower, _STORY))
    elif genre == "motivational":
        hook += min(12.0, 4.0 * _hits(lower, _DRIVE))
        trend += min(24.0, 8.0 * _hits(lower, _DRIVE))
    elif genre == "tutorial":
        value += min(22.0, 5.0 * _hits(lower, _STEPS))
        hook += 8 if re.search(r"\bhow (?:to|you|i)\b", lower[:160]) else 0
    else:
        return cand
    return cand.with_scores(hook=_clamp(hook), flow=_clamp(flow), value=_clamp(value), trend=_clamp(trend))


# --------------------------------------------------------------------------- #
# Candidate generation
# --------------------------------------------------------------------------- #


def _text_of(segments: Sequence[Segment]) -> str:
    return " ".join(s.text.strip() for s in segments if s.text.strip())


def _title_from(text: str, max_chars: int = 62) -> str:
    spoken = [w.lower() for w in _TITLE_WORD.findall(text)]
    words = spoken[:10]
    while words and words[0] in STOPWORDS:
        words.pop(0)
    if not words:
        words = spoken[:6]
    title = " ".join(words).strip()
    if not title:
        return "Untitled clip"
    return title[:max_chars].rstrip(" ,;:-").capitalize()


def _headline_from(text: str, max_chars: int = 46) -> str:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if not sentences:
        return _title_from(text, max_chars).upper()
    best = max(
        sentences[:6],
        key=lambda s: sum(1 for w in _words_of(s) if w in PUNCH) * 2 + s.count("?") + len(_words_of(s)) * 0.1,
    )
    out = best.strip()
    if len(out) > max_chars:
        cut = out[:max_chars].rsplit(" ", 1)[0]
        out = cut or out[:max_chars]
    return out.rstrip(" ,;:-.!?").upper()


def _rationale(c: Candidate) -> str:
    bits: list[str] = []
    if c.hook >= 70:
        bits.append("opens on a line that stops a scroll")
    elif c.hook >= 55:
        bits.append("solid opening line")
    if c.value >= 70:
        bits.append("dense with concrete detail")
    elif c.value >= 55:
        bits.append("carries a clear point")
    if c.flow >= 70:
        bits.append("speech rate sits in the sweet spot")
    elif c.flow < 45:
        bits.append("pacing is uneven")
    if c.trend >= 65:
        bits.append("wording reads as high-engagement")
    if not bits:
        bits.append("best available window in this stretch")
    return "; ".join(bits).capitalize() + "."


def _windows(segments: Sequence[Segment], opts: ProjectOptions) -> list[tuple[int, int, int, int]]:
    """(first_index, last_index, start_ms, end_ms) over segment spans."""
    out: list[tuple[int, int, int, int]] = []
    n = len(segments)
    for i in range(n):
        for j in range(i, n):
            start = segments[i].start_ms
            end = segments[j].end_ms
            span = end - start
            if span < opts.min_duration_ms:
                continue
            if span > opts.max_duration_ms:
                break
            if j > i and segments[j].start_ms - segments[j - 1].end_ms > 2200:
                break  # a long silence is a natural end, not a seam to cross
            out.append((i, j, start, end))
    return out


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> float:
    lo = max(a[0], b[0])
    hi = min(a[1], b[1])
    if hi <= lo:
        return 0.0
    return (hi - lo) / max(1, min(a[1] - a[0], b[1] - b[0]))


def _iou(a: tuple[int, int], b: tuple[int, int]) -> float:
    """Intersection over union of two millisecond intervals."""
    lo = max(a[0], b[0])
    hi = min(a[1], b[1])
    inter = max(0, hi - lo)
    union = max(1, (a[1] - a[0]) + (b[1] - b[0]) - inter)
    return inter / union


def dedup_candidates(
    candidates: Sequence[Candidate], *, iou_threshold: float = 0.6
) -> list[Candidate]:
    """Drop near-duplicate candidates, keeping the highest-scoring one."""
    ordered = sorted(candidates, key=lambda c: (-c.score, c.start_ms))
    kept: list[Candidate] = []
    for cand in ordered:
        if any(
            _iou((cand.start_ms, cand.end_ms), (k.start_ms, k.end_ms)) >= iou_threshold
            for k in kept
        ):
            continue
        kept.append(cand)
    kept.sort(key=lambda c: c.start_ms)
    return kept


def _select(candidates: Sequence[Candidate], count: int, max_overlap: float = 0.22) -> list[Candidate]:
    ranked = sorted(candidates, key=lambda c: (-c.score, c.start_ms))
    chosen: list[Candidate] = []
    for cand in ranked:
        if len(chosen) >= count:
            break
        if any(_overlap((cand.start_ms, cand.end_ms), (c.start_ms, c.end_ms)) > max_overlap for c in chosen):
            continue
        chosen.append(cand)
    chosen.sort(key=lambda c: c.start_ms)
    return chosen


def _from_transcript(
    transcript: Transcript,
    env: Envelope | None,
    opts: ProjectOptions,
    count: int,
) -> list[Candidate]:
    segments = list(transcript.segments) or segment_words(transcript.words)
    if not segments:
        return []

    words = list(transcript.words)
    total_words = max(1, len(words))

    out: list[Candidate] = []
    for i, j, start, end in _windows(segments, opts):
        window_segments = segments[i : j + 1]
        text = _text_of(window_segments)
        if len(text) < 24:
            continue
        word_count = sum(len(_words_of(s.text)) for s in window_segments)
        if word_count < 6:
            continue
        span = end - start
        # Guard the ends of a *long* source: intros and outros are rarely the
        # clip. Proportional guards are wrong on short sources — on a 24 s
        # transcript a 1 % guard excludes the last 240 ms, which is the final
        # sentence, so the window that ends on the punchline could never be
        # selected. Below three minutes there is no intro to skip.
        duration = transcript.duration_ms
        if duration >= 180_000:
            head = min(4_000, duration * 0.02)
            tail = min(6_000, duration * 0.02)
            if start < head or end > duration - tail:
                continue

        hook = score_hook(text, env, start, min(end, start + 4000))
        flow = score_flow(text, word_count, span, len(window_segments), env, start, end)
        value = score_value(text, word_count, span)
        trend = score_trend(text)
        cand = Candidate(
            start_ms=start,
            end_ms=end,
            hook=hook,
            flow=flow,
            value=value,
            trend=trend,
            title=_title_from(text),
            headline=_headline_from(text),
            rationale="",
            text=text,
        )
        cand = for_genre(cand, opts.genre)
        out.append(replace(cand, rationale=_rationale(cand)))

    return _select(out, count=max(count * 6, 12))


def _from_energy(env: Envelope, opts: ProjectOptions, count: int) -> list[Candidate]:
    """No transcript at all: rank loud, sustained windows and say so honestly."""
    if not env.values:
        return []
    window_ms = int((opts.min_duration_ms + opts.max_duration_ms) / 2)
    window_ms = max(opts.min_duration_ms, min(opts.max_duration_ms, window_ms))
    wins = loudest_windows(env, count=max(count * 3, 9), window_ms=window_ms)
    if not wins:
        return []
    floor = env.quantile(0.25)
    ceiling = env.quantile(0.95)
    out: list[Candidate] = []
    for start, end, db in wins:
        energy = _pct(db - floor, 0.0, max(1.0, ceiling - floor))
        # Without words there is no hook to judge; low-confidence by construction.
        hook = 26.0 + energy * 22.0
        flow = 34.0 + energy * 28.0
        value = 24.0 + energy * 18.0
        trend = 14.0 + energy * 12.0
        cand = Candidate(
            start_ms=max(0, start),
            end_ms=end,
            hook=hook,
            flow=flow,
            value=value,
            trend=trend,
            title=f"Loud stretch at {_mmss(start)}",
            headline=f"{_mmss(start)} — {_mmss(end)}",
            rationale="No speech was found here, so this part was picked because its sound is the loudest.",
        )
        out.append(cand)
    return _select(out, count=count)


def _mmss(ms: int) -> str:
    total = max(0, ms) // 1000
    m, s = divmod(total, 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


# --------------------------------------------------------------------------- #
# Model refinement
# --------------------------------------------------------------------------- #


def refine_with_model(
    candidates: Sequence[Candidate],
    gateway: Any,
    *,
    count: int,
    genre: str = "auto",
) -> list[Candidate]:
    """Rescore the shortlist with a model. Any failure returns the input unchanged."""
    if not candidates:
        return list(candidates)

    limit = min(len(candidates), 24)
    payload = [
        {
            "i": idx,
            "t": c.text[:420],
            "dur": round(c.duration_ms / 1000, 1),
        }
        for idx, c in enumerate(candidates[:limit])
    ]
    system = (
        "You rank short-form video clips cut from a long recording. "
        "Score each candidate on four axes from 0 to 99: "
        "hook (does the first line stop a scroll), flow (pacing and completeness), "
        "value (concrete information or story payoff), trend (how well the wording "
        "matches what performs on TikTok, Reels and Shorts). "
        "Also return a title of at most 8 words, a headline of at most 6 words in "
        "capitals, and a one-sentence reason. "
        "Judge only the text given. Answer with a JSON array and nothing else: "
        '[{"i":0,"hook":0,"flow":0,"value":0,"trend":0,"title":"","headline":"","why":""}]'
    )
    if genre in GENRE_ADVICE:
        system = f"{system} {GENRE_ADVICE[genre]}"
    user = f"Rank these {len(payload)} candidates.\n{_json(payload)}"

    try:
        doc = gateway.complete_json(system=system, user=user, temperature=0.1, max_tokens=2600)
    except Exception:  # noqa: BLE001 - the heuristic result is already good enough
        return list(candidates)

    if isinstance(doc, dict):
        doc = doc.get("clips") or doc.get("results") or doc.get("items") or []
    if not isinstance(doc, list):
        return list(candidates)

    merged: list[Candidate] = []
    by_index = {idx: c for idx, c in enumerate(candidates)}
    touched: set[int] = set()

    for row in doc:
        if not isinstance(row, dict):
            continue
        try:
            idx = int(row.get("i", row.get("index", -1)))
        except (TypeError, ValueError):
            continue
        base = by_index.get(idx)
        if base is None or idx in touched:
            continue
        touched.add(idx)

        def num(key: str, fallback: float) -> float:
            try:
                v = float(row.get(key, fallback))
            except (TypeError, ValueError):
                return fallback
            return max(0.0, min(99.0, v))

        title = str(row.get("title") or base.title).strip()[:70] or base.title
        headline = str(row.get("headline") or base.headline).strip()[:60] or base.headline
        why = str(row.get("why") or "").strip()[:200]
        merged.append(
            replace(
                base,
                hook=num("hook", base.hook),
                flow=num("flow", base.flow),
                value=num("value", base.value),
                trend=num("trend", base.trend),
                title=title,
                headline=headline.upper() if headline else base.headline,
                rationale=(why or base.rationale),
            )
        )

    for idx, cand in by_index.items():
        if idx not in touched:
            merged.append(cand)

    return _select(merged, count=count)


def _json(value: Any) -> str:
    from twistclip.domain.models import canonical_json

    return canonical_json(value)


def snap_start_ms(words: Sequence[Word], ms: int) -> int:
    """Snap a millisecond value to the nearest word start."""
    if not words:
        return ms
    ordered = sorted(words, key=lambda w: w.start_ms)
    starts = [w.start_ms for w in ordered]
    idx = bisect.bisect_left(starts, ms)
    cand = []
    if idx < len(starts):
        cand.append(idx)
    if idx > 0:
        cand.append(idx - 1)
    if not cand:
        return ms
    best = min(cand, key=lambda i: abs(starts[i] - ms))
    return int(ordered[best].start_ms)


def snap_end_ms(words: Sequence[Word], ms: int) -> int:
    """Snap a millisecond value to the nearest word end."""
    if not words:
        return ms
    ordered = sorted(words, key=lambda w: w.end_ms)
    ends = [w.end_ms for w in ordered]
    idx = bisect.bisect_left(ends, ms)
    cand = []
    if idx < len(ends):
        cand.append(idx)
    if idx > 0:
        cand.append(idx - 1)
    if not cand:
        return ms
    best = min(cand, key=lambda i: abs(ends[i] - ms))
    return int(ordered[best].end_ms)


def snap_candidate(
    candidate: "Candidate",
    words: Sequence[Word],
    *,
    min_duration_ms: int | None = None,
    max_duration_ms: int | None = None,
) -> "Candidate":
    """Snap a candidate's boundaries to word ends so no cut lands mid-word.

    Snapped boundaries are clamped to the original candidate bounds so the
    clip cannot extend past (or collapse inside) the candidate window; when
    min/max durations are supplied the result is also kept inside them.
    """
    if not words:
        return candidate
    new_start = snap_start_ms(words, candidate.start_ms)
    new_end = snap_end_ms(words, candidate.end_ms)
    # Clamp to the original candidate bounds so we never extend the window.
    new_start = max(candidate.start_ms, min(new_start, candidate.end_ms))
    new_end = max(candidate.start_ms, min(new_end, candidate.end_ms))
    # Enforce min/max durations when provided.
    if min_duration_ms is not None and new_end - new_start < min_duration_ms:
        # Try to recover by extending the end, without leaving the bounds.
        new_end = min(candidate.end_ms, new_start + min_duration_ms)
        if new_end - new_start < min_duration_ms:
            new_start = max(candidate.start_ms, new_end - min_duration_ms)
    if max_duration_ms is not None and new_end - new_start > max_duration_ms:
        new_end = new_start + max_duration_ms
        if new_end > candidate.end_ms:
            new_end = candidate.end_ms
            new_start = max(candidate.start_ms, new_end - max_duration_ms)
    if new_end <= new_start:
        return candidate
    return replace(candidate, start_ms=new_start, end_ms=new_end)


def snap_candidates(
    candidates: Sequence["Candidate"],
    words: Sequence[Word],
    *,
    min_duration_ms: int | None = None,
    max_duration_ms: int | None = None,
) -> list["Candidate"]:
    return [
        snap_candidate(
            c, words, min_duration_ms=min_duration_ms, max_duration_ms=max_duration_ms
        )
        for c in candidates
    ]


def inside_source(candidates: Sequence[Candidate], duration_ms: int) -> list[Candidate]:
    """End every window by the end of the video.

    The sound is measured in steps and often runs a moment longer than the picture,
    so a window at the end can stick out. An export would refuse such a clip.
    """
    if duration_ms <= 0:
        return list(candidates)
    cut = [replace(c, end_ms=min(c.end_ms, duration_ms)) for c in candidates]
    return [c for c in cut if c.end_ms - c.start_ms >= 250]


# Backwards/alternate names for callers and tests.
snap_ms = snap_start_ms
snap_to_word = snap_candidate
snap_boundaries = snap_candidates
snap_to_words = snap_candidates


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def select_clips(
    *,
    transcript: Transcript,
    env: Envelope | None,
    options: ProjectOptions,
    count: int,
    gateway: Any | None = None,
    analytics_boost_terms: set[str] | None = None,
) -> list[Candidate]:
    """Produce the ranked clip list. Never returns empty for a usable source."""
    usable = [s for s in transcript.segments if s.text.strip()]
    has_words = bool(transcript.words) or bool(usable)

    words = list(transcript.words)
    if has_words:
        ranked = _from_transcript(transcript, env, options, count)
        if ranked:
            if words:
                ranked = snap_candidates(
                    ranked,
                    words,
                    min_duration_ms=options.min_duration_ms,
                    max_duration_ms=options.max_duration_ms,
                )
            # "auto" uses the model when a key is saved, which is what the
            # reference does; "heuristic" stays deterministic on purpose.
            if options.scorer != "heuristic" and gateway is not None and getattr(gateway, "available", False):
                # Heuristic pre-filter: keep only the top candidates to cut LLM cost and time.
                ranked = sorted(ranked, key=lambda c: -c.score)[: max(count * 3, count)]
                ranked = refine_with_model(ranked, gateway, count=count, genre=options.genre)
            # Analytics feedback loop: nudge candidates that echo high-performing clips.
            if analytics_boost_terms:
                terms = {t.lower() for t in analytics_boost_terms if t}
                boosted = []
                for c in ranked:
                    low = (c.text or "").lower()
                    if any(t in low for t in terms):
                        boosted.append(c.with_scores(value=min(100.0, c.value + 6.0)))
                    else:
                        boosted.append(c)
                ranked = boosted
            ranked = dedup_candidates(ranked)
            final = _select(ranked, count=count)[:count]
            if words:
                final = snap_candidates(
                    final,
                    words,
                    min_duration_ms=options.min_duration_ms,
                    max_duration_ms=options.max_duration_ms,
                )
            return final

    if env is not None and len(env):
        return _from_energy(env, options, count)[:count]

    return []
