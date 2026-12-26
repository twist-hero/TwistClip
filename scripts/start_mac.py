"""Starts TwistClip on a Mac. The same job as start.ps1 on Windows.

TwistClip.app holds Python, ffmpeg and one copy of this code. The app itself is
never written to, so macOS always finds it as it was made. What it does, in order:

  1. The first time, copies the code out of the app into
     ~/Library/Application Support/TwistClip App and carries on from that copy.
  2. If TwistClip is already running on this Mac, says where.
  3. Asks GitHub for a newer version and installs it.
  4. Adds Python packages when the new version needs other ones.
  5. Starts TwistClip.

The window (setup/mac/main.swift) reads the lines printed here. They are the same
lines start.ps1 prints. Projects and settings live in another folder,
~/Library/Application Support/TWISTCLIP, and are never touched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import sysconfig
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
STAMP = ".twistclip-version"
MARKER = ".twistclip-ready"
# Without these a folder is not a TwistClip that can start on a Mac.
MUST_HAVE = ("pyproject.toml", "apps/api/main.py", "twistclip/cli.py", "scripts/start_mac.py")
# Developer files and the files of the Windows copy.
SKIP = {
    "tests", "docs", "desktop", "setup", "reports", "research", ".github", ".git", ".gitignore",
    "Start-TwistClip.bat", "Make-Share-Zip.bat", "HOW-TO-INSTALL-TWISTCLIP.txt",
    "MYFACELESSAI_DASHBOARD_ANALYSIS.md", "rea-dashboard.evidence.json",
}
SHA = re.compile(r"[0-9a-f]{40}")


def step(text: str) -> None:
    print(f"\n  > {text}", flush=True)


def ok(text: str) -> None:
    print(f"    [ok] {text}", flush=True)


def warn(text: str) -> None:
    print(f"    [!!] {text}", flush=True)


def fatal(text: str) -> None:
    print(f"    [XX] {text}", flush=True)
    raise SystemExit(1)


def default_home() -> Path:
    # Not "TwistClip": a Mac sees no difference between that and the TWISTCLIP data folder.
    return Path.home() / "Library" / "Application Support" / "TwistClip App"


# --------------------------------------------------------------------------- #
# the copy of the code
# --------------------------------------------------------------------------- #


def complete(folder: Path) -> bool:
    return all((folder / name).is_file() for name in MUST_HAVE)


def starts(folder: Path) -> bool:
    """The starter in this copy can at least be read by Python."""
    try:
        compile((folder / "scripts" / "start_mac.py").read_bytes(), "start_mac.py", "exec")
    except (OSError, SyntaxError, ValueError):
        return False
    return True


def seed(source: Path, home: Path) -> Path:
    """The copy to run. Made again from the app when it is missing or damaged."""
    code = home / "app"
    if complete(code) and starts(code):
        return code
    home.mkdir(parents=True, exist_ok=True)
    fresh, broken = home / "app.new", home / "app.old"
    for left in (fresh, broken):
        shutil.rmtree(left, ignore_errors=True)
    shutil.copytree(source, fresh, ignore=shutil.ignore_patterns("__pycache__"))
    if code.exists():
        code.rename(broken)
    fresh.rename(code)
    shutil.rmtree(broken, ignore_errors=True)
    return code


# --------------------------------------------------------------------------- #
# updates
# --------------------------------------------------------------------------- #


def fetch(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "TwistClip"})
    with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310 - https, or a test address
        return answer.read()


def update_source(code: Path) -> tuple[str, str]:
    """("owner/name", branch) of the GitHub copy that updates come from."""
    repo, branch = "https://github.com/twist-hero/TwistClip.git", "main"
    try:
        doc = json.loads((code / "scripts" / "update-source.json").read_text(encoding="utf-8-sig"))
        repo, branch = str(doc.get("repo") or repo), str(doc.get("branch") or branch)
    except (OSError, ValueError, AttributeError):
        pass
    repo = os.environ.get("TWISTCLIP_UPDATE_REPO") or repo
    branch = os.environ.get("TWISTCLIP_UPDATE_BRANCH") or branch
    found = re.search(r"github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$", repo.strip())
    return (f"{found[1]}/{found[2]}" if found else ""), branch.strip()


def newest(repo: str, branch: str) -> str:
    """The newest version on GitHub, or "" when GitHub cannot be reached."""
    try:
        sha = str(json.loads(fetch(f"https://api.github.com/repos/{repo}/commits/{branch}", 10))["sha"])
        if SHA.fullmatch(sha):
            return sha
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:  # The same list without a limit on how often one may ask.
        feed = fetch(f"https://github.com/{repo}/commits/{branch}.atom", 10).decode("utf-8", "replace")
        found = re.search(r"Commit/([0-9a-f]{40})", feed)
        return found[1] if found else ""
    except (OSError, ValueError):
        return ""


def installed(code: Path) -> str:
    try:
        text = (code / STAMP).read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return ""
    return text if SHA.fullmatch(text) else ""


def overlay(source: Path, target: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)
        return
    # Whole or not at all: this can be the very file that is running.
    part = target.with_name(target.name + ".part")
    shutil.copyfile(source, part)
    os.replace(part, target)


def install(source: Path, code: Path) -> None:
    """Put a new version in place. If anything fails, the old one is put back and stays."""
    swap = [name for name in ("apps", "twistclip", "scripts") if (source / name).is_dir()]
    rest = [p for p in source.iterdir() if p.name not in swap and p.name not in SKIP and not p.name.startswith("_")]
    fresh = {name: code / f"{name}.new" for name in swap}
    old = {name: code / f"{name}.old" for name in swap}
    for left in (*fresh.values(), *old.values()):
        shutil.rmtree(left, ignore_errors=True)
    before = code / ".before-update"
    shutil.rmtree(before, ignore_errors=True)
    before.mkdir()
    moved: list[str] = []
    files: list[tuple[Path, bool]] = []
    try:
        for name in swap:
            shutil.copytree(source / name, fresh[name])
        for name in swap:
            if (code / name).exists():
                (code / name).rename(old[name])
            moved.append(name)
            fresh[name].rename(code / name)
        for item in rest:
            target = code / item.name
            if item.is_file():
                files.append((target, target.is_file()))
                if target.is_file():
                    shutil.copyfile(target, before / item.name)
            overlay(item, target)
        if not complete(code):
            raise OSError("some files did not arrive")
    except Exception:
        for name in moved:
            shutil.rmtree(code / name, ignore_errors=True)
            if old[name].exists():
                old[name].rename(code / name)
        for target, existed in files:
            if existed:
                shutil.copyfile(before / target.name, target)
            else:
                target.unlink(missing_ok=True)
        raise
    finally:
        for left in (*fresh.values(), *old.values(), before):
            shutil.rmtree(left, ignore_errors=True)


def update(code: Path) -> bool:
    """True when a newer version was installed."""
    if (code / ".git").exists():
        return False
    repo, branch = update_source(code)
    remote = newest(repo, branch) if repo else ""
    if not remote:
        warn("Update check skipped (could not reach GitHub). Starting the installed version.")
        return False
    if installed(code) == remote:
        ok(f"TwistClip is up to date ({remote[:7]})")
        return False
    print("\n  UPGRADING TWISTCLIP", flush=True)
    step(f"Downloading update (build {remote[:7]})")
    url = os.environ.get("TWISTCLIP_UPDATE_ARCHIVE_URL") or f"https://codeload.github.com/{repo}/zip/{remote}"
    try:
        with tempfile.TemporaryDirectory(prefix="twistclip-update-") as tmp:
            archive = Path(tmp) / "update.zip"
            archive.write_bytes(fetch(url, 60))
            with zipfile.ZipFile(archive) as z:
                z.extractall(Path(tmp) / "out")
            found = next((p for p in (Path(tmp) / "out").iterdir() if (p / "pyproject.toml").is_file()), None)
            if found is None or not complete(found) or not starts(found):
                warn("That version cannot run on a Mac. Starting the current version.")
                return False
            step("Installing the new version")
            install(found, code)
            (code / STAMP).write_text(remote + "\n", encoding="ascii")
    except Exception as exc:  # noqa: BLE001 - an update must never stop TwistClip from opening
        warn(f"Automatic update failed: {exc}. Starting the current version.")
        return False
    ok(f"Updated TwistClip to {remote[:7]}")
    return True


# --------------------------------------------------------------------------- #
# Python packages
# --------------------------------------------------------------------------- #


def digest(path: Path) -> str:
    # The same on every computer, however the lines end.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def environment(code: Path, home: Path, tools: Path | None) -> dict[str, str]:
    """Everything that is added later goes into our own folder, and no other Python is looked at."""
    env = dict(os.environ)
    for name in ("PYTHONHOME", "PYTHONNOUSERSITE", "PYTHONSTARTUP", "VIRTUAL_ENV", "PIP_TARGET", "PIP_PREFIX"):
        env.pop(name, None)
    packages = home / "packages"
    env.update(
        PYTHONPATH=str(code),
        PYTHONUSERBASE=str(packages),
        PIP_USER="1",
        PIP_BREAK_SYSTEM_PACKAGES="1",
        PIP_CONFIG_FILE=os.devnull,
    )
    # Python only looks in this folder when it is there at the start.
    site = Path(sysconfig.get_path("purelib", sysconfig.get_preferred_scheme("user"), vars={"userbase": str(packages)}))
    site.mkdir(parents=True, exist_ok=True)
    if tools and (tools / "ffmpeg").is_file():
        env["TWISTCLIP_FFMPEG"], env["TWISTCLIP_FFPROBE"] = str(tools / "ffmpeg"), str(tools / "ffprobe")
    return env


def packages_ready(code: Path, home: Path) -> bool:
    want = digest(code / "pyproject.toml")
    # One note comes with the app, one is written here. A new Python needs its packages again.
    notes = (Path(sys.prefix) / MARKER, home / "packages" / f"{MARKER}-{sys.version_info[0]}.{sys.version_info[1]}")
    for note in notes:
        try:
            if note.read_text(encoding="ascii").strip() == want:
                return True
        except (OSError, ValueError):
            pass
    return False


def add_packages(code: Path, home: Path, env: dict[str, str]) -> None:
    import tomllib

    if packages_ready(code, home):
        ok("Python packages are ready")
        return
    step("Installing Python packages (can take a minute)")
    needs = tomllib.loads((code / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--no-warn-script-location"]
    done = subprocess.run(
        [*pip, *needs], env=env, cwd=code, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if done.returncode == 0:
        note = home / "packages" / f"{MARKER}-{sys.version_info[0]}.{sys.version_info[1]}"
        note.write_text(digest(code / "pyproject.toml"), encoding="ascii")
        ok("Python packages installed")
        return
    for line in done.stdout.splitlines()[-12:]:
        print("    " + line, flush=True)
    # Without internet the packages from before are often still good enough.
    check = subprocess.run([sys.executable, "-c", "import apps.api.main"], env=env, cwd=code, capture_output=True, check=False)
    if check.returncode != 0:
        fatal("Could not install the Python packages. Check the internet connection and try again.")
    warn("Could not install the new Python packages. Starting with the ones that are here.")


# --------------------------------------------------------------------------- #
# starting
# --------------------------------------------------------------------------- #


def running_at(port: int) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/v1/faceless/catalog", timeout=2) as answer:
            body = answer.read()
    except (OSError, ValueError):
        return False
    return b'"caption_styles"' in body and b'"steps"' in body


def free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if os.name == "posix":  # as the server does, so a port that was just used counts as free
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def choose_port(wish: int) -> int | None:
    """A free port, or None when TwistClip is already running."""
    first = wish or 8080
    for port in ([wish] if wish else range(first, first + 21)):
        if running_at(port):
            ok(f"TwistClip is already running at http://localhost:{port}/")
            return None
        if free(port):
            return port
    fatal(f"Port {wish} is already used by another program." if wish else f"No free port was found between {first} and {first + 20}.")
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, default=Path(os.environ.get("TWISTCLIP_HOME") or default_home()))
    parser.add_argument("--tools", type=Path, default=None, help="the folder with ffmpeg and ffprobe")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--skip-update", action="store_true")
    args = parser.parse_args()
    home = args.home.resolve()
    if os.name == "posix" and os.getpgrp() != os.getpid():
        # Everything TwistClip starts belongs to one group, so the window can stop all of it.
        os.setpgid(0, 0)

    def again(code: Path, *more: str) -> None:
        script = str(code / "scripts" / "start_mac.py")
        argv = [sys.executable, "-X", "utf8", script, "--home", str(home), "--port", str(args.port), *more]
        if args.tools:
            argv += ["--tools", str(args.tools)]
        sys.stdout.flush()
        os.chdir(code)
        os.execv(sys.executable, argv)  # noqa: S606 - our own Python

    code = home / "app"
    if HERE != code.resolve():
        again(seed(HERE, home), *(["--skip-update"] if args.skip_update else []))
    port = choose_port(args.port)
    if port is None:
        return 0
    if not args.skip_update and update(code):
        again(code, "--skip-update")
    env = environment(code, home, args.tools)
    add_packages(code, home, env)
    step("Starting server...")
    os.chdir(code)
    argv = [sys.executable, "-X", "utf8", "-m", "twistclip.cli", "serve", "--port", str(port), "--log-level", "warning", "--watch-parent"]
    sys.stdout.flush()
    os.execve(sys.executable, argv, env)  # noqa: S606 - our own Python
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
