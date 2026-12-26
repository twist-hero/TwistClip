"""The copy that TwistClip-Setup.exe installs: it brings its own Python and ffmpeg and updates by itself."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = (ROOT / "scripts" / "start.ps1").read_text(encoding="utf-8")


def _run(work: Path, script: str, **extra: str) -> str:
    powershell = shutil.which("powershell.exe")
    if os.name != "nt" or not powershell:
        pytest.skip("needs Windows PowerShell")
    env = {**os.environ, "TWISTCLIP_LAUNCHER_LIB_ONLY": "1", "NO_COLOR": "1", **extra}
    start = work / "scripts" / "start.ps1"
    proc = subprocess.run(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", f". '{start}'; {script}"],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    return proc.stdout.strip()


@pytest.fixture
def work(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "scripts", tmp_path / "copy" / "scripts")
    return tmp_path / "copy"


def test_only_the_installed_copy_counts_as_installed(work):
    assert _run(work, "Test-Installed") == "False"
    (work / ".twistclip-installed").write_text("version=1\n", encoding="ascii")
    assert _run(work, "Test-Installed") == "True"


def test_no_built_in_python_means_the_old_way(work):
    assert _run(work, "if (Get-BuiltInPython) { 'yes' } else { 'no' }") == "no"


def test_a_broken_built_in_python_is_not_used(work):
    exe = work / "runtime" / "python" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"not a program")
    assert _run(work, "if (Get-BuiltInPython) { 'yes' } else { 'no' }") == "no"


def test_the_built_in_ffmpeg_is_used_before_any_other(work, tmp_path):
    other = tmp_path / "other"
    mine = work / "runtime" / "ffmpeg" / "bin"
    for folder in (other, mine):
        folder.mkdir(parents=True)
        for name in ("ffmpeg.exe", "ffprobe.exe"):
            (folder / name).write_bytes(b"x")
    path = f"{other}{os.pathsep}{os.environ['PATH']}"
    assert Path(_run(work, "Find-FfmpegDir", PATH=path, TWISTCLIP_FFMPEG="")) == mine


def test_the_installed_copy_updates_without_asking():
    assert "Update-TwistClip -Prompt:(-not (Test-Installed))" in LAUNCHER


def test_the_installed_copy_does_not_fetch_the_optional_clip_finder():
    assert "elseif (-not $clipsaiOk -and $builtIn)" in LAUNCHER


def test_updates_do_not_copy_the_setup_sources():
    assert "'setup'" in LAUNCHER


def test_the_app_does_not_send_people_to_a_file_they_may_not_have():
    for path in ("apps/api/static/guide.js", "apps/api/routes.py"):
        assert "Start-TwistClip.bat" not in (ROOT / path).read_text(encoding="utf-8"), path


def test_the_window_hears_that_the_app_is_up():
    """TwistClip.exe waits for this line. Inside the script it would otherwise be kept as a return value."""
    assert "$env:TWISTCLIP_WINDOW -eq '1'" in LAUNCHER
    assert "& $venvPy @serverArgs | Out-Host" in LAUNCHER
    assert 'EnvironmentVariables["TWISTCLIP_WINDOW"] = "1"' in (ROOT / "setup" / "src" / "Launcher.cs").read_text(encoding="utf-8")


def _link(file: Path) -> tuple[str, str]:
    said = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", f"$l = (New-Object -ComObject WScript.Shell).CreateShortcut('{file}'); $l.TargetPath; $l.Arguments"],
        capture_output=True, text=True, timeout=60, check=True,
    ).stdout.splitlines()
    return said[0], said[1]


def test_an_older_copy_gets_uninstall_in_the_start_menu_once(work):
    menu = work.parent / "Menu"
    menu.mkdir()
    note = work / ".twistclip-installed"
    _run(work, "Add-UninstallLink")  # not installed: nothing happens
    assert not list(menu.iterdir())
    note.write_text(f"menu={menu / 'TwistClip.lnk'}\nitem=apps\n", encoding="utf-8")
    (work / "TwistClip.exe").write_bytes(b"x")
    _run(work, "Add-UninstallLink")
    link = menu / "Uninstall TwistClip.lnk"
    assert _link(link) == (str(work / "TwistClip.exe"), "/uninstall")
    assert f"menu={link}" in note.read_text(encoding="utf-8").splitlines()  # so uninstalling deletes it too
    link.unlink()
    _run(work, "Add-UninstallLink")
    assert not link.exists()


def test_the_setup_brings_an_uninstall_program():
    assert "'Uninstall.exe'" in (ROOT / "setup" / "build.ps1").read_text(encoding="utf-8")
    copy = (ROOT / "setup" / "src" / "Copy.cs").read_text(encoding="utf-8")
    assert 'Uninstaller = "Uninstall.exe"' in copy and '"Uninstall TwistClip.lnk"' in copy
