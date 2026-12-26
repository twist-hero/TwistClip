"""Speak a line into a WAV with the voice that comes with every Mac."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SAY = "/usr/bin/say"
# Both come with macOS. Without a wish, the Mac uses the voice chosen in its settings.
VOICES = {"female": "Samantha", "male": "Daniel"}


def available() -> bool:
    return sys.platform == "darwin" and Path(SAY).is_file()


def speak(text: str, out_wav: Path, gender: str = "") -> bool:
    if not available():
        return False
    # "say" reads [[...]] as commands, for example [[slnc 5000]].
    line = text.replace("[[", " ").replace("]]", " ")
    base = [SAY, "--file-format=WAVE", "--data-format=LEI16@22050", "-o", str(out_wav), "-f", "-"]
    wish = VOICES.get(gender)
    for argv in ([*base, "-v", wish], base) if wish else (base,):
        out_wav.unlink(missing_ok=True)
        try:
            done = subprocess.run(  # noqa: S603 - fixed argv, text goes through stdin
                argv, input=line.encode("utf-8"), capture_output=True, timeout=60, check=False
            )
        except (OSError, subprocess.SubprocessError):
            continue
        # A WAV with only a header is 44 bytes or a little more, and has no sound in it.
        if done.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 5000:
            return True
    return False
