"""Test setup.

Two rules keep this suite honest:

* it never touches the operator's real data directory, and
* it never claims a media test passed when ffmpeg was absent — those skip loudly
  and the skip reason says which binary is missing.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="twistclip-tests-"))
os.environ["TWISTCLIP_DATA"] = str(_TMP / "data")
os.environ.setdefault("TWISTCLIP_WORKSPACE", "ws_test")
os.environ.setdefault("TWISTCLIP_PLAN", "studio")
# Tests must never call a model provider, even if the machine has a key.
os.environ.pop("TWISTCLIP_LLM_KEY", None)


def _find(binary: str, env: str) -> str | None:
    explicit = os.environ.get(env)
    if explicit and Path(explicit).is_file():
        return explicit
    return shutil.which(binary)


FFMPEG = _find("ffmpeg", "TWISTCLIP_FFMPEG")
FFPROBE = _find("ffprobe", "TWISTCLIP_FFPROBE")
if FFMPEG:
    os.environ["TWISTCLIP_FFMPEG"] = FFMPEG
if FFPROBE:
    os.environ["TWISTCLIP_FFPROBE"] = FFPROBE

HAS_FFMPEG = bool(FFMPEG and FFPROBE)
needs_ffmpeg = pytest.mark.skipif(
    not HAS_FFMPEG,
    reason="ffmpeg and ffprobe are required for media tests (set TWISTCLIP_FFMPEG / TWISTCLIP_FFPROBE)",
)


@pytest.fixture(scope="session")
def data_dir() -> Path:
    from twistclip import settings

    cfg = settings.refresh()
    cfg.ensure_dirs()
    return cfg.data_dir


@pytest.fixture(scope="session")
def workspace(data_dir: Path) -> str:
    from twistclip.store import db, repo

    db.migrate()
    repo.ensure_workspace("ws_test", "Test", "studio")
    return "ws_test"


@pytest.fixture(scope="session")
def spoken_video() -> Path:
    """A 24-second source with a sidecar transcript, generated once per session."""
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is required to build the fixture")
    folder = _TMP / "fixtures"
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / "spoken.mp4"
    if video.is_file():
        return video

    argv = [
        str(FFMPEG),
        "-y",
        "-hide_banner",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=320x240:rate=25:duration=24",
        "-f",
        "lavfi",
        "-i",
        "aevalsrc=0.25*sin(2*PI*180*t)*(0.5+0.5*abs(sin(2*PI*0.5*t))):s=44100:d=24",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-shortest",
        str(video),
    ]
    subprocess.run(argv, check=True, capture_output=True, timeout=180)

    video.with_suffix(".srt").write_text(
        """1
00:00:00,200 --> 00:00:04,000
What if the first four seconds decide everything?

2
00:00:04,400 --> 00:00:09,000
I spent three years learning this the hard way.

3
00:00:10,000 --> 00:00:14,500
Here is the part nobody tells you about editing.

4
00:00:15,000 --> 00:00:19,600
You do not need a better camera, you need a better opening.

5
00:00:20,000 --> 00:00:23,800
That is the whole trick, ask first and explain second.
""",
        encoding="utf-8",
    )
    return video


@pytest.fixture()
def clean_workspace(workspace: str):
    """A workspace id nobody else in the suite reuses."""
    import uuid

    from twistclip.store import repo

    ws = f"ws_{uuid.uuid4().hex[:8]}"
    repo.ensure_workspace(ws, "Scratch", "studio")
    return ws
