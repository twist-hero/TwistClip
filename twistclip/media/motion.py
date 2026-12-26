"""Moving graphics: titles, name tags, numbers, quotes, follow buttons, lists.

Each graphic is one small HTML and CSS drawing made here. The editor shows it
as it is, and HyperFrames (free, open source) films the same drawing with a
clear background for the export, so both always look the same.

Only the way in and the way out are filmed. While a graphic stands still, ffmpeg
holds one frame, so making it stay longer costs nothing and needs no new film.
"""

from __future__ import annotations

import contextlib
import html
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from twistclip import settings
from twistclip.domain.errors import MediaError
from twistclip.domain.models import MotionGraphic, short_hash

FPS = 30
OUT_MS = 400
RENDER_TIMEOUT_S = 240
CACHE_BYTES = 600 * 1024 * 1024
MAX_SHEET = 6000  # pixels of height drawn at once
DESIGN = 1  # raise it when a drawing below changes, so old films are not reused

_FONTS = Path(__file__).resolve().parents[2] / "apps" / "api" / "static" / "fonts"
FONT_FILES = {"sora-800.ttf": ("Sora", 800), "jakarta-600.ttf": ("Plus Jakarta Sans", 600)}


class Kind(NamedTuple):
    in_ms: int
    height: int  # share of the short side, in hundredths


KINDS: dict[str, Kind] = {
    "title": Kind(1000, 76),
    "name": Kind(1000, 34),
    "number": Kind(1700, 60),
    "quote": Kind(2000, 92),
    "follow": Kind(2200, 30),
    "list": Kind(2200, 96),
}


# --------------------------------------------------------------------------- #
# fitting words into a space
# --------------------------------------------------------------------------- #


def _em(text: str) -> float:
    """Roughly how wide a text is, in letter heights, in the heavy font."""
    total = 0.0
    for ch in text:
        if ord(ch) > 0x2E7F:
            total += 1.05
        elif ch in " .,:;'!|ilIj()[]’‘":
            total += 0.36
        elif ch in "mwMW@%&":
            total += 0.98
        elif ch.isupper() or ch.isdigit():
            total += 0.74
        else:
            total += 0.64
    return total


def _wrap(text: str, limit: float) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        while _em(word) > limit:  # one very long word, or a language without spaces
            cut = max(1, int(len(word) * limit / _em(word)))
            lines.append(word[:cut])
            word = word[cut:]
        if lines and _em(f"{lines[-1]} {word}") <= limit:
            lines[-1] = f"{lines[-1]} {word}"
        elif word:
            lines.append(word)
    return lines


def _one(text: str, width: float, size: float) -> str:
    """One line in the small font, which is narrower than the heavy one."""
    return _fit(text, width=width * 1.16, sizes=(size, size), lines=1)[1][0]


def _fit(text: str, *, width: float, sizes: tuple[float, float], lines: int) -> tuple[float, list[str]]:
    """The biggest size (in hundredths) at which the text fits in ``lines`` lines."""
    size = sizes[0]
    while True:
        got = _wrap(text, width / size)
        if len(got) <= lines or size <= sizes[1]:
            if len(got) > lines:
                got = got[:lines]
                got[-1] = got[-1].rstrip(" .,;:") + "…"
            return size, got
        size = max(sizes[1], size * 0.93)


def _light(colour: str) -> float:
    r, g, b = (int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _ink(colour: str) -> str:
    """Black or white, whichever reads best in big letters on the colour."""
    return "#0B0B0C" if _light(colour) > 0.3 else "#FFFFFF"


# --------------------------------------------------------------------------- #
# the drawings
# --------------------------------------------------------------------------- #

# --u is one hundredth of the short side. Every size below is counted in it.
_BASE = """
.m{position:absolute;inset:0;overflow:hidden;font-family:"Plus Jakarta Sans","Segoe UI",Arial,sans-serif;font-weight:600;line-height:1.2;text-align:center;color:#fff}
.m *{box-sizing:border-box;margin:0}
.m b{font-family:"Sora","Segoe UI Black",Arial,sans-serif;font-weight:800;letter-spacing:-.02em}
.m .all{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;animation:bye .4s cubic-bezier(.5,0,.9,.4) var(--in) both}
@keyframes bye{to{opacity:0;transform:translateY(calc(var(--u)*-3))}}
@keyframes wipe{from{clip-path:inset(0 100% 0 0)}to{clip-path:inset(0 0 0 0)}}
@keyframes rise{from{transform:translateY(110%)}to{transform:none}}
@keyframes show{from{opacity:0}to{opacity:1}}
"""

_CSS = {
    "title": """
.t b{display:block;width:max-content;margin:0 auto calc(var(--u)*-.6);padding:calc(var(--u)*.9) calc(var(--u)*3) calc(var(--u)*1.5);background:var(--c);color:var(--ink);line-height:1.12;overflow:hidden;animation:wipe .42s cubic-bezier(.2,.8,.2,1) both}
.t b i{display:block;font-style:normal;animation:rise .5s cubic-bezier(.16,1,.3,1) both}
.t p{width:max-content;max-width:calc(var(--u)*88);margin:calc(var(--u)*1.6) auto 0;padding:calc(var(--u)*1.2) calc(var(--u)*3);background:#0B0B0C;font-size:calc(var(--u)*4.4);animation:wipe .4s cubic-bezier(.2,.8,.2,1) .5s both}
""",
    "name": """
.m-name .all{align-items:flex-start;padding-left:calc(var(--u)*7)}
.n{display:flex;text-align:left}
.n>i{width:calc(var(--u)*1.6);background:var(--c);transform-origin:50% 100%;animation:grow .35s cubic-bezier(.2,.8,.2,1) both}
@keyframes grow{from{transform:scaleY(0)}to{transform:none}}
.n b{display:block;width:max-content;padding:calc(var(--u)*1.5) calc(var(--u)*4) calc(var(--u)*1.7) calc(var(--u)*3);background:#fff;color:#0B0B0C;animation:wipe .45s cubic-bezier(.2,.8,.2,1) .25s both}
.n p{width:max-content;max-width:calc(var(--u)*80);padding:calc(var(--u)*1.2) calc(var(--u)*4) calc(var(--u)*1.4) calc(var(--u)*3);background:#0B0B0C;font-size:calc(var(--u)*3.9);animation:wipe .45s cubic-bezier(.2,.8,.2,1) .45s both}
""",
    "number": """
.k{width:calc(var(--u)*82);padding:calc(var(--u)*5) calc(var(--u)*4) calc(var(--u)*5.5);background:#0B0B0C;border-radius:calc(var(--u)*3.4);animation:open .5s cubic-bezier(.16,1,.3,1) both}
@keyframes open{from{clip-path:inset(50% 0 50% 0 round calc(var(--u)*3.4))}to{clip-path:inset(0 0 0 0 round calc(var(--u)*3.4))}}
.k b{display:flex;justify-content:center;height:1.18em;line-height:1.18;color:var(--on-dark);overflow:hidden;white-space:pre}
.k b span{display:block;font-variant-numeric:tabular-nums;animation:roll var(--d) cubic-bezier(.12,.8,.16,1) .15s both}
.k b span i{display:block;font-style:normal}
@keyframes roll{from{transform:none}to{transform:translateY(calc(var(--to)*-1.18em))}}
.k p{margin-top:calc(var(--u)*1.4);font-size:calc(var(--u)*4.8);animation:show .4s ease-out .7s both}
""",
    "quote": """
.q{position:relative;width:calc(var(--u)*86);padding:calc(var(--u)*9) calc(var(--u)*6) calc(var(--u)*6);background:#fff;color:#0B0B0C;text-align:left;animation:card .55s cubic-bezier(.16,1,.3,1) both}
@keyframes card{from{clip-path:inset(-20% 100% 0 0)}to{clip-path:inset(-20% 0 0 0)}}
.q svg{position:absolute;left:calc(var(--u)*5);top:calc(var(--u)*-4.6);width:calc(var(--u)*15);height:calc(var(--u)*11);fill:var(--c);animation:pop .4s cubic-bezier(.2,1.5,.4,1) .3s both}
@keyframes pop{from{transform:scale(0)}to{transform:none}}
.q b{display:block;width:max-content;line-height:1.34;letter-spacing:-.01em;background:linear-gradient(var(--tint),var(--tint)) 0 62%/100% 74% no-repeat;animation:mark .42s cubic-bezier(.4,0,.2,1) both}
@keyframes mark{from{background-size:0 74%}to{background-size:100% 74%}}
.q p{margin-top:calc(var(--u)*3);font-size:calc(var(--u)*4);color:#4A4B50;animation:show .35s ease-out 1.5s both}
""",
    "follow": """
.f{display:flex;align-items:center;gap:calc(var(--u)*4);padding:calc(var(--u)*2) calc(var(--u)*2) calc(var(--u)*2) calc(var(--u)*5);background:#fff;color:#0B0B0C;border-radius:calc(var(--u)*9);animation:up .55s cubic-bezier(.2,1.25,.35,1) both}
@keyframes up{from{opacity:0;transform:translateY(calc(var(--u)*14)) scale(.9)}to{opacity:1;transform:none}}
.f .go{position:relative;display:grid;border-radius:calc(var(--u)*7);background:var(--c);color:var(--ink);animation:press .3s ease-in-out 1.25s both}
@keyframes press{50%{transform:scale(.9)}}
.f .go>b{grid-area:1/1;padding:calc(var(--u)*2.4) calc(var(--u)*5);font-size:calc(var(--u)*4.6);white-space:nowrap}
.f .go .was{animation:gone .01s linear 1.4s both}
@keyframes gone{to{opacity:0}}
.f .go .now{border-radius:inherit;background:#0B0B0C;color:#fff;animation:show .01s linear 1.4s both}
.f svg{position:absolute;right:calc(var(--u)*3);top:55%;width:calc(var(--u)*7);height:calc(var(--u)*9);animation:hand .65s cubic-bezier(.3,.7,.2,1) .6s both,show .3s ease-in 1.8s reverse forwards}
@keyframes hand{from{opacity:0;transform:translate(calc(var(--u)*12),calc(var(--u)*12))}to{opacity:1;transform:none}}
""",
    "list": """
.l{width:calc(var(--u)*82);padding:calc(var(--u)*5.5) calc(var(--u)*6);background:#0B0B0C;border-radius:calc(var(--u)*3.4);text-align:left;animation:lift .5s cubic-bezier(.16,1,.3,1) both}
@keyframes lift{from{opacity:0;transform:translateY(calc(var(--u)*8))}to{opacity:1;transform:none}}
.l>b{display:block;margin-bottom:calc(var(--u)*3.4);line-height:1.15}
.l p{display:flex;align-items:center;gap:calc(var(--u)*3);padding:calc(var(--u)*1.3) 0;font-size:calc(var(--u)*4.7);animation:in .4s cubic-bezier(.16,1,.3,1) both}
@keyframes in{from{opacity:0;transform:translateX(calc(var(--u)*-6))}to{opacity:1;transform:none}}
.l svg{flex:none;width:calc(var(--u)*6);height:calc(var(--u)*6);border-radius:calc(var(--u)*1.5);background:var(--c);stroke:var(--ink);stroke-width:3.2;fill:none;stroke-linecap:round;stroke-linejoin:round}
.l path{stroke-dasharray:20 40;animation:tick .3s ease-out both}
@keyframes tick{from{stroke-dashoffset:23}to{stroke-dashoffset:0}}
""",
}


def _style(size: float, delay_ms: int | None = None) -> str:
    delay = "" if delay_ms is None else f";animation-delay:{delay_ms}ms"
    return f'style="font-size:calc(var(--u)*{size:.2f}){delay}"'


def _body(item: MotionGraphic) -> str:
    esc = html.escape
    text = " ".join(item.text.split()) or " "
    detail = " ".join(item.detail.split())
    small = f"<p>{esc(_one(detail, 72, 4.8 if item.kind == "number" else 4.4))}</p>" if detail else ""

    if item.kind == "title":
        size, lines = _fit(text, width=84, sizes=(13, 6.4), lines=3)
        rows = "".join(
            f'<b {_style(size, n * 110)}><i style="animation-delay:{n * 110 + 60}ms">{esc(line)}</i></b>'
            for n, line in enumerate(lines)
        )
        return f'<div class="t">{rows}{small}</div>'

    if item.kind == "name":
        size, lines = _fit(text, width=76, sizes=(6.6, 4), lines=1)
        return f'<div class="n"><i></i><div><b {_style(size)}>{esc(lines[0])}</b>{small}</div></div>'

    if item.kind == "number":
        size, lines = _fit(text, width=72, sizes=(24, 8), lines=1)
        out = []
        for n, ch in enumerate(lines[0]):
            if ch.isascii() and ch.isdigit():
                # Each digit rolls down its own strip, the right ones further.
                stop = int(ch) + 10 * min(2, 1 + n // 2)
                strip = "".join(f"<i>{i % 10}</i>" for i in range(stop + 1))
                out.append(f'<span style="--to:{stop};--d:{900 + min(n, 6) * 90}ms">{strip}</span>')
            else:
                out.append(esc(ch))
        return f'<div class="k"><b {_style(size)}>{"".join(out)}</b>{small}</div>'

    if item.kind == "quote":
        size, lines = _fit(text, width=70, sizes=(7.6, 4.4), lines=6)
        each = min(260, 1050 // max(1, len(lines)))
        rows = "".join(f"<b {_style(size, 380 + n * each)}>{esc(line)}</b>" for n, line in enumerate(lines))
        mark = '<svg viewBox="0 0 30 22"><path d="M0 22V13C0 5 4 1 12 0v5C8 6 7 8 7 11h5v11zM17 22V13c0-8 4-12 12-13v5c-4 1-5 3-5 6h5v11z"/></svg>'
        return f'<div class="q">{mark}{rows}{small}</div>'

    if item.kind == "follow":
        size, lines = _fit(text, width=36, sizes=(5.6, 3.4), lines=1)
        hand = '<svg viewBox="0 0 28 36"><path d="M3 2 25 19l-10 1.6 5.6 11-4.6 2.3-5.4-11.2L3 29z" fill="#0B0B0C" stroke="#fff" stroke-width="2.4" stroke-linejoin="round"/></svg>'
        return (
            f'<div class="f"><b {_style(size)}>{esc(lines[0])}</b>'
            f'<div class="go"><b class="was">Follow</b><b class="now">Following</b>{hand}</div></div>'
        )

    size, lines = _fit(text, width=68, sizes=(7.4, 4.6), lines=2)
    rows = [" ".join(row.split()) for row in item.detail.splitlines()]
    points = [row for row in rows if row][:5]
    step = min(320, 1200 // max(1, len(points)))
    drawn = "".join(
        f'<p style="animation-delay:{350 + n * step}ms"><svg viewBox="0 0 24 24">'
        f'<path d="m6 12.5 4 4 8-9" style="animation-delay:{520 + n * step}ms"/></svg>'
        f"{esc(_one(row, 60, 4.7))}</p>"
        for n, row in enumerate(points)
    )
    return f'<div class="l"><b {_style(size)}>{"<br>".join(esc(line) for line in lines)}</b>{drawn}</div>'


def drawing(item: MotionGraphic, canvas_w: int, canvas_h: int) -> dict[str, Any]:
    """One graphic as HTML and CSS, with its size and the length of its two moves."""
    kind = KINDS[item.kind]
    unit = min(canvas_w, canvas_h * 9 / 16) / 100
    if canvas_w > canvas_h:
        unit *= 1.25  # a wide video has room for bigger words
    colour = item.color.upper()
    tint = "".join(f"{round(int(colour[i : i + 2], 16) * 0.45 + 255 * 0.55):02X}" for i in (1, 3, 5))
    root = (
        f"--u:{unit:.3f}px;--c:{colour};--ink:{_ink(colour)};--tint:#{tint};--in:{kind.in_ms}ms;"
        f"--on-dark:{colour if _light(colour) > 0.15 else '#FFFFFF'}"
    )
    return {
        "kind": item.kind,
        "css": (_BASE + _CSS[item.kind]).strip(),
        "html": f'<div class="m m-{item.kind}" style="{root}"><div class="all">{_body(item)}</div></div>',
        "width": canvas_w,
        "height": min(canvas_h, int(round(unit * kind.height / 2)) * 2),
        "in_ms": kind.in_ms,
        "out_ms": OUT_MS,
    }


# --------------------------------------------------------------------------- #
# filming one
# --------------------------------------------------------------------------- #

_one_at_a_time = threading.Lock()
_PROGRESS = re.compile(rb'"pct":(\d+)')
_SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", re.I)


def _page(draws: list[dict[str, Any]]) -> str:
    """One web page with the drawings under each other, all playing at once."""
    faces = "".join(
        f'@font-face{{font-family:"{family}";src:url({name}) format("truetype");font-weight:{weight}}}'
        for name, (family, weight) in FONT_FILES.items()
    )
    seconds = max(d["in_ms"] + d["out_ms"] for d in draws) / 1000
    w, h = draws[0]["width"], sum(d["height"] for d in draws)
    # The shared rules once and first, or they would undo a graphic's own rules.
    css = _BASE + "".join(_CSS[kind] for kind in dict.fromkeys(d["kind"] for d in draws))
    rows, top = "", 0
    for d in draws:
        rows += f'<div style="position:absolute;left:0;top:{top}px;width:{w}px;height:{d["height"]}px">{d["html"]}</div>'
        top += d["height"]
    return (
        '<!doctype html><html><head><meta charset="utf-8"><style>'
        f"{faces}html,body{{margin:0;background:transparent}}"
        f"#main{{position:relative;width:{w}px;height:{h}px;overflow:hidden}}{css}</style></head><body>"
        f'<div id="main" data-composition-id="main" data-start="0" data-duration="{seconds:g}" '
        f'data-width="{w}" data-height="{h}">{rows}</div></body></html>'
    )


def cache_dir() -> Path:
    folder = settings.get().data_dir / "motion" / "films"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _target(draw: dict[str, Any]) -> Path:
    from twistclip.media import motion_engine

    key = {"page": _page([draw]), "engine": motion_engine.VERSION, "design": DESIGN}
    return cache_dir() / f"{short_hash(key, length=32)}.mov"


def _drawn(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def films(
    items: Sequence[MotionGraphic], canvas_w: int, canvas_h: int, *, on_progress: Callable[[float], None] | None = None
) -> list[tuple[Path, dict[str, Any]]]:
    """The graphics as videos with a clear background. Each is made once, then reused.

    Starting the drawing program takes far longer than drawing, so everything
    that is missing is drawn together and cut apart afterwards.
    """
    draws = [drawing(item, canvas_w, canvas_h) for item in items]
    out = [(_target(draw), draw) for draw in draws]
    with _one_at_a_time:
        missing = [pair for pair in dict((str(path), (path, draw)) for path, draw in out).values() if not _drawn(pair[0])]
        groups: list[list[tuple[Path, dict[str, Any]]]] = []
        for pair in missing:
            tall = sum(d["height"] for _, d in groups[-1]) if groups else 0
            if groups and tall + pair[1]["height"] <= MAX_SHEET:
                groups[-1].append(pair)
            else:
                groups.append([pair])
        for n, group in enumerate(groups):
            _draw(group, (lambda f, n=n: on_progress((n + f) / len(groups))) if on_progress else None)
        for path, _ in out:
            os.utime(path)
        _prune({path for path, _ in out})
    return out


def _draw(group: list[tuple[Path, dict[str, Any]]], on_progress: Callable[[float], None] | None) -> None:
    from twistclip.media import ffmpeg, motion_engine

    engine = motion_engine.require()
    work = settings.get().work_dir / f"motion-{os.urandom(6).hex()}"
    work.mkdir(parents=True)
    try:
        (work / "index.html").write_text(_page([draw for _, draw in group]), encoding="utf-8")
        for name in FONT_FILES:
            shutil.copyfile(_FONTS / name, work / name)
        sheet = work / "sheet.mov"
        _run([*engine.command, "render", str(work), "--format", "mov", "--fps", str(FPS), "--workers", "1",
              "--output", str(sheet)], {**_quiet_env(), **engine.env}, work, on_progress)
        if not _drawn(sheet):
            raise MediaError("The moving graphic could not be drawn.", code="motion_failed")
        args, top = ["-y", "-loglevel", "error", "-i", str(sheet)], 0
        for n, (_, draw) in enumerate(group):
            frames = round((draw["in_ms"] + draw["out_ms"]) * FPS / 1000)
            args += ["-map", "0:v", "-vf", f"crop={draw['width']}:{draw['height']}:0:{top}", "-frames:v", str(frames),
                     "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", str(work / f"{n}.mov")]
            top += draw["height"]
        ffmpeg.ffmpeg(args, timeout=RENDER_TIMEOUT_S)
        for n, (path, _) in enumerate(group):
            (work / f"{n}.mov").replace(path)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _quiet_env() -> dict[str, str]:
    """The drawing program gets no keys and sends no usage reports."""
    from twistclip.pipeline.ingest import child_env

    env = {k: v for k, v in child_env().items() if not _SECRET.search(k)}
    return {**env, "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1", "HYPERFRAMES_NO_UPDATE_CHECK": "1"}


def _run(argv: list[str], env: dict[str, str], cwd: Path, on_progress: Callable[[float], None] | None = None) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    log = cwd / "log.txt"
    deadline = time.monotonic() + RENDER_TIMEOUT_S
    with open(log, "wb") as out:
        proc = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env, cwd=cwd, creationflags=flags
        )
        try:
            while True:
                try:
                    code = proc.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() > deadline:
                        raise MediaError(
                            "Drawing the moving graphics took too long.", code="motion_failed", retryable=True
                        ) from None
                seen = _PROGRESS.findall(log.read_bytes()[-4000:])
                if on_progress is not None and seen:
                    on_progress(min(1.0, int(seen[-1]) / 100))
        finally:
            # Also when the export is stopped: never leave a hidden browser behind.
            if proc.poll() is None:
                stop_tree(proc)
    if code != 0:
        tail = log.read_text(encoding="utf-8", errors="replace")[-1500:]
        raise MediaError("The moving graphic could not be drawn.", code="motion_failed", detail=tail)


def _started_by(pid: int) -> list[int]:
    """Every program that this one started, and the ones those started (Mac and Linux)."""
    try:
        listed = subprocess.run(["/bin/ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    children: dict[int, list[int]] = {}
    for line in listed.stdout.splitlines():
        child, parent = map(int, line.split())
        children.setdefault(parent, []).append(child)
    found, look = [], [pid]
    while look:
        more = children.get(look.pop(), [])
        found += more
        look += more
    return found


def stop_tree(proc: subprocess.Popen[Any]) -> None:
    """Stop a program we started together with the browser it opened."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        for pid in (*_started_by(proc.pid), proc.pid):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _prune(keep: set[Path]) -> None:
    files = sorted(cache_dir().glob("*.mov"), key=lambda p: p.stat().st_mtime, reverse=True)
    total = 0
    for path in files:
        total += path.stat().st_size
        if total > CACHE_BYTES and path not in keep:
            path.unlink(missing_ok=True)
