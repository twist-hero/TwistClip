"""Getting HyperFrames, the program that films the moving graphics.

It is optional and about 150 MB, so it is only downloaded when someone presses
the button in the editor. Nothing about the download can be chosen from outside:
the version is fixed here, the lock file next to this app holds a hash for every
package, and Node.js is checked against the hash below before it is unpacked.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, NamedTuple

from twistclip import settings
from twistclip.domain.errors import MediaError

VERSION = "0.10.63"
_LOCK_FILES = Path(__file__).resolve().parents[1] / "assets" / "motion"

NODE_AT_LEAST = (22, 19)
NODE_VERSION = "24.24.0"
# From https://nodejs.org/dist/v24.24.0/SHASUMS256.txt
NODE_FILES = {
    "win-x64.zip": "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc",
    "darwin-arm64.tar.gz": "a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14",
    "darwin-x64.tar.gz": "584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272",
}


def _node_file() -> str | None:
    """Which Node.js download fits this computer."""
    if sys.platform == "win32":
        return "win-x64.zip"
    if sys.platform == "darwin":
        return "darwin-arm64.tar.gz" if platform.machine() == "arm64" else "darwin-x64.tar.gz"
    return None


NODE_URL = f"https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-{_node_file() or 'win-x64.zip'}"
NODE_SHA256 = NODE_FILES[_node_file() or "win-x64.zip"]
STEP_TIMEOUT_S = 20 * 60

NOT_READY = "Moving graphics need one download first. Open the clip in the editor, choose Motion, and press Get moving graphics."


class Engine(NamedTuple):
    command: list[str]
    env: dict[str, str]


def folder() -> Path:
    return settings.get().data_dir / "motion" / "engine"


# --------------------------------------------------------------------------- #
# what is already here
# --------------------------------------------------------------------------- #


def _node_ok(node: str) -> bool:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired):
        return False
    found = re.match(r"v(\d+)\.(\d+)", out.stdout.strip())
    return bool(found) and (int(found[1]), int(found[2])) >= NODE_AT_LEAST


def _npm_for(node: Path) -> Path | None:
    for base in (node.parent, node.parent.parent / "lib"):
        cli = base / "node_modules" / "npm" / "bin" / "npm-cli.js"
        if cli.is_file():
            return cli
    return None


def _own_node() -> Path:
    base = folder() / "node"
    if sys.platform == "darwin":
        return base / f"node-v{NODE_VERSION}-{str(_node_file()).removesuffix('.tar.gz')}" / "bin" / "node"
    return base / f"node-v{NODE_VERSION}-win-x64" / "node.exe"


def find_node() -> Path | None:
    """A Node.js that is new enough and has npm: ours first, then the computer's."""
    for candidate in (_own_node(), shutil.which("node")):
        if candidate and Path(candidate).is_file() and _npm_for(Path(candidate).resolve()) and _node_ok(str(candidate)):
            return Path(candidate).resolve()
    return None


def system_browser() -> str | None:
    """Edge is on every Windows computer, so most people download no browser."""
    if sys.platform == "win32":
        places = [os.environ.get(name) for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        for tail in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            for base in places:
                if base and (Path(base) / tail).is_file():
                    return str(Path(base) / tail)
        return None
    if sys.platform == "darwin":
        path = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        return path if Path(path).is_file() else None
    return next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chromium-browser"))), None)


def _script() -> Path:
    return folder() / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs"


def _receipt() -> dict[str, Any]:
    """Written last, so a download that stopped half way never counts."""
    try:
        doc = json.loads((folder() / "ready.json").read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def ready() -> bool:
    doc = _receipt()
    return doc.get("version") == VERSION and Path(str(doc.get("node") or "")).is_file() and _script().is_file()


def _env() -> dict[str, str]:
    cfg = settings.get()
    base = folder()
    env = {
        # Everything it writes stays in this app's own folder.
        "HYPERFRAMES_CONFIG_DIR": str(base / "config"),
        "HYPERFRAMES_CACHE_DIR": str(base / "cache"),
        "HYPERFRAMES_RENDER_LOCK": "off",
        "PRODUCER_RESTRICT_PAGE_NETWORK": "1",
    }
    if cfg.ffmpeg:
        env["HYPERFRAMES_FFMPEG_PATH"] = cfg.ffmpeg
    if cfg.ffprobe:
        env["HYPERFRAMES_FFPROBE_PATH"] = cfg.ffprobe
    browser = system_browser()
    if browser:
        env["HYPERFRAMES_BROWSER_PATH"] = browser
    return env


def require() -> Engine:
    if not ready():
        raise MediaError(NOT_READY, code="motion_not_ready")
    return Engine([str(_receipt()["node"]), str(_script())], _env())


# --------------------------------------------------------------------------- #
# the download
# --------------------------------------------------------------------------- #

_lock = threading.Lock()
_proc: subprocess.Popen[Any] | None = None
_state: dict[str, Any] = {"state": "idle", "step": "", "detail": "", "log": []}


def status() -> dict[str, Any]:
    with _lock:
        snap = {**_state, "log": list(_state["log"][-40:])}
    snap["running"] = snap["state"] == "running"
    snap["ready"] = not snap["running"] and ready()
    return snap


def _say(step: str) -> None:
    with _lock:
        _state["step"] = step


def _note(line: str) -> None:
    line = line.strip()
    if line:
        with _lock:
            _state["log"] = [*_state["log"][-200:], line[:400]]


@atexit.register
def _stop() -> None:
    proc = _proc
    if proc is not None and proc.poll() is None:
        from twistclip.media.motion import stop_tree

        stop_tree(proc)


def _call(argv: list[str], cwd: Path, env: dict[str, str]) -> None:
    global _proc
    from twistclip.media.motion import stop_tree

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", cwd=cwd, env=env, creationflags=flags,
    )
    _proc = proc
    timer = threading.Timer(STEP_TIMEOUT_S, stop_tree, args=(proc,))
    timer.daemon = True
    timer.start()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            _note(line)
        code = proc.wait()
    finally:
        timer.cancel()
        _proc = None
    if code != 0:
        raise MediaError("The download did not finish. Check your internet, then try again.", code="motion_install_failed")


def _get_node() -> Path:
    if _node_file() is None:
        raise MediaError("Install Node.js 22 or newer from nodejs.org, then try again.", code="motion_install_failed")
    _say("Getting Node.js, 36 MB" if sys.platform == "win32" else "Getting Node.js, about 50 MB")
    base = folder() / "node"
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)
    packed = base / ("node.zip" if sys.platform == "win32" else "node.tar.gz")
    digest = hashlib.sha256()
    with urllib.request.urlopen(NODE_URL, timeout=60) as resp, open(packed, "wb") as out:
        while block := resp.read(1 << 20):
            digest.update(block)
            out.write(block)
    if digest.hexdigest() != NODE_SHA256:
        packed.unlink(missing_ok=True)
        raise MediaError("The Node.js download was not the real file, so it was deleted.", code="motion_install_failed")
    if packed.suffix == ".zip":
        with zipfile.ZipFile(packed) as doc:
            doc.extractall(base)
    else:
        with tarfile.open(packed) as doc:
            doc.extractall(base, filter="data")
    packed.unlink(missing_ok=True)
    node = find_node()
    if node is None:
        raise MediaError("Node.js could not start on this computer.", code="motion_install_failed")
    return node


def install() -> None:
    """Every step, in order. Raises on the first one that fails."""
    from twistclip.media.motion import _quiet_env

    base = folder()
    base.mkdir(parents=True, exist_ok=True)
    (base / "ready.json").unlink(missing_ok=True)
    node = find_node() or _get_node()
    npm = _npm_for(node)
    env = {**_quiet_env(), **_env()}
    env["PATH"] = f"{node.parent}{os.pathsep}{env.get('PATH') or env.get('Path') or ''}"

    _say("Getting HyperFrames, about 114 MB on disk")
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(_LOCK_FILES / name, base / name)
    # ``ci`` accepts only the exact files in the lock file, and no package may
    # run a script of its own while it is installed.
    _call(
        [str(node), str(npm), "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel=error",
         "--registry=https://registry.npmjs.org/"],
        base, env,
    )
    if not _script().is_file():
        raise MediaError("HyperFrames did not install fully. Try again.", code="motion_install_failed")
    if "HYPERFRAMES_BROWSER_PATH" not in env:
        _say("Getting a small browser to draw with")
        _call([str(node), str(_script()), "browser", "ensure"], base, env)
    (base / "ready.json").write_text(json.dumps({"version": VERSION, "node": str(node)}), encoding="utf-8")


def _work() -> None:
    try:
        install()
        done = {"state": "done", "step": "", "detail": "Moving graphics are ready."}
    except MediaError as exc:
        done = {"state": "failed", "step": "", "detail": exc.message}
    except Exception as exc:  # noqa: BLE001 - shown to the person, details in the log
        _note(f"{type(exc).__name__}: {exc}")
        done = {
            "state": "failed", "step": "",
            "detail": "The download did not finish. Check your internet and free disk space, then try again.",
        }
    with _lock:
        _state.update(done)


def start() -> dict[str, Any]:
    """Begin the download in the background. Pressing twice is harmless."""
    if not ready():
        with _lock:
            busy = _state["state"] == "running"
            if not busy:
                _state.update({"state": "running", "step": "Starting", "detail": "", "log": []})
        if not busy:
            threading.Thread(target=_work, name="motion-install", daemon=True).start()
    return status()
