"""Energy analysis over the audio track.

Decoding to raw PCM and computing RMS in pure Python keeps the heuristic scorer
dependency-free: the product must work on a machine with nothing installed but
ffmpeg. The decode is *streamed* and the sample rate is deliberately low, so a
three-hour source costs a few megabytes of memory and about a second of work
rather than a 200 MB buffer.
"""

from __future__ import annotations

import array
import math
import operator
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from twistclip.domain.errors import MediaError
from twistclip.media import ffmpeg

# 4 kHz mono is enough resolution for a loudness envelope: speech RMS is
# dominated by energy below 1 kHz, and the low rate keeps the Python loop short.
DECODE_RATE = 4000
SAMPLE_BYTES = 2  # s16le
READ_BLOCK = 1 << 16


@dataclass(frozen=True, slots=True)
class Envelope:
    """Root-mean-square loudness per hop, in dBFS, plus the hop size."""

    values: list[float]
    hop_ms: int
    start_ms: int

    def __len__(self) -> int:
        return len(self.values)

    def at(self, t_ms: int) -> float:
        """dBFS at an absolute time; -90 when outside the analysed span."""
        idx = (t_ms - self.start_ms) // self.hop_ms
        if idx < 0 or idx >= len(self.values):
            return -90.0
        return self.values[idx]

    def mean_between(self, start_ms: int, end_ms: int) -> float:
        lo = max(0, (start_ms - self.start_ms) // self.hop_ms)
        hi = min(len(self.values), max(lo + 1, (end_ms - self.start_ms) // self.hop_ms))
        window = self.values[lo:hi]
        if not window:
            return -90.0
        # Average in linear power, report in dB: averaging dB values over-weights silence.
        power = sum(10 ** (v / 10.0) for v in window) / len(window)
        return 10.0 * math.log10(max(power, 1e-12))

    def peak_between(self, start_ms: int, end_ms: int) -> float:
        lo = max(0, (start_ms - self.start_ms) // self.hop_ms)
        hi = min(len(self.values), max(lo + 1, (end_ms - self.start_ms) // self.hop_ms))
        window = self.values[lo:hi]
        return max(window) if window else -90.0

    def quantile(self, q: float) -> float:
        if not self.values:
            return -90.0
        ordered = sorted(self.values)
        idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
        return ordered[idx]

    def normalised(self, start_ms: int, end_ms: int) -> float:
        """0..1 position of this span's mean loudness between the 10th and 95th percentile."""
        mean = self.mean_between(start_ms, end_ms)
        lo = self.quantile(0.10)
        hi = self.quantile(0.95)
        if hi <= lo:
            return 0.5
        return max(0.0, min(1.0, (mean - lo) / (hi - lo)))


def _decode_args(path: str | Path, start_ms: int, end_ms: int | None) -> list[str]:
    args = ["-v", "error", "-nostdin"]
    if start_ms > 0:
        args += ["-ss", f"{start_ms / 1000:.3f}"]
    args += [
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(DECODE_RATE),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
    ]
    if end_ms is not None and end_ms > start_ms:
        args += ["-t", f"{(end_ms - start_ms) / 1000:.3f}"]
    args += ["-"]
    return args


def envelope(
    path: str | Path,
    *,
    start_ms: int = 0,
    end_ms: int | None = None,
    hop_ms: int = 250,
) -> Envelope:
    """Decode the audio track and return one dBFS value per hop.

    Raises ``MediaError`` only when ffmpeg itself fails; a source with no audio
    stream yields an empty envelope, which callers treat as "no energy data"
    rather than as an error.
    """
    binary = ffmpeg.MediaBinaries().require_ffmpeg()
    argv = [binary, *_decode_args(path, start_ms, end_ms)]

    hop_samples = max(1, int(DECODE_RATE * hop_ms / 1000))
    values: list[float] = []
    acc = 0
    count = 0
    carry = b""
    swap = sys.byteorder == "big"

    try:
        proc = subprocess.Popen(  # noqa: S603 - argv list, no shell
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise MediaError(f"ffmpeg could not be started: {exc}", code="binary_missing") from exc

    assert proc.stdout is not None
    try:
        while True:
            block = proc.stdout.read(READ_BLOCK)
            if not block:
                break
            buf = carry + block if carry else block
            usable = len(buf) - (len(buf) % SAMPLE_BYTES)
            carry = buf[usable:]
            if not usable:
                continue
            chunk = array.array("h")
            chunk.frombytes(buf[:usable])
            if swap:  # pragma: no cover - x86/arm64 hosts are little-endian
                chunk.byteswap()

            i = 0
            total = len(chunk)
            while i < total:
                take = min(hop_samples - count, total - i)
                piece = chunk[i : i + take]
                acc += sum(map(operator.mul, piece, piece))
                count += take
                i += take
                if count >= hop_samples:
                    rms = math.sqrt(acc / count)
                    values.append(20.0 * math.log10(max(rms / 32768.0, 1e-9)))
                    acc = 0
                    count = 0
    finally:
        try:
            proc.stdout.close()
        except OSError:
            pass

    stderr = b""
    if proc.stderr is not None:
        stderr = proc.stderr.read()
        proc.stderr.close()
    code = proc.wait()

    if count > 0:
        rms = math.sqrt(acc / count)
        values.append(20.0 * math.log10(max(rms / 32768.0, 1e-9)))

    if code != 0 and not values:
        tail = stderr.decode("utf-8", "replace").strip().splitlines()
        raise MediaError(
            f"ffmpeg could not decode audio: {tail[-1] if tail else f'exit {code}'}",
            code="audio_decode_failed",
            detail="\n".join(tail[-8:]),
        )

    return Envelope(values=values, hop_ms=hop_ms, start_ms=start_ms)


def silence_spans(
    env: Envelope,
    *,
    threshold_db: float = -38.0,
    min_ms: int = 350,
) -> list[tuple[int, int]]:
    """Spans quieter than the threshold for at least ``min_ms``."""
    spans: list[tuple[int, int]] = []
    run_start: int | None = None
    min_hops = max(1, min_ms // env.hop_ms)

    for i, value in enumerate(env.values):
        quiet = value < threshold_db
        if quiet and run_start is None:
            run_start = i
        elif not quiet and run_start is not None:
            if i - run_start >= min_hops:
                spans.append((env.start_ms + run_start * env.hop_ms, env.start_ms + i * env.hop_ms))
            run_start = None
    if run_start is not None and len(env.values) - run_start >= min_hops:
        spans.append((env.start_ms + run_start * env.hop_ms, env.start_ms + len(env.values) * env.hop_ms))
    return spans


def speech_mask(env: Envelope, *, threshold_db: float = -40.0) -> list[bool]:
    return [v >= threshold_db for v in env.values]


def loudest_windows(env: Envelope, *, count: int, window_ms: int) -> list[tuple[int, int, float]]:
    """The ``count`` highest-energy non-overlapping windows.

    This is layer L0 of the selector: a cheap, deterministic shortlist that gives
    the judge something sane to look at, and that still produces usable clips
    when no transcript exists at all.
    """
    if not env.values:
        return []
    span = max(1, window_ms // env.hop_ms)
    if span >= len(env.values):
        return [(env.start_ms, env.start_ms + len(env.values) * env.hop_ms, env.quantile(0.9))]

    scored: list[tuple[float, int]] = []
    step = max(1, span // 2)
    for i in range(0, len(env.values) - span + 1, step):
        window = env.values[i : i + span]
        power = sum(10 ** (v / 10.0) for v in window) / len(window)
        scored.append((10.0 * math.log10(max(power, 1e-12)), i))
    # Equally loud parts differ by a hair from one ffmpeg to the next. Rounding keeps
    # the choice the same on every computer.
    scored.sort(key=lambda x: (round(x[0], 1), x[1]), reverse=True)

    chosen: list[tuple[int, int, float]] = []
    used: list[tuple[int, int]] = []
    for db, i in scored:
        lo, hi = i, i + span
        if any(not (hi <= a or lo >= b) for a, b in used):
            continue
        used.append((lo, hi))
        chosen.append((env.start_ms + lo * env.hop_ms, env.start_ms + hi * env.hop_ms, db))
        if len(chosen) >= count:
            break
    chosen.sort(key=lambda x: x[0])
    return chosen


def require_audio(path: str | Path) -> None:
    from twistclip.media.probe import probe

    if not probe(path).get("has_audio"):
        raise MediaError(
            "This file has no audio track, so it cannot be transcribed or scored on speech.",
            code="no_audio_stream",
        )
