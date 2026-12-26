"""TwistClip on a Mac: the starter that updates it, saved keys, the voice and the graphics download.

The starter is plain Python, so most of this also runs on Windows. That way a change
made on a Windows PC cannot quietly break the Mac copy.
"""

from __future__ import annotations

import importlib.util
import io
import os
import plistlib
import re
import subprocess
import sys
import wave
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW = "a" * 40, "b" * 40
on_mac = pytest.mark.skipif(sys.platform != "darwin", reason="needs a Mac")


@pytest.fixture
def start():
    spec = importlib.util.spec_from_file_location("start_mac", ROOT / "scripts" / "start_mac.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _copy(folder: Path, says: str, **more: str) -> Path:
    files = {
        "pyproject.toml": '[project]\nname = "twistclip"\ndependencies = ["one>=1"]\n',
        "apps/api/main.py": f"says = {says!r}\n",
        "twistclip/cli.py": f"says = {says!r}\n",
        "scripts/start_mac.py": f"says = {says!r}\n",
        "README.md": says,
        **more,
    }
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def _says(code: Path) -> set[str]:
    texts = [(code / n).read_text(encoding="utf-8") for n in ("apps/api/main.py", "twistclip/cli.py", "scripts/start_mac.py", "README.md")]
    return {t.removeprefix("says = ").strip().strip("'") for t in texts}


@pytest.fixture
def github(start, monkeypatch, tmp_path):
    """A GitHub with one newer version. Returns a function that decides what is in it."""
    asked: list[str] = []

    def offer(folder: Path) -> list[str]:
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as z:
            for path in folder.rglob("*"):
                if path.is_file():
                    z.write(path, f"TwistClip-{NEW}/{path.relative_to(folder).as_posix()}")

        def fetch(url: str, timeout: float) -> bytes:
            asked.append(url)
            return packed.getvalue() if "codeload" in url else b'{"sha": "%s"}' % NEW.encode()

        monkeypatch.setattr(start, "fetch", fetch)
        return asked

    for name in ("REPO", "BRANCH", "ARCHIVE_URL"):
        monkeypatch.delenv(f"TWISTCLIP_UPDATE_{name}", raising=False)
    return offer


# ---- the copy of the code -------------------------------------------------- #


def test_this_version_can_start_on_a_mac(start):
    assert start.complete(ROOT) and start.starts(ROOT)


def test_first_start_copies_the_code_out_of_the_app(start, tmp_path):
    inside = _copy(tmp_path / "inside", "old")
    code = start.seed(inside, tmp_path / "home")
    assert code == tmp_path / "home" / "app" and _says(code) == {"old"}


def test_a_later_start_keeps_the_updated_copy(start, tmp_path):
    inside = _copy(tmp_path / "inside", "old")
    _copy(tmp_path / "home" / "app", "new")
    assert _says(start.seed(inside, tmp_path / "home")) == {"new"}


@pytest.mark.parametrize("harm", ["missing", "broken"])
def test_a_damaged_copy_is_made_again(start, tmp_path, harm):
    inside = _copy(tmp_path / "inside", "old")
    code = _copy(tmp_path / "home" / "app", "new")
    if harm == "missing":
        (code / "twistclip" / "cli.py").unlink()
    else:
        (code / "scripts" / "start_mac.py").write_text("def (", encoding="utf-8")
    assert _says(start.seed(inside, tmp_path / "home")) == {"old"}
    assert sorted(p.name for p in (tmp_path / "home").iterdir()) == ["app"]


# ---- updates --------------------------------------------------------------- #


def test_an_update_replaces_the_code_and_remembers_it(start, github, tmp_path, capsys):
    code = _copy(tmp_path / "app", "old", **{"twistclip/gone.py": "x = 1\n"})
    (code / ".twistclip-version").write_text(OLD, encoding="ascii")
    asked = github(_copy(tmp_path / "new", "new", **{"tests/test_x.py": "", "setup/build.ps1": "", "tools/a/b.txt": "tool"}))
    assert start.update(code) is True
    assert _says(code) == {"new"} and start.installed(code) == NEW
    assert not (code / "twistclip" / "gone.py").exists()
    assert (code / "tools" / "a" / "b.txt").read_text(encoding="utf-8") == "tool"
    assert not (code / "tests").exists() and not (code / "setup").exists()
    assert not [p.name for p in code.iterdir() if p.name.endswith((".new", ".old", ".part", "-update"))]
    # Exactly the version that was announced, not whatever is newest a moment later.
    assert asked[-1].endswith(f"/zip/{NEW}")
    said = capsys.readouterr().out
    assert "UPGRADING TWISTCLIP" in said and "Downloading update" in said
    # The next start has nothing to do.
    assert start.update(code) is False


def test_a_version_without_a_mac_starter_is_left_alone(start, github, tmp_path):
    code = _copy(tmp_path / "app", "old")
    newer = _copy(tmp_path / "new", "new")
    (newer / "scripts" / "start_mac.py").unlink()
    github(newer)
    assert start.update(code) is False
    assert _says(code) == {"old"} and start.installed(code) == ""


def test_a_failed_update_puts_everything_back(start, github, monkeypatch, tmp_path, capsys):
    code = _copy(tmp_path / "app", "old")
    (code / ".twistclip-version").write_text(OLD, encoding="ascii")
    github(_copy(tmp_path / "new", "new", **{"ADDED.md": "new"}))
    real, calls = start.overlay, []

    def full_disk(source: Path, target: Path) -> None:
        calls.append(source)
        if len(calls) == 3:
            raise OSError("no space left")
        real(source, target)

    monkeypatch.setattr(start, "overlay", full_disk)
    assert start.update(code) is False
    assert len(calls) == 3
    assert _says(code) == {"old"} and start.installed(code) == OLD
    assert not (code / "ADDED.md").exists()
    assert "no space left" in capsys.readouterr().out


def test_no_internet_still_opens_the_installed_version(start, monkeypatch, tmp_path):
    code = _copy(tmp_path / "app", "old")

    def offline(url: str, timeout: float) -> bytes:
        raise OSError("no internet")

    monkeypatch.setattr(start, "fetch", offline)
    assert start.update(code) is False and _says(code) == {"old"}


def test_updates_come_from_the_same_place_as_on_windows(start, monkeypatch):
    for name in ("REPO", "BRANCH"):
        monkeypatch.delenv(f"TWISTCLIP_UPDATE_{name}", raising=False)
    assert start.update_source(ROOT) == ("twist-hero/TwistClip", "main")


# ---- packages and starting ------------------------------------------------- #


def test_packages_are_only_added_when_the_list_changed(start, monkeypatch, tmp_path):
    code, home = _copy(tmp_path / "home" / "app", "old"), tmp_path / "home"
    monkeypatch.setattr(start.sys, "prefix", str(tmp_path / "python"))
    (tmp_path / "python").mkdir()
    assert not start.packages_ready(code, home)
    (tmp_path / "python" / start.MARKER).write_text(start.digest(code / "pyproject.toml"), encoding="ascii")
    assert start.packages_ready(code, home)
    text = (code / "pyproject.toml").read_bytes()
    (code / "pyproject.toml").write_bytes(text.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert start.packages_ready(code, home), "line endings are not a new list"
    (code / "pyproject.toml").write_text("[project]\ndependencies = ['two']\n", encoding="utf-8")
    assert not start.packages_ready(code, home)


def test_added_packages_go_into_our_own_folder(start, monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHONHOME", "elsewhere")
    monkeypatch.setenv("PYTHONNOUSERSITE", "1")
    env = start.environment(tmp_path / "app", tmp_path, None)
    assert env["PYTHONUSERBASE"] == str(tmp_path / "packages") and env["PIP_USER"] == "1"
    assert "PYTHONHOME" not in env and "PYTHONNOUSERSITE" not in env
    found = subprocess.run(
        [sys._base_executable, "-c", "import site, sys; print(site.getusersitepackages() in sys.path)"],
        env=env, capture_output=True, text=True, check=True,
    )
    assert found.stdout.strip() == "True"


def test_a_used_port_is_passed_over(start, monkeypatch):
    monkeypatch.setattr(start, "running_at", lambda port: False)
    monkeypatch.setattr(start, "free", lambda port: port == 8083)
    assert start.choose_port(0) == 8083


def test_a_running_copy_is_named_in_the_words_the_window_knows(start, monkeypatch, capsys):
    monkeypatch.setattr(start, "running_at", lambda port: port == 8081)
    monkeypatch.setattr(start, "free", lambda port: False)
    assert start.choose_port(0) is None
    assert "already running at http://localhost:8081/" in capsys.readouterr().out


def test_the_window_and_the_starter_use_the_same_words():
    window = (ROOT / "setup" / "mac" / "main.swift").read_text(encoding="utf-8")
    starter = (ROOT / "scripts" / "start_mac.py").read_text(encoding="utf-8")
    for words in ("already running at ", "UPGRADING TWISTCLIP", "Downloading update", "Installing Python packages", "Starting server"):
        assert words in window and words in starter, words
    assert "TWISTCLIP_READY" in window and "TWISTCLIP_READY" in (ROOT / "twistclip" / "cli.py").read_text(encoding="utf-8")


def test_the_app_file_names_what_the_build_makes():
    info = plistlib.loads((ROOT / "setup" / "mac" / "Info.plist").read_bytes())
    build = (ROOT / "setup" / "mac" / "build.sh").read_text(encoding="utf-8")
    assert info["CFBundleExecutable"] == "TwistClip" and "Contents/MacOS/TwistClip" in build
    assert f'macos{info["LSMinimumSystemVersion"]}' in build
    assert len(re.findall(r"\b[0-9a-f]{64}\b", build)) == 6, "every download is checked"


# ---- saved keys ------------------------------------------------------------ #


@on_mac
def test_saved_keys_go_through_the_keychain(monkeypatch):
    from twistclip import mac_keys

    monkeypatch.setattr(mac_keys, "SERVICE", b"TwistClip test")
    monkeypatch.setattr(mac_keys, "_master", None)
    secret = "sk-\u00e9-secret".encode()
    try:
        first, second = mac_keys.protect(secret), mac_keys.protect(secret)
        assert secret not in first and first != second
        monkeypatch.setattr(mac_keys, "_master", None)  # as after a new start
        assert mac_keys.unprotect(first) == mac_keys.unprotect(second) == secret
        with pytest.raises(ValueError):
            mac_keys.unprotect(first[:-1] + bytes([first[-1] ^ 1]))
    finally:
        subprocess.run(["/usr/bin/security", "delete-generic-password", "-s", "TwistClip test"], capture_output=True, check=False)


# ---- voice, graphics, helper programs -------------------------------------- #


@on_mac
def test_the_mac_voice_makes_sound(tmp_path):
    from twistclip.media import mac_voice

    out = tmp_path / "line.wav"
    assert mac_voice.speak("Hello from TwistClip. [[slnc 9000]] Bye.", out, "male")
    with wave.open(str(out)) as sound:
        assert 0.5 < sound.getnframes() / sound.getframerate() < 8


def test_no_mac_voice_elsewhere(monkeypatch, tmp_path):
    from twistclip.media import mac_voice

    monkeypatch.setattr(mac_voice.sys, "platform", "win32")
    assert not mac_voice.available() and not mac_voice.speak("Hello", tmp_path / "x.wav")


@pytest.mark.parametrize(
    ("system", "chip", "file"),
    [("win32", "AMD64", "win-x64.zip"), ("darwin", "arm64", "darwin-arm64.tar.gz"), ("darwin", "x86_64", "darwin-x64.tar.gz")],
)
def test_each_computer_gets_its_own_graphics_download(monkeypatch, system, chip, file):
    from twistclip.media import motion_engine

    monkeypatch.setattr(motion_engine.sys, "platform", system)
    monkeypatch.setattr(motion_engine.platform, "machine", lambda: chip)
    assert motion_engine._node_file() == file and len(motion_engine.NODE_FILES[file]) == 64


@pytest.mark.skipif(os.name != "posix", reason="Windows does this with taskkill")
def test_stopping_a_program_also_stops_what_it_started(tmp_path):
    from twistclip.media import motion

    note = tmp_path / "pid"
    child = "import time; time.sleep(60)"
    code = (
        "import subprocess, sys, time, pathlib\n"
        f"p = subprocess.Popen([sys.executable, '-c', {child!r}], start_new_session=True)\n"
        f"pathlib.Path({str(note)!r}).write_text(str(p.pid)); time.sleep(60)"
    )
    proc = subprocess.Popen([sys.executable, "-c", code])
    import time

    for _ in range(100):
        if note.exists() and note.read_text():
            break
        time.sleep(0.05)
    motion.stop_tree(proc)
    time.sleep(0.5)
    left = subprocess.run(["/bin/ps", "-o", "stat=", "-p", note.read_text()], capture_output=True, text=True, check=False).stdout.strip()
    assert left in ("", "Z") or left.startswith("Z")
