"""Every account a video can go to, and sending one video to several of them."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from twistclip.domain.errors import TwistclipError
from twistclip.publish import direct


class PublishError(RuntimeError):
    """Not every account got the video. The message says which did and which did not."""


def available() -> bool:
    return bool(direct.list_accounts())


def list_accounts() -> list[dict[str, Any]]:
    return direct.list_accounts()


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
    tiktok_video: Callable[[Callable[[float], None]], str | Path] | None = None,
) -> dict[str, Any]:
    """Send one video to every chosen account.

    ``tiktok_video`` makes the file for TikTok when that has to be another one.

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
    own = [i for i in ids if i.removeprefix(direct.PREFIX) in direct.NAMES and i.startswith(direct.PREFIX)]
    out: dict[str, Any] = {"direct": []}
    done: list[str] = []
    failed: list[str] = []
    for n, iid in enumerate(own):
        platform = iid.removeprefix(direct.PREFIX)
        tell = (lambda share, n=n: on_progress((n + share) / len(own))) if on_progress else (lambda share: None)
        video = path
        try:
            if platform == "tiktok" and tiktok_video:
                video = tiktok_video(lambda share, tell=tell: tell(share / 2))
                tell = lambda share, whole=tell: whole(0.5 + share / 2)  # noqa: E731
            out["direct"].append(
                direct.post(
                    platform, video, title=title, content=content, when=when, date=date,
                    chosen=(account_settings or {}).get(iid),
                    on_progress=tell,
                )
            )
            done.append(direct.NAMES[platform])
        except (direct.DirectError, TwistclipError) as exc:
            failed.append(f"{direct.NAMES.get(platform, platform)}: {exc}")
    if len(own) < len(ids):
        # Chosen before Postiz was taken out of TwistClip.
        failed.append("An account you chose is not connected to TwistClip any more. Choose YouTube or TikTok.")
    if failed:
        sent = f" It did go to {' and '.join(done)}, so leave {'that' if len(done) == 1 else 'those'} out next time." if done else ""
        raise PublishError(" ".join(failed) + sent)
    return out
