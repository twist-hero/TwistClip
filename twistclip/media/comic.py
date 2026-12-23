"""Comic scenes for faceless videos: a stickman who acts, panels, close-ups, speed lines.

Picture models cannot draw the same stickman twice, so TwistClip draws him here
and only asks the model for the place he stands in. He is made of plain vector
shapes, written as an ASS file, so ffmpeg can draw him and nothing new has to be
installed. The creepy comic look uses the same camera work without the stickman.

Poses are measured in his own height (1.0 is feet to top of head). An angle of 0
points straight down and grows towards the way he faces.
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from twistclip.domain.errors import MediaError
from twistclip.media import ffmpeg

STEP = 2  # he gets a new drawing every second frame, like hand-drawn animation
INK = "#101014"
PAPER = "#F6F1E4"
SCARF = "#E5262B"
POP = ("#FFD21F", "#FF8A1F", "#35D0E8", "#FF5D8F")

Point = tuple[float, float]


# --------------------------------------------------------------------------- #
# what he can do
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Pose:
    lean: float = 0
    head: float = 0
    front_arm: tuple[float, float] = (14, 24)  # upper arm, lower arm
    back_arm: tuple[float, float] = (-14, -4)
    front_leg: tuple[float, float] = (9, 4)
    back_leg: tuple[float, float] = (-9, -12)
    up: float = 0  # height of his feet above the ground
    turn: float = 0  # the whole body, for tumbling
    wind: float = 0.35
    finger: bool = False


def _wave(t: float, per_second: float, shift: float = 0.0) -> float:
    return math.sin(2 * math.pi * (t * per_second + shift))


def _pop(t: float, start: float = 0.0, length: float = 0.35) -> float:
    """0 to 1 with a small overshoot, so a move lands with a snap."""
    x = min(1.0, max(0.0, (t - start) / length)) - 1
    return 1 + 2.7 * x**3 + 1.7 * x**2


def _mix(a: float, b: float, k: float) -> float:
    return a + (b - a) * k


def _stand(t: float) -> Pose:
    b = _wave(t, 0.45)
    return Pose(lean=2 * b, head=3 * _wave(t, 0.2), front_arm=(16 + 3 * b, 34 + 4 * b), back_arm=(-18 - 3 * b, -2))


def _explain(t: float) -> Pose:
    a, b = _wave(t, 0.8), _wave(t, 0.8, 0.35)
    return Pose(
        lean=4 + 2 * a, head=6 * b, front_arm=(48 + 14 * a, 112 + 24 * a), back_arm=(22 + 12 * b, 84 + 26 * b),
        front_leg=(14, 6), back_leg=(-12, -16),
    )


def _point(t: float) -> Pose:
    k, b = _pop(t, 0.15), _wave(t, 1.4) * 2
    return Pose(
        lean=_mix(-8, 9, k), head=4 * k, front_arm=(_mix(-30, 104, k) + b, _mix(20, 108, k) + b), back_arm=(-46, 34),
        front_leg=(24, 8), back_leg=(-20, -26), wind=0.6, finger=True,
    )


def _think(t: float) -> Pose:
    b = _wave(t, 0.5)
    return Pose(
        lean=5 + b, head=12 + 5 * b, front_arm=(30, 158 + 4 * _wave(t, 1.5)), back_arm=(26, 98),
        front_leg=(10, 3), back_leg=(-10, -13),
    )


def _shock(t: float) -> Pose:
    k = _pop(t, 0.0, 0.25)
    jump = max(0.0, 1 - ((t - 0.24) / 0.24) ** 2) * 0.2
    shake = 3 * _wave(t, 6)
    return Pose(
        lean=-14 * k + shake * 0.4, head=-10 * k, front_arm=(_mix(20, 128, k) + shake, _mix(20, 168, k) - shake),
        back_arm=(_mix(-20, -124, k) - shake, _mix(-20, -164, k) + shake), front_leg=(28, 20), back_leg=(-26, -34),
        up=jump, wind=0.7,
    )


def _run(t: float) -> Pose:
    a = _wave(t, 1.9)
    c = math.cos(2 * math.pi * t * 1.9)
    return Pose(
        lean=20, head=-6, front_arm=(-58 * a, -58 * a + 88), back_arm=(58 * a, 58 * a + 88),
        front_leg=(10 + 52 * a, 10 + 52 * a - 18 - 62 * max(0.0, c)), back_leg=(10 - 52 * a, 10 - 52 * a - 18 - 62 * max(0.0, -c)),
        up=0.05 * abs(c), wind=1.0,
    )


def _cheer(t: float) -> Pose:
    beat = (t * 1.35) % 1.0
    jump = max(0.0, 1 - ((beat - 0.5) / 0.32) ** 2)
    return Pose(
        lean=3 * _wave(t, 0.7), front_arm=(116 + 14 * jump, 150 + 8 * jump), back_arm=(-116 - 14 * jump, -150 - 8 * jump),
        front_leg=(_mix(12, 38, jump), _mix(16, -34, jump)), back_leg=(_mix(-12, -30, jump), _mix(-16, -78, jump)),
        up=0.2 * jump, wind=0.75,
    )


def _fall(t: float) -> Pose:
    a, b = _wave(t, 1.6), _wave(t, 1.6, 0.3)
    return Pose(
        lean=10, head=-8, front_arm=(118 + 24 * a, 150 + 30 * b), back_arm=(-112 + 24 * b, -140 + 30 * a),
        front_leg=(46 + 16 * b, 6 + 26 * a), back_leg=(-38 + 16 * a, -78 + 20 * b), up=0.24, turn=-22 + 26 * _wave(t, 0.32), wind=1.0,
    )


def _look(t: float) -> Pose:
    s = _wave(t, 0.28)
    return Pose(
        lean=14 + 3 * s, head=7 * s, front_arm=(84, 164), back_arm=(-38, 30), front_leg=(30, 10), back_leg=(-16, -24), wind=0.65,
    )


def _tired(t: float) -> Pose:
    b = _wave(t, 0.7)
    return Pose(
        lean=27 + 5 * b, head=22 + 4 * b, front_arm=(18, 40 + 3 * b), back_arm=(8, 28 + 3 * b),
        front_leg=(24, -8), back_leg=(4, -26), wind=0.12,
    )


def _shrug(t: float) -> Pose:
    k = _pop(t % 2.4, 0.1) * (1 - _pop(t % 2.4, 1.7, 0.4))
    return Pose(
        head=12 * k, front_arm=(_mix(14, 52, k), _mix(24, 132, k)), back_arm=(_mix(-14, -62, k), _mix(-4, -118, k)),
        front_leg=(12, 6), back_leg=(-12, -16),
    )


def _push(t: float) -> Pose:
    a = _wave(t, 0.9)
    return Pose(
        lean=34 + 3 * a, head=6, front_arm=(98 + 4 * a, 92), back_arm=(84 + 4 * a, 96),
        front_leg=(44 + 10 * a, -4), back_leg=(-32 + 8 * a, -48), wind=0.4,
    )


def _float(t: float) -> Pose:
    a, b = _wave(t, 0.35), _wave(t, 0.35, 0.3)
    return Pose(
        lean=6 * a, head=5 * b, front_arm=(72 + 14 * a, 100 + 18 * b), back_arm=(-70 + 14 * b, -96 + 18 * a),
        front_leg=(26 + 9 * b, -6 + 12 * a), back_leg=(-16 + 9 * a, -48 + 10 * b), up=0.16 + 0.05 * a, turn=8 * b, wind=0.8,
    )


class Act(NamedTuple):
    pose: Callable[[float], Pose]
    says: str  # told to the script writer and shown in the app
    words: str  # used when the writer did not choose
    mark: str = ""
    burst: bool = False
    rush: bool = False  # speed lines all the time


ACTS: dict[str, Act] = {
    "explain": Act(_explain, "talks with his hands", ""),
    "point": Act(_point, "points at something", r"this|here|first|secret|key|answer|because|found|fact|look at", burst=True),
    "think": Act(_think, "thinks with a hand on his chin", r"why|how|wonder|think|question|mystery|maybe|brain|idea|believe", mark="?"),
    "shock": Act(_shock, "jumps back in shock", r"shock|sudden|never|terrif|scar|fear|explo|danger|dead|kill|insane|impossible|surpris", mark="!", burst=True),
    "run": Act(_run, "runs fast", r"run|fast|race|rush|chase|escape|speed|hurry|quick|every day|scroll", rush=True),
    "cheer": Act(_cheer, "jumps for joy", r"win|won|success|best|celebrat|happy|great|follow|finally|rich|love|save this", mark="stars", burst=True),
    "fall": Act(_fall, "falls through the air", r"fall|fell|drop|crash|collapse|lost|lose|fail|sink", rush=True),
    "look": Act(_look, "looks far away with a hand over his eyes", r"search|explor|discover|horizon|far|map|see|watch|scientist|hidden"),
    "tired": Act(_tired, "bends over, worn out", r"tired|sad|hard|pain|stress|work|debt|broke|alone|struggl|cold", mark="sweat"),
    "shrug": Act(_shrug, "shrugs, he does not know", r"nobody|no one|unknown|unsolved|unclear|strange|weird|don't know", mark="?"),
    "push": Act(_push, "pushes something heavy", r"push|pressure|heavy|build|force|fight|against|effort|carry", mark="sweat"),
    "float": Act(_float, "floats in water or in space", r"ocean|sea|water|space|planet|moon|star|swim|dream|sky|deep"),
}
DEFAULT_ACT = "explain"
# Used one after the other when nothing in a line hints at a move.
_SPARE = ("point", "explain", "look", "think", "shock", "run")


def choose_act(wanted: object, line: str, index: int, used: Iterable[str] = ()) -> str:
    """The writer's choice when it is a real one, or else the best guess from the words."""
    name = re.sub(r"[^a-z]", "", str(wanted or "").lower())
    if name in ACTS:
        return name
    text, before = (line or "").lower(), set(used)
    scores = {k: len(re.findall(rf"\b(?:{a.words})", text)) - 1.5 * (k in before) for k, a in ACTS.items() if a.words}
    best = max(scores, key=lambda k: scores[k])
    if scores[best] > 0:
        return best
    free = [k for k in _SPARE if k not in before] or list(_SPARE)
    return free[index % len(free)]


# --------------------------------------------------------------------------- #
# vector shapes
# --------------------------------------------------------------------------- #


def _dir(angle: float) -> Point:
    a = math.radians(angle)
    return math.sin(a), math.cos(a)


def _go(p: Point, angle: float, length: float) -> Point:
    dx, dy = _dir(angle)
    return p[0] + dx * length, p[1] + dy * length


def _circle(c: Point, rx: float, ry: float | None = None, turn: float = 0, n: int = 20) -> list[Point]:
    ry = rx if ry is None else ry
    ca, sa = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    out = []
    for i in range(n):
        x, y = rx * math.cos(2 * math.pi * i / n), ry * math.sin(2 * math.pi * i / n)
        out.append((c[0] + x * ca - y * sa, c[1] + x * sa + y * ca))
    return out


def _stroke(path: list[Point], widths: list[float]) -> list[Point]:
    """A line with thickness, as one closed shape."""
    left, right = [], []
    for i, (x, y) in enumerate(path):
        ax, ay = path[max(0, i - 1)]
        bx, by = path[min(len(path) - 1, i + 1)]
        d = math.hypot(bx - ax, by - ay) or 1e-6
        nx, ny = -(by - ay) / d * widths[i] / 2, (bx - ax) / d * widths[i] / 2
        left.append((x + nx, y + ny))
        right.append((x - nx, y - ny))
    return left + right[::-1]


def _bend(a: Point, b: Point, c: Point, n: int = 9) -> list[Point]:
    """From a to c past the joint b, a little rounded like a brush stroke."""
    k = 0.42
    p, q = (_mix(b[0], a[0], k), _mix(b[1], a[1], k)), (_mix(b[0], c[0], k), _mix(b[1], c[1], k))
    out = [a]
    for i in range(n):
        t = i / (n - 1)
        out.append((
            (1 - t) ** 2 * p[0] + 2 * t * (1 - t) * b[0] + t * t * q[0],
            (1 - t) ** 2 * p[1] + 2 * t * (1 - t) * b[1] + t * t * q[1],
        ))
    return [*out, c]


def _star(c: Point, outer: float, inner: float, points: int, turn: float = 0, rough: random.Random | None = None) -> list[Point]:
    out = []
    for i in range(points * 2):
        r = outer if i % 2 == 0 else inner
        if rough and i % 2 == 0:
            r *= rough.uniform(0.82, 1.12)
        out.append((c[0] + r * math.sin(turn + math.pi * i / points), c[1] - r * math.cos(turn + math.pi * i / points)))
    return out


def _path(shapes: Iterable[list[Point]]) -> str:
    """ASS drawing text, in eighths of a pixel. All shapes turn the same way, so overlaps stay filled."""
    out = []
    for pts in shapes:
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))
        pts = pts if area >= 0 else pts[::-1]
        nums = [f"{round(x * 8)} {round(y * 8)}" for x, y in pts]
        out.append(f"m {nums[0]} l {' '.join(nums[1:])}")
    return " ".join(out)


# --------------------------------------------------------------------------- #
# the stickman
# --------------------------------------------------------------------------- #

HEAD, TORSO, ARM, LEG = 0.128, 0.285, 0.165, 0.225


@dataclass
class Figure:
    ink: list[list[Point]] = field(default_factory=list)
    head: list[Point] = field(default_factory=list)
    shade: list[Point] = field(default_factory=list)
    scarf: list[list[Point]] = field(default_factory=list)
    top: Point = (0, 0)
    feet: Point = (0, 0)


def figure(pose: Pose, t: float, size: float, at: Point, *, flip: bool = False, seed: int = 0) -> Figure:
    """His shapes on the canvas. ``at`` is the spot on the ground under him."""
    rng = random.Random(seed)

    def wobble(p: Point) -> Point:  # every drawing is a little different, like ink on paper
        return p[0] + rng.uniform(-0.0035, 0.0035), p[1] + rng.uniform(-0.0035, 0.0035)

    hip = (0.0, 0.0)
    neck = _go(hip, 180 - pose.lean, TORSO)
    shoulder = _go(hip, 180 - pose.lean, TORSO * 0.9)
    centre = _go(neck, 180 - pose.lean - pose.head, HEAD * 0.98)

    def limb(start: Point, angles: tuple[float, float], length: float) -> tuple[Point, Point]:
        joint = wobble(_go(start, angles[0], length))
        return joint, wobble(_go(joint, angles[1], length))

    arms = [limb(shoulder, a, ARM) for a in (pose.back_arm, pose.front_arm)]
    legs = [limb(hip, a, LEG) for a in (pose.back_leg, pose.front_leg)]

    thick = 0.05
    ink = [_stroke(_bend(neck, wobble(_go(hip, 180 - pose.lean, TORSO * 0.45)), hip), [thick * 1.1] * 11), _circle(hip, thick * 0.55)]
    for joint, end in arms:
        ink += [_stroke(_bend(shoulder, joint, end), [thick * 0.95] * 6 + [thick * 0.8] * 5), _circle(end, thick * 0.72)]
    if pose.finger:
        end = arms[1][1]
        ink.append(_stroke([end, _go(end, pose.front_arm[1], 0.075)], [0.03, 0.022]))
    for joint, end in legs:
        ink += [_stroke(_bend(hip, joint, end), [thick] * 6 + [thick * 0.85] * 5), _circle((end[0] + 0.026, end[1] + 0.002), 0.052, 0.027)]

    # The scarf: a band round the neck and two tails that blow behind him.
    band = _go(hip, 180 - pose.lean, TORSO * 1.0)
    across = 90 - pose.lean
    scarf = []
    for n, (long, lift) in enumerate(((0.36, 4), (0.27, -20))):
        tail = [_go(band, across, -0.02)]
        angle = -(28 + 74 * pose.wind) + lift
        for i in range(1, 9):
            sway = (6 + 20 * pose.wind) * math.sin(2 * math.pi * (t * (0.8 + 1.5 * pose.wind) - i * 0.17 + n * 0.3)) * i / 8
            tail.append(_go(tail[-1], angle + sway, long / 8))
        scarf.append(_stroke(tail, [0.045 + 0.034 * i / 8 for i in range(9)]))
    scarf.append(_stroke([_go(band, across, -0.062), band, _go(band, across, 0.066)], [0.052, 0.066, 0.052]))

    ground = max(p[1] for _, p in legs) + 0.028
    turn = math.radians(pose.turn)
    mirror = -1 if flip else 1

    def place(p: Point) -> Point:
        x, y = p[0], p[1] + 0.12
        x, y = x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn)
        return at[0] + mirror * x * size, at[1] + (y - 0.12 - ground - pose.up) * size

    def put(pts: list[Point]) -> list[Point]:
        return [place(p) for p in pts]

    # A thin moon of shade on the side of the head that is away from the light.
    moon = [_go(centre, a, HEAD * 0.97) for a in range(-150, 41, 10)] + [
        (centre[0] + 0.028 + HEAD * 0.9 * _dir(a)[0], centre[1] - 0.03 + HEAD * 0.9 * _dir(a)[1]) for a in range(40, -151, -10)
    ]
    return Figure(
        ink=[put(s) for s in ink], head=put(_circle(centre, HEAD, n=36)), shade=put(moon), scarf=[put(s) for s in scarf],
        top=place(_go(centre, 180, HEAD)), feet=(at[0], at[1]),
    )


# --------------------------------------------------------------------------- #
# the page: which shots, which panels
# --------------------------------------------------------------------------- #


class Panel(NamedTuple):
    x: float  # all in shares of the canvas
    y: float
    w: float
    h: float
    zoom: float  # how much of the picture it shows
    cx: float
    cy: float
    hero: tuple[float, float, float] | None  # x and ground y inside the panel, height in canvas heights
    slide: tuple[int, int] = (0, 0)
    delay: float = 0.0


class Shot(NamedTuple):
    start: float
    end: float
    panels: tuple[Panel, ...]

    @property
    def page(self) -> bool:
        return len(self.panels) > 1


GAP = 0.012
# The first panel of a page is already halfway in on the cut, so nobody sees an empty page.


def _wide(tall: bool, side: float) -> tuple[Panel, ...]:
    return (Panel(0, 0, 1, 1, 1.0, 0.5, 0.5, (0.5 + 0.07 * side, 0.7, 0.4 if tall else 0.56)),)


def _close(tall: bool, side: float) -> tuple[Panel, ...]:
    return (Panel(0, 0, 1, 1, 1.55, 0.5 + 0.08 * side, 0.4, (0.5 - 0.04 * side, 1.27, 1.0) if tall else (0.5 - 0.1 * side, 1.28, 1.1)),)


def _panels(tall: bool, side: float, kind: int) -> tuple[Panel, ...]:
    g = GAP
    if not tall:
        w = 0.58 if side > 0 else 0.4
        return (
            Panel(g, 2 * g, w - 1.5 * g, 1 - 4 * g, 1.15, 0.45, 0.5, (0.5, 0.74, 0.58), (-1, 0), -0.1),
            Panel(w + g / 2, 2 * g, 1 - w - 1.5 * g, 0.5 - 3 * g, 1.7, 0.6, 0.35, None if kind % 2 else (0.5, 2.25, 1.15), (1, 0), 0.14),
            Panel(w + g / 2, 0.5 + g, 1 - w - 1.5 * g, 0.5 - 3 * g, 2.2, 0.35, 0.6, (0.5, 2.25, 1.15) if kind % 2 else None, (1, 0), 0.28),
        )
    v = g * 0.6  # canvas is taller than wide, so the same gap is a smaller share
    if kind % 2:
        return (
            Panel(g * 1.6, v * 1.6, 1 - 3.2 * g, 0.36 - 2 * v, 1.35, 0.5, 0.3, (0.5, 2.06, 0.72), (-1, 0), -0.1),
            Panel(g * 1.6, 0.36 + v / 2, 1 - 3.2 * g, 0.64 - 2.1 * v, 1.1, 0.5, 0.6, (0.5, 0.63, 0.36), (1, 0), 0.16),
        )
    return (
        Panel(g * 1.6, v * 1.6, 1 - 3.2 * g, 0.6 - 2 * v, 1.1, 0.5, 0.45, (0.5, 0.86, 0.4), (0, -1), -0.1),
        Panel(g * 1.6, 0.6 + v / 2, 0.5 - 2.2 * g, 0.4 - 2.1 * v, 2.1, 0.32, 0.35, None, (-1, 0), 0.16),
        Panel(0.5 + g * 0.6, 0.6 + v / 2, 0.5 - 2.2 * g, 0.4 - 2.1 * v, 1.8, 0.66, 0.4, (0.5, 1.98, 0.7), (1, 0), 0.3),
    )


def plan_shots(seconds: float, index: int, *, tall: bool) -> list[Shot]:
    """Cut one scene into shots of about three seconds: whole view, comic page, close-up."""
    side = 1.0 if index % 2 == 0 else -1.0
    order = (("wide", "page", "close"), ("close", "wide", "page"), ("wide", "close", "page"))[index % 3]
    count = 1 if seconds < 2.6 else max(2, round(seconds / 2.9))
    shots, at = [], 0.0
    for n in range(count):
        name = order[n % 3]
        end = seconds if n == count - 1 else round(seconds * (n + 1) / count * 30) / 30
        panels = _wide(tall, side) if name == "wide" else _close(tall, side) if name == "close" else _panels(tall, side, index + n // 3)
        shots.append(Shot(at, end, panels))
        at, side = end, -side
    return shots


# --------------------------------------------------------------------------- #
# writing the drawing file
# --------------------------------------------------------------------------- #


def _colour(hex6: str) -> str:
    return f"&H{hex6[5:7]}{hex6[3:5]}{hex6[1:3]}&"


def _clock(frame: int, fps: int) -> str:
    cs = frame * 100 // fps
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


class _Page:
    def __init__(self, width: int, height: int, fps: int) -> None:
        self.w, self.h, self.fps = width, height, fps
        self.lines: list[str] = []

    def draw(
        self, layer: int, first: int, last: int, shapes: list[list[Point]], fill: str, *,
        edge: str = INK, edge_px: float = 0, alpha: int = 0, clip: tuple[float, float, float, float] | None = None, extra: str = "",
    ) -> None:
        if not shapes or last <= first:
            return
        tags = f"\\an7\\pos(0,0)\\bord{edge_px:.1f}\\shad0\\1c{_colour(fill)}\\3c{_colour(edge)}\\1a&H{alpha:02X}&\\3a&H{alpha:02X}&{extra}"
        if clip:
            tags += f"\\clip({clip[0]:.0f},{clip[1]:.0f},{clip[2]:.0f},{clip[3]:.0f})"
        self.lines.append(f"Dialogue: {layer},{_clock(first, self.fps)},{_clock(last, self.fps)},D,,0,0,0,,{{{tags}\\p4}}{_path(shapes)}")

    def sign(self, layer: int, first: int, last: int, text: str, at: Point, size: float, fill: str, turn: float, clip) -> None:  # type: ignore[no-untyped-def]
        tags = f"\\an5\\pos({at[0]:.1f},{at[1]:.1f})\\fs{size:.0f}\\frz{turn:.0f}\\bord{size * 0.07:.1f}\\shad{size * 0.05:.1f}\\1c{_colour(fill)}\\3c{_colour(INK)}\\4c{_colour(INK)}"
        if clip:
            tags += f"\\clip({clip[0]:.0f},{clip[1]:.0f},{clip[2]:.0f},{clip[3]:.0f})"
        self.lines.append(f"Dialogue: {layer},{_clock(first, self.fps)},{_clock(last, self.fps)},D,,0,0,0,,{{{tags}}}{text}")

    def text(self) -> str:
        return (
            f"[Script Info]\nScriptType: v4.00+\nPlayResX: {self.w}\nPlayResY: {self.h}\nScaledBorderAndShadow: yes\nWrapStyle: 2\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
            "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: D,Arial Black,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(self.lines) + "\n"
        )


def _slide(panel: Panel, t: float) -> Point:
    """How far a panel still is from its place, in shares of the canvas."""
    k = min(1.0, max(0.0, (t - panel.delay) / 0.27))
    far = (1 - k) ** 3 * 1.1
    return panel.slide[0] * far, panel.slide[1] * far


def _speed_lines(centre: Point, reach: float, inner: float, rng: random.Random, count: int) -> list[list[Point]]:
    out = []
    for i in range(count):
        a = 2 * math.pi * (i + rng.uniform(-0.4, 0.4)) / count
        r, half = inner * rng.uniform(0.85, 1.35), rng.uniform(0.004, 0.016)
        out.append([
            (centre[0] + r * math.cos(a), centre[1] + r * math.sin(a)),
            (centre[0] + reach * math.cos(a - half), centre[1] + reach * math.sin(a - half)),
            (centre[0] + reach * math.cos(a + half), centre[1] + reach * math.sin(a + half)),
        ])
    return out


def _drop(c: Point, r: float, turn: float) -> list[Point]:
    pts = [(0.0, -2.1 * r)] + [(r * math.sin(math.radians(a)), -r * math.cos(math.radians(a))) for a in range(50, 311, 20)]
    ca, sa = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return [(c[0] + x * ca - y * sa, c[1] + x * sa + y * ca) for x, y in pts]


def _marks(page: _Page, act: Act, t: float, fig: Figure, size: float, first: int, last: int, clip, flip: bool, n: int) -> None:  # type: ignore[no-untyped-def]
    """The small signs comics use for a feeling, since he has no face."""
    x, y = fig.top
    way = -1 if flip else 1
    if act.mark in ("!", "?"):
        k = _pop(t, 0.2 if act.mark == "!" else 0.45, 0.3)
        if k > 0.05:
            side, high = (0.03, 0.17) if act.mark == "!" else (0.23, 0.02)
            left, right = (clip[0], clip[2]) if clip else (0, page.w)
            room = min(0.11 * size, (right - left) / 2)
            spot = min(right - room, max(left + room, x + way * side * size)), max(0.13 * size, y - high * size) + 0.012 * size * _wave(t, 0.8)
            page.sign(8, first, last, act.mark, spot, 0.26 * size * k, POP[0], -way * (12 + 4 * _wave(t, 0.9)), clip)
    elif act.mark == "stars":
        shapes = []
        for i in range(5):
            life = (t * 0.9 + i * 0.37) % 1.0
            if not 0.12 < life < 0.88:  # too small to read as a star
                continue
            a = math.radians(-160 + i * 35 + 8 * math.sin(i * 5))
            shapes.append(_star((x + math.cos(a) * size * (0.14 + 0.3 * life), y + 0.1 * size + math.sin(a) * size * (0.14 + 0.3 * life)), 0.045 * size * math.sin(math.pi * life), 0.019 * size * math.sin(math.pi * life), 5, life))
        page.draw(8, first, last, shapes, POP[0], edge_px=0.006 * size, clip=clip)
    elif act.mark == "sweat":
        shapes = []
        for i in range(3):
            life = (t * 1.1 + i / 3) % 1.0
            a = math.radians(-125 - i * 28) if not flip else math.radians(-55 + i * 28)
            far = size * (0.13 + 0.14 * life)
            shapes.append(_drop((x + math.cos(a) * far, y + 0.12 * size + math.sin(a) * far), 0.017 * size * (1 - 0.5 * life), math.degrees(a) + 90))
        page.draw(8, first, last, shapes, POP[2], edge_px=0.005 * size, clip=clip)


def _dots(w: int, h: int) -> list[list[Point]]:
    """Printed dots that fade in from the lower corners."""
    step, out = min(w, h) / 34, []
    for row in range(int(h / step / 0.87) + 2):
        for col in range(int(w / step) + 2):
            x, y = (col + 0.5 * (row % 2)) * step, row * step * 0.87
            depth = (y / h - 0.62) * 1.7 + abs(x / w - 0.5) * 0.9 - 0.25
            if depth > 0.04:
                out.append(_circle((x, y), step * min(0.42, 0.5 * depth), n=8))
    return out


def build_dots(width: int, height: int) -> str:
    """Printed on the background once, not on every frame: that is much faster."""
    page = _Page(width, height, 25)
    page.draw(0, 0, 25, _dots(width, height), INK, alpha=0xA0)
    return page.text()


def build_page(shots: list[Shot], *, act: str | None, width: int, height: int, fps: int, index: int) -> str:
    """The ASS file with everything that is drawn over the background."""
    page = _Page(width, height, fps)
    unit = min(width, height)
    line = unit * 0.0075
    doing = ACTS.get(act or "")
    pop = POP[index % len(POP)]

    for number, shot in enumerate(shots):
        start, stop = round(shot.start * fps), round(shot.end * fps)
        # A blink on the cut, gone in a moment.
        if number:
            page.draw(12, start, start + 2, [[(0, 0), (width, 0), (width, height), (0, height)]], "#FFFFFF" if doing else INK, alpha=0x50)
        for first in range(start, stop, STEP):
            last = min(stop, first + STEP)
            here = (first - start) / fps
            told = first / fps  # moves go on through the cuts
            tick = first // STEP
            for n, panel in enumerate(shot.panels):
                dx, dy = _slide(panel, here)
                x0, y0 = (panel.x + dx) * width, (panel.y + dy) * height
                x1, y1 = x0 + panel.w * width, y0 + panel.h * height
                if x1 <= 0 or y1 <= 0 or x0 >= width or y0 >= height:
                    continue
                clip = (max(0, x0), max(0, y0), min(width, x1), min(height, y1)) if shot.page else None
                rng = random.Random(index * 1000 + tick // 2 * 7 + n)
                landing = here - panel.delay
                spot = None
                if doing and panel.hero:
                    size = panel.hero[2] * height * (1 + 0.16 * max(0.0, 1 - landing / 0.2) ** 2)
                    flip = (index + number) % 2 == 1
                    # A big close-up shows him from the chest up, so he stays low and calm.
                    near = panel.hero[1] > 0.95
                    acting = max(0.0, told if number == 0 or doing.rush else here + 0.0)
                    pose = doing.pose(acting)
                    if near:
                        pose = replace(pose, up=min(pose.up, 0.03), turn=pose.turn * 0.4)
                    at = (x0 + panel.hero[0] * (x1 - x0), y0 + panel.hero[1] * (y1 - y0))
                    fig = figure(pose, told, size, at, flip=flip, seed=index * 997 + tick // 2)
                    spot = (at[0], at[1] - 0.62 * size)
                    if doing.burst and landing > 0.05 and not (near and not shot.page):
                        k = _pop(landing, 0.05, 0.3)
                        if not shot.page:  # on the big picture it bangs and goes, so the place stays visible
                            k *= max(0.0, 1 - max(0.0, landing - 1.0) / 0.3)
                        shape = _star(spot, 0.62 * size * k, 0.4 * size * k, 15, 0.03 * _wave(told, 0.5), random.Random(index * 31 + n))
                        if k > 0.02:
                            page.draw(2, first, last, [shape], pop, edge_px=line, clip=clip)
                    if not near and pose.up < 0.12:
                        page.draw(3, first, last, [_circle((at[0], at[1] + 0.004 * size), (0.2 - pose.up * 0.5) * size, 0.022 * size)], INK, alpha=0x70, clip=clip)
                    edge = max(2.0, size * 0.012)
                    page.draw(4, first, last, [*fig.ink, fig.head, *fig.scarf], INK, edge="#FFFFFF", edge_px=edge * 1.9, clip=clip)
                    page.draw(5, first, last, fig.ink, INK, clip=clip)
                    page.draw(6, first, last, [fig.head], "#FFFFFF", edge_px=edge, clip=clip)
                    page.draw(6, first, last, [fig.shade], "#C9CED8", clip=clip)
                    page.draw(7, first, last, fig.scarf, SCARF, edge_px=edge * 0.75, clip=clip)
                    _marks(page, doing, acting, fig, size, first, last, clip, flip, n)
                    if doing.rush and not near and act == "run" and tick % 3 < 2:
                        way = 1 if flip else -1
                        puffs = [_circle((at[0] + way * size * (0.2 + 0.11 * i + rng.uniform(0, 0.03)), at[1] - 0.02 * size - rng.uniform(0, 0.03) * size), size * (0.045 - 0.012 * i), n=12) for i in range(3)]
                        page.draw(3, first, last, puffs, "#FFFFFF", edge_px=edge * 0.7, clip=clip)
                rush = bool(doing and doing.rush and panel.hero)
                if rush or (doing and -0.01 <= landing < 0.42):
                    centre = spot or ((x0 + x1) / 2, (y0 + y1) / 2)
                    reach = math.hypot(x1 - x0, y1 - y0)
                    calm = 0.0 if rush else max(0.0, landing) / 0.42
                    inner = (0.36 + 0.3 * calm) * min(reach, 1.3 * (x1 - x0))
                    page.draw(1, first, last, _speed_lines(centre, reach, inner, rng, 46 if not shot.page else 30), "#FFFFFF" if number % 2 or rush else INK, alpha=int(0x40 + 0x90 * calm), clip=clip)
                if shot.page:
                    page.draw(9, first, last, [_stroke([(x0, y0), (x1, y0)], [line * 1.6] * 2), _stroke([(x1, y0), (x1, y1)], [line * 1.6] * 2), _stroke([(x1, y1), (x0, y1)], [line * 1.6] * 2), _stroke([(x0, y1), (x0, y0)], [line * 1.6] * 2)], INK)
    return page.text()


# --------------------------------------------------------------------------- #
# the ffmpeg side
# --------------------------------------------------------------------------- #


def _even(value: float) -> int:
    return max(2, int(round(value / 2)) * 2)


def build_graph(shots: list[Shot], *, width: int, height: int, fps: int, extras: Iterable[str], page_file: str, dots_file: str, creepy: bool) -> str:
    """The background with its camera moves and panels, then the drawings on top."""
    extra = set(extras or ())
    push = 0.10 if "zoom-pan" in extra else 0.0
    sway = "animated-scenes" in extra
    big_w, big_h = _even(width * 1.3), _even(height * 1.3)

    def per_shot(values: list[str]) -> str:
        out = values[-1]
        for shot, value in reversed(list(zip(shots[:-1], values[:-1]))):
            out = f"if(lt(in,{round(shot.end * fps)}),{value},{out})"
        return out

    zooms, xs, ys = [], [], []
    for n, shot in enumerate(shots):
        panel, first = shot.panels[0], round(shot.start * fps)
        frames = max(1, round((shot.end - shot.start) * fps))
        at = f"(in-{first})"
        base = max(1.02, panel.zoom if not shot.page else 1.02)
        zooms.append(f"{base:.3f}+{push:.3f}*{at}/{frames}+0.18*pow(max(0,1-{at}/6),2)")
        swing = f"+0.18*sin(2*PI*in/{fps * 3.4:.1f})" if sway else ""
        pan = f"+{(0.5 if push else 0) * (1 if n % 2 else -1):.2f}*({at}/{frames}-0.5)*0.5"
        xs.append(f"(iw-iw/zoom)*clip({panel.cx:.3f}{pan}{swing},0,1)")
        ys.append(f"(ih-ih/zoom)*clip({panel.cy:.3f}{'+0.14*cos(2*PI*in/' + format(fps * 2.9, '.1f') + ')' if sway else ''},0,1)")

    # A few flat colours, like print, so even a soft painting turns into a comic.
    flat = "scale='min(720,iw)':-2,median=radius=3,elbg=codebook_length=28:seed=7,format=yuv420p,eq=saturation=1.35:contrast=1.04:gamma=1.22,"
    look = "eq=contrast=1.08:saturation=1.1:gamma=1.3,unsharp=5:5:0.8" if creepy else "gblur=sigma=1.1,unsharp=7:7:1.4"
    pages = [(s, p) for s in shots if s.page for p in s.panels]
    parts = [
        f"[0:v]{'' if creepy else flat}scale={big_w}:{big_h}:force_original_aspect_ratio=increase:flags=lanczos,crop={big_w}:{big_h},setsar=1,{look},"
        f"scale=out_range=limited:out_color_matrix=bt709,format=yuv420p,setparams=range=limited:colorspace=bt709,ass={dots_file},split={1 + len(pages)}[full]{''.join(f'[s{i}]' for i in range(len(pages)))}",
        f"[full]loop=loop=-1:size=1:start=0,settb=1/{fps},setpts=N,zoompan=z='{per_shot(zooms)}':x='{per_shot(xs)}':y='{per_shot(ys)}':d=1:s={width}x{height}:fps={fps}"
        + "".join(f",drawbox=x=0:y=0:w=iw:h=ih:color={'0xB9AE92' if creepy else '0x' + PAPER[1:]}:t=fill:enable='gte(round(t*{fps}),{round(s.start * fps)})*lt(round(t*{fps}),{round(s.end * fps)})'" for s in shots if s.page)
        + "[b0]",
    ]
    for i, (shot, p) in enumerate(pages):
        pw, ph = _even(p.w * width), _even(p.h * height)
        # The piece of the picture this panel shows, in the panel's own shape.
        shape = pw / ph
        cw = min(big_w, big_h * shape) / p.zoom
        ch = cw / shape
        cx, cy = min(big_w - cw, max(0, big_w * p.cx - cw / 2)), min(big_h - ch, max(0, big_h * p.cy - ch / 2))
        parts.append(f"[s{i}]crop={_even(cw)}:{_even(ch)}:{int(cx)}:{int(cy)},scale={pw}:{ph}:flags=lanczos,setsar=1,loop=loop=-1:size=1:start=0,settb=1/{fps},setpts=N[p{i}]")
        # Same steps as the drawings, so he never slips inside his panel.
        k = f"pow(1-clip((floor((round(t*{fps})-{round(shot.start * fps)})/{STEP})*{STEP / fps:.6f}-{p.delay})/0.27,0,1),3)*1.1"
        parts.append(
            f"[b{i}][p{i}]overlay=x='{p.x * width:.1f}+{p.slide[0] * width}*{k}':y='{p.y * height:.1f}+{p.slide[1] * height}*{k}'"
            f":enable='gte(round(t*{fps}),{round(shot.start * fps)})*lt(round(t*{fps}),{round(shot.end * fps)})':shortest=0[b{i + 1}]"
        )
    tail = [f"ass={page_file}"]
    if creepy:
        tail += ["eq=brightness='0.035*sin(t*11)*lt(mod(t,2.7),0.5)-0.012*sin(t*2)':eval=frame", "vignette=a=PI/6", "noise=alls=7:allf=t"]
    if "shake-glitch" in extra:
        quiet = "lt(mod(t,3.1),0.22)"
        tail += [
            f"scale={_even(width * 1.03)}:{_even(height * 1.03)}",
            f"crop={width}:{height}:'(iw-ow)/2+if({quiet},iw*0.011*sin(t*95),0)':'(ih-oh)/2+if({quiet},ih*0.006*cos(t*83),0)'",
            f"rgbashift=rh=8:bh=-6:edge=wrap:enable='{quiet}'",
        ]
    parts.append(f"[b{len(pages)}]{','.join(tail)},format=yuv420p[out]")
    return ";".join(parts)


def render_scene(
    image_path: str | Path, out_path: str | Path, *, width: int, height: int, duration_ms: int,
    extras: Iterable[str], index: int, act: str | None, creepy: bool = False, fps: int = 30,
) -> None:
    """Film one scene. ``act`` is what the stickman does, or None for a scene without him."""
    out = Path(out_path)
    frames = max(15, round(duration_ms * fps / 1000))
    shots = plan_shots(frames / fps, index, tall=height >= width)
    page, dots = out.with_suffix(".ass"), out.with_suffix(".dots.ass")
    dots.write_text(build_dots(width, height), encoding="utf-8")
    page.write_text(build_page(shots, act=act, width=width, height=height, fps=fps, index=index), encoding="utf-8")
    graph = build_graph(shots, width=width, height=height, fps=fps, extras=extras, page_file=page.name, dots_file=dots.name, creepy=creepy)
    try:
        ffmpeg.run(
            [
                ffmpeg.MediaBinaries().require_ffmpeg(), "-y", "-hide_banner", "-nostdin", "-loglevel", "error",
                "-i", str(Path(image_path).resolve()), "-filter_complex", graph, "-map", "[out]", "-an",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(fps),
                "-frames:v", str(frames), str(out.resolve()),
            ],
            cwd=out.parent,
            timeout=max(300.0, frames / fps * 40),
        )
    finally:
        page.unlink(missing_ok=True)
        dots.unlink(missing_ok=True)
    if not out.is_file() or out.stat().st_size == 0:
        raise MediaError(f"ffmpeg produced no video for scene {index + 1}.", code="scene_render_failed")


def still(video_path: str | Path, out_path: str | Path, at_s: float = 0.9) -> None:
    """One picture out of a finished scene, for the cover and the list of scenes."""
    ffmpeg.run(
        [
            ffmpeg.MediaBinaries().require_ffmpeg(), "-y", "-hide_banner", "-nostdin", "-loglevel", "error",
            "-ss", f"{at_s:.2f}", "-i", str(video_path), "-frames:v", "1", "-q:v", "3", str(out_path),
        ],
        timeout=60,
    )
