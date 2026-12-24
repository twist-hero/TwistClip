"""The AI services that listen to a video and send back its words, and the order TwistClip tries them in.

Captions light up word by word and clips are cut between words, so only services
that say when each word starts and ends are here. OpenAI, Gemini, Mistral and
Hugging Face write speech down too, but do not give those times.

The sound of a video is private. A key that was given for writing or drawing does
not send any sound until the person lets that service listen. Groq is the only
one that starts by itself: listening is what its key was always for.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Sequence

from twistclip import settings
from twistclip.domain.errors import ValidationError
from twistclip.llm import services
from twistclip.llm.roster import Helper, Roster, account_id, api_key, has_key  # noqa: F401 - used through this module too

LIST_KEY = "listeners"
TIMEOUT_S = 300

# Pollinations first, then the free ones, then paid. Cohere is last: its free keys are for tests.
LISTENERS: tuple[Helper, ...] = (
    Helper("pollinations", "Pollinations", "pollinations_key", "https://enter.pollinations.ai/keys",
           "Some free credit, then paid: about 16 cents for an hour of video. The same key also draws pictures and speaks the voice.", "start", "Whisper Large V3"),
    Helper("groq", "Groq", "groq_key", "https://console.groq.com/keys",
           "Free, with a limit for each hour and day. Very fast.", "free", "Whisper Large V3 Turbo", True),
    Helper("cloudflare", "Cloudflare", "cloudflare_key", "https://dash.cloudflare.com/?to=/:account/ai/workers-ai",
           "Free every day, with no card: about 3 hours of video. Pictures use the same free amount.", "free", "Whisper Large V3 Turbo"),
    Helper("deepgram", "Deepgram", "deepgram_key", "https://console.deepgram.com/",
           "Starts with $200 of free credit, then paid.", "start", "Nova-3"),
    Helper("openrouter", "OpenRouter", "or_key", "https://openrouter.ai/keys",
           "Paid, about 1 to 4 cents for an hour of video. Its free models only write.", "paid", "Whisper Large V3 Turbo"),
    Helper("cohere", "Cohere", "cohere_key", "https://dashboard.cohere.com/api-keys",
           "Free keys are only for testing, and it knows 14 languages.", "test", "Cohere Transcribe 2"),
)

_roster = Roster(LISTENERS, LIST_KEY, unknown="That is not a listening AI TwistClip knows.", unknown_code="bad_listener", no_key_code="no_listener_key")
BY_ID = _roster.by_id
listener = _roster.find
ready = _roster.ready
save_order = _roster.save_order
note, last, forget, rest, awake_first = _roster.note, _roster.last, _roster.forget, _roster.rest, _roster.awake_first
_last, _resting = _roster.last_results, _roster.resting


def view() -> dict[str, Any]:
    return _roster.view(removable=frozenset({"groq"}))


def piece_s(who: Helper) -> int:
    """How much sound one request carries. Groq takes long pieces, others stop waiting sooner."""
    return 600 if who.id in {"groq", "deepgram"} else 300


def sound(who: Helper) -> tuple[str, str]:
    """The kind of sound file it gets: the ending and the type."""
    return ("m4a", "audio/mp4") if who.id == "groq" else ("mp3", "audio/mpeg")


# --------------------------------------------------------------------------- #
# asking for the words
# --------------------------------------------------------------------------- #


def multipart(fields: Sequence[tuple[str, str]], filename: str, data: bytes, mime: str) -> tuple[bytes, str]:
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


def _post(url: str, headers: dict[str, str], body: bytes) -> dict[str, Any]:
    # Groq's Cloudflare refuses Python's default user agent with 403, even for a good key.
    head = {"user-agent": "twistclip/0.1", "accept": "application/json", **headers}
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=head, method="POST"), timeout=TIMEOUT_S) as resp:
        doc = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    if not isinstance(doc, dict):
        raise ValueError("not an answer")
    return doc


def _bearer(key: str) -> dict[str, str]:
    return {"authorization": f"Bearer {key}"}


def _whisper_way(who: Helper, base: str, model: str, data: bytes, key: str, language: str, names: str) -> dict[str, Any]:
    """The request most services share. It asks for the time of each word, and of each sentence."""
    fields = [("model", model), ("response_format", "verbose_json"), ("timestamp_granularities[]", "word")]
    if who.id == "cohere":
        fields.append(("language", language or "auto"))
    else:
        fields.append(("timestamp_granularities[]", "segment"))
        if language:
            fields.append(("language", language))
        if names:
            fields.append(("prompt", names))
    ending, mime = sound(who)
    body, content_type = multipart(fields, f"audio.{ending}", data, mime)
    return _post(f"{settings.validate_endpoint(base).rstrip('/')}/audio/transcriptions", {**_bearer(key), "content-type": content_type}, body)


def _groq(*args: Any) -> dict[str, Any]:
    cfg = settings.get()
    return _whisper_way(BY_ID["groq"], cfg.groq_base_url, cfg.stt_model, *args)


def _pollinations(*args: Any) -> dict[str, Any]:
    base = settings.get().pollinations_base_url.rstrip("/").removesuffix("/v1")
    return _whisper_way(BY_ID["pollinations"], f"{base}/v1", "openai/whisper-large-v3", *args)


def _openrouter(*args: Any) -> dict[str, Any]:
    return _whisper_way(BY_ID["openrouter"], services.base_url(services.BY_ID["openrouter"]), "openai/whisper-large-v3-turbo", *args)


def _cohere(*args: Any) -> dict[str, Any]:
    return _whisper_way(BY_ID["cohere"], "https://api.cohere.com/v2", "cohere-transcribe-2.0", *args)


def _cloudflare(data: bytes, key: str, language: str, names: str) -> dict[str, Any]:
    account = account_id(settings.configured("cloudflare_account"))
    body = {"audio": base64.b64encode(data).decode(), "task": "transcribe"}
    if language:
        body["language"] = language
    if names:
        body["initial_prompt"] = names
    doc = _post(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/openai/whisper-large-v3-turbo",
                {**_bearer(key), "content-type": "application/json"}, json.dumps(body).encode())
    found = doc.get("result")
    found = found if isinstance(found, dict) else doc
    segments = [s for s in found.get("segments") or [] if isinstance(s, dict)]
    # The words are inside each sentence.
    return {"text": found.get("text"), "segments": segments, "words": [w for s in segments for w in s.get("words") or []]}


def _deepgram(data: bytes, key: str, language: str, names: str) -> dict[str, Any]:
    ask = [("model", "nova-3"), ("smart_format", "true"), ("language", language) if language else ("detect_language", "true")]
    ask += [("keyterm", name) for name in re.split(r"[,;\n]+", names) if name.strip()]
    doc = _post(f"https://api.deepgram.com/v1/listen?{urllib.parse.urlencode(ask)}",
                {"authorization": f"Token {key}", "content-type": "audio/mpeg"}, data)
    best = doc["results"]["channels"][0]["alternatives"][0]
    words = [{**w, "word": w.get("punctuated_word") or w.get("word")} for w in best.get("words") or []]
    return {"text": best.get("transcript"), "words": words}


_ASK: dict[str, Callable[[bytes, str, str, str], dict[str, Any]]] = {
    "pollinations": _pollinations, "groq": _groq, "cloudflare": _cloudflare,
    "deepgram": _deepgram, "openrouter": _openrouter, "cohere": _cohere,
}


def problem(who: Helper, exc: urllib.error.HTTPError) -> ValidationError:
    """What went wrong, in words a person can act on."""
    said = services.why(exc)
    low = said.lower()
    if exc.code == 429 and not re.search(r"free allocation|credit|balance", low):
        text = "Groq is at its free limit for now." if who.id == "groq" else f"{who.name} is busy or at its limit for now."
        return ValidationError(text, code="listen_busy", retryable=True)
    if exc.code == 402 or re.search(r"free allocation|quota|credit|balance|insufficient funds", low):
        text = "The free listening for today is used up." if who.id == "cloudflare" else f"{who.name} has no credit left for listening."
        return ValidationError(text, code="listen_credit")
    if exc.code == 403 and who.id == "groq":
        return ValidationError("Groq blocked the request. Turn off any VPN or proxy.", code="listen_key")
    if exc.code in (401, 403) or (who.id == "cloudflare" and exc.code == 404):
        text = "Cloudflare did not accept the key or the account ID." if who.id == "cloudflare" else f"{who.name} did not accept the key for listening."
        return ValidationError(text, code="listen_key")
    return ValidationError(f"{who.name} answered with an error ({exc.code}). {said}".strip(), code="listen_error")


def ask(who: Helper, data: bytes, language: str | None = None, names: str = "") -> dict[str, Any]:
    """The words of one piece of sound, with their times in seconds. Every failure is a ValidationError."""
    spoken = "" if (language or "auto") == "auto" else str(language)
    try:
        doc = _ASK[who.id](data, api_key(who), spoken, names)
    except settings.SettingsError as exc:
        raise ValidationError(f"The address of {who.name} is not valid: {exc}", code="listen_error") from exc
    except urllib.error.HTTPError as exc:
        raise problem(who, exc) from exc
    except OSError as exc:
        raise ValidationError(f"Could not reach {who.name}.", code="network_error") from exc
    except (ValueError, AttributeError, IndexError, KeyError, TypeError) as exc:
        raise ValidationError(f"{who.name} did not send back the words.", code="listen_error") from exc
    if str(doc.get("text") or "").strip() and not doc.get("words") and not doc.get("segments"):
        raise ValidationError(f"{who.name} did not say when each word was spoken.", code="listen_error")
    return doc


def check_key(key: str) -> dict[str, Any]:
    """Prove a Deepgram key. The other keys are checked where they write or draw."""
    request = urllib.request.Request("https://api.deepgram.com/v1/projects", headers={"user-agent": "twistclip/0.1", "authorization": f"Token {key}"})
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403):
            return {"ok": False, "detail": "Deepgram rejected this key. Copy it again from console.deepgram.com."}
        return {"ok": False, "detail": f"Deepgram answered with an error ({exc.code})."}
    except (OSError, ValueError):
        return {"ok": False, "detail": "Could not reach Deepgram. Check the internet connection."}
    return {"ok": True, "detail": "Deepgram accepts the key."}
