"""The AI services that draw pictures, and the order TwistClip tries them in.

Drawing works like writing (see ``twistclip.llm.services``): the list is tried
from the top, and when one service fails the next one draws the same picture.

A service that costs money for each picture never draws until the person turns
it on. Some keys here were given for writing, and must not start to spend.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import urllib.error
import urllib.request
import uuid
from typing import Any, Callable

from twistclip import settings
from twistclip.domain.errors import ValidationError
from twistclip.llm import services
from twistclip.llm.roster import Helper, Roster, account_id, api_key, has_key  # noqa: F401 - used through this module too

LIST_KEY = "pictures"
MAX_BYTES = 40_000_000
TIMEOUT_S = 120


# Pollinations first: its key also writes and speaks. Then the free one, then from the cheapest up. NVIDIA is last: its terms allow tests only.
PAINTERS: tuple[Helper, ...] = (
    Helper("pollinations", "Pollinations", "pollinations_key", "https://enter.pollinations.ai/keys",
           "Some free credit, then paid. The same key also writes the story and speaks the voice.", "start", "FLUX", True),
    Helper("cloudflare", "Cloudflare", "cloudflare_key", "https://dash.cloudflare.com/?to=/:account/ai/workers-ai",
           "Free every day, with no card. The free amount starts again each day.", "free", "FLUX.2 klein", True),
    Helper("huggingface", "Hugging Face", "hf_key", "https://huggingface.co/settings/tokens",
           "Paid, less than 1 cent a picture. The token needs the permission called Inference Providers.", "paid", "FLUX.1 schnell"),
    Helper("openrouter", "OpenRouter", "or_key", "https://openrouter.ai/keys",
           "Paid, about 1 to 2 cents a picture. Its free models only write.", "paid", "FLUX.2 klein"),
    Helper("gemini", "Google Gemini", "gemini_key", "https://aistudio.google.com/apikey",
           "Paid, about 3 to 4 cents a picture. The free part of Gemini only writes.", "paid", "Nano Banana 3"),
    Helper("openai", "OpenAI", "openai_key", "https://platform.openai.com/api-keys",
           "Paid for each picture. A ChatGPT plan does not include it.", "paid", "GPT Image 2.6"),
    Helper("nvidia", "NVIDIA", "nvidia_key", "https://build.nvidia.com/settings/api-keys",
           "Free, but NVIDIA allows it only for testing. Do not post videos made with it.", "test", "FLUX.1 schnell"),
)

_roster = Roster(PAINTERS, LIST_KEY, unknown="That is not a picture AI TwistClip knows.", unknown_code="bad_painter", no_key_code="no_picture_key")
BY_ID = _roster.by_id
painter = _roster.find
ready = _roster.ready
save_order = _roster.save_order
view = _roster.view
note, last, forget, rest, awake_first = _roster.note, _roster.last, _roster.forget, _roster.rest, _roster.awake_first
_last, _resting = _roster.last_results, _roster.resting


# --------------------------------------------------------------------------- #
# asking for a picture
# --------------------------------------------------------------------------- #

# Around one million dots. That is what these models draw best and what free
# amounts are counted in. The video maker scales the picture to the frame.
_RATIOS = {"9:16": (768, 1344), "2:3": (832, 1216), "3:4": (896, 1152), "4:5": (896, 1088), "1:1": (1024, 1024),
           "5:4": (1088, 896), "4:3": (1152, 896), "3:2": (1216, 832), "16:9": (1344, 768)}


def shape(width: int, height: int) -> tuple[str, tuple[int, int]]:
    """The nearest shape every service can draw, and its size."""
    want = width / max(1, height)
    name = min(_RATIOS, key=lambda r: abs(int(r.split(":")[0]) / int(r.split(":")[1]) - want))
    return name, _RATIOS[name]


def _kind(data: bytes) -> str:
    """The real type of a picture, from its first bytes. Empty when it is not a picture."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _read(request: urllib.request.Request) -> bytes:
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as resp:
        data = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("too big")
    return data


def _ask(url: str, headers: dict[str, str], body: dict[str, Any] | bytes) -> dict[str, Any]:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    head = {"user-agent": "twistclip/0.1", "accept": "application/json", "content-type": "application/json", **headers}
    doc = json.loads(_read(urllib.request.Request(url, data=raw, headers=head, method="POST")).decode("utf-8", "replace"))
    if not isinstance(doc, dict):
        raise ValueError("not an answer")
    return doc


def _decode(text: Any) -> bytes:
    clean = str(text or "")
    if clean.startswith("data:"):
        clean = clean.partition(",")[2]
    try:
        return base64.b64decode(clean, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("not a picture") from exc


def _bearer(key: str) -> dict[str, str]:
    return {"authorization": f"Bearer {key}"}


def _cloudflare(prompt: str, width: int, height: int, key: str) -> bytes:
    # This model takes a form, even for words alone.
    account = account_id(settings.configured("cloudflare_account"))
    mark = uuid.uuid4().hex
    _, (w, h) = shape(width, height)
    form = "".join(
        f'--{mark}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in (("prompt", prompt), ("width", w), ("height", h))
    ) + f"--{mark}--\r\n"
    doc = _ask(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/flux-2-klein-4b",
               {**_bearer(key), "content-type": f"multipart/form-data; boundary={mark}"}, form.encode())
    result = doc.get("result")
    return _decode(result.get("image") if isinstance(result, dict) else doc.get("image"))


def _nvidia(prompt: str, width: int, height: int, key: str) -> bytes:
    _, (w, h) = shape(width, height)
    url = "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.1-schnell"
    body = {"prompt": prompt, "width": w, "height": h, "steps": 4, "seed": 0, "cfg_scale": 0, "mode": "base"}
    try:
        doc = _ask(url, _bearer(key), body)
    except urllib.error.HTTPError as exc:
        # NVIDIA lists more sizes, and also says only this one works.
        if exc.code != 422 or (w, h) == (1024, 1024):
            raise
        doc = _ask(url, _bearer(key), {**body, "width": 1024, "height": 1024})
    first = (doc.get("artifacts") or [{}])[0]
    if first.get("finishReason") == "CONTENT_FILTERED":
        raise _refused(BY_ID["nvidia"])
    return _decode(first.get("base64"))


def _gemini(prompt: str, width: int, height: int, key: str) -> bytes:
    doc = _ask("https://generativelanguage.googleapis.com/v1beta/interactions",
               {"x-goog-api-key": key, "api-revision": "2026-05-20"},
               {"model": "gemini-nano-banana-3", "input": prompt, "store": False,
                "response_format": {"type": "image", "mime_type": "image/jpeg", "aspect_ratio": shape(width, height)[0], "image_size": "1K"}})
    for step in doc.get("steps") or []:
        if isinstance(step, dict) and step.get("type") == "model_output":
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "image" and part.get("data"):
                    return _decode(part["data"])
    # It answers with words alone when it does not want to draw something.
    raise _refused(BY_ID["gemini"])


def _openai(prompt: str, width: int, height: int, key: str) -> bytes:
    size = {"9:16": "864x1536", "16:9": "1536x864"}.get(shape(width, height)[0]) or "x".join(map(str, shape(width, height)[1]))
    doc = _ask("https://api.openai.com/v1/images/generations", _bearer(key),
               {"model": "gpt-image-2.6-flare", "prompt": prompt, "size": size, "quality": "medium", "output_format": "jpeg"})
    return _decode((doc.get("data") or [{}])[0].get("b64_json"))


def _openrouter(prompt: str, width: int, height: int, key: str) -> bytes:
    doc = _ask(f"{services.base_url(services.BY_ID['openrouter'])}/images", _bearer(key),
               {"model": "black-forest-labs/flux.2-klein-4b", "prompt": prompt, "aspect_ratio": shape(width, height)[0], "output_format": "jpeg"})
    return _decode((doc.get("data") or [{}])[0].get("b64_json"))


def _huggingface(prompt: str, width: int, height: int, key: str) -> bytes:
    _, (w, h) = shape(width, height)
    doc = _ask("https://router.huggingface.co/fal-ai/fal-ai/flux/schnell", _bearer(key),
               {"prompt": prompt, "image_size": {"width": w, "height": h}, "sync_mode": True})
    url = str((doc.get("images") or [{}])[0].get("url") or "")
    if url.startswith("https://"):
        # The picture is on another address. The key stays here.
        return _read(urllib.request.Request(url, headers={"user-agent": "twistclip/0.1"}))
    return _decode(url)


# Pollinations is not here: it has its own ways and its own spare address (see twistclip.pipeline.faceless).
_DRAW: dict[str, Callable[[str, int, int, str], bytes]] = {
    "cloudflare": _cloudflare, "nvidia": _nvidia, "gemini": _gemini, "openai": _openai,
    "openrouter": _openrouter, "huggingface": _huggingface,
}


def _refused(who: Helper) -> ValidationError:
    return ValidationError(f"{who.name} did not want to draw this.", code="picture_refused")


def problem(who: Helper, exc: urllib.error.HTTPError) -> ValidationError:
    """What went wrong, in words a person can act on."""
    said = services.why(exc)
    low = said.lower()
    if exc.code in (400, 403, 422) and re.search(r"safety|moderat|content polic|sensitive|nsfw|flagged", low):
        return _refused(who)
    if exc.code == 402 or re.search(r"free allocation|quota|billing|credit|balance|insufficient", low):
        text = "The free pictures for today are used up." if who.id == "cloudflare" else f"{who.name} has no credit left for pictures."
        return ValidationError(text, code="picture_credit")
    if exc.code in (401, 403) or (exc.code == 400 and "key" in low) or (who.id == "cloudflare" and exc.code == 404):
        text = "Cloudflare did not accept the key or the account ID." if who.id == "cloudflare" else f"{who.name} did not accept the key for pictures."
        return ValidationError(text, code="picture_key")
    if exc.code == 429:
        return ValidationError(f"{who.name} is busy.", code="picture_busy", retryable=True)
    return ValidationError(f"{who.name} answered with an error ({exc.code}). {said}".strip(), code="picture_error")


def draw(who: Helper, prompt: str, width: int, height: int) -> tuple[bytes, str]:
    """One picture from one service, as its bytes and type. Every failure is a ValidationError."""
    try:
        data = _DRAW[who.id](prompt, width, height, api_key(who))
        kind = _kind(data)
        if not kind:
            raise ValueError("not a picture")
        return data, kind
    except ValidationError:
        raise
    except urllib.error.HTTPError as exc:
        raise problem(who, exc) from exc
    except OSError as exc:
        raise ValidationError(f"Could not reach {who.name}.", code="network_error") from exc
    except (ValueError, AttributeError, IndexError, KeyError, TypeError) as exc:
        raise ValidationError(f"{who.name} did not send a picture.", code="picture_error") from exc


# --------------------------------------------------------------------------- #
# checking a key, which costs nothing
# --------------------------------------------------------------------------- #


def check_key(who: Helper, key: str, account: str = "") -> dict[str, Any]:
    """Prove the key of a service that only draws. The other keys are checked where they write."""
    where = who.home.removeprefix("https://").split("?")[0]
    url = {"openai": "https://api.openai.com/v1/models", "huggingface": "https://huggingface.co/api/whoami-v2"}.get(who.id, "")
    if who.id == "cloudflare":
        account = account_id(account)
        if not account:
            return {"ok": False, "detail": "The account ID is not right. It is 32 letters and numbers, next to the key on the Cloudflare page."}
        url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/models/search?per_page=1"
    try:
        _read(urllib.request.Request(url, headers={"user-agent": "twistclip/0.1", **_bearer(key)}))
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403, 404):
            text = "Cloudflare did not accept this key with this account ID. Copy both again." if who.id == "cloudflare" else f"{who.name} rejected this key. Copy it again from {where}."
            return {"ok": False, "detail": text}
        return {"ok": False, "detail": f"{who.name} answered with an error ({exc.code})."}
    except (OSError, ValueError):
        return {"ok": False, "detail": f"Could not reach {who.name}. Check the internet connection."}
    return {"ok": True, "detail": f"{who.name} accepts the key."}
