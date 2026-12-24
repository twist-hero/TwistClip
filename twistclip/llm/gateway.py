"""Model gateway for the optional scoring upgrade.

Design constraints, deliberately different from the reference:

* **The product never requires a key.** ``available`` is a property, and every
  caller has a heuristic path already computed before it asks.
* **Every response is cached by prompt hash** in SQLite, so a re-run of the same
  project costs nothing and produces the same clip list. Reproducibility is a
  product feature here, not a nice-to-have.
* **One HTTP call, one shape.** Every service in ``twistclip.llm.services`` is
  OpenAI-compatible, so there is no vendor-specific adapter layer to rot.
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
from twistclip.llm import services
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
    """Asks the models on the person's list, from the top, until one answers.

    With ``api_key`` or ``base_url`` given, it talks to that one endpoint instead.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_s: float | None = None,
    ) -> None:
        cfg = settings.get()
        self.own = base_url is not None or api_key is not None
        try:
            self.base_url = settings.validate_endpoint(base_url or cfg.llm_base_url).rstrip("/")
        except settings.SettingsError as exc:
            raise ProviderUnavailable(
                f"The model endpoint is not valid: {exc}", code="llm_bad_endpoint"
            ) from exc
        self.api_key = api_key if api_key is not None else cfg.llm_api_key
        self.model = model or (cfg.llm_model if self.own else "")
        self.timeout_s = timeout_s if timeout_s is not None else cfg.llm_timeout_s
        self.last_model: str | None = None

    @property
    def available(self) -> bool:
        return bool(self.api_key) if self.own else bool(services.ready_entries())

    def _plan(self, model: str | None) -> list[str]:
        """The entries to try, best first."""
        model = model or self.model
        if model:
            return [model if model.split(":", 1)[0] in services.BY_ID else f"openrouter:{model}"]
        if self.own:
            return [*(f"openrouter:{m}" for m in AUTO_MODELS), services.AUTO]
        return services.ready_entries()

    def _spread(self, plan: list[str]) -> list[str]:
        """Swap the automatic entry for the free models that are up now."""
        out: list[str] = []
        for entry in plan:
            if entry == services.AUTO:
                live = [f"openrouter:{m}" for m in free_models(self.base_url)]
                out += [e for e in live if e not in out and e not in plan][:8]
            elif entry not in out:
                out.append(entry)
        return out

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
        plan = self._plan(model)
        key = short_hash({"m": plan, "t": temperature, "s": system, "u": user}, length=64)
        if cache:
            hit = repo.cache_get(key)
            if hit is not None:
                return hit

        if not plan or not (self.available or model):
            raise ProviderUnavailable(
                "This needs a key for an AI model. You can add a free one in AI setup.",
                code="llm_not_configured",
            )

        failures: list[str] = []
        kinds: list[str] = []
        refused: set[str] = set()
        for entry in self._spread(plan):
            service, name = services.split(entry)
            if service.id in refused:
                continue
            text = ""
            for attempt in (0, 1):
                try:
                    text = self._complete_one(
                        service, name, system=system, user=user, temperature=temperature, max_tokens=max_tokens
                    )
                    problem = "" if text.strip() else "It answered with nothing."
                    kind = "empty"
                except ProviderUnavailable as exc:
                    problem, kind = exc.message, exc.code
                if kind == "llm_busy" and problem and attempt == 0:
                    time.sleep(1.5)
                    continue
                break
            if problem:
                failures.append(f"{entry}: {problem}")
                kinds.append(kind)
                services.note(entry, False, problem)
                # A refused key fails for every model of that service.
                if kind == "llm_refused":
                    refused.add(service.id)
                continue
            services.note(entry, True, "Works")
            self.last_model = name
            if cache:
                repo.cache_put(key, name, text)
            return text

        if len(failures) == 1:
            message = failures[0].split(": ", 1)[1]
        elif kinds and all(k == "llm_refused" for k in kinds):
            message = "Your key was refused. Save a new one in AI setup."
        elif "llm_busy" in kinds:
            message = "Your AI models are busy right now. Wait a minute, or add another model in AI setup."
        else:
            message = "No AI model answered. Test your models in AI setup."
        raise ProviderUnavailable(message, detail=" | ".join(failures)[:900], code="llm_all_failed")

    def _complete_one(
        self,
        service: services.Service,
        model: str,
        *,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int,
    ) -> str:
        listed = not (self.own or service.id == "openrouter")
        base = services.base_url(service) if listed else self.base_url
        key = services.api_key(service) if listed else (self.api_key or "")
        if not key:
            raise ProviderUnavailable(f"Add a {service.name} key first.", code="llm_refused")
        payload: dict[str, Any] = {
            "model": model,
            # Models that think first spend answer tokens on it.
            "max_tokens": max_tokens + service.room,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if service.id == "claude" or "claude" in model:
            # New Claude models refuse a temperature, and always think first.
            payload["max_tokens"] = max_tokens + 8000
        else:
            payload["temperature"] = temperature
        request = urllib.request.Request(
            f"{base}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "content-type": "application/json",
                "authorization": f"Bearer {key}",
                "user-agent": "twistclip/0.1",
            },
            method="POST",
        )
        name = service.name
        timeout = max(self.timeout_s, 150) if service.room or "claude" in model else self.timeout_s
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                doc = json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as exc:
            reason = services.why(exc)
            low = reason.lower()
            if exc.code == 429:
                raise ProviderUnavailable("Busy, or its limit is reached.", detail=reason, code="llm_busy") from exc
            if exc.code == 402 or "credit balance" in low or "insufficient" in low:
                raise ProviderUnavailable(f"Your {name} account has no credit left.", detail=reason, code="llm_no_credit") from exc
            if exc.code in (401, 403) or (exc.code == 400 and "api key" in low):
                raise ProviderUnavailable(f"{name} refused the key.", detail=reason, code="llm_refused") from exc
            if exc.code == 404:
                raise ProviderUnavailable(f"{name} does not have this model.", detail=reason, code="llm_no_model") from exc
            raise ProviderUnavailable(
                f"{name} answered with an error ({exc.code}). {reason}".strip(), code="llm_http_error"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderUnavailable(
                f"{name} did not answer. Check the internet connection.", detail=str(exc), code="llm_unreachable"
            ) from exc
        except json.JSONDecodeError as exc:
            raise ProviderUnavailable(f"{name} sent an answer TwistClip could not read.", code="llm_bad_json") from exc

        try:
            message = doc["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderUnavailable(
                f"{name} sent an answer TwistClip could not read.", detail=canonical_json(doc)[:400]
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
        """One short question, for "Test" in AI setup and ``cli doctor``."""
        if not (self.available or model):
            return {"ok": False, "reason": "No key for an AI model is saved."}
        try:
            text = self.complete(
                system="Reply with the single word: ok",
                user="ping",
                model=model,
                max_tokens=64,
                temperature=0.0,
                cache=False,
            )
        except ProviderUnavailable as exc:
            return {"ok": False, "reason": exc.message, "detail": exc.detail}
        return {"ok": True, "model": self.last_model or "A model", "reply": text.strip()[:40]}
