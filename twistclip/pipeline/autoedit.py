"""Auto-edit helpers: pure functions, no I/O, testable without ffmpeg.

Ported from Oclip's autoedit.mjs. Turns Whisper word timings into a cut list and
an ffmpeg filter graph.
"""

from __future__ import annotations

from typing import Iterable

FILLERS = {
    "um", "umm", "uh", "uhh", "uhm", "er", "erm", "ah", "ahh",
    "hmm", "hm", "mm", "mmm", "mhm", "eh", "huh",
}


def is_filler(word: str) -> bool:
    return word.lower().strip(".,!?;:\"'()[]").strip() in FILLERS or (
        word.lower().strip(".,!?;:\"'()[]").strip().strip(".,!?") in FILLERS
    )


# simpler robust version:
def _clean(w: str) -> str:
    return "".join(ch for ch in w.lower() if ch.isalpha())


def is_filler_clean(word: str) -> bool:
    return _clean(word) in FILLERS


# replace is_filler with clean version
is_filler = is_filler_clean  # type: ignore


def plan_keep(
    words: list[dict],
    duration: float,
    *,
    silence: bool = False,
    fillers: bool = False,
    min_gap: float = 0.7,
    pad: float = 0.18,
) -> list[tuple[float, float]]:
    """Return list of [start, end] segments to KEEP."""
    cuts: list[list[float]] = []
    spoken: list[dict] = []
    for w in words:
        if fillers and is_filler(w["w"] if "w" in w else w.get("text", "")):
            s = max(0.0, float(w.get("s", w.get("start", 0))) - 0.02)
            e = float(w.get("e", w.get("end", 0))) + 0.02
            cuts.append([s, e])
            continue
        spoken.append(w)

    if silence and spoken:
        def gs(x):
            return float(x.get("s", x.get("start", 0)))
        def ge(x):
            return float(x.get("e", x.get("end", 0)))
        lead = gs(spoken[0])
        if lead > min_gap:
            cuts.append([0.0, gs(spoken[0]) - pad])
        for i in range(1, len(spoken)):
            a = ge(spoken[i - 1])
            b = gs(spoken[i])
            if b - a > min_gap:
                cuts.append([a + pad, b - pad])
        tail = duration - ge(spoken[-1])
        if tail > min_gap:
            cuts.append([ge(spoken[-1]) + pad, duration])

    cuts.sort(key=lambda c: c[0])
    merged: list[list[float]] = []
    for c in cuts:
        if c[1] <= c[0]:
            continue
        last = merged[-1] if merged else None
        if last and c[0] <= last[1] + 0.01:
            last[1] = max(last[1], c[1])
        else:
            merged.append([c[0], c[1]])

    keep: list[tuple[float, float]] = []
    at = 0.0
    for s, e in merged:
        if s - at >= 0.15:
            keep.append((max(0.0, at), min(duration, s)))
        at = max(at, e)
    if duration - at >= 0.15:
        keep.append((max(0.0, at), min(duration, duration)))
    return [(round(s, 3), round(e, 3)) for s, e in keep]


def total(keep: Iterable[tuple[float, float]]) -> float:
    return sum(e - s for s, e in keep)


def mapper(keep: list[tuple[float, float]]):
    offs: list[float] = []
    acc = 0.0
    for s, e in keep:
        offs.append(acc)
        acc += e - s

    def _map(t: float):
        for i, (s, e) in enumerate(keep):
            if t >= s - 1e-6 and t <= e + 1e-6:
                return offs[i] + (t - s)
        return None

    return _map


def remap_words(words: list[dict], keep: list[tuple[float, float]], fillers: bool) -> list[dict]:
    m = mapper(keep)
    out: list[dict] = []
    for w in words:
        text = w.get("w", w.get("text", ""))
        if fillers and is_filler(text):
            continue
        s = w.get("s", w.get("start", 0))
        e = w.get("e", w.get("end", 0))
        ns = m(float(s))
        ne = m(float(e) - 0.001)
        if ns is None or ne is None:
            continue
        out.append({"w": text, "s": round(ns, 2), "e": round(max(ns + 0.05, ne), 2)})
    return out


def build_filter(keep: list[tuple[float, float]], has_audio: bool, vf: str = "null", af: str = "") -> str:
    n = len(keep)
    parts: list[str] = []
    for i, (s, e) in enumerate(keep):
        parts.append(f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS[v{i}]")
        if has_audio:
            parts.append(
                f"[0:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS,"
                f"afade=t=in:d=0.015,afade=t=out:st={max(0.0, round(e - s - 0.015, 3))}:d=0.015[a{i}]"
            )
    ins = "".join(f"[v{i}]" + (f"[a{i}]" if has_audio else "") for i in range(n))
    parts.append(f"{ins}concat=n={n}:v=1:a={1 if has_audio else 0}[jv]" + ("[ja]" if has_audio else ""))
    parts.append(f"[jv]{vf}[v]")
    if has_audio:
        parts.append(f"[ja]{af or 'anull'}[a]")
    return ";\n".join(parts)


CLEAN_AUDIO = "highpass=f=70,afftdn=nf=-25,loudnorm=I=-16:TP=-1.5:LRA=11"
CLEAN_AUDIO_FILTER = CLEAN_AUDIO
