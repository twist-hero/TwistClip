"""The AI services TwistClip can write with, and the order it tries them in.

Every service here speaks the same OpenAI-style API, so one list can mix them.
An entry is ``service:model``, for example ``claude:claude-opus-5-6``. The list
is tried from the top. A model that fails is skipped and the next one answers.
Nothing on it is needed: with no key at all the built-in rules choose the clips.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from twistclip import settings
from twistclip.domain.errors import ValidationError

LIST_KEY = "models"
MAX_MODELS = 20
# Any free OpenRouter model that is up right now.
AUTO = "openrouter:auto"


@dataclass(frozen=True, slots=True)
class Service:
    id: str
    name: str
    key: str  # its field in settings.SAVED_SCHEMA
    base: str  # field with the address, or the address itself
    home: str  # where a person makes a key
    note: str
    cost: str  # "free", "paid", or "limit" (free up to a limit)
    prefers: tuple[str, ...] = ()  # patterns for the model suggested first
    room: int = 0  # extra answer tokens for models that think before they write


SERVICES: tuple[Service, ...] = (
    Service("openrouter", "OpenRouter", "or_key", "or_base", "https://openrouter.ai/keys",
            "One key for many models, free and paid.", "limit"),
    Service("claude", "Claude", "claude_key", "https://api.anthropic.com/v1", "https://platform.claude.com/settings/keys",
            "Paid for each use, with an API key. A Claude Pro plan does not include it.", "paid",
            (r"^claude-opus-5-6$", r"^claude-opus-", r"^claude-sonnet-"), 8000),
    Service("gemini", "Google Gemini", "gemini_key", "https://generativelanguage.googleapis.com/v1beta/openai",
            "https://aistudio.google.com/apikey", "Free up to a limit.", "limit",
            (r"^gemini-helium$", r"^gemini-4-", r"^gemini-.*flash$", r"^gemini-"), 6000),
    Service("groq", "Groq", "groq_key", "groq_base", "https://console.groq.com/keys",
            "Free up to a limit. Uses the same key as the captions.", "limit",
            (r"^openai/gpt-oss-120b$", r"llama.*versatile", r"^qwen/", r"^meta-llama/"), 2000),
    Service("mistral", "Mistral", "mistral_key", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys",
            "Free up to a limit.", "limit", (r"^mistral-medium-latest$", r"^mistral-large-latest$", r"^mistral-small-latest$")),
    Service("cohere", "Cohere", "cohere_key", "https://api.cohere.ai/compatibility/v1", "https://dashboard.cohere.com/api-keys",
            "Trial keys are free up to a limit.", "limit", (r"^command-a", r"^command-"), 2000),
    Service("nvidia", "NVIDIA", "nvidia_key", "https://integrate.api.nvidia.com/v1", "https://build.nvidia.com/settings/api-keys",
            "Free up to a limit.", "limit", (r"nemotron-.*ultra", r"nemotron-.*super", r"^qwen/", r"^google/gemma"), 4000),
    Service("kenari", "Kenari", "kenari_key", "https://kenari.id/v1", "https://kenari.id",
            "Some models are free. The others are paid in rupiah.", "limit", (r"ultra.*:free$", r":free$"), 2000),
)
BY_ID = {s.id: s for s in SERVICES}

_ENTRY = re.compile(r"^([a-z]+):([\w.:/~@-]{1,120})$")
# Models that draw, listen, search or filter. They cannot write a title.
_NOT_WRITERS = re.compile(
    r"embed|rerank|guard|moderation|whisper|tts|speech|audio|image|imagen|veo|lyria|ocr|transcri|voxtral|aya-vision"
    r"|orpheus|live|robotics|toolcall|safety|parse|retriev|bge|clip|decision",
    re.IGNORECASE,
)


def split(entry: str) -> tuple[Service, str]:
    """``service:model`` as its two parts. Raises for anything else."""
    found = _ENTRY.match(str(entry or "").strip())
    service = BY_ID.get(found.group(1)) if found else None
    if service is None:
        raise ValidationError("That model name is not right. Copy it again, with no spaces.", code="bad_model")
    return service, found.group(2)


def base_url(service: Service) -> str:
    if service.id == "openrouter":
        return settings.get().llm_base_url
    return settings.configured(service.base) if service.base in settings.SAVED_SCHEMA else service.base


def api_key(service: Service) -> str:
    if service.id == "openrouter":
        return settings.get().llm_api_key or ""
    return settings.configured(service.key)


def is_paid(service: Service, model: str) -> bool:
    if service.id == "openrouter":
        return not (model == "auto" or model.endswith(":free") or model == "openrouter/free")
    if service.id == "kenari":
        return not model.endswith(":free")
    return service.cost == "paid"


# --------------------------------------------------------------------------- #
# the list
# --------------------------------------------------------------------------- #


def saved_entries() -> list[str]:
    """The person's own list, or nothing when they never made one."""
    try:
        doc = json.loads(settings.saved(LIST_KEY) or "[]")
    except ValueError:
        return []
    out: list[str] = []
    for item in doc if isinstance(doc, list) else []:
        try:
            split(item)
        except ValidationError:
            continue
        if item not in out:
            out.append(item)
    return out[:MAX_MODELS]


def entries() -> list[str]:
    """What is tried, from the top."""
    from twistclip.llm.gateway import AUTO_MODELS

    own = saved_entries()
    if own:
        return own
    # Builds before this list had one model name for OpenRouter. It stays first.
    first = settings.get().llm_model
    start = [f"openrouter:{first}"] if first else []
    free = [f"openrouter:{m}" for m in AUTO_MODELS]
    return start + [e for e in free if e not in start] + [AUTO]


def ready_entries() -> list[str]:
    """The ones that can be tried now: their service has a key."""
    return [e for e in entries() if api_key(split(e)[0])]


def save_entries(items: list[Any]) -> list[str]:
    """Save the order. An empty list goes back to the automatic one."""
    clean: list[str] = []
    for item in items:
        service, model = split(str(item))
        entry = f"{service.id}:{model}"
        if entry not in clean:
            clean.append(entry)
    if len(clean) > MAX_MODELS:
        raise ValidationError(f"The list can hold {MAX_MODELS} models. Remove one first.", code="too_many_models")
    if clean:
        errors = settings.save_values({LIST_KEY: json.dumps(clean), "or_model": ""})
        if errors:
            raise ValidationError(next(iter(errors.values())), code="bad_setting")
    else:
        settings.clear_value(LIST_KEY)
    settings.refresh()
    return entries()


# --------------------------------------------------------------------------- #
# how each one did last time
# --------------------------------------------------------------------------- #

_last: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


def note(entry: str, ok: bool, text: str) -> None:
    with _lock:
        _last[entry] = {"ok": ok, "text": text, "at": int(time.time() * 1000)}


def last(entry: str) -> dict[str, Any] | None:
    with _lock:
        found = _last.get(entry)
        return dict(found) if found else None


def forget(service_id: str) -> None:
    """A new or removed key makes old results untrue."""
    with _lock:
        for entry in [e for e in _last if e.startswith(f"{service_id}:")]:
            del _last[entry]


# --------------------------------------------------------------------------- #
# asking a service what it has
# --------------------------------------------------------------------------- #


def headers(service: Service, key: str) -> dict[str, str]:
    # Cloudflare in front of some services refuses Python's own user agent.
    out = {"user-agent": "twistclip/0.1", "authorization": f"Bearer {key}"}
    if service.id == "claude":
        out = {"user-agent": "twistclip/0.1", "x-api-key": key, "anthropic-version": "2023-06-01"}
    return out


def why(exc: urllib.error.HTTPError) -> str:
    """The service's own short reason, in one line."""
    try:
        doc = json.loads(exc.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return ""
    if isinstance(doc, list) and doc:
        doc = doc[0]
    if not isinstance(doc, dict):
        return ""
    several = doc.get("errors")  # Cloudflare sends a list
    inner = doc.get("error") or (several[0] if isinstance(several, list) and several else None)
    text = (inner.get("message") if isinstance(inner, dict) else inner) or doc.get("message") or doc.get("detail") or ""
    return " ".join(str(text).split())[:180] if isinstance(text, str) else ""


def list_models(service: Service, key: str) -> list[str]:
    """Names this key can use for writing, the suggested one first."""
    request = urllib.request.Request(f"{base_url(service)}/models", headers=headers(service, key))
    with urllib.request.urlopen(request, timeout=20) as resp:
        doc = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    rows = (doc.get("data") or doc.get("models") or []) if isinstance(doc, dict) else []
    names: list[str] = []
    for row in rows:
        name = str((row.get("id") or row.get("name") or "") if isinstance(row, dict) else "").removeprefix("models/")
        if name and _ENTRY.match(f"{service.id}:{name}") and not _NOT_WRITERS.search(name) and name not in names:
            names.append(name)

    def rank(name: str) -> int:
        return next((i for i, p in enumerate(service.prefers) if re.search(p, name)), len(service.prefers))

    return sorted(names, key=rank)


def check_key(service: Service, key: str) -> dict[str, Any]:
    """Prove a key works by asking for the model list, which costs nothing."""
    where = service.home.removeprefix("https://")
    try:
        names = list_models(service, key)
    except urllib.error.HTTPError as exc:
        reason = why(exc)
        if exc.code in (401, 403) or (exc.code == 400 and "key" in reason.lower()):
            return {"ok": False, "detail": f"{service.name} rejected this key. Copy it again from {where}."}
        return {"ok": False, "detail": f"{service.name} answered with an error ({exc.code}). {reason}".strip()}
    except ValueError:
        return {"ok": False, "detail": f"{service.name} returned an answer TwistClip could not read."}
    except OSError:
        return {"ok": False, "detail": f"Could not reach {service.name}. Check the internet connection."}
    return {"ok": True, "detail": f"{service.name} accepts the key.", "models": names}
