"""A list of AI services for one job: which ones may work, in which order, and how each did last time.

The picture AIs (``twistclip.llm.pictures``) and the AIs that listen
(``twistclip.llm.listeners``) both keep one. The first service that is on and has
a key does the work, and when it fails the next one takes over.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from twistclip import settings
from twistclip.domain.errors import ValidationError
from twistclip.llm import services


@dataclass(frozen=True, slots=True)
class Helper:
    id: str
    name: str
    key: str  # its field in settings.SAVED_SCHEMA
    home: str  # where a person makes a key
    note: str
    cost: str  # "free", "start" (a little is free, then paid), "paid" or "test"
    model: str  # its name for a person
    auto: bool = False  # works as soon as it has a key


_ACCOUNT = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])", re.IGNORECASE)


def account_id(text: str) -> str:
    """The Cloudflare account ID, also from a pasted dashboard address."""
    found = _ACCOUNT.search(str(text or ""))
    return found.group(0).lower() if found else ""


def api_key(who: Helper) -> str:
    if who.id in services.BY_ID:
        return services.api_key(services.BY_ID[who.id])
    if who.id == "pollinations":
        return (settings.get().pollinations_api_key or "").strip()
    return settings.configured(who.key)


def has_key(who: Helper) -> bool:
    return bool(api_key(who)) and (who.id != "cloudflare" or bool(account_id(settings.configured("cloudflare_account"))))


class Roster:
    def __init__(self, helpers: tuple[Helper, ...], list_key: str, *, unknown: str, unknown_code: str, no_key_code: str) -> None:
        self.helpers = helpers
        self.by_id = {h.id: h for h in helpers}
        self.list_key = list_key
        self._unknown = (unknown, unknown_code)
        self._no_key_code = no_key_code
        self.last_results: dict[str, dict[str, Any]] = {}
        self.resting: dict[str, float] = {}
        self._lock = threading.Lock()

    def find(self, name: Any) -> Helper:
        found = self.by_id.get(str(name or ""))
        if found is None:
            raise ValidationError(self._unknown[0], code=self._unknown[1])
        return found

    # ---- the order, and which ones are on

    def _plan(self) -> list[tuple[str, bool]]:
        """Every service once, in order, with whether it is on. Off is saved as ``-id``."""
        try:
            doc = json.loads(settings.saved(self.list_key) or "[]")
        except ValueError:
            doc = []
        out: dict[str, bool] = {}
        for item in doc if isinstance(doc, list) else []:
            name = str(item)
            if name.removeprefix("-") in self.by_id:
                out.setdefault(name.removeprefix("-"), not name.startswith("-"))
        for who in self.helpers:
            out.setdefault(who.id, who.auto)
        return list(out.items())

    def ready(self) -> list[Helper]:
        """The ones that can work now, in the order they are tried."""
        return [self.by_id[i] for i, on in self._plan() if on and has_key(self.by_id[i])]

    def save_order(self, items: list[Any]) -> None:
        """Turn on exactly these, in this order.

        A service without a key is not on the person's screen, so it keeps its
        place and its state for when its key is added later.
        """
        wanted = list(dict.fromkeys(self.find(i).id for i in items))
        if any(not has_key(self.by_id[i]) for i in wanted):
            raise ValidationError("Add its key first.", code=self._no_key_code)
        turn = iter(wanted)
        plan = [
            f"{'' if on else '-'}{i}" if not has_key(self.by_id[i]) else next(turn) if i in wanted else f"-{i}"
            for i, on in self._plan()
        ]
        errors = settings.save_values({self.list_key: json.dumps(plan)})
        if errors:
            raise ValidationError(next(iter(errors.values())), code="bad_setting")
        settings.refresh()

    def view(self, *, removable: frozenset[str] = frozenset()) -> dict[str, Any]:
        """What the settings page shows. ``removable`` are keys the AI models use too, but that may be removed here."""
        ready = self.ready()
        on = {h.id for h in ready}
        return {
            "items": [{"id": h.id, "name": h.name, "model": h.model, "cost": h.cost, "last": self.last(h.id)} for h in ready],
            "services": [
                {
                    "id": h.id, "name": h.name, "key": h.key, "home": h.home, "note": h.note, "cost": h.cost,
                    "set": has_key(h), "on": h.id in on, "mask": settings.mask(api_key(h)),
                    "from_env": bool(api_key(h)) and not settings.is_saved(h.key),
                    "writes": h.id in services.BY_ID,
                    "remove": h.id not in services.BY_ID or h.id in removable,
                }
                for h in self.helpers
            ],
        }

    # ---- how each one did last time

    def note(self, name: str, ok: bool, text: str) -> None:
        with self._lock:
            self.last_results[name] = {"ok": ok, "text": text, "at": int(time.time() * 1000)}
            if ok:
                self.resting.pop(name, None)

    def last(self, name: str) -> dict[str, Any] | None:
        with self._lock:
            found = self.last_results.get(name)
            return dict(found) if found else None

    def forget(self, name: str) -> None:
        """A new or removed key makes the old result untrue."""
        with self._lock:
            self.last_results.pop(name, None)
            self.resting.pop(name, None)

    def rest(self, name: str, seconds: float) -> None:
        """Do not ask this one first for a while, so the rest of the work does not wait for it too."""
        with self._lock:
            self.resting[name] = time.monotonic() + seconds

    def awake_first(self, found: list[Helper]) -> list[Helper]:
        """The same ones, with those that just failed at the end."""
        with self._lock:
            now = time.monotonic()
            return sorted(found, key=lambda h: self.resting.get(h.id, 0) > now)
