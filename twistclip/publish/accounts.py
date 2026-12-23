"""Every account a video can go to: the direct ones first, then those in Postiz."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from twistclip.publish import direct, postiz


class PublishError(RuntimeError):
    """Not every account got the video. The message says which did and which did not."""


def available() -> bool:
    return bool(direct.list_accounts()) or postiz.available()


def list_accounts() -> tuple[list[dict[str, Any]], str]:
    """(accounts, what went wrong with Postiz). A Postiz problem never hides the direct ones."""
    items, problem = direct.list_accounts(), ""
    if postiz.available():
        try:
            items += postiz.list_integrations()
        except postiz.PostizError as exc:
            problem = str(exc)
    return items, problem


def publish(
    path: str | Path,
    *,
    account_ids: list[str],
    content: str = "",
    title: str = "",
    when: str = "now",
    date: str | None = None,
    account_settings: dict[str, dict[str, Any]] | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Send one video to every chosen account.

    One account failing does not stop the others. The error then names the ones
    that worked, so nobody posts there twice.
    """
    if when not in {"now", "schedule", "draft"}:
        raise PublishError("Choose now, a time, or a draft.")
    if when == "schedule" and not date:
        raise PublishError("Choose a date and time.")
    ids = list(dict.fromkeys(str(x) for x in account_ids))
    if not ids:
        raise PublishError("Pick at least one social account.")
    own = [i for i in ids if i.startswith(direct.PREFIX)]
    rest = [i for i in ids if i not in own]
    out: dict[str, Any] = {"direct": []}
    done: list[str] = []
    failed: list[str] = []
    for n, iid in enumerate(own):
        platform = iid.removeprefix(direct.PREFIX)
        try:
            out["direct"].append(
                direct.post(
                    platform, path, title=title, content=content, when=when, date=date,
                    chosen=(account_settings or {}).get(iid),
                    on_progress=(lambda share, n=n: on_progress((n + share) / len(own))) if on_progress else None,
                )
            )
            done.append(direct.NAMES[platform])
        except direct.DirectError as exc:
            failed.append(f"{direct.NAMES.get(platform, platform)}: {exc}")
    if rest:
        try:
            out["media"] = postiz.upload_file(path)
            out["post"] = postiz.create_post(
                integration_ids=rest, content=content, media=out["media"], schedule_type=when, date=date,
                integration_settings=account_settings, title=title,
            )
            done.append("Postiz")
        except postiz.PostizError as exc:
            failed.append(f"Postiz: {exc}" if own else str(exc))
    if failed:
        sent = f" It did go to {' and '.join(done)}, so leave {'that' if len(done) == 1 else 'those'} out next time." if done else ""
        raise PublishError(" ".join(failed) + sent)
    return out
