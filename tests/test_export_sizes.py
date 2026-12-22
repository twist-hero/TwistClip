"""The export sizes on the page, and page loads that arrive together."""

from __future__ import annotations

import importlib
import re
import threading
import time
from pathlib import Path

from twistclip.domain.models import SHORT_SIDES, OutputPlan
from twistclip.pipeline import transcribe

APP_JS = Path(__file__).resolve().parents[1] / "apps" / "api" / "static" / "app.js"


def test_every_size_on_the_export_window_is_accepted():
    offered = re.search(r"const allowed = \[([\d, ]+)\]", APP_JS.read_text(encoding="utf-8"))
    assert offered
    sizes = [int(n) for n in offered.group(1).split(",")]
    assert 540 in sizes
    for size in sizes:
        assert size in SHORT_SIDES
        assert OutputPlan(short_side=size).short_side == size


def test_speech_checks_from_two_page_loads_take_turns(monkeypatch):
    active = 0
    peak = 0
    guard = threading.Lock()

    def slow_invalidate():
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with guard:
            active -= 1

    monkeypatch.setattr(importlib, "invalidate_caches", slow_invalidate)
    monkeypatch.setattr(transcribe, "_patch_av_open", lambda: None)
    threads = [threading.Thread(target=transcribe.faster_whisper_available) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == 1
