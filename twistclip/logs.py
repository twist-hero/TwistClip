"""In-memory log capture for the Settings & live log page.

The service prints nothing but its own startup banner, and a failed job stores
only its last error. An operator needs the lines around a failure. This module
keeps the last records of the ``twistclip`` logger in memory (never on disk, no
API key ever passes through it) and the UI streams them over SSE.

It is a diagnostic aid, not an audit log: a restart clears it.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Any

CAPACITY = 1500
LOGGER_NAME = "twistclip"
STARTED = time.time()

_LEVELS = {
    logging.DEBUG: "debug",
    logging.INFO: "info",
    logging.WARNING: "warn",
    logging.ERROR: "error",
    logging.CRITICAL: "error",
}


def get_logger() -> logging.Logger:
    return logging.getLogger(LOGGER_NAME)


class RingHandler(logging.Handler):
    """Keep the most recent records in a bounded deque, numbered by sequence."""

    def __init__(self, capacity: int = CAPACITY) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._items: deque[dict[str, Any]] = deque(maxlen=capacity)
        self._seq = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = record.getMessage()
        except Exception:  # noqa: BLE001 - formatting must never break a request
            text = str(record.msg)
        if record.exc_info:
            text = f"{text} ({record.exc_info[0].__name__ if record.exc_info[0] else 'error'})"
        item = {
            "seq": 0,
            "t": int(record.created * 1000),
            "level": _LEVELS.get(record.levelno, "info"),
            "text": text,
        }
        with self._lock:
            self._seq += 1
            item["seq"] = self._seq
            self._items.append(item)

    def since(self, after: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(i) for i in self._items if i["seq"] > after]

    def items(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(i) for i in self._items]

    def clear(self) -> int:
        with self._lock:
            count = len(self._items)
            self._items.clear()
            return count


_handler: RingHandler | None = None
_lock = threading.Lock()


def install() -> RingHandler:
    """Attach the ring to the app logger once. Safe to call many times."""
    global _handler
    with _lock:
        if _handler is not None:
            return _handler
        handler = RingHandler()
        logger = get_logger()
        logger.setLevel(logging.INFO)
        logger.addHandler(handler)
        _handler = handler
        return handler


def since(after: int = 0) -> list[dict[str, Any]]:
    return _handler.since(after) if _handler is not None else []


def items() -> list[dict[str, Any]]:
    return _handler.items() if _handler is not None else []


def clear() -> int:
    return _handler.clear() if _handler is not None else 0
