"""Receive a long video in small pieces.

A phone on mobile data loses its connection now and then. With one long upload that
means starting again; with pieces only the last one is sent again.
"""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import AsyncIterator

from twistclip import settings
from twistclip.domain.errors import NotFound, ValidationError
from twistclip.pipeline import ingest

PIECE = 8 * 1024 * 1024
KEEP = 24 * 3600
MAX_OPEN = 6
ROOM = 1024**3


class Upload:
    def __init__(self, path: Path, size: int) -> None:
        self.path = path
        self.size = size
        self.done = 0  # pieces stored, always in order
        self.used = time.time()
        self.lock = threading.Lock()

    @property
    def pieces(self) -> int:
        return -(-self.size // PIECE)


_open: dict[str, Upload] = {}
_lock = threading.Lock()


def _tidy() -> None:
    """Forget uploads nobody finished, also those from before a restart."""
    old = time.time() - KEEP
    for key, up in list(_open.items()):
        if up.used < old and not up.lock.locked():
            _open.pop(key).path.unlink(missing_ok=True)
    known = {up.path for up in _open.values()}
    for path in settings.get().work_dir.glob("pieces-*"):
        try:
            if path not in known and path.stat().st_mtime < old:
                path.unlink()
        except OSError:
            pass


def begin(name: object, size: object) -> dict[str, object]:
    if not isinstance(size, int) or isinstance(size, bool) or size < 1:
        raise ValidationError("That file is empty.", code="empty_file")
    if size > ingest.MAX_BYTES:
        raise ValidationError("That upload is too large.", code="source_too_large")
    suffix = Path(str(name or "")).suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,5}", suffix):
        suffix = ""
    work = settings.get().work_dir
    work.mkdir(parents=True, exist_ok=True)
    with _lock:
        _tidy()
        if len(_open) >= MAX_OPEN:
            raise ValidationError("Too many videos are being sent at once. Wait for one to finish.", code="too_many_uploads")
        waiting = sum(up.size - up.done * PIECE for up in _open.values())
        if shutil.disk_usage(work).free < size + waiting + ROOM:
            raise ValidationError("Your computer does not have enough free space for this video.", code="disk_full")
        key = os.urandom(12).hex()
        _open[key] = Upload(work / f"pieces-{key}{suffix}", size)
        _open[key].path.touch()
    return {"id": key, "piece_bytes": PIECE, "pieces": _open[key].pieces}


def _get(key: str) -> Upload:
    up = _open.get(key)
    if up is None:
        raise NotFound("This upload is not open any more. Send the video again.", code="upload_gone")
    return up


async def store(key: str, number: int, stream: AsyncIterator[bytes]) -> dict[str, int]:
    up = _get(key)
    if not up.lock.acquire(blocking=False):
        raise ValidationError("This piece is still being stored.", code="piece_busy")
    try:
        # The last stored piece may come again, when its answer got lost on the way.
        if number not in (up.done, up.done - 1) or number >= up.pieces:
            raise ValidationError("That piece does not fit here.", code="wrong_piece")
        want = min(PIECE, up.size - number * PIECE)
        got = 0
        with open(up.path, "r+b") as fh:
            fh.seek(number * PIECE)
            async for block in stream:
                got += len(block)
                if got > want:
                    raise ValidationError("That piece is too large.", code="wrong_piece")
                fh.write(block)
        if got != want:
            raise ValidationError("Part of that piece got lost. Send it again.", code="piece_short")
        up.done = max(up.done, number + 1)
        up.used = time.time()
        return {"stored": up.done, "pieces": up.pieces}
    except OSError as exc:
        raise ValidationError("Could not store the file on this computer.", code="asset_store_failed") from exc
    finally:
        up.lock.release()


def take(key: str) -> Path:
    """The whole file, once every piece is there. The upload is closed."""
    with _lock:
        up = _get(key)
        if up.lock.locked() or up.done < up.pieces or up.path.stat().st_size != up.size:
            raise ValidationError("The video is not complete yet.", code="upload_incomplete")
        _open.pop(key)
    return up.path


def drop(key: str) -> None:
    with _lock:
        up = _open.get(key)
        if up is None or up.lock.locked():
            return
        _open.pop(key)
    up.path.unlink(missing_ok=True)
