"""Try TwistClip the way a person does, on a Mac that has never seen it.

Opens the dmg, puts the app in Applications, starts it, updates it from GitHub, makes
clips and quits. For GitHub's Macs (.github/workflows/tests.yml), because it replaces
/Applications/TwistClip.app. Projects and settings go to a temporary folder.

Usage: try_app.py <file.dmg> <folder for pictures> [branch to update from]
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

DMG, SHOTS = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
BRANCH = sys.argv[3] if len(sys.argv) > 3 else "main"
APP = Path("/Applications/TwistClip.app")
RES = APP / "Contents" / "Resources"
PYTHON = RES / "python" / "bin" / "python3"
PORT = 8123
if os.environ.get("CI") != "true" and APP.exists():
    raise SystemExit("TwistClip is installed on this Mac. This test would replace it.")

tmp = Path(tempfile.mkdtemp(prefix="twistclip-try-"))
home, data, log = tmp / "home with spaces", tmp / "data", tmp / "window.log"
code = home / "app"
SHOTS.mkdir(parents=True, exist_ok=True)


def run(*argv: object, **more) -> str:
    done = subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=300, check=False, **more)
    if done.returncode != 0:
        raise SystemExit(f"{argv}\nstopped with {done.returncode}\n{done.stdout[-4000:]}\n{done.stderr[-4000:]}")
    return done.stdout


def wait(what: str, check, seconds: float = 90) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            print(f"ok   {what}", flush=True)
            return
        time.sleep(0.5)
    picture("failed")
    print(log.read_text() if log.exists() else "the window said nothing")
    print("running:", *running(), sep="\n  ")
    raise SystemExit(f"FAILED  {what}")


def picture(name: str) -> None:
    subprocess.run(["screencapture", "-x", str(SHOTS / f"{name}.png")], check=False)


def page(path: str = "api/v1/faceless/catalog") -> bytes:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/{path}", timeout=3) as answer:
            return answer.read()
    except OSError:
        return b""


def running() -> list[str]:
    """Everything that runs out of the app or its copy of the code."""
    listed = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, check=True).stdout
    return [line.strip() for line in listed.splitlines() if str(APP) in line or str(home) in line]


def window() -> int | None:
    return next((int(line.split()[0]) for line in running() if "Contents/MacOS/TwistClip" in line), None)


def start() -> None:
    log.unlink(missing_ok=True)
    env = {
        "TWISTCLIP_HOME": home, "TWISTCLIP_DATA": data, "TWISTCLIP_NO_BROWSER": "1", "TWISTCLIP_UPDATE_BRANCH": BRANCH,
        "TWISTCLIP_UPDATE_REPO": f"https://github.com/{os.environ.get('GITHUB_REPOSITORY', 'twist-hero/TwistClip')}.git",
    }
    named = [x for key, value in env.items() for x in ("--env", f"{key}={value}")]
    run("open", *named, "--stdout", log, "--stderr", log, APP, "--args", "--port", PORT)


# ---- install ---------------------------------------------------------------- #

mount = tmp / "dmg"
run("hdiutil", "attach", DMG, "-nobrowse", "-readonly", "-mountpoint", mount)
print("in the dmg:", sorted(p.name for p in mount.iterdir()))
if APP.exists():
    shutil.rmtree(APP)
run("ditto", mount / "TwistClip.app", APP)
run("codesign", "--verify", "--strict", APP)
print("ok   the app's seal is whole after installing")
# Slow on GitHub's Intel Macs, and nothing below needs it.
subprocess.Popen(["hdiutil", "detach", "-force", str(mount)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

# As after a download from the website: everything is marked, and the person has pressed Open Anyway for the app.
print("Gatekeeper:", subprocess.run(["spctl", "--status"], capture_output=True, text=True, check=False).stdout.strip())
run("xattr", "-r", "-w", "com.apple.quarantine", "0181;65a00000;Safari;11111111-2222-3333-4444-555555555555", APP)
judged = subprocess.run(["spctl", "--assess", "--type", "execute", "-v", str(APP)], capture_output=True, text=True, check=False)
print("before Open Anyway:", (judged.stdout + judged.stderr).strip())
run("xattr", "-w", "com.apple.quarantine", "01c1;65a00000;Safari;11111111-2222-3333-4444-555555555555", APP)

# ---- first start ------------------------------------------------------------ #

began = time.monotonic()
start()
time.sleep(1.5)
picture("1-opening")
wait("it opens for the first time", lambda: b"caption_styles" in page())
print(f"     after {time.monotonic() - began:.0f} s")
time.sleep(1.5)
picture("2-open")
health = page("")
assert b"<title>" in health and b"TwistClip" in health.replace(b"TWISTCLIP", b"TwistClip"), health[:300]
stamp = (code / ".twistclip-version").read_text().strip()

# ---- quitting asks first, and a lost window leaves nothing running ----------- #

subprocess.run(["osascript", "-e", 'tell application "TwistClip" to quit'], capture_output=True, timeout=30, check=False)
time.sleep(1.5)
picture("3-quit")
assert page(), "it must keep running until the person confirms"
print("ok   quitting asks first")
os.kill(window(), signal.SIGKILL)
wait("nothing is left running when the window is lost", lambda: not running() and not page(), 15)

# ---- an update from GitHub ---------------------------------------------------- #

(code / ".twistclip-version").write_text("0" * 40 + "\n")
extra = code / "twistclip" / "only_in_the_old_version.py"
extra.write_text("")
start()
wait("it updates itself and opens", lambda: b"caption_styles" in page() and "TWISTCLIP_READY" in log.read_text())
said = log.read_text()
assert "Updated TwistClip to" in said, said
assert not extra.exists() and (code / ".twistclip-version").read_text().strip() != "0" * 40
print("     from", stamp[:7], "to", (code / ".twistclip-version").read_text().strip()[:7])
picture("4-updated")

# A second start finds the first one.
found = run(PYTHON, "-X", "utf8", code / "scripts" / "start_mac.py", "--home", home, "--port", PORT, "--skip-update")
assert f"already running at http://localhost:{PORT}/" in found, found
print("ok   a second start finds the first one")

# ---- quitting from the page --------------------------------------------------------- #

ask = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/v1/quit", method="POST", headers={"x-twistclip": "1"})
urllib.request.urlopen(ask, timeout=5).close()
wait("Quit on the page closes the window and stops everything", lambda: not running() and not page() and not window(), 15)
start()
wait("it opens again", lambda: b"caption_styles" in page() and "TWISTCLIP_READY" in log.read_text())

# ---- the person quits ---------------------------------------------------------- #

pid = window()
subprocess.run(["osascript", "-e", 'tell application "TwistClip" to quit'], capture_output=True, timeout=30, check=False)
time.sleep(1)
pressed = subprocess.run(
    ["osascript", "-e", 'tell application "System Events" to tell process "TwistClip" to click button "Quit" of window 1'],
    capture_output=True, text=True, timeout=30, check=False,
)
if pressed.returncode == 0:
    wait("Quit stops everything", lambda: not running() and not page(), 15)
else:
    print("--   could not press Quit here:", pressed.stderr.strip())
    os.kill(pid, signal.SIGTERM)
    wait("ending the window stops everything", lambda: not running() and not page(), 15)

# ---- clips, and packages that are added later ------------------------------------ #

env = {
    **os.environ, "TWISTCLIP_DATA": str(data), "PYTHONPATH": str(code), "PYTHONUSERBASE": str(home / "packages"),
    "TWISTCLIP_FFMPEG": str(RES / "ffmpeg" / "ffmpeg"), "TWISTCLIP_FFPROBE": str(RES / "ffmpeg" / "ffprobe"),
    "PIP_USER": "1", "PIP_BREAK_SYSTEM_PACKAGES": "1",
}
print(run(PYTHON, "-X", "utf8", "-m", "twistclip.cli", "demo", "--seconds", 30, "--count", 2, "--render", 1, "--short-side", 480, env=env, cwd=code)[-900:])
clips = [p for p in (data / "renders").rglob("*.mp4") if p.stat().st_size > 20_000]
assert clips, "no clip was made"
shape = json.loads(run(RES / "ffmpeg" / "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height", "-of", "json", clips[0]))
print("ok   it makes clips", shape["streams"])
shutil.copy(clips[0], SHOTS / "clip.mp4")
packages = run(PYTHON, "-c", "from twistclip.pipeline.speech_install import PACKAGES; print('\\n'.join(PACKAGES))", env=env, cwd=code).split("\n")
run(PYTHON, "-m", "pip", "install", "--dry-run", "--only-binary", ":all:", "--quiet", *filter(None, packages), env=env, cwd=code)
print("ok   speech on this computer can be added")

# ---- moving graphics, on a Mac without Chrome and without Node.js ------------------ #

draw = """
import time
from twistclip.domain.models import MotionGraphic
from twistclip.media import motion, motion_engine
motion_engine.system_browser = lambda: None
began = time.monotonic()
motion_engine.install()
print("ready after", round(time.monotonic() - began), "s with", motion_engine.find_node())
for path, _ in motion.films([MotionGraphic(kind="title", text="Made on a Mac", start_ms=0, end_ms=2000)], 1080, 1920):
    print(path)
"""
plain = {**env, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
drawn = run(PYTHON, "-X", "utf8", "-c", draw, env=plain, cwd=code)
film = Path(drawn.strip().splitlines()[-1])
assert str(data) in drawn.splitlines()[0] and film.stat().st_size > 10_000, drawn
run(RES / "ffmpeg" / "ffmpeg", "-y", "-v", "error", "-ss", 1, "-i", film, "-frames:v", 1, SHOTS / "5-graphic.png")
print("ok   it draws moving graphics:", drawn.splitlines()[0])

run("codesign", "--verify", "--strict", APP)
print("ok   the app itself was not changed by any of this")
