"""Domain contract.

One module owns every shape that crosses a boundary: the editor sends
``ClipState``, the compiler produces ``RenderPlan``, the worker executes it, the
API serialises it, the tests assert on it. If a field is not here, it does not
exist anywhere in the product.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ENGINE_VERSION = "0.1.0"
PLAN_VERSION = 3

RATIOS: dict[str, tuple[int, int]] = {
    "9:16": (9, 16),
    "16:9": (16, 9),
    "1:1": (1, 1),
    "4:5": (4, 5),
}


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def even(n: float) -> int:
    """Nearest even integer, minimum 2. H.264 requires even dimensions."""
    v = int(round(n / 2.0)) * 2
    return max(2, v)


# Every export size the app offers. The export window and the API read the same list.
SHORT_SIDES: tuple[int, ...] = (360, 480, 540, 720, 1080, 1440, 2160)


def canvas_for(ratio: str, short_side: int) -> tuple[int, int]:
    """Pixel canvas for a ratio and a short-side resolution class.

    The short side is the knob (720 / 1080 / 2160) because that is how creators
    and platforms think about it: "720p vertical" is 720x1280, not 405x720.
    """
    if ratio not in RATIOS:
        raise ValueError(f"unsupported ratio {ratio!r}; expected one of {sorted(RATIOS)}")
    a, b = RATIOS[ratio]
    if a <= b:
        return even(short_side), even(short_side * b / a)
    return even(short_side * a / b), even(short_side)


def canonical_json(obj: Any) -> str:
    """Deterministic JSON for hashing. Sorted keys, no whitespace, no NaN."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def short_hash(obj: Any, *, length: int = 40) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()[:length]


# --------------------------------------------------------------------------- #
# Transcript
# --------------------------------------------------------------------------- #


class Word(BaseModel):
    """A single spoken word with times in milliseconds from the source start."""

    model_config = ConfigDict(frozen=True)

    text: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    speaker: int | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _ordered(self) -> "Word":
        if self.end_ms < self.start_ms:
            raise ValueError("word end_ms precedes start_ms")
        return self

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


class Segment(BaseModel):
    """A sentence-or-clause span, derived from words or supplied by a provider."""

    text: str
    start_ms: int
    end_ms: int
    speaker: int | None = None
    index: int = 0


class Speaker(BaseModel):
    index: int
    label: str = "S1"
    face_cluster: int | None = None


class Transcript(BaseModel):
    language: str = "en"
    provider: str = "sidecar"
    model: str = "unknown"
    version: str = "1"
    words: list[Word] = Field(default_factory=list)
    segments: list[Segment] = Field(default_factory=list)
    speakers: list[Speaker] = Field(default_factory=list)

    @property
    def duration_ms(self) -> int:
        return max((w.end_ms for w in self.words), default=0)

    def text_between(self, start_ms: int, end_ms: int) -> str:
        return " ".join(w.text for w in self.words if w.start_ms >= start_ms and w.end_ms <= end_ms)

    def words_between(self, start_ms: int, end_ms: int) -> list[Word]:
        return [w for w in self.words if w.start_ms < end_ms and w.end_ms > start_ms]

    def signature(self) -> str:
        return short_hash(
            {"v": self.version, "m": self.model, "p": self.provider, "w": [[w.text, w.start_ms, w.end_ms] for w in self.words]}
        )


# --------------------------------------------------------------------------- #
# Source
# --------------------------------------------------------------------------- #


class SourceRef(BaseModel):
    """The immutable identity of the media a plan renders from."""

    model_config = ConfigDict(frozen=True)

    sha256: str
    duration_ms: int
    width: int
    height: int
    fps: float
    has_audio: bool


class Source(BaseModel):
    id: str = Field(default_factory=lambda: new_id("src"))
    workspace_id: str
    kind: Literal["upload", "url", "drive"] = "upload"
    origin_url: str | None = None
    storage_path: str
    sha256: str
    size_bytes: int = 0
    duration_ms: int
    width: int
    height: int
    fps: float
    has_audio: bool
    language_hint: str | None = None
    probe: dict[str, Any] = Field(default_factory=dict)
    created_at: int = 0

    def ref(self) -> SourceRef:
        return SourceRef(
            sha256=self.sha256,
            duration_ms=self.duration_ms,
            width=self.width,
            height=self.height,
            fps=self.fps,
            has_audio=self.has_audio,
        )


# --------------------------------------------------------------------------- #
# Crop geometry
# --------------------------------------------------------------------------- #


class CropPoint(BaseModel):
    """A crop-window centre at a moment in source time, in source pixels."""

    model_config = ConfigDict(frozen=True)

    t_ms: int = Field(ge=0)
    x: int
    y: int


class CropPlan(BaseModel):
    """The crop window and its path.

    ``points`` may be empty (static crop) or hold a solved path. The renderer
    interpolates linearly between points, which is what makes a tracked subject
    look stable without shipping a per-frame transform list.
    """

    src_w: int = Field(gt=0)
    src_h: int = Field(gt=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)
    points: list[CropPoint] = Field(default_factory=list)

    @model_validator(mode="after")
    def _fits(self) -> "CropPlan":
        if self.w > self.src_w or self.h > self.src_h:
            raise ValueError(f"crop {self.w}x{self.h} exceeds source {self.src_w}x{self.src_h}")
        return self

    def clamp(self, x: int, y: int) -> tuple[int, int]:
        return (
            min(max(0, x), max(0, self.src_w - self.w)),
            min(max(0, y), max(0, self.src_h - self.h)),
        )


# --------------------------------------------------------------------------- #
# Captions
# --------------------------------------------------------------------------- #


class CaptionStyle(BaseModel):
    """One ASS style row. Values map 1:1 onto the ASS v4+ style line."""

    font: str = "Inter"
    size: int = 64
    primary: str = "&H00FFFFFF"
    secondary: str = "&H0000D7FF"
    outline: str = "&H00000000"
    back: str = "&H80000000"
    bold: int = -1
    italic: int = 0
    border_style: int = 1
    outline_w: float = 2.5
    shadow: float = 0.0
    alignment: int = 2
    margin_l: int = 0
    margin_r: int = 0
    margin_v: int = 0


class CaptionCue(BaseModel):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str
    style: str = "base"

    @model_validator(mode="after")
    def _ordered(self) -> "CaptionCue":
        if self.end_ms <= self.start_ms:
            raise ValueError("caption cue ends before it starts")
        return self


class CaptionPlan(BaseModel):
    engine: Literal["ass", "compose"] = "ass"
    template: str = "word-cut"
    play_w: int = Field(gt=0)
    play_h: int = Field(gt=0)
    styles: dict[str, CaptionStyle] = Field(default_factory=dict)
    cues: list[CaptionCue] = Field(default_factory=list)

    @model_validator(mode="after")
    def _styles_present(self) -> "CaptionPlan":
        if self.cues and not self.styles:
            raise ValueError("caption plan has cues but no styles")
        return self


# --------------------------------------------------------------------------- #
# Audio / overlays / output
# --------------------------------------------------------------------------- #


class DubClip(BaseModel):
    """One spoken line made on this computer, placed at its cue time."""

    path: str
    start_ms: int = Field(default=0, ge=0)


class AudioPlan(BaseModel):
    """The audio filter chain, as an ordered list of ffmpeg filter strings."""

    filters: list[str] = Field(default_factory=list)
    has_source_audio: bool = True
    music_path: str | None = None
    music_gain_db: float = -18.0
    duck: bool = True
    dub: bool = False
    dub_files: list[DubClip] = Field(default_factory=list)


class OverlaySpec(BaseModel):
    kind: Literal["logo", "watermark", "lower_third"]
    asset: str
    position: Literal["top-left", "top-right", "bottom-left", "bottom-right", "center"] = "top-right"
    opacity: float = Field(default=0.9, ge=0.0, le=1.0)
    scale: float = Field(default=0.12, gt=0.0, le=1.0)


class OutputPlan(BaseModel):
    short_side: int = 1080
    codec: Literal["h264", "h265"] = "h264"
    crf: int = Field(default=21, ge=0, le=51)
    preset: str = "veryfast"
    pix_fmt: str = "yuv420p"
    audio_codec: str = "aac"
    audio_bitrate: str = "160k"
    faststart: bool = True
    container: str = "mp4"

    @field_validator("short_side")
    @classmethod
    def _allowed_short_side(cls, v: int) -> int:
        if v not in SHORT_SIDES:
            raise ValueError(f"unsupported short side {v}")
        return v


# --------------------------------------------------------------------------- #
# The plan
# --------------------------------------------------------------------------- #


class Canvas(BaseModel):
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: int = Field(default=30, ge=1, le=120)

    @field_validator("width", "height")
    @classmethod
    def _even(cls, v: int) -> int:
        if v % 2:
            raise ValueError(f"canvas dimension {v} must be even")
        return v


class EffectsSettings(BaseModel):
    """Colour and polish that the render bakes in."""

    look: Literal["none", "warm", "cool", "mono", "vivid", "cinema", "vintage", "noir"] = "none"
    vignette: bool = False
    sharpen: float = Field(default=0.0, ge=0.0, le=1.0)
    fade_in: float = Field(default=0.0, ge=0.0, le=2.0)
    fade_out: float = Field(default=0.0, ge=0.0, le=2.0)
    brightness: float = Field(default=0.0, ge=-0.3, le=0.3)
    contrast: float = Field(default=1.0, ge=0.6, le=1.6)
    saturation: float = Field(default=1.0, ge=0.0, le=2.0)
    mirror: bool = False
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    upscale: bool = False
    upscale_strength: float = Field(default=0.5, ge=0.0, le=1.0)
    broll: bool = False
    broll_every_s: float = Field(default=7.0, ge=3.0, le=30.0)
    broll_len_s: float = Field(default=2.0, ge=0.8, le=5.0)


class TextLayer(BaseModel):
    """A line of the person's own text. Times are clip-local milliseconds."""

    text: str = Field(min_length=1, max_length=200)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    # The middle of the text, as a share of the frame.
    x: float = Field(default=0.5, ge=0.0, le=1.0)
    y: float = Field(default=0.3, ge=0.0, le=1.0)
    size: float = Field(default=1.0, ge=0.4, le=3.0)
    color: str = "#FFFFFF"
    box: bool = False
    animation: Literal["none", "fade", "pop"] = "fade"

    @field_validator("color")
    @classmethod
    def _color(cls, v: str) -> str:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
            raise ValueError("a text colour looks like #FFFFFF")
        return v.upper()

    @model_validator(mode="after")
    def _ordered(self) -> "TextLayer":
        if self.end_ms <= self.start_ms:
            raise ValueError("a text must end after it starts")
        if not self.text.strip():
            raise ValueError("a text cannot be empty")
        return self


class MotionGraphic(BaseModel):
    """An animated graphic over the video. Times are clip-local milliseconds."""

    kind: Literal["title", "name", "number", "quote", "follow", "list"] = "title"
    text: str = Field(min_length=1, max_length=200)
    # The smaller line. For a list, one point on each line.
    detail: str = Field(default="", max_length=400)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    # The middle of the graphic, as a share of the frame's height.
    y: float = Field(default=0.3, ge=0.0, le=1.0)
    color: str = "#FFD400"

    @field_validator("color")
    @classmethod
    def _color(cls, v: str) -> str:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
            raise ValueError("a graphic colour looks like #FFD400")
        return v.upper()

    @model_validator(mode="after")
    def _ordered(self) -> "MotionGraphic":
        if self.end_ms <= self.start_ms:
            raise ValueError("a graphic must end after it starts")
        if not self.text.strip():
            raise ValueError("a graphic needs some text")
        return self


class ZoomSpan(BaseModel):
    """A move closer to the picture. ``snap`` jumps in, ``slow`` creeps in."""

    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    scale: float = Field(default=1.25, ge=1.05, le=2.0)
    style: Literal["snap", "slow"] = "snap"

    @model_validator(mode="after")
    def _ordered(self) -> "ZoomSpan":
        if self.end_ms <= self.start_ms:
            raise ValueError("a zoom must end after it starts")
        return self


class BumperSpec(BaseModel):
    """A short video the person plays before or after every clip."""

    path: str
    duration_ms: int = Field(gt=0)
    has_audio: bool = True


class RenderPlan(BaseModel):
    """Everything needed to produce one file, and nothing else.

    ``plan_hash`` is the content address: identical inputs produce identical
    bytes, so a render is cached, reproducible and auditable.
    """

    plan_version: int = PLAN_VERSION
    engine: str = ENGINE_VERSION
    source: SourceRef
    ratio: str = "9:16"
    canvas: Canvas
    trim_start_ms: int = Field(ge=0)
    trim_end_ms: int = Field(ge=0)
    crop: CropPlan
    captions: CaptionPlan | None = None
    audio: AudioPlan = Field(default_factory=AudioPlan)
    effects: EffectsSettings = Field(default_factory=EffectsSettings)
    overlays: list[OverlaySpec] = Field(default_factory=list)
    output: OutputPlan = Field(default_factory=OutputPlan)
    brand_kit_version: str | None = None
    translate_to: str = ""
    dub: bool = False
    intro: BumperSpec | None = None
    outro: BumperSpec | None = None
    # The parts that stay when words or pauses are cut, from the trim start.
    keep: list[list[int]] | None = None
    # Zooms in the finished clip's own time, after cuts and speed.
    zooms: list[ZoomSpan] = Field(default_factory=list)
    # Animated graphics, also in the finished clip's own time.
    motion: list[MotionGraphic] = Field(default_factory=list)

    @model_validator(mode="after")
    def _span(self) -> "RenderPlan":
        if self.trim_end_ms <= self.trim_start_ms:
            raise ValueError("trim_end_ms must be greater than trim_start_ms")
        if self.trim_end_ms > self.source.duration_ms:
            raise ValueError("trim end exceeds source duration")
        if self.ratio not in RATIOS:
            raise ValueError(f"unsupported ratio {self.ratio!r}")
        expected = canvas_for(self.ratio, self.output.short_side)
        if (self.canvas.width, self.canvas.height) != expected:
            raise ValueError(
                f"canvas {self.canvas.width}x{self.canvas.height} does not match "
                f"ratio {self.ratio} at short side {self.output.short_side} ({expected[0]}x{expected[1]})"
            )
        return self

    @property
    def span_ms(self) -> int:
        return self.trim_end_ms - self.trim_start_ms

    @property
    def kept_ms(self) -> int:
        """How much of the source plays: the span without the cut parts."""
        return sum(end - start for start, end in self.keep) if self.keep else self.span_ms

    @property
    def body_ms(self) -> int:
        """Length of the finished clip, before any intro or outro."""
        return max(1, int(round(self.kept_ms / self.effects.speed)))

    def plan_hash(self) -> str:
        # brand_kit_version is already folded into overlays/styles by the compiler;
        # it is included so a kit bump invalidates the cache explicitly.
        data = self.model_dump(mode="json")
        for key in ("intro", "outro", "keep", "zooms", "motion"):
            # Left out when unused, so files exported before these existed stay cached.
            if not data[key]:
                del data[key]
        return short_hash(data, length=40)


# --------------------------------------------------------------------------- #
# Editable clip state
# --------------------------------------------------------------------------- #


class CropSettings(BaseModel):
    mode: Literal["fill", "fit", "split", "three", "four", "screenshare", "gameplay", "subject"] = "fill"
    zoom: float = Field(default=1.0, ge=1.0, le=3.0)
    focus_x: float = Field(default=0.5, ge=0.0, le=1.0)
    focus_y: float = Field(default=0.5, ge=0.0, le=1.0)
    # Manual overrides, normalised centres keyed by milliseconds into the clip.
    keyframes: list[dict[str, float]] = Field(default_factory=list)


class CaptionSettings(BaseModel):
    enabled: bool = True
    template: str = "word-cut"
    font: str | None = None
    safe_areas: list[str] = Field(default_factory=list)
    max_chars_per_line: int = 22
    max_lines: int = 2
    uppercase: bool = False
    highlight: str = "&H0000D7FF"
    offset_y: float = 0.0
    headline_position: Literal["top", "center", "bottom"] = "top"
    headline_size: float = Field(default=1.0, ge=0.6, le=1.6)
    translate_to: str = ""
    # Words to colour in every cue, on top of the template look. Plain text,
    # capped so a state row cannot grow without bound.
    keywords: list[str] = Field(default_factory=list)

    @field_validator("keywords")
    @classmethod
    def _keywords(cls, v: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in v:
            word = " ".join(str(raw).split()).strip()[:40]
            if not word:
                continue
            key = word.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(word)
            if len(cleaned) >= 40:
                break
        return cleaned


class AudioSettings(BaseModel):
    normalize: bool = True
    target_lufs: float = -14.0
    true_peak: float = -1.5
    highpass_hz: int = Field(default=80, ge=0, le=400)
    deess: bool = True
    music_asset: str | None = None
    music_gain_db: float = -18.0
    duck: bool = True
    original_gain_db: float = Field(default=0.0, ge=-24.0, le=24.0)
    dub: bool = False
    denoise: bool = False


class ClipState(BaseModel):
    """What the user edited. The only mutable object in the render path."""

    # A list, not a tuple: this round-trips through JSON in the database and the
    # API, and pydantic serialises a tuple as a list anyway — declaring the tuple
    # only produced a serialiser warning on every save.
    trim: list[int] | None = None
    ratio: str = "9:16"
    crop: CropSettings = Field(default_factory=CropSettings)
    captions: CaptionSettings = Field(default_factory=CaptionSettings)
    audio: AudioSettings = Field(default_factory=AudioSettings)
    effects: EffectsSettings = Field(default_factory=EffectsSettings)
    overlays: list[OverlaySpec] = Field(default_factory=list)
    deleted_words: list[int] = Field(default_factory=list)
    # Parts removed from the middle of the clip, as clip-local [start, end] ms.
    cuts: list[list[int]] = Field(default_factory=list, max_length=500)
    texts: list[TextLayer] = Field(default_factory=list, max_length=20)
    zooms: list[ZoomSpan] = Field(default_factory=list, max_length=40)
    motion: list[MotionGraphic] = Field(default_factory=list, max_length=12)
    # Hand-edited caption cues, in clip-local milliseconds. ``None`` means the
    # cues are generated from the transcript; a list replaces the word cues
    # while the headline and brand overlays still compile from the state.
    caption_cues: list[CaptionCue] | None = None
    headline: str | None = None
    show_headline: bool = False
    languages: list[str] = Field(default_factory=list)
    revision: int = 1

    @field_validator("cuts")
    @classmethod
    def _cuts(cls, v: list[list[int]]) -> list[list[int]]:
        """Sorted, and joined where they touch, so every reader sees one answer."""
        merged: list[list[int]] = []
        for pair in sorted(v):
            if len(pair) != 2 or pair[0] < 0 or pair[1] <= pair[0]:
                raise ValueError("a cut must be [start_ms, end_ms] with the end after the start")
            if merged and pair[0] <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], int(pair[1]))
            else:
                merged.append([int(pair[0]), int(pair[1])])
        return merged

    @field_validator("caption_cues")
    @classmethod
    def _caption_cues(cls, v: list[CaptionCue] | None) -> list[CaptionCue] | None:
        if v is None:
            return None
        if len(v) > 2000:
            raise ValueError("a clip can carry at most 2000 caption cues")
        cleaned: list[CaptionCue] = []
        for cue in v:
            text = " ".join(str(cue.text).split())
            if not text:
                raise ValueError("caption cue text cannot be empty")
            if len(text) > 300:
                raise ValueError("caption cue text is limited to 300 characters")
            cleaned.append(cue.model_copy(update={"text": text, "style": "base"}))
        return cleaned

    @field_validator("ratio")
    @classmethod
    def _ratio(cls, v: str) -> str:
        if v not in RATIOS:
            raise ValueError(f"unsupported ratio {v!r}")
        return v

    @field_validator("trim")
    @classmethod
    def _trim(cls, v: list[int] | None) -> list[int] | None:
        if v is None:
            return None
        if len(v) != 2:
            raise ValueError("trim must be [start_ms, end_ms]")
        if v[0] < 0 or v[1] <= v[0]:
            raise ValueError("trim must be an increasing pair of non-negative milliseconds")
        return [int(v[0]), int(v[1])]


# --------------------------------------------------------------------------- #
# Records
# --------------------------------------------------------------------------- #


class ClipPost(BaseModel):
    """The text to post with a clip. Hashtags are stored without the ``#``."""

    description: str = ""
    hashtags: list[str] = Field(default_factory=list)


class Clip(BaseModel):
    id: str = Field(default_factory=lambda: new_id("clp"))
    project_id: str
    idx: int
    start_ms: int
    end_ms: int
    title: str = ""
    headline: str | None = None
    score: float = 0.0
    hook: float = 0.0
    flow: float = 0.0
    value: float = 0.0
    trend: float = 0.0
    rationale: str = ""
    state: ClipState = Field(default_factory=ClipState)
    post: ClipPost | None = None
    created_at: int = 0

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


class ProjectStatus(StrEnum):
    CREATED = "created"
    IMPORTING = "importing"
    TRANSCRIBING = "transcribing"
    ANALYZING = "analyzing"
    SCORING = "scoring"
    READY = "ready"
    RENDERING = "rendering"
    EXPORTED = "exported"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ProjectOptions(BaseModel):
    """The options form. Every field maps to a control in the UI inspector."""

    clip_count: int = Field(default=6, ge=1, le=40)
    min_duration_ms: int = Field(default=30_000, ge=5_000, le=600_000)
    max_duration_ms: int = Field(default=90_000, ge=10_000, le=900_000)
    ratio: str = "9:16"
    crop_mode: str = "fill"
    caption_template: str = "word-cut"
    captions: bool = True
    language: str = "en"
    translate_to: list[str] = Field(default_factory=list)
    safe_areas: list[str] = Field(default_factory=lambda: ["tiktok", "reels"])
    normalize_audio: bool = True
    target_lufs: float = -14.0
    # Only this part of a linked video is downloaded, as [start, end] ms.
    source_range: tuple[int, int] | None = None
    # Names and unusual words, so the captions spell them right.
    spell_words: str = Field(default="", max_length=300)
    scorer: Literal["auto", "heuristic", "model", "clipsai"] = "auto"
    genre: str = "auto"

    @model_validator(mode="after")
    def _span(self) -> "ProjectOptions":
        if self.max_duration_ms <= self.min_duration_ms:
            raise ValueError("max_duration_ms must exceed min_duration_ms")
        if self.ratio not in RATIOS:
            raise ValueError(f"unsupported ratio {self.ratio!r}")
        if self.source_range is not None and not 0 <= self.source_range[0] < self.source_range[1]:
            raise ValueError("the part of the video must end after it starts")
        return self


class Project(BaseModel):
    id: str = Field(default_factory=lambda: new_id("prj"))
    workspace_id: str
    source_id: str | None = None
    title: str = ""
    status: ProjectStatus = ProjectStatus.CREATED
    options: ProjectOptions = Field(default_factory=ProjectOptions)
    error_code: str | None = None
    error_message: str | None = None
    created_at: int = 0
    updated_at: int = 0


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Job(BaseModel):
    id: str = Field(default_factory=lambda: new_id("job"))
    workspace_id: str
    project_id: str | None = None
    kind: Literal["analyze", "render", "batch", "package", "publish", "auto_edit", "split", "faceless", "faceless_regen"] = "analyze"
    status: JobStatus = JobStatus.QUEUED
    stage: str = "queued"
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    message: str = ""
    attempts: int = 0
    error_code: str | None = None
    error_detail: str | None = None
    created_at: int = 0
    started_at: int | None = None
    finished_at: int | None = None
    parent_id: str | None = None


class Render(BaseModel):
    id: str = Field(default_factory=lambda: new_id("rnd"))
    clip_id: str
    plan_hash: str
    path: str
    bytes: int = 0
    engine: str = ENGINE_VERSION
    short_side: int = 1080
    language: str | None = None
    # How much of the file is the intro and the outro, so the clip can be found in it.
    intro_ms: int = 0
    outro_ms: int = 0
    created_at: int = 0


class FacelessVideo(BaseModel):
    """One generated faceless short: the spec the operator chose and the result."""

    id: str = Field(default_factory=lambda: new_id("fac"))
    workspace_id: str
    title: str = ""
    topic: str = ""
    status: str = "queued"
    spec: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    job_id: str | None = None
    video_path: str | None = None
    schedule_mode: str = "draft"
    schedule_at: int | None = None
    created_at: int = 0
    updated_at: int = 0


class BrandKit(BaseModel):
    id: str = Field(default_factory=lambda: new_id("bkt"))
    workspace_id: str
    version: int = 1
    name: str = "Default"
    logo_path: str | None = None
    logo_position: Literal["top-left", "top-right", "bottom-left", "bottom-right", "center"] = "top-right"
    logo_scale: float = 0.12
    primary: str = "#FFFFFF"
    accent: str = "#FFD400"
    background: str = "#000000"
    caption_font: str = "Inter"
    watermark_text: str | None = None
    extras: dict[str, Any] = Field(default_factory=dict)
    created_at: int = 0

    def version_tag(self) -> str:
        return short_hash({"id": self.id, "v": self.version}, length=12)
