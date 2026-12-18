"""Model gateway for the optional scoring upgrade.

Design constraints, deliberately different from the reference:

* **The product never requires a key.** ``available`` is a property, and every
  caller has a heuristic path already computed before it asks.
* **Every response is cached by prompt hash** in SQLite, so a re-run of the same
  project costs nothing and produces the same clip list. Reproducibility is a
  product feature here, not a nice-to-have.
* **One HTTP call, one shape.** Any OpenAI-compatible endpoint works; there is no
  vendor-specific adapter layer to rot.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

from twistclip import settings
from twistclip.domain.errors import ProviderUnavailable
from twistclip.domain.models import canonical_json, short_hash
from twistclip.store import repo

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)

# Tried in order when no model is saved. All are free on OpenRouter, so the same
# free key the reference asks for works here. A model that is gone is skipped
# and the next one answers, which is how the reference stays up too.
AUTO_MODELS = (
    "google/gemma-4-31b-it:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "openrouter/free",
)

_FREE_CACHE: dict[str, Any] = {"at": 0.0, "ids": []}

# Free lists fill up with vision, audio and reasoning models. They are poor at
# short text answers, so they go last.
_WEAK_WORDS = ("vl", "vision", "omni", "lyria", "tts", "whisper", "embed", "reason", "reasoning", "toolcall")
_STRONG_WORDS = ("instruct", "gemma", "llama", "qwen", "deepseek", "mistral", "chat", "gpt-oss")


def _rank(model_id: str) -> tuple[int, str]:
    name = model_id.lower()
    score = 0
    if any(word in name for word in _STRONG_WORDS):
        score += 4
    if any(word in name for word in _WEAK_WORDS):
        score -= 3
    if name.endswith(":free"):
        score += 1
    return (-score, name)


def free_models(base_url: str) -> list[str]:
    """Free model ids from the endpoint, best for short text first.

    The free list changes often. Asking the endpoint keeps the app working after
    a free model is retired, without a release.
    """
    now = time.time()
    if now - float(_FREE_CACHE["at"]) < 3600:
        return list(_FREE_CACHE["ids"])
    ids: list[str] = []
    try:
        request = urllib.request.Request(f"{base_url.rstrip('/')}/models")
        with urllib.request.urlopen(request, timeout=20) as resp:
            doc = json.loads(resp.read().decode("utf-8", "replace") or "{}")
        for item in doc.get("data") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("id") or "")
            price = item.get("pricing") or {}
            free = str(price.get("prompt")) in {"0", "0.0"} and str(price.get("completion")) in {
                "0",
                "0.0",
            }
            if name and free and not name.startswith("google/lyria"):
                ids.append(name)
    except (OSError, ValueError, urllib.error.URLError):
        ids = []
    ids = sorted(dict.fromkeys(ids), key=_rank)
    _FREE_CACHE["at"] = now
    _FREE_CACHE["ids"] = ids
    return list(ids)


def extract_json(text: str) -> Any:
    """Pull the first JSON value out of a model response.

    Models wrap JSON in prose and fences; this handles the three shapes that
    actually occur (bare, fenced, prose-then-object) without a full parser hack.
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("empty model response")

    fenced = _FENCE.search(raw)
    candidates = [fenced.group(1)] if fenced else []
    candidates.append(raw)

    start = min((i for i in (raw.find("["), raw.find("{")) if i >= 0), default=-1)
    if start >= 0:
        candidates.append(raw[start:])

    for candidate in candidates:
        body = candidate.strip()
        for attempt in (body, body.rstrip(".,;:")):
            try:
                return json.loads(attempt)
            except json.JSONDecodeError:
                continue
        # Brace/bracket counting fallback for trailing commentary.
        for opener, closer in (("[", "]"), ("{", "}")):
            if body.startswith(opener):
                depth = 0
                in_str = False
                esc = False
                for i, ch in enumerate(body):
                    if in_str:
                        if esc:
                            esc = False
                        elif ch == "\\":
                            esc = True
                        elif ch == '"':
                            in_str = False
                        continue
                    if ch == '"':
                        in_str = True
                    elif ch == opener:
                        depth += 1
                    elif ch == closer:
                        depth -= 1
                        if depth == 0:
                            try:
                                return json.loads(body[: i + 1])
                            except json.JSONDecodeError:
                                break
    raise ValueError(f"no JSON found in model response: {raw[:120]!r}")


class Gateway:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_s: float | None = None,
    ) -> None:
        cfg = settings.get()
        try:
            self.base_url = settings.validate_endpoint(base_url or cfg.llm_base_url).rstrip("/")
        except settings.SettingsError as exc:
            raise ProviderUnavailable(
                f"The model endpoint is not valid: {exc}", code="llm_bad_endpoint"
            ) from exc
        self.api_key = api_key if api_key is not None else cfg.llm_api_key
        self.model = model or cfg.llm_model
        self.timeout_s = timeout_s if timeout_s is not None else cfg.llm_timeout_s
        self.last_model: str | None = None

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    @property
    def models(self) -> list[str]:
        """The one saved model, or the automatic free list."""
        return [self.model] if self.model else list(AUTO_MODELS)

    def complete(
        self,
        *,
        system: str,
        user: str,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1600,
        cache: bool = True,
    ) -> str:
        use_model = model or self.model
        key = short_hash(
            {"m": use_model or "auto", "t": temperature, "s": system, "u": user}, length=64
        )
        if cache:
            hit = repo.cache_get(key)
            if hit is not None:
                return hit

        if not self.api_key:
            raise ProviderUnavailable(
                "No model key is saved. Add an OpenRouter key in Settings, AI setup.",
                code="llm_not_configured",
            )

        if use_model:
            candidates = [use_model]
        else:
            live = [m for m in free_models(self.base_url) if m not in AUTO_MODELS]
            candidates = list(AUTO_MODELS) + live
        failures: list[str] = []
        busy = 0
        empty = 0
        for candidate in candidates[:12]:
            text = ""
            errored = False
            for attempt in (0, 1):
                try:
                    text = self._complete_one(
                        candidate,
                        system=system,
                        user=user,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    break
                except ProviderUnavailable as exc:
                    failures.append(f"{candidate}: {exc.message}")
                    errored = True
                    if "429" in exc.message and attempt == 0:
                        busy += 1
                        time.sleep(1.5)
                        continue
                    if "429" in exc.message or "rate" in exc.message.lower():
                        busy += 1
                    break
            if not isinstance(text, str) or not text.strip():
                if not errored:
                    empty += 1
                    failures.append(f"{candidate}: empty answer")
                continue
            self.last_model = candidate
            if cache:
                repo.cache_put(key, candidate, text)
            return text

        refused = sum(1 for line in failures if "401" in line or "403" in line)
        if refused and refused >= len(failures) - 1:
            message = "The model key was refused. Save a new OpenRouter key in Settings, AI setup."
        elif busy and not empty:
            message = "The free model pool is busy right now. Wait a minute, then test again."
        elif empty and not busy:
            message = "The free models answered with nothing. Test again, or save a model name in Settings."
        else:
            message = "No AI model answered. Check the key in Settings, AI setup, then test again."
        raise ProviderUnavailable(message, detail=" | ".join(failures)[:900], code="llm_all_failed")

    def _complete_one(
        self,
        use_model: str,
        *,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int,
    ) -> str:
        payload = {
            "model": use_model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "content-type": "application/json",
                "authorization": f"Bearer {self.api_key}",
                "user-agent": "twistclip/0.1",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as resp:
                doc = json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:400]
            raise ProviderUnavailable(
                f"The model endpoint returned HTTP {exc.code}.",
                detail=detail,
                code="llm_http_error",
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderUnavailable(
                f"The model endpoint could not be reached: {exc}", code="llm_unreachable"
            ) from exc
        except json.JSONDecodeError as exc:
            raise ProviderUnavailable("The model endpoint returned invalid JSON.", code="llm_bad_json") from exc

        try:
            message = doc["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderUnavailable(
                "The model endpoint returned an unexpected shape.", detail=canonical_json(doc)[:400]
            ) from exc
        text = message.get("content")
        if not (isinstance(text, str) and text.strip()):
            # Some free models put their answer in the reasoning field and leave
            # content empty. Any text beats an empty reply for scoring and tests.
            for spare in ("reasoning_content", "reasoning"):
                extra = message.get(spare)
                if isinstance(extra, str) and extra.strip():
                    text = extra
                    break
        return text if isinstance(text, str) else ""

    def complete_json(self, *, system: str, user: str, **kwargs: Any) -> Any:
        return extract_json(self.complete(system=system, user=user, **kwargs))

    def test(self, model: str | None = None) -> dict[str, Any]:
        """One-token probe used by ``cli doctor`` and the admin panel."""
        if not self.api_key:
            return {"ok": False, "reason": "no OpenRouter key is saved"}
        try:
            text = self.complete(
                system="Reply with the single word: ok",
                user="ping",
                model=model,
                max_tokens=32,
                temperature=0.0,
                cache=False,
            )
        except ProviderUnavailable as exc:
            return {"ok": False, "reason": exc.message, "detail": exc.detail}
        answered = model or self.last_model or self.model or "a free model"
        return {"ok": True, "model": answered, "reply": text.strip()[:40]}
