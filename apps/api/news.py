"""Which version this is, and what is new since the person last looked.

``news.json`` lists the versions, newest first. Add one at the top when people should
hear about a change. An update without a new entry still says that it was installed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from twistclip import settings
from twistclip.store import db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def read() -> list[dict[str, Any]]:
    return json.loads((HERE / "news.json").read_text(encoding="utf-8"))


def _installed() -> tuple[str, int | None]:
    """The commit the starter installed, and when. A developer's folder has neither."""
    stamp = ROOT / ".twistclip-version"
    try:
        build = stamp.read_text(encoding="ascii").strip()
        when = int(stamp.stat().st_mtime * 1000)
    except (OSError, ValueError):
        return "", None
    if (ROOT / ".git").exists() or not re.fullmatch(r"[0-9a-f]{40}", build):
        return "", None
    return build, when


def _note() -> Path:
    return settings.get().data_dir / "news-seen.json"


def used_before() -> bool:
    return db.query_one("SELECT 1 AS n FROM projects LIMIT 1") is not None


def mark_seen() -> None:
    _note().write_text(json.dumps({"build": _installed()[0], "version": read()[0]["version"]}), encoding="utf-8")


def view() -> dict[str, Any]:
    updates = read()
    build, when = _installed()
    try:
        seen = json.loads(_note().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = None
    if not isinstance(seen, dict):
        seen = None
    if build and seen is None and not used_before():
        # Somebody new: everything is new to them, so there is no update to tell about.
        mark_seen()
        seen = {"build": build}
    updated = bool(build) and (seen or {}).get("build") != build
    fresh: list[dict[str, Any]] = []
    if updated:
        versions = [u["version"] for u in updates]
        last = (seen or {}).get("version")
        fresh = updates[: versions.index(last)] if last in versions else updates[:1]
    return {"version": updates[0]["version"], "build": build[:7], "installed_at": when,
            "updated": updated, "fresh": fresh, "updates": updates}
