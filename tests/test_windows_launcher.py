"""Windows one-click launcher: bat file, PowerShell bootstrap, share zip and auto-updates."""

from __future__ import annotations

import functools
import http.server
import json
import os
import shutil
import subprocess
import threading
import time
import webbrowser
import zipfile
from pathlib import Path

import pytest
import uvicorn

from twistclip import cli

ROOT = Path(__file__).resolve().parents[1]


def _powershell() -> str | None:
    return shutil.which("powershell.exe") or shutil.which("powershell")


def _git(args: list[str], cwd: Path, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=60,
    )
    if check:
        assert proc.returncode == 0, proc.stderr or proc.stdout
    return proc.stdout.strip()


def _make_remote_repo(tmp_path: Path) -> tuple[Path, Path]:
    """A local bare git repo (as origin) and a developer clone with a minimal TwistClip tree."""
    remote = tmp_path / "remote.git"
    _git(["init", "--bare", str(remote)], tmp_path)
    dev = tmp_path / "dev"
    _git(["init", str(dev)], tmp_path)
    _git(["checkout", "-B", "main"], dev)
    shutil.copytree(ROOT / "scripts", dev / "scripts")
    (dev / "apps" / "api").mkdir(parents=True)
    (dev / "twistclip").mkdir()
    (dev / "tools").mkdir()
    (dev / "apps" / "api" / "main.py").write_text("v1\n", encoding="utf-8")
    (dev / "twistclip" / "cli.py").write_text("v1\n", encoding="utf-8")
    (dev / "pyproject.toml").write_text("v1\n", encoding="utf-8")
    (dev / "tools" / "mcp_server.py").write_text("v1\n", encoding="utf-8")
    _git(["add", "-A"], dev)
    _git(["commit", "-m", "v1"], dev)
    _git(["remote", "add", "origin", str(remote)], dev)
    _git(["push", "-u", "origin", "main"], dev)
    _git(["symbolic-ref", "HEAD", "refs/heads/main"], remote)
    return remote, dev


def _push_v2(dev: Path) -> str:
    (dev / "apps" / "api" / "main.py").write_text("v2\n", encoding="utf-8")
    (dev / "twistclip" / "cli.py").write_text("v2\n", encoding="utf-8")
    (dev / "pyproject.toml").write_text("v2\n", encoding="utf-8")
    (dev / "tools" / "mcp_server.py").write_text("v2\n", encoding="utf-8")
    (dev / "scripts" / "extra.txt").write_text("new script file\n", encoding="utf-8")
    # Developer files that should not be copied onto a friend's zip install.
    (dev / "docs").mkdir()
    (dev / "docs" / "internal.md").write_text("secret plans\n", encoding="utf-8")
    (dev / "_scratch.py").write_text("print('scratch')\n", encoding="utf-8")
    _git(["add", "-A"], dev)
    _git(["commit", "-m", "v2"], dev)
    _git(["push", "origin", "main"], dev)
    return _git(["rev-parse", "HEAD"], dev)


def _update_env(remote: Path, **extra: str) -> dict[str, str]:
    env = os.environ.copy()
    env["TWISTCLIP_UPDATE_REPO"] = str(remote)
    env["TWISTCLIP_UPDATE_BRANCH"] = "main"
    env.pop("TWISTCLIP_UPDATE_ARCHIVE_URL", None)
    env.update(extra)
    return env


def _run_update(
    powershell: str,
    script: Path,
    env: dict[str, str],
    *,
    input_text: str | None = None,
    extra_args: list[str] | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-UpdateOnly",
            "-NoPause",
            *(extra_args or []),
        ],
        capture_output=True,
        text=True,
        input=input_text,
        timeout=120,
        env=env,
    )


def test_cli_serve_has_open_browser_flag():
    parser = cli.build_parser()
    assert parser.parse_args(["serve"]).open_browser is False
    assert parser.parse_args(["serve", "--open-browser"]).open_browser is True


def test_cmd_serve_opens_browser_when_ready(monkeypatch, workspace):
    opened: list[str] = []

    class FakeServer:
        def __init__(self, config):
            self.config = config
            self.started = False

        def run(self, sockets=None):
            self.started = True
            try:
                deadline = time.time() + 2.0
                while not opened and time.time() < deadline:
                    time.sleep(0.01)
            finally:
                self.started = False
                for sock in sockets or []:
                    try:
                        sock.close()
                    except OSError:
                        pass

    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    args = cli.build_parser().parse_args(["serve", "--port", "0", "--open-browser", "--log-level", "critical"])

    assert cli.cmd_serve(args) == 0
    assert len(opened) == 1
    assert opened[0].startswith("http://localhost:")
    assert opened[0].endswith("/")


def test_cmd_serve_does_not_open_browser_by_default(monkeypatch, workspace):
    opened: list[str] = []

    class FakeServer:
        def __init__(self, config):
            self.started = False

        def run(self, sockets=None):
            self.started = True
            try:
                time.sleep(0.1)
            finally:
                self.started = False
                for sock in sockets or []:
                    try:
                        sock.close()
                    except OSError:
                        pass

    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    args = cli.build_parser().parse_args(["serve", "--port", "0", "--log-level", "critical"])

    assert cli.cmd_serve(args) == 0
    assert opened == []


def test_launcher_files_exist():
    bat = ROOT / "Start-TwistClip.bat"
    ps1 = ROOT / "scripts" / "start.ps1"
    assert bat.is_file()
    assert ps1.is_file()

    bat_text = bat.read_text(encoding="utf-8")
    assert "scripts\\start.ps1" in bat_text
    assert "-ExecutionPolicy Bypass" in bat_text
    assert "pause" in bat_text.lower()
    assert "TWISTCLIP PRO" in bat_text
    assert all(ord(ch) < 128 for ch in bat_text)

    script = ps1.read_text(encoding="utf-8")
    # First run bootstraps everything the app needs; later runs reuse it.
    for needle in (
        "3.12.8",
        "python.org",
        "InstallAllUsers=0",
        "Get-AuthenticodeSignature",
        "-m venv",
        "pip install",
        "ffmpeg-release-essentials.zip",
        "TWISTCLIP_FFMPEG",
        "TWISTCLIP_FFPROBE",
        "--open-browser",
        "twistclip.cli",
        # Pro startup screen with big ASCII logo, version/build and status.
        "function Show-Banner",
        "function Get-AppVersion",
        "function Get-FfmpegVersion",
        "TWISTCLIP PRO",
        "TWISTCLIP READY",
        "Write-Field 'Version'",
        "Write-Field 'Python'",
        "Write-Field 'ffmpeg'",
    ):
        assert needle in script, needle
    assert all(ord(ch) < 128 for ch in script)

    # Never embed secrets or user-specific paths in the shared launcher.
    assert "C:\\Users\\CLEMENT" not in script
    assert "C:\\Users\\CLEMENT" not in bat_text


def test_launcher_powershell_syntax():
    powershell = _powershell()
    if not powershell:
        return
    for ps1 in (ROOT / "scripts" / "start.ps1", ROOT / "scripts" / "make-share-zip.ps1"):
        command = (
            "$e = $null; "
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ps1}', [ref]$null, [ref]$e); "
            "if ($e) { $e | ForEach-Object { Write-Error $_.Message }; exit 1 }"
        )
        proc = subprocess.run(
            [powershell, "-NoLogo", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr or proc.stdout


def test_launcher_ui_process_run_and_cancel(tmp_path):
    powershell = _powershell()
    if os.name != "nt" or not powershell:
        pytest.skip("needs Windows PowerShell")

    ps1 = ROOT / "scripts" / "start.ps1"
    helper = tmp_path / "ui_helper.ps1"
    helper.write_text(
        "$env:TWISTCLIP_LAUNCHER_LIB_ONLY = '1'\n"
        f". '{str(ps1).replace(chr(39), chr(39) * 2)}'\n"
        "$ok = Invoke-UiProcess -FilePath $env:ComSpec -Arguments '/c \"echo one & echo two & exit /b 3\"' -Label 'Capture check'\n"
        "Write-Output ('CAPTURE_EXIT=' + $ok.ExitCode + ' OUT=' + (($ok.StdOut | ForEach-Object { $_.Trim() }) -join '|'))\n"
        "function Test-UiCancelKey { return $true }\n"
        "$script:UiCanAnimate = $true\n"
        "$sw = [System.Diagnostics.Stopwatch]::StartNew()\n"
        "$c = Invoke-UiProcess -FilePath $env:ComSpec -Arguments '/c \"ping -n 15 127.0.0.1 >nul\"' -Label 'Cancel check' -AllowCancel\n"
        "$sw.Stop()\n"
        "Write-Output ('CANCEL_RESULT=' + $c.Cancelled + ' EXIT=' + $c.ExitCode + ' FAST=' + ($sw.Elapsed.TotalSeconds -lt 10))\n",
        encoding="ascii",
    )
    proc = subprocess.run(
        [powershell, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(helper)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "CAPTURE_EXIT=3 OUT=one|two" in proc.stdout
    assert "CANCEL_RESULT=True EXIT=-1 FAST=True" in proc.stdout


def test_launcher_console_panel_helpers(tmp_path):
    powershell = _powershell()
    if os.name != "nt" or not powershell:
        pytest.skip("needs Windows PowerShell")

    ps1 = ROOT / "scripts" / "start.ps1"
    helper = tmp_path / "panel_helper.ps1"
    helper.write_text(
        "$env:TWISTCLIP_LAUNCHER_LIB_ONLY = '1'\n"
        f". '{str(ps1).replace(chr(39), chr(39) * 2)}'\n"
        "$s0 = Get-UiPipStage @()\n"
        "$s1 = Get-UiPipStage @('Collecting faster-whisper', 'Looking in indexes: https://pypi.org/simple')\n"
        "$s2 = Get-UiPipStage @('Collecting x', 'Installing collected packages: x')\n"
        "$s3 = Get-UiPipStage @('Successfully installed x')\n"
        "Write-Output ('STAGES=' + $s0 + ',' + $s1 + ',' + $s2 + ',' + $s3)\n"
        "$b1 = (New-UiBarSegments -Percent 50 -BarWidth 10 -Tick 0 | ForEach-Object { $_.Text }) -join ''\n"
        "$b2 = (New-UiBarSegments -Percent -1 -BarWidth 10 -Tick 3 | ForEach-Object { $_.Text }) -join ''\n"
        "$b3 = (New-UiBarSegments -Percent 100 -BarWidth 10 -Tick 0 | ForEach-Object { $_.Text }) -join ''\n"
        "Write-Output ('BARS=' + $b1 + '|' + $b2 + '|' + $b3)\n"
        "Write-Output ('LIMIT=' + (Limit-UiText ('abc' + [char]9 + 'def') 5))\n",
        encoding="ascii",
    )
    proc = subprocess.run(
        [powershell, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(helper)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "STAGES=0,1,2,3" in proc.stdout
    bars_line = next(line for line in proc.stdout.splitlines() if line.startswith("BARS="))
    parts = bars_line[len("BARS="):].split("|")
    assert parts[0] == "[#####>....]"
    assert "[##########]" == parts[2]
    assert len(parts[1]) == 12
    assert "====>" in parts[1]
    assert "LIMIT=ab..." in proc.stdout


def test_make_share_zip_and_update_source_files():
    bat = ROOT / "Make-Share-Zip.bat"
    ps1 = ROOT / "scripts" / "make-share-zip.ps1"
    assert bat.is_file()
    assert ps1.is_file()

    bat_text = bat.read_text(encoding="utf-8")
    assert "scripts\\make-share-zip.ps1" in bat_text
    assert "-ExecutionPolicy Bypass" in bat_text
    assert "pause" in bat_text.lower()
    assert "TWISTCLIP PRO" in bat_text
    assert all(ord(ch) < 128 for ch in bat_text)

    script = ps1.read_text(encoding="utf-8")
    for needle in (
        "CreateFromDirectory",
        "twistclip-version",
        "update-source.json",
        "ls-files",
        "Start-TwistClip.bat",
        "NoNetwork",
        "TWISTCLIP PRO",
        "SHARE ZIP READY",
        "Zip file",
        "Folder",
    ):
        assert needle in script, needle
    assert all(ord(ch) < 128 for ch in script)

    config = json.loads((ROOT / "scripts" / "update-source.json").read_text(encoding="utf-8"))
    assert "twist-hero/TwistClip" in config["repo"]
    assert config["branch"] == "main"

    start_script = (ROOT / "scripts" / "start.ps1").read_text(encoding="utf-8")
    for needle in (
        "-SkipUpdate",
        "-UpdateOnly",
        "update-source.json",
        ".twistclip-version",
        "TWISTCLIP_UPDATE_REPO",
        "TWISTCLIP_UPDATE_BRANCH",
        "ls-remote",
        "--ff-only",
        "codeload.github.com",
        "System.IO.Compression.FileSystem",
        "Get-FileHash",
        "merge-base",
        "UPDATE AVAILABLE",
        "Install the new version now?",
        "-PromptUpdate",
    ):
        assert needle in start_script, needle

    for path in (bat, ps1, ROOT / "Start-TwistClip.bat", ROOT / "scripts" / "start.ps1"):
        assert "C:\\Users\\CLEMENT" not in path.read_text(encoding="utf-8")


def test_make_share_zip_builds_clean_zip(tmp_path):
    powershell = _powershell()
    if os.name != "nt" or not powershell or not shutil.which("git") or not (ROOT / ".git").exists():
        pytest.skip("needs Windows PowerShell, git and a git checkout")

    out = tmp_path / "share.zip"
    proc = subprocess.run(
        [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "scripts" / "make-share-zip.ps1"),
            "-Output",
            str(out),
            "-NoNetwork",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert out.is_file()

    head = _git(["rev-parse", "HEAD"], ROOT)
    with zipfile.ZipFile(out) as archive:
        raw_names = archive.namelist()
        names = [name.replace("\\", "/") for name in raw_names]
        by_norm = {name.replace("\\", "/"): name for name in raw_names}

        assert all(name.startswith("TwistClip/") for name in names)
        for needed in (
            "TwistClip/Start-TwistClip.bat",
            "TwistClip/HOW-TO-INSTALL-TWISTCLIP.txt",
            "TwistClip/Make-Share-Zip.bat",
            "TwistClip/scripts/start.ps1",
            "TwistClip/scripts/make-share-zip.ps1",
            "TwistClip/scripts/update-source.json",
            "TwistClip/pyproject.toml",
            "TwistClip/apps/api/main.py",
            "TwistClip/twistclip/cli.py",
            "TwistClip/.twistclip-version",
        ):
            assert needed in by_norm, needed
        assert archive.read(by_norm["TwistClip/.twistclip-version"]).decode("ascii").strip() == head

        bad_tokens = (
            ".venv/",
            ".git/",
            "/tests/",
            "/docs/",
            "/desktop/",
            "/reports/",
            "__pycache__",
            "/tools/yt-dlp/",
            "_smoke",
            "MYFACELESSAI",
        )
        for name in names:
            for token in bad_tokens:
                assert token not in name, name


def test_make_share_zip_from_a_zip_install(tmp_path):
    """No git history: the build comes from the stamp and the person's own videos stay out."""
    powershell = _powershell()
    if os.name != "nt" or not powershell:
        pytest.skip("needs Windows PowerShell")

    app = tmp_path / "app"
    for rel in (
        "Start-TwistClip.bat",
        "HOW-TO-INSTALL-TWISTCLIP.txt",
        "scripts/start.ps1",
        "scripts/make-share-zip.ps1",
        "scripts/update-source.json",
        "pyproject.toml",
        "apps/api/main.py",
        "twistclip/cli.py",
    ):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, app / rel)
    sha = "abc1234" + "0" * 33
    (app / ".twistclip-version").write_text(sha + "\n", encoding="ascii")
    (app / "my holiday.mp4").write_bytes(b"private")

    out = tmp_path / "share.zip"
    proc = subprocess.run(
        [powershell, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(app / "scripts" / "make-share-zip.ps1"), "-Output", str(out), "-NoNetwork"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "build abc1234" in proc.stdout
    assert "\x1b[" not in proc.stdout  # piped output stays plain text
    with zipfile.ZipFile(out) as archive:
        names = [name.replace("\\", "/") for name in archive.namelist()]
    assert "TwistClip/.twistclip-version" in names
    assert not [name for name in names if name.endswith(".mp4")]


def test_launcher_git_copy_updates_itself(tmp_path):
    powershell = _powershell()
    if os.name != "nt" or not powershell or not shutil.which("git"):
        pytest.skip("needs Windows PowerShell and git")

    remote, dev = _make_remote_repo(tmp_path)
    work = tmp_path / "work"
    _git(["clone", str(remote), str(work)], tmp_path)
    env = _update_env(remote)

    first = _git(["rev-parse", "HEAD"], work)
    proc = _run_update(powershell, work / "scripts" / "start.ps1", env)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "up to date" in proc.stdout.lower()
    assert _git(["rev-parse", "HEAD"], work) == first

    second = _push_v2(dev)
    proc = _run_update(powershell, work / "scripts" / "start.ps1", env)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "updated twistclip" in proc.stdout.lower()
    assert _git(["rev-parse", "HEAD"], work) == second
    assert (work / "apps" / "api" / "main.py").read_text(encoding="utf-8").strip() == "v2"
    assert (work / "scripts" / "extra.txt").is_file()
    assert (work / ".twistclip-version").read_text(encoding="ascii").strip() == second

    # Local code edits are never overwritten by an update.
    (work / "apps" / "api" / "main.py").write_text("my local edit\n", encoding="utf-8")
    (dev / "apps" / "api" / "main.py").write_text("v3\n", encoding="utf-8")
    _git(["add", "-A"], dev)
    _git(["commit", "-m", "v3"], dev)
    _git(["push", "origin", "main"], dev)
    proc = _run_update(powershell, work / "scripts" / "start.ps1", env)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "local code changes" in proc.stdout.lower()
    assert _git(["rev-parse", "HEAD"], work) == second
    assert (work / "apps" / "api" / "main.py").read_text(encoding="utf-8").strip() == "my local edit"


def test_launcher_prompts_before_installing_update(tmp_path):
    powershell = _powershell()
    if os.name != "nt" or not powershell or not shutil.which("git"):
        pytest.skip("needs Windows PowerShell and git")

    remote, dev = _make_remote_repo(tmp_path)
    work = tmp_path / "work"
    _git(["clone", str(remote), str(work)], tmp_path)
    env = _update_env(remote)
    first = _git(["rev-parse", "HEAD"], work)

    second = _push_v2(dev)
    skipped = _run_update(
        powershell,
        work / "scripts" / "start.ps1",
        env,
        input_text="n\n",
        extra_args=["-PromptUpdate"],
    )
    assert skipped.returncode == 0, skipped.stderr or skipped.stdout
    assert "UPDATE AVAILABLE" in skipped.stdout
    assert "Install the new version now? [Y/n]" in skipped.stdout
    assert "Update skipped" in skipped.stdout
    assert _git(["rev-parse", "HEAD"], work) == first
    assert (work / "apps" / "api" / "main.py").read_text(encoding="utf-8").strip() == "v1"

    accepted = _run_update(
        powershell,
        work / "scripts" / "start.ps1",
        env,
        input_text="\n",
        extra_args=["-PromptUpdate"],
    )
    assert accepted.returncode == 0, accepted.stderr or accepted.stdout
    assert "UPDATE AVAILABLE" in accepted.stdout
    assert "UPGRADING TWISTCLIP" in accepted.stdout
    assert "Updated TwistClip" in accepted.stdout
    assert _git(["rev-parse", "HEAD"], work) == second
    assert (work / "apps" / "api" / "main.py").read_text(encoding="utf-8").strip() == "v2"


def test_launcher_zip_copy_updates_from_archive(tmp_path):
    powershell = _powershell()
    if os.name != "nt" or not powershell or not shutil.which("git"):
        pytest.skip("needs Windows PowerShell and git")

    remote, dev = _make_remote_repo(tmp_path)
    first = _git(["rev-parse", "HEAD"], dev)

    # Simulate an unzipped friend install: no .git folder, with version stamp and local tool data.
    work = tmp_path / "work"
    shutil.copytree(ROOT / "scripts", work / "scripts")
    (work / "apps" / "api").mkdir(parents=True)
    (work / "twistclip").mkdir()
    (work / "tools" / "yt-dlp").mkdir(parents=True)
    (work / "apps" / "api" / "main.py").write_text("v1\n", encoding="utf-8")
    (work / "twistclip" / "cli.py").write_text("v1\n", encoding="utf-8")
    (work / "pyproject.toml").write_text("v1\n", encoding="utf-8")
    (work / "tools" / "mcp_server.py").write_text("v1\n", encoding="utf-8")
    (work / "tools" / "yt-dlp" / "keep.txt").write_text("keep me\n", encoding="utf-8")
    (work / ".twistclip-version").write_text(first + "\n", encoding="ascii")

    second = _push_v2(dev)
    archive_path = tmp_path / "update.zip"
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(dev.rglob("*")):
            if not path.is_file():
                continue
            if ".git" in path.relative_to(dev).parts:
                continue
            arcname = (Path("TwistClip-main") / path.relative_to(dev)).as_posix()
            archive.write(path, arcname=arcname)

    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = functools.partial(QuietHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/update.zip"
        env = _update_env(remote, TWISTCLIP_UPDATE_ARCHIVE_URL=url)
        proc = _run_update(powershell, work / "scripts" / "start.ps1", env)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "updated twistclip" in proc.stdout.lower()
    assert "Downloaded update archive" in proc.stdout
    assert "Update package verified" in proc.stdout
    assert (work / "apps" / "api" / "main.py").read_text(encoding="utf-8").strip() == "v2"
    assert (work / "twistclip" / "cli.py").read_text(encoding="utf-8").strip() == "v2"
    assert (work / "pyproject.toml").read_text(encoding="utf-8").strip() == "v2"
    assert (work / "tools" / "mcp_server.py").read_text(encoding="utf-8").strip() == "v2"
    assert (work / "scripts" / "extra.txt").is_file()
    assert (work / "tools" / "yt-dlp" / "keep.txt").read_text(encoding="utf-8").strip() == "keep me"
    assert (work / ".twistclip-version").read_text(encoding="ascii").strip() == second
    # Developer-only files are not copied onto the friend's install.
    assert not (work / "docs").exists()
    assert not (work / "_scratch.py").exists()
    leftovers = [p.name for p in work.iterdir() if "twistclip-new" in p.name or "twistclip-old" in p.name]
    assert leftovers == []
