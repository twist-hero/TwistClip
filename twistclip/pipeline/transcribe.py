"""Transcript acquisition.

Three backends, tried in the order the operator asked for:

``sidecar``
    A ``.srt`` / ``.vtt`` / ``.json`` next to the media file. This is the path
    that makes the product usable with zero downloads and zero keys, and it is
    how a studio that already has transcripts avoids paying for ASR twice.

``faster-whisper``
    A local CTranslate2 engine. Imported lazily; if the wheel is not installed
    the backend reports unavailable instead of exploding. ~0.10x realtime on a
    mid-range GPU, which is the whole commercial argument for owning inference.

``none``
    Return an empty transcript. The scorer falls back to the audio-energy path
    and still produces clips.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from collections import Counter
import re
import tempfile
import threading
import time
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from twistclip import settings
from twistclip.domain.errors import MediaError
from twistclip.domain.models import Segment, Transcript, Word
from twistclip.media import ffmpeg as ffmpeg_bin

log = logging.getLogger("twistclip")

GROQ_CHUNK_S = 600
GROQ_TIMEOUT_S = 300

# Local speech defaults tuned for first-run friends: the base model is ~3x
# smaller/faster than small, no audio filter chain is applied before decoding,
# and beam search is off so captions appear in a reasonable time on CPU.
DEFAULT_ASR_MODEL = "base"
DEFAULT_ASR_BEAM = "1"
DEFAULT_ASR_PREPROCESS = ""
DEFAULT_ASR_DECODE_TIMEOUT_S = 300.0
DEFAULT_ASR_LOAD_TIMEOUT_S = 300.0
DEFAULT_ASR_TIMEOUT_S = 1800.0
DEFAULT_HF_DOWNLOAD_TIMEOUT_S = 20.0


class _AsrTimeout(RuntimeError):
    """A local speech step exceeded its time budget."""


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return float(default)
    return value if value > 0 else float(default)


# WebVTT allows the hours field to be omitted (``MM:SS.mmm``); SRT always has it.
TIMESTAMP = re.compile(
    r"(?:(\d{1,3}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})"
    r"\s*-->\s*"
    r"(?:(\d{1,3}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})"
)
TAGS = re.compile(r"<[^>]+>|\{[^}]*\}")
SIDECAR_SUFFIXES = (".srt", ".vtt", ".json")

SENTENCE_END = ".!?…。！？؟।"
CLAUSE_END = ",;:—–"


@dataclass(frozen=True, slots=True)
class Cue:
    start_ms: int
    end_ms: int
    text: str


def _ms(h: str | None, m: str, s: str, frac: str) -> int:
    digits = (frac + "000")[:3]
    hours = int(h) if h else 0
    return ((hours * 3600 + int(m) * 60 + int(s)) * 1000) + int(digits)


def parse_cues(text: str) -> list[Cue]:
    """Parse SRT or WebVTT into cues. Tolerates missing indices and both separators."""
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    lines = body.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        match = TIMESTAMP.search(line)
        if not match:
            i += 1
            continue
        start = _ms(*match.group(1, 2, 3, 4))
        end = _ms(*match.group(5, 6, 7, 8))
        i += 1
        collected: list[str] = []
        while i < len(lines) and lines[i].strip():
            collected.append(lines[i].strip())
            i += 1
        text = TAGS.sub("", " ".join(collected)).strip()
        if text and end >= start:
            cues.append(Cue(start_ms=start, end_ms=max(end, start + 200), text=text))
        i += 1
    return cues


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"\s+", text.strip()) if t and not set(t) <= {"-", "—", "–"}]


def cue_to_words(cue: Cue) -> list[Word]:
    """Spread a cue's span across its words by character weight.

    Word-level timing from a cue-level transcript is an estimate. Weighting by
    character count tracks speech rhythm better than a uniform split because
    long words are spoken longer, which is the same property the reference
    relies on when it spreads SRT cues.
    """
    tokens = _tokens(cue.text)
    if not tokens:
        return []
    weights = [max(1, len(re.sub(r"\W", "", t))) for t in tokens]
    total = sum(weights)
    span = max(1, cue.end_ms - cue.start_ms)
    out: list[Word] = []
    cursor = cue.start_ms
    for token, weight in zip(tokens, weights):
        dur = max(40, int(span * weight / total))
        end = min(cue.end_ms, cursor + dur)
        out.append(Word(text=token, start_ms=cursor, end_ms=max(cursor + 40, end)))
        cursor = end
    if out:
        out[-1] = Word(text=out[-1].text, start_ms=out[-1].start_ms, end_ms=cue.end_ms)
    return out


def words_from_cues(cues: Sequence[Cue]) -> tuple[list[Word], list[Segment]]:
    words: list[Word] = []
    segments: list[Segment] = []
    for idx, cue in enumerate(cues):
        cue_words = cue_to_words(cue)
        words.extend(cue_words)
        segments.append(
            Segment(text=cue.text, start_ms=cue.start_ms, end_ms=cue.end_ms, index=idx)
        )
    return words, segments


def segment_words(
    words: Sequence[Word],
    *,
    max_words: int = 18,
    gap_ms: int = 620,
) -> list[Segment]:
    """Group words into clause-sized segments using gaps and punctuation.

    Segment boundaries are what the candidate generator slides over, so they
    must land on natural speech breaks. Gaps and punctuation are the only two
    signals present in every transcript backend, so both are used.
    """
    segments: list[Segment] = []
    current: list[Word] = []

    def flush() -> None:
        if not current:
            return
        segments.append(
            Segment(
                text=" ".join(w.text for w in current),
                start_ms=current[0].start_ms,
                end_ms=current[-1].end_ms,
                index=len(segments),
                speaker=current[0].speaker,
            )
        )
        current.clear()

    for word in words:
        if current:
            gap = word.start_ms - current[-1].end_ms
            prev = current[-1].text
            if gap > gap_ms or (prev and prev[-1] in SENTENCE_END) or len(current) >= max_words:
                flush()
        current.append(word)
        if word.text and word.text[-1] in SENTENCE_END and len(current) >= 4:
            flush()
    flush()
    return segments


def _load_sidecar(media_path: Path) -> tuple[str, str, str, list[Cue]] | None:
    for suffix in SIDECAR_SUFFIXES:
        candidate = media_path.with_suffix(suffix)
        if not candidate.is_file():
            continue
        raw = candidate.read_text(encoding="utf-8", errors="replace")
        if suffix == ".json":
            try:
                doc = json.loads(raw)
            except json.JSONDecodeError:
                continue
            cues = _cues_from_json(doc)
            if cues:
                return ("sidecar-json", candidate.name, "1", cues)
            continue
        cues = parse_cues(raw)
        if cues:
            provider = "sidecar-vtt" if suffix == ".vtt" else "sidecar-srt"
            return (provider, candidate.name, "1", cues)
    return None


def _cues_from_json(doc: object) -> list[Cue]:
    """Accept the shapes that transcripts actually arrive in.

    ``{words:[{w,s,e}]}`` is the reference's own contract; ``[{word,start,end}]``
    is whisper's; ``{text,start_ms,end_ms}`` is what people hand-write. All three
    are accepted because rejecting a valid transcript is a worse failure than
    carrying three small adapters.
    """
    cues: list[Cue] = []
    words: list[dict] = []

    if isinstance(doc, dict):
        for key in ("words", "segments", "cues", "items"):
            value = doc.get(key)
            if isinstance(value, list) and value and isinstance(value[0], dict):
                words = value
                break
    elif isinstance(doc, list) and doc and isinstance(doc[0], dict):
        words = doc

    for item in words:
        text = item.get("w") or item.get("word") or item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        start = item.get("s", item.get("start_ms", item.get("start")))
        end = item.get("e", item.get("end_ms", item.get("end")))
        try:
            sf, ef = float(start), float(end)
        except (TypeError, ValueError):
            continue
        if ef > 10000 and sf > 1000:  # milliseconds
            sms, ems = int(sf), int(ef)
        else:  # seconds
            sms, ems = int(sf * 1000), int(ef * 1000)
        if ems <= sms:
            ems = sms + 120
        cues.append(Cue(start_ms=sms, end_ms=ems, text=text.strip()))
    return cues


def _av_version() -> str:
    """Installed PyAV version, read from metadata without importing the DLLs.

    Importing ``av`` here would load its C extensions into the long-lived server
    process; if the Settings installer later replaces PyAV with a pinned build
    the old modules can no longer be unloaded. Availability checks stay pure
    metadata lookups and the decoder is only imported when a job runs.
    """
    from importlib import metadata

    try:
        return str(metadata.version("av"))
    except metadata.PackageNotFoundError:
        return ""


def _av_compatible() -> bool:
    """PyAV 19 removed the ``metadata_errors`` argument faster-whisper needs.

    Treat an incompatible PyAV as "not installed" so the Settings button runs
    the pinned installer and repairs the environment in place.
    """
    raw = _av_version()
    if not raw:
        return False
    head = raw.split(".", 1)[0]
    try:
        return int(head) < 19
    except ValueError:
        # Unknown version scheme: assume compatible rather than hiding a
        # working install behind a version string we cannot parse.
        return True


def _patch_av_open() -> None:
    """Make PyAV 19 tolerate faster-whisper's ``metadata_errors`` kwarg.

    faster-whisper 1.x calls ``av.open(..., metadata_errors="ignore")``. PyAV 19
    removed that argument, which makes every local transcription fail with
    "open() got an unexpected keyword argument 'metadata_errors'". Dropping the
    keyword lets the same code run on any PyAV build, so local speech works
    regardless of the installed av version.
    """
    try:
        import av
    except Exception:  # noqa: BLE001
        return
    if getattr(av, "_twistclip_patched", False):
        return
    original = getattr(av, "open", None)
    if not callable(original):
        return
    def _open(*args, **kwargs):
        kwargs.pop("metadata_errors", None)
        return original(*args, **kwargs)
    try:
        av.open = _open
        av._twistclip_patched = True
    except Exception:  # noqa: BLE001
        pass


def _decode_audio_to_array(media_path: Path, *, timeout_s: float | None = None):
    """Decode ``media_path`` to a 16 kHz mono float32 array via ffmpeg.

    Bypasses PyAV entirely so local speech works even when the installed PyAV
    build is incompatible with faster-whisper's decoder. No loudness/denoise
    filter runs by default: ffmpeg's ``loudnorm,afftdn`` chain is CPU-heavy and
    can take longer than the transcription itself. Set TWISTCLIP_ASR_PREPROCESS
    to opt in. The subprocess is time-bounded so a stuck decode cannot leave the
    Transcript stage spinning forever.
    """
    import subprocess

    try:
        ffmpeg = ffmpeg_bin.MediaBinaries().require_ffmpeg()
    except Exception:  # noqa: BLE001
        ffmpeg = "ffmpeg"

    filters = os.environ.get("TWISTCLIP_ASR_PREPROCESS", DEFAULT_ASR_PREPROCESS).strip()
    if timeout_s is None:
        timeout_s = _env_float("TWISTCLIP_ASR_DECODE_TIMEOUT", DEFAULT_ASR_DECODE_TIMEOUT_S)
    cmd = [str(ffmpeg), "-nostdin", "-loglevel", "error", "-i", str(media_path), "-vn", "-ac", "1", "-ar", "16000"]
    if filters:
        cmd += ["-af", filters]
    cmd += ["-f", "s16le", "-"]

    def _run(argv: list[str]):
        try:
            return subprocess.run(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise _AsrTimeout(
                f"ffmpeg took longer than {int(timeout_s)} seconds to decode the audio."
            ) from exc
        except OSError as exc:
            raise RuntimeError(f"ffmpeg could not decode the audio: {exc}") from exc

    proc = _run(cmd)
    if (proc.returncode != 0 or not proc.stdout) and filters:
        # Fall back to decoding without preprocessing filters.
        cmd = [str(ffmpeg), "-nostdin", "-loglevel", "error", "-i", str(media_path), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
        proc = _run(cmd)
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError("ffmpeg could not decode the audio")
    import numpy as np  # type: ignore[import-not-found]

    audio = np.frombuffer(proc.stdout, dtype=np.int16).astype("float32") / 32768.0
    if audio.size == 0:
        raise RuntimeError("decoded audio is empty")
    return audio


# importlib.invalidate_caches() changes a cache shared by every thread: two page
# loads at the same moment could raise KeyError. Every caller takes this lock.
import_lock = threading.RLock()


def faster_whisper_available() -> bool:
    import importlib
    import importlib.util

    with import_lock:
        importlib.invalidate_caches()
        try:
            if importlib.util.find_spec("faster_whisper") is None:
                return False
        except (ImportError, ValueError):
            return False
    # Speech no longer depends on a compatible PyAV: audio is decoded through
    # ffmpeg and av.open is patched to tolerate removed kwargs.
    _patch_av_open()
    return True


@lru_cache(maxsize=1)
def cuda_ready() -> bool:
    """True when there is an NVIDIA card *and* the maths library the model needs on it.

    A card without that library is counted by ctranslate2 all the same. The first
    try then fails and the next one never returns, so the job would hang for good.
    """
    import ctypes

    try:
        import ctranslate2  # type: ignore[import-not-found]

        if ctranslate2.get_cuda_device_count() < 1:
            return False
        if os.name == "nt":
            ctypes.WinDLL("cublas64_12.dll", winmode=0)
        else:
            ctypes.CDLL("libcublas.so.12")
    except Exception:  # noqa: BLE001
        return False
    return True


@lru_cache(maxsize=4)
def _load_whisper_model(model_size: str, device: str, compute_type: str, cpu_threads: int):
    """Load (and cache) a faster-whisper model. Cached so repeat jobs skip loading."""
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]

    kwargs = {"device": device, "compute_type": compute_type}
    if cpu_threads > 0:
        kwargs["cpu_threads"] = cpu_threads
    return WhisperModel(model_size, **kwargs)


def _configure_hf_download_timeouts() -> None:
    """Bound stalled Hugging Face downloads so a first run cannot hang forever."""
    try:
        timeout = float(
            os.environ.setdefault(
                "HF_HUB_DOWNLOAD_TIMEOUT", str(int(DEFAULT_HF_DOWNLOAD_TIMEOUT_S))
            )
        )
    except (TypeError, ValueError):
        timeout = DEFAULT_HF_DOWNLOAD_TIMEOUT_S
        os.environ["HF_HUB_DOWNLOAD_TIMEOUT"] = str(int(timeout))
    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "10")
    try:
        import huggingface_hub.constants as hf_constants

        hf_constants.HF_HUB_DOWNLOAD_TIMEOUT = timeout
    except Exception:  # noqa: BLE001
        pass


def _load_whisper_model_with_timeout(
    model_size: str,
    device: str,
    compute_type: str,
    cpu_threads: int,
    timeout_s: float,
):
    """Load a model in a daemon thread so a stalled download does not hang a job."""
    result: dict[str, Any] = {}

    def _work() -> None:
        try:
            result["model"] = _load_whisper_model(
                model_size, device, compute_type, cpu_threads
            )
        except Exception as exc:  # noqa: BLE001
            result["error"] = exc

    worker = threading.Thread(target=_work, name="twistclip-asr-load", daemon=True)
    worker.start()
    worker.join(timeout=max(0.05, float(timeout_s)))
    if worker.is_alive():
        raise _AsrTimeout(
            f"The speech model '{model_size}' did not finish loading within "
            f"{int(timeout_s)} seconds. Check the internet connection, or set "
            "TWISTCLIP_ASR_MODEL to a smaller model such as tiny or base."
        )
    if "error" in result:
        raise result["error"]
    return result["model"]


def _is_repeated_phrase(text: str) -> bool:
    """True when ``text`` looks like a Whisper hallucination (repeated phrase)."""
    tokens = [t for t in text.lower().split() if t]
    if len(tokens) < 4:
        return False
    if len(set(tokens)) == 1:
        return True
    for n in (2, 3, 4):
        grams = [" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)]
        if any(count >= 3 for count in Counter(grams).values()):
            return True
    return False


def _transcribe_local(
    media_path: Path,
    *,
    language: str | None,
    model_size: str,
    device: str,
    compute_type: str,
    on_progress: Any = None,
    spell_words: str = "",
) -> tuple[list[Word], list[Segment], str]:
    _patch_av_open()
    _configure_hf_download_timeouts()

    def report(frac: float, message: str) -> None:
        if on_progress is not None:
            try:
                on_progress(frac, message)
            except Exception:  # noqa: BLE001
                pass

    cpu_threads = int(os.environ.get("TWISTCLIP_ASR_CPU_THREADS", "0"))
    report(0.01, f"Loading speech model ({model_size})")
    model = _load_whisper_model_with_timeout(
        model_size,
        device,
        compute_type,
        cpu_threads,
        _env_float("TWISTCLIP_ASR_LOAD_TIMEOUT", DEFAULT_ASR_LOAD_TIMEOUT_S),
    )

    # Decode through ffmpeg so a broken/incompatible PyAV cannot break local
    # speech. Fall back to the file path if decoding fails for other reasons.
    report(0.03, "Preparing audio")
    try:
        audio_input = _decode_audio_to_array(media_path)
    except _AsrTimeout:
        raise
    except Exception:  # noqa: BLE001
        audio_input = str(media_path)

    beam_size = max(
        1,
        int(os.environ.get("TWISTCLIP_ASR_BEAM", DEFAULT_ASR_BEAM) or DEFAULT_ASR_BEAM),
    )
    report(0.05, "Transcribing speech")
    segments_iter, info = model.transcribe(
        audio_input,
        language=language or None,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
        beam_size=beam_size,
        best_of=beam_size,
        condition_on_previous_text=False,
        **({"hotwords": spell_words} if spell_words else {}),
    )

    total_ms = _duration_ms(media_path) or 1
    total_s = max(1.0, total_ms / 1000.0)
    deadline = time.monotonic() + _env_float(
        "TWISTCLIP_ASR_TIMEOUT", DEFAULT_ASR_TIMEOUT_S
    )
    words: list[Word] = []
    segments: list[Segment] = []
    last_pct = -1
    for seg in segments_iter:
        if time.monotonic() > deadline:
            raise _AsrTimeout("Local transcription took too long and was stopped.")
        text = (seg.text or "").strip()
        no_speech = getattr(seg, "no_speech_prob", None)
        if no_speech is not None and float(no_speech) > 0.6:
            continue
        compression = getattr(seg, "compression_ratio", None)
        if compression is not None and float(compression) > 2.4:
            continue
        if _is_repeated_phrase(text):
            continue
        if not text:
            continue
        segments.append(
            Segment(
                text=text,
                start_ms=int(round(seg.start * 1000)),
                end_ms=int(round(seg.end * 1000)),
                index=len(segments),
            )
        )
        for w in getattr(seg, "words", None) or []:
            token = (w.word or "").strip()
            if not token:
                continue
            words.append(
                Word(
                    text=token,
                    start_ms=int(round(w.start * 1000)),
                    end_ms=int(round(max(w.end, w.start + 0.04) * 1000)),
                    confidence=float(getattr(w, "probability", 0.0) or 0.0) or None,
                )
            )
        frac = min(1.0, float(seg.end) / total_s)
        pct = min(99, max(1, int(frac * 100)))
        if pct != last_pct:
            last_pct = pct
            report(frac, f"Transcribing {pct}%")
    report(1.0, "Speech transcribed")
    return words, segments, getattr(info, "language", language or "en")


def groq_available() -> bool:
    """True when a Groq key is saved, so speech can become timed words."""
    return bool(settings.get().groq_api_key)


def _duration_ms(media_path: Path) -> int:
    try:
        proc = ffmpeg_bin.ffprobe(
            [
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(media_path),
            ]
        )
        return int(float(json.loads(proc.stdout or b"{}")["format"]["duration"]) * 1000)
    except (MediaError, KeyError, ValueError, TypeError, json.JSONDecodeError):
        return 0


def _multipart(fields: Sequence[tuple[str, str]], filename: str, data: bytes, mime: str) -> tuple[bytes, str]:
    boundary = f"----twistclip{uuid.uuid4().hex}"
    body = bytearray()
    for name, value in fields:
        clean_name = str(name).replace('"', "").replace("\r", "").replace("\n", "")
        clean_value = str(value).replace("\r", "").replace("\n", "")
        body += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{clean_name}"\r\n\r\n{clean_value}\r\n'
        ).encode("utf-8")
    body += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8")
    body += data
    body += f"\r\n--{boundary}--\r\n".encode("utf-8")
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def _groq_words(doc: dict) -> list[Word]:
    """Read the word timestamps Groq returns in verbose_json.

    Fall back to the segment list when a service omits words, because captions
    need word times. ``cue_to_words`` spreads a segment across its words.
    """
    words: list[Word] = []
    for item in doc.get("words") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("word") or item.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(item.get("start") or 0.0)
            end = float(item.get("end") if item.get("end") is not None else start + 0.2)
        except (TypeError, ValueError):
            continue
        words.append(
            Word(
                text=text,
                start_ms=max(0, int(start * 1000)),
                end_ms=max(int(start * 1000) + 40, int(end * 1000)),
            )
        )
    if words:
        return words
    for item in doc.get("segments") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(item.get("start") or 0.0)
            end = float(item.get("end") if item.get("end") is not None else start + 0.5)
        except (TypeError, ValueError):
            continue
        words.extend(
            cue_to_words(Cue(start_ms=int(start * 1000), end_ms=int(max(end, start + 0.2) * 1000), text=text))
        )
    return words


def _groq_request(data: bytes, language: str | None, spell_words: str = "") -> list[Word]:
    """One audio chunk to Groq Whisper. Raises RuntimeError with a short reason."""
    cfg = settings.get()
    fields = [
        ("model", cfg.stt_model),
        ("response_format", "verbose_json"),
        ("timestamp_granularities[]", "word"),
        ("timestamp_granularities[]", "segment"),
    ]
    if language and language not in {"auto", ""}:
        fields.append(("language", language))
    if spell_words:
        fields.append(("prompt", spell_words))
    body, content_type = _multipart(fields, "audio.m4a", data, "audio/mp4")
    try:
        base_url = settings.validate_endpoint(cfg.groq_base_url)
    except settings.SettingsError as exc:
        raise RuntimeError(f"The speech endpoint is not valid: {exc}") from exc
    request = urllib.request.Request(
        f"{base_url}/audio/transcriptions",
        data=body,
        headers={
            "authorization": f"Bearer {cfg.groq_api_key}",
            "content-type": content_type,
            "user-agent": "twistclip/0.1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=GROQ_TIMEOUT_S) as resp:
            doc = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200].replace("\n", " ")
        if exc.code == 401:
            raise RuntimeError("Groq rejected the key. Check it in Settings, AI setup.") from exc
        if exc.code == 429:
            raise RuntimeError("Groq is at its free limit for now. Try again later.") from exc
        raise RuntimeError(f"Groq answered HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Groq could not be reached: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Groq returned an answer that is not JSON.") from exc
    return _groq_words(doc if isinstance(doc, dict) else {})


def _groq_one_chunk(
    media_path: Path,
    folder: Path,
    idx: int,
    start_s: int,
    length_s: float,
    total_parts: int,
    language: str | None,
    spell_words: str = "",
) -> list[Word]:
    """Cut one audio slice and transcribe it. Raises on any failure so the caller can abort."""
    chunk = folder / f"audio{idx}.m4a"
    try:
        ffmpeg_bin.ffmpeg(
            [
                "-y",
                "-loglevel",
                "error",
                "-ss",
                str(start_s),
                "-t",
                str(length_s),
                "-i",
                str(media_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "aac",
                "-b:a",
                "48k",
                str(chunk),
            ],
            timeout=900,
        )
    except MediaError as exc:
        raise RuntimeError(f"the audio could not be cut: {exc}") from exc
    log.info("Groq: sending part %d of %d (%.0f s of audio)", idx + 1, total_parts, length_s)
    try:
        part = _groq_request(chunk.read_bytes(), language, spell_words)
    except RuntimeError as exc:
        raise RuntimeError(f"Groq: {exc}") from exc
    finally:
        try:
            chunk.unlink(missing_ok=True)
        except OSError:
            pass
    offset = start_s * 1000
    return [Word(text=w.text, start_ms=w.start_ms + offset, end_ms=w.end_ms + offset) for w in part]


def _transcribe_groq(
    media_path: Path, language: str | None, on_progress: Any = None, spell_words: str = ""
) -> tuple[list[Word], list[Segment]] | None:
    """Cut the audio into 10-minute parts and send them to Groq in parallel. Returns None on any failure."""
    total_ms = _duration_ms(media_path)
    if total_ms <= 0:
        log.warning("Groq: the length of the media could not be read, so speech was skipped")
        return None
    starts = list(range(0, math.ceil(total_ms / 1000), GROQ_CHUNK_S))
    chunks: list[tuple[int, int, float]] = []
    for idx, start_s in enumerate(starts):
        length_s = min(GROQ_CHUNK_S, (total_ms / 1000) - start_s)
        if length_s < 1:
            break
        chunks.append((idx, start_s, length_s))
    if not chunks:
        log.warning("Groq: the audio had no words in it")
        return None
    total_parts = len(chunks)
    words_by_idx: dict[int, list[Word]] = {}
    workers = min(3, len(chunks))
    with tempfile.TemporaryDirectory(prefix="twistclip-groq-") as folder:
        folder_path = Path(folder)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(
                    _groq_one_chunk,
                    media_path,
                    folder_path,
                    idx,
                    start_s,
                    length_s,
                    total_parts,
                    language,
                    spell_words,
                ): idx
                for idx, start_s, length_s in chunks
            }
            completed = 0
            for future in as_completed(futures):
                idx = futures[future]
                try:
                    words_by_idx[idx] = future.result()
                except RuntimeError as exc:
                    log.warning("Groq: %s", exc)
                    pool.shutdown(wait=False, cancel_futures=True)
                    return None
                completed += 1
                if on_progress is not None:
                    try:
                        frac = completed / max(1, total_parts)
                        on_progress(frac, f"Transcribed part {completed} of {total_parts}")
                    except Exception:  # noqa: BLE001
                        pass
    words: list[Word] = []
    for idx, _, _ in chunks:
        words.extend(words_by_idx.get(idx, []))
    if not words:
        log.warning("Groq: the audio had no words in it")
        return None
    return words, segment_words(words)


_NUMBER_TAIL = re.compile(r"[.,]\d|%")


def join_numbers(words: list[Word]) -> list[Word]:
    """Whisper cuts "$12,480" into "$12" and ",480", and "85%" into two. Put them together."""
    out: list[Word] = []
    for word in words:
        last = out[-1] if out else None
        if last and last.text[-1:].isdigit() and _NUMBER_TAIL.match(word.text) and word.start_ms - last.end_ms < 200:
            out[-1] = last.model_copy(update={"text": last.text + word.text, "end_ms": word.end_ms})
        else:
            out.append(word)
    return out


_TRANSCRIPT_CACHE_VERSION = "1"


def _file_sha256(path: Path) -> str:
    """Hash a file's bytes so the cache key changes when the file changes."""
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
    except OSError:
        h.update(str(path).encode("utf-8", "replace"))
    return h.hexdigest()


def _sidecar_sha256(media_path: Path) -> str:
    """Hash the sidecar transcript that would be used, if any."""
    for suffix in SIDECAR_SUFFIXES:
        candidate = media_path.with_suffix(suffix)
        if candidate.is_file():
            return _file_sha256(candidate)
    return ""


def _transcript_cache_key(
    media_path: Path,
    *,
    language: str | None = None,
    backend: str | None = None,
    model_size: str | None = None,
    device: str | None = None,
    compute: str | None = None,
    spell_words: str = "",
) -> str:
    """A stable key for the cached transcript of ``media_path``."""
    cfg = settings.get()
    context = {
        "v": _TRANSCRIPT_CACHE_VERSION,
        "media": _file_sha256(media_path),
        "sidecar": _sidecar_sha256(media_path),
        "language": language or "",
        "backend": backend or cfg.asr_backend or "auto",
        "asr_backend": cfg.asr_backend,
        "groq": bool(cfg.groq_api_key),
        "stt_model": cfg.stt_model,
        "asr_settings": "|".join(
            (
                model_size or os.environ.get("TWISTCLIP_ASR_MODEL", DEFAULT_ASR_MODEL),
                device or os.environ.get("TWISTCLIP_ASR_DEVICE", "auto"),
                compute or os.environ.get("TWISTCLIP_ASR_COMPUTE", ""),
            )
        ),
    }
    if spell_words:
        context["spell_words"] = spell_words
    return hashlib.sha256(json.dumps(context, sort_keys=True).encode("utf-8")).hexdigest()


def _transcript_cache_dir() -> Path:
    return settings.get().transcript_cache_dir


def _load_cached_transcript(key: str) -> Transcript | None:
    """Return the cached transcript, or None on a miss or bad payload."""
    path = _transcript_cache_dir() / f"{key}.json"
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict) or doc.get("version") != _TRANSCRIPT_CACHE_VERSION:
        return None
    payload = doc.get("transcript")
    if not isinstance(payload, dict):
        return None
    try:
        return Transcript.model_validate(payload)
    except Exception:  # noqa: BLE001 - a bad cache file is just a miss
        return None


def _store_cached_transcript(key: str, transcript: Transcript) -> None:
    """Store a transcript. Empty transcripts are never stored."""
    if not transcript.words:
        return
    cache_dir = _transcript_cache_dir()
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": _TRANSCRIPT_CACHE_VERSION,
            "transcript": transcript.model_dump(mode="json"),
        }
        (cache_dir / f"{key}.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )
    except OSError:
        pass


def transcribe(
    media_path: str | Path,
    *,
    language: str | None = None,
    backend: str | None = None,
    on_progress: Any = None,
    cache_only: bool = False,
    spell_words: str = "",
) -> Transcript:
    """Produce the best available transcript for ``media_path``. Never raises for absence.

    When ``cache_only`` is true, only a cached transcript is returned; no ASR
    runs and an empty transcript is returned on a cache miss. ``spell_words`` are
    names the speech model should know, so it writes them the right way.
    """
    spell_words = " ".join(spell_words.split())[:300]
    cfg = settings.get()
    path = Path(media_path)
    chosen = (backend or cfg.asr_backend or "auto").strip().lower()

    _model_size = os.environ.get("TWISTCLIP_ASR_MODEL", DEFAULT_ASR_MODEL)
    _device = os.environ.get("TWISTCLIP_ASR_DEVICE", "auto")
    if _device == "auto":
        _device = "cuda" if cuda_ready() else "cpu"
    _compute = os.environ.get(
        "TWISTCLIP_ASR_COMPUTE", "float16" if _device == "cuda" else "int8"
    )

    cache_key = _transcript_cache_key(
        path,
        language=language,
        backend=backend,
        model_size=_model_size,
        device=_device,
        compute=_compute,
        spell_words=spell_words,
    )
    cached = _load_cached_transcript(cache_key)
    if cached is not None:
        log.info("Transcript cache hit: %s", cache_key)
        if on_progress is not None:
            try:
                on_progress(1.0, "Transcript ready (cached)")
            except Exception:  # noqa: BLE001
                pass
        return cached
    if cache_only:
        return Transcript(language=language or "en", provider="none", model="none")
    log.info("Transcript cache miss: %s", cache_key)
    known = {"spell_words": spell_words} if spell_words else {}

    if chosen in {"auto", "sidecar"}:
        found = _load_sidecar(path)
        if found is not None:
            provider, model, version, cues = found
            words, segments = words_from_cues(cues)
            if on_progress is not None:
                try:
                    on_progress(1.0, "Transcript ready")
                except Exception:  # noqa: BLE001
                    pass
            _transcript = Transcript(
                language=language or "en",
                provider=provider,
                model=model,
                version=version,
                words=words,
                segments=segments,
            )
            _store_cached_transcript(cache_key, _transcript)
            return _transcript
        if chosen == "sidecar":
            return Transcript(language=language or "en", provider="none", model="none")

    if chosen in {"auto", "groq"} and cfg.groq_api_key:
        groq = _transcribe_groq(path, language, on_progress=on_progress, **known)
        if groq is not None:
            words, segments = groq
            words = join_numbers(words)
            log.info("Groq wrote %d words", len(words))
            _transcript = Transcript(
                language=language or "en",
                provider="groq",
                model=cfg.stt_model,
                version="1",
                words=words,
                segments=segments,
            )
            _store_cached_transcript(cache_key, _transcript)
            return _transcript

    if chosen in {"auto", "faster-whisper", "whisper"}:
        if faster_whisper_available():
            model_size = _model_size
            device = _device
            compute = _compute
            try:
                words, segments, lang = _transcribe_local(
                    path,
                    language=language,
                    model_size=model_size,
                    device=device,
                    compute_type=compute,
                    on_progress=on_progress,
                    **known,
                )
            except _AsrTimeout as exc:
                log.warning("faster-whisper timed out: %s", exc)
                return Transcript(language=language or "en", provider="none", model="none")
            except Exception as exc:  # noqa: BLE001 - a model failure must not fail the job
                log.warning("faster-whisper failed: %s", exc)
                if device == "cpu" and compute == "int8":
                    return Transcript(language=language or "en", provider="none", model="none")
                try:
                    words, segments, lang = _transcribe_local(
                        path,
                        language=language,
                        model_size=model_size,
                        device="cpu",  # a graphics card that failed once can hang on a second try
                        compute_type="int8",
                        on_progress=on_progress,
                        **known,
                    )
                except Exception as retry_exc:  # noqa: BLE001
                    log.warning("faster-whisper retry failed: %s", retry_exc)
                    return Transcript(language=language or "en", provider="none", model="none")
            if words:
                words = join_numbers(words)
                _transcript = Transcript(
                    language=lang or language or "en",
                    provider="faster-whisper",
                    model=model_size,
                    version="1",
                    words=words,
                    segments=segments,
                )
                _store_cached_transcript(cache_key, _transcript)
                return _transcript

    return Transcript(language=language or "en", provider="none", model="none")


def backends() -> dict[str, object]:
    """What the doctor command and the settings page report."""
    cfg = settings.get()
    return {
        "configured": cfg.asr_backend,
        "groq": bool(cfg.groq_api_key),
        "groq_model": cfg.stt_model,
        "faster_whisper": faster_whisper_available(),
        "sidecar_suffixes": list(SIDECAR_SUFFIXES),
    }


def words_between(words: Iterable[Word], start_ms: int, end_ms: int) -> list[Word]:
    return [w for w in words if w.start_ms < end_ms and w.end_ms > start_ms]
