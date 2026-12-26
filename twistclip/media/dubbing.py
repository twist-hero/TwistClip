"""Make a spoken line for each caption on this computer, with its own voice.

No cloud voice service and no key: Windows and macOS have a speech engine. Each cue
becomes one small WAV, placed at its own time, so the voice follows the picture.
The result is a robot voice, not a clone; it is meant as a first pass.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from twistclip.domain.errors import ValidationError
from twistclip.domain.models import DubClip, RenderPlan

from . import mac_voice
from .translate import plain

SPEAK_PS1 = r"""
Add-Type -AssemblyName System.Speech
$text = [Console]::In.ReadToEnd()
if ([string]::IsNullOrWhiteSpace($text)) { exit 1 }
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SetOutputToWaveFile($args[0])
$s.Speak($text)
$s.Dispose()
"""

MAX_LINES = 40


def available() -> bool:
    return os.name == "nt" or mac_voice.available()


def dub_plan(plan: RenderPlan, workdir: str | Path) -> RenderPlan:
    """Return a copy of the plan with one spoken WAV per cue."""
    if not plan.captions or not plan.captions.cues:
        return plan
    if not available():
        raise ValidationError(
            "Dubbing needs a voice that this computer does not have.",
            code="dub_unavailable",
        )
    work = Path(workdir)
    script = work / "speak.ps1"
    script.write_text(SPEAK_PS1, encoding="utf-8")
    lines = [cue for cue in plan.captions.cues if cue.style in {"base", "headline"} and plain(cue.text)]
    clips: list[DubClip] = []
    for index, cue in enumerate(lines[:MAX_LINES]):
        text = plain(cue.text)
        target = work / f"dub-{index:02d}.wav"
        if os.name != "nt":
            if mac_voice.speak(text, target):
                clips.append(DubClip(path=str(target), start_ms=cue.start_ms))
            continue
        try:
            subprocess.run(  # noqa: S603 - fixed argv, text goes through stdin
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    str(target),
                ],
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if target.is_file() and target.stat().st_size > 0:
            clips.append(DubClip(path=str(target), start_ms=cue.start_ms))
    if not clips:
        raise ValidationError(
            "The voice of this computer made no sound for this clip. Try a shorter clip.",
            code="dub_failed",
        )
    return plan.model_copy(
        update={"audio": plan.audio.model_copy(update={"dub": True, "dub_files": clips})}
    )
