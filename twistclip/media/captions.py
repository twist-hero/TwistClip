"""Caption build: word timings in, an ASS document out.

Three things the reference does not do that live here:

* **Safe areas.** A template declares where platform chrome sits; the style's
  bottom margin is derived from the destination, so captions never render under
  a Reels caption box or a TikTok action rail.
* **A real template registry**, so a new caption look is a dataclass, not a
  branch inside a 2,000-line flow module.
* **Deterministic output.** The same words and the same template produce the
  same bytes, which is what makes the render plan hashable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from twistclip.domain.models import CaptionCue, CaptionPlan, CaptionStyle, Word
from twistclip.media import branding

# Fraction of frame height occupied by bottom UI chrome, per destination.
SAFE_BOTTOM: dict[str, float] = {
    "tiktok": 0.20,
    "reels": 0.22,
    "shorts": 0.16,
    "linkedin": 0.03,
    "x": 0.04,
    "facebook": 0.12,
    "none": 0.04,
}

DEFAULT_FONT = "Inter"

_ASS_TIMES = re.compile(r"^(\d+):([0-5]\d):([0-5]\d)\.(\d{2})$")


def ass_time(ms: int) -> str:
    """Seconds with centisecond precision, which is all ASS carries."""
    ms = max(0, int(ms))
    total_s, remainder = divmod(ms, 1000)
    centis = remainder // 10
    h, rem = divmod(total_s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}.{centis:02d}"


def parse_ass_time(value: str) -> int:
    m = _ASS_TIMES.match(value)
    if not m:
        raise ValueError(f"bad ASS time {value!r}")
    h, mm, ss, cc = (int(g) for g in m.groups())
    return ((h * 3600 + mm * 60 + ss) * 1000) + cc * 10


STANDARD_HIGHLIGHT = "&H0000D7FF"  # what every clip starts with


def ass_color(value: str, alpha: int = 0x00) -> str:
    """Accept ``#RRGGBB`` or an already-formed ``&HAABBGGRR`` and emit ASS form."""
    v = (value or "").strip()
    if v.startswith("&H"):
        if not re.fullmatch(r"&H[0-9A-Fa-f]{1,8}", v):
            raise ValueError(f"cannot read colour {value!r}")
        return v.upper()
    if v.startswith("#"):
        v = v[1:]
    if len(v) not in (6, 8) or not re.fullmatch(r"[0-9A-Fa-f]+", v):
        raise ValueError(f"cannot read colour {value!r}")
    r, g, b = v[0:2], v[2:4], v[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def escape_ass_text(text: str) -> str:
    """Braces start an override block; line breaks would split the ASS row."""
    return (
        str(text)
        .replace("\r", " ")
        .replace("\\", "\\\\")
        .replace("{", "(")
        .replace("}", ")")
    )


@dataclass(frozen=True, slots=True)
class Template:
    """One caption look. Everything about it is data."""

    name: str
    max_words: int
    max_chars: int
    max_lines: int
    size_frac: float
    uppercase: bool
    bold: bool = True
    italic: bool = False
    outline_w: float = 2.5
    shadow: float = 0.0
    border_style: int = 1
    alignment: int = 2
    karaoke: bool = False
    emphasise: str = "last"  # none | first | last | longest
    back_alpha: int = 0x80
    primary: str = "#FFFFFF"
    highlight: str = "#FFD400"
    font: str | None = None
    gap_break_ms: int = 700
    min_cue_ms: int = 380
    max_cue_ms: int = 4200


TEMPLATES: dict[str, Template] = {
    "word-cut": Template(
        name="word-cut",
        max_words=3,
        max_chars=16,
        max_lines=1,
        size_frac=0.058,
        uppercase=True,
        outline_w=3.0,
        emphasise="last",
        max_cue_ms=2600,
    ),
    "karaoke": Template(
        name="karaoke",
        max_words=7,
        max_chars=30,
        max_lines=2,
        size_frac=0.046,
        uppercase=False,
        outline_w=2.0,
        karaoke=True,
        emphasise="none",
        max_cue_ms=5200,
    ),
    "marker": Template(
        name="marker",
        max_words=6,
        max_chars=34,
        max_lines=2,
        size_frac=0.044,
        uppercase=False,
        outline_w=2.0,
        emphasise="longest",
        max_cue_ms=4800,
    ),
    "boxed": Template(
        name="boxed",
        max_words=5,
        max_chars=26,
        max_lines=2,
        size_frac=0.042,
        uppercase=True,
        border_style=3,
        outline_w=0.0,
        back_alpha=0x38,
        emphasise="none",
        max_cue_ms=4200,
    ),
    "simple": Template(
        name="simple",
        max_words=9,
        max_chars=40,
        max_lines=2,
        size_frac=0.036,
        uppercase=False,
        bold=False,
        outline_w=1.4,
        emphasise="none",
        max_cue_ms=6000,
    ),
    "bold": Template(
        name="bold",
        max_words=4,
        max_chars=20,
        max_lines=1,
        size_frac=0.064,
        uppercase=True,
        outline_w=4.0,
        shadow=1.5,
        emphasise="first",
        max_cue_ms=3000,
    ),
    "podcast": Template(
        name="podcast",
        max_words=8,
        max_chars=40,
        max_lines=2,
        size_frac=0.04,
        uppercase=False,
        bold=False,
        outline_w=1.6,
        shadow=1.0,
        emphasise="none",
        max_cue_ms=6000,
    ),
    "impact": Template(
        name="impact",
        max_words=2,
        max_chars=14,
        max_lines=1,
        size_frac=0.072,
        uppercase=True,
        outline_w=4.5,
        shadow=2.0,
        emphasise="first",
        max_cue_ms=2000,
    ),
    "neon": Template(
        name="neon",
        max_words=3,
        max_chars=16,
        max_lines=1,
        size_frac=0.06,
        uppercase=True,
        outline_w=3.5,
        shadow=2.5,
        primary="#00FFCC",
        highlight="#FF00FF",
        emphasise="last",
        max_cue_ms=2400,
    ),
    "minimal": Template(
        name="minimal",
        max_words=6,
        max_chars=36,
        max_lines=2,
        size_frac=0.038,
        uppercase=False,
        bold=False,
        outline_w=1.0,
        shadow=0.0,
        emphasise="none",
        max_cue_ms=6000,
    ),
    "lime-pop": Template(
        name="lime-pop",
        max_words=3,
        max_chars=18,
        max_lines=1,
        size_frac=0.062,
        uppercase=True,
        bold=True,
        outline_w=3.8,
        shadow=1.6,
        primary="#FFFFFF",
        highlight="#B6FF3B",
        emphasise="last",
        max_cue_ms=2400,
    ),
    "punch": Template(
        name="punch",
        max_words=2,
        max_chars=14,
        max_lines=1,
        size_frac=0.076,
        uppercase=True,
        bold=True,
        outline_w=4.6,
        shadow=2.4,
        primary="#FFE45C",
        highlight="#FF3B30",
        emphasise="last",
        max_cue_ms=2000,
    ),
}

# Names the reference uses, so a migrated configuration lands somewhere sensible.
TEMPLATE_ALIASES: dict[str, str] = {
    "word-cut2": "word-cut",
    "neg": "marker",
    "negative keywords": "marker",
    "hand": "simple",
    "handwritten": "simple",
    "minimal": "simple",
    "clean": "simple",
    "mozi": "bold",
    "subtitle": "podcast",
    "subtitles": "podcast",
    "huge": "impact",
    "glow": "neon",
    "clean": "minimal",
    "uppercase": "word-cut",
    "classic": "word-cut",
    "editorial": "marker",
    "statement": "bold",
    "lime": "lime-pop",
    "limepop": "lime-pop",
    "punchy": "punch",
}


def resolve_template(name: str | None) -> Template:
    key = (name or "word-cut").strip().lower()
    key = TEMPLATE_ALIASES.get(key, key)
    return TEMPLATES.get(key, TEMPLATES["word-cut"])


def _safe_margin_v(play_h: int, safe_areas: Sequence[str], offset_y: float) -> int:
    frac = max([SAFE_BOTTOM.get(a, SAFE_BOTTOM["none"]) for a in safe_areas] or [SAFE_BOTTOM["none"]])
    return int(round(play_h * (frac + 0.03) + play_h * offset_y))


CAPTION_WIDTH_FRACTION = 0.92

_UPPER_EM = {
    "A": 0.72,
    "B": 0.70,
    "C": 0.72,
    "D": 0.72,
    "E": 0.68,
    "F": 0.62,
    "G": 0.78,
    "H": 0.72,
    "I": 0.32,
    "J": 0.56,
    "K": 0.72,
    "L": 0.62,
    "M": 0.92,
    "N": 0.72,
    "O": 0.78,
    "P": 0.68,
    "Q": 0.78,
    "R": 0.72,
    "S": 0.67,
    "T": 0.63,
    "U": 0.72,
    "V": 0.67,
    "W": 0.96,
    "X": 0.67,
    "Y": 0.67,
    "Z": 0.62,
}


def _glyph_em(ch: str) -> float:
    if ch == " " or ch in ".,:;'!|`":
        return 0.32
    if ch in "-()[]{}/\\\"_~<>=" :
        return 0.42
    if ch.isdigit():
        return 0.64
    if "A" <= ch <= "Z":
        return _UPPER_EM.get(ch, 0.72)
    if "a" <= ch <= "z":
        if ch in "mw":
            return 0.90
        if ch in "iljtfr":
            return 0.34
        return round(_UPPER_EM.get(ch.upper(), 0.72) * 0.78, 3)
    if ord(ch) > 0x2E7F:
        return 1.0
    return 0.62


def estimate_text_width(text: str, size: float, *, bold: bool = False) -> float:
    """Conservative rendered width of ``text`` in pixels for caption fonts.

    libass wraps at glyph advances, not character counts, so one-line
    templates need a pixel budget based on font size, casing and weight.
    """
    total = sum(_glyph_em(ch) for ch in str(text))
    return total * max(0.0, float(size)) * (1.04 if bold else 1.0)


def _caption_max_width(play_w: int) -> float:
    return max(1.0, float(play_w) * CAPTION_WIDTH_FRACTION)


def _wrap_indices(
    tokens: Sequence[str],
    *,
    max_width: float,
    size: float,
    bold: bool,
) -> list[list[int]]:
    """Greedy word wrap by estimated pixel width; returns index groups per line."""
    lines: list[list[int]] = []
    current: list[int] = []
    space_w = estimate_text_width(" ", size, bold=bold)
    current_w = 0.0
    for idx, token in enumerate(tokens):
        token_w = estimate_text_width(token, size, bold=bold)
        proposed = token_w if not current else current_w + space_w + token_w
        if current and proposed > max_width:
            lines.append(current)
            current = [idx]
            current_w = token_w
        else:
            current.append(idx)
            current_w = proposed
    if current:
        lines.append(current)
    return lines


def _wrap(
    words: list[str],
    max_chars: int,
    max_lines: int,
    *,
    max_width: float | None = None,
    size: float = 64.0,
    bold: bool = False,
) -> list[str]:
    """Greedy wrap that respects the line budget and drops overflow."""
    if max_width is not None:
        line_idx = _wrap_indices(words, max_width=max_width, size=size, bold=bold)
        lines = [" ".join(words[i] for i in line) for line in line_idx]
        return lines[:max_lines]
    lines: list[str] = []
    current = ""
    for w in words:
        candidate = f"{current} {w}".strip()
        if len(candidate) <= max_chars or not current:
            current = candidate
        else:
            lines.append(current)
            current = w
            if len(lines) >= max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    return lines


def wrap_text(text: str, *, size: float, play_w: int) -> list[str]:
    """Break one line of free text so it stays inside the frame."""
    tokens = text.split()
    lines = _wrap_indices(tokens, max_width=_caption_max_width(play_w), size=size, bold=True)
    return [" ".join(tokens[i] for i in line) for line in lines] or [text]


def group_words(
    words: Sequence[Word],
    tpl: Template,
    *,
    play_w: int = 1080,
    play_h: int = 1920,
    size: int | None = None,
    uppercase: bool | None = None,
) -> list[list[Word]]:
    """Cluster words into cues. Gap and budget driven, never sentence driven.

    Sentence-based grouping is what makes burned captions lag behind fast speech
    on a cut timeline; a duration budget per cue keeps each line on screen for
    roughly as long as it takes to read. The width budget uses rendered pixel
    estimates so libass never has to auto-wrap a one-line template.
    """
    eff_size = size if size is not None else max(16, int(round(play_h * tpl.size_frac)))
    max_width = _caption_max_width(play_w)
    use_upper = tpl.uppercase if uppercase is None else uppercase

    def surface(word: Word) -> str:
        return word.text.upper() if use_upper else word.text

    def fits(cue: Sequence[Word]) -> bool:
        if len(cue) > tpl.max_words:
            return False
        chars = sum(len(x.text) + 1 for x in cue) - 1
        if chars > tpl.max_chars * tpl.max_lines:
            return False
        lines = _wrap_indices(
            [surface(x) for x in cue],
            max_width=max_width,
            size=eff_size,
            bold=tpl.bold,
        )
        return len(lines) <= tpl.max_lines

    cues: list[list[Word]] = []
    current: list[Word] = []

    for w in words:
        if current:
            gap = w.start_ms - current[-1].end_ms
            span = w.end_ms - current[0].start_ms
            over = (
                span > tpl.max_cue_ms
                or gap > tpl.gap_break_ms
                or not fits([*current, w])
            )
            if over:
                cues.append(current)
                current = [w]
                continue
        current.append(w)

    if current:
        cues.append(current)

    # A cue shorter than the read threshold merges into its neighbour.
    merged: list[list[Word]] = []
    for cue in cues:
        if merged and (cue[-1].end_ms - cue[0].start_ms) < tpl.min_cue_ms:
            merged[-1].extend(cue)
        else:
            merged.append(list(cue))
    return merged


def _emphasise_index(cue: Sequence[Word], mode: str) -> int | None:
    if mode == "none" or not cue:
        return None
    if mode == "first":
        return 0
    if mode == "last":
        return len(cue) - 1
    if mode == "longest":
        return max(range(len(cue)), key=lambda i: len(cue[i].text))
    return None


def _normalise_keyword(text: str) -> str:
    """Case- and punctuation-insensitive token used for keyword matching."""
    return re.sub(r"[^\w']+", "", str(text).casefold()).strip("'")


def keyword_set(keywords: Iterable[str] | None) -> frozenset[str]:
    """Flatten a user keyword list into matchable tokens."""
    out: set[str] = set()
    for phrase in keywords or ():
        for token in str(phrase).split():
            norm = _normalise_keyword(token)
            if norm:
                out.add(norm)
    return frozenset(out)


def _cue_coloured_indices(
    cue: Sequence[Word],
    tpl: Template,
    keywords: frozenset[str],
) -> set[int]:
    if keywords:
        return {i for i, w in enumerate(cue) if _normalise_keyword(w.text) in keywords}
    idx = _emphasise_index(cue, tpl.emphasise)
    return {idx} if idx is not None else set()


def _styled_cue_tokens(
    cue: Sequence[Word],
    tpl: Template,
    *,
    primary: str,
    highlight: str,
    uppercase: bool,
    keywords: frozenset[str],
) -> list[str]:
    coloured_idx = _cue_coloured_indices(cue, tpl, keywords)
    tokens: list[str] = []
    for i, w in enumerate(cue):
        text = escape_ass_text(w.text)
        if uppercase:
            text = text.upper()
        if i in coloured_idx:
            tokens.append(f"{{\\1c{highlight}}}{text}{{\\1c{primary}}}")
        else:
            tokens.append(text)
    return tokens


def _cue_text(
    cue: Sequence[Word],
    tpl: Template,
    *,
    primary: str,
    highlight: str,
    uppercase: bool,
    keywords: frozenset[str] = frozenset(),
) -> str:
    if tpl.karaoke and any(w.duration_ms > 0 for w in cue):
        coloured_idx = _cue_coloured_indices(cue, tpl, keywords)
        parts: list[str] = []
        for i, w in enumerate(cue):
            cs = max(3, int(round(w.duration_ms / 10)))
            text = escape_ass_text(w.text)
            if uppercase:
                text = text.upper()
            if i in coloured_idx:
                parts.append(f"{{\\kf{cs}}}{{\\1c{highlight}}}{text}{{\\1c{primary}}}")
            else:
                parts.append(f"{{\\kf{cs}}}{text}")
        return " ".join(parts)

    return " ".join(
        _styled_cue_tokens(
            cue,
            tpl,
            primary=primary,
            highlight=highlight,
            uppercase=uppercase,
            keywords=keywords,
        )
    )


def format_cue_text(
    text: str,
    *,
    template: str = "word-cut",
    uppercase: bool | None = None,
    highlight: str | None = None,
    keywords: Iterable[str] | None = None,
    brand: Any = None,
) -> str:
    """Style hand-edited plain cue text for ASS.

    Edited cues are stored as plain words, never raw override blocks. This
    escapes them and applies the template's casing, emphasis and keyword
    highlight so an edited line looks like the rest of the clip and cannot
    inject ASS rows or override tags.
    """
    tpl = resolve_template(template)
    use_upper = tpl.uppercase if uppercase is None else uppercase
    own_primary, own_accent = brand_colours(brand)
    primary_ass = ass_color(own_primary or tpl.primary)
    try:
        highlight_ass = ass_color(_highlight(highlight, own_accent) or tpl.highlight)
    except ValueError:
        highlight_ass = ass_color(tpl.highlight)
    # Backslashes, braces and newlines are ordinary text in an edit box and
    # must not survive as ASS control syntax (escape_ass_text neutralises the
    # braces; whitespace collapse keeps the cue on one event row).
    cleaned = re.sub(r"\s+", " ", str(text or "").replace("\\", " ")).strip()
    words = [Word(text=token, start_ms=0, end_ms=0) for token in cleaned.split(" ") if token]
    if not words:
        return ""
    return _cue_text(
        words,
        tpl,
        primary=primary_ass,
        highlight=highlight_ass,
        uppercase=use_upper,
        keywords=keyword_set(keywords),
    )


def brand_colours(brand: Any) -> tuple[str | None, str | None]:
    """The caption and highlight colours the person chose, or None for the template's own.

    A kit starts out white and yellow. Those two mean "not chosen", so a template
    such as Neon keeps its colours until the person picks others.
    """
    out: list[str | None] = []
    for name, standard in (("primary", "#FFFFFF"), ("accent", "#FFD400")):
        value = str(getattr(brand, name, None) or "").strip()
        chosen = re.fullmatch(r"#[0-9A-Fa-f]{6}", value) and value.upper() != standard
        out.append(value.upper() if chosen else None)
    return out[0], out[1]


def _highlight(clip: str | None, accent: str | None) -> str | None:
    """A colour picked for one clip wins over the brand; the standard yellow is not a pick."""
    return accent if accent and (clip or STANDARD_HIGHLIGHT).upper() == STANDARD_HIGHLIGHT else clip


def build_caption_plan(
    words: Iterable[Word],
    *,
    template: str = "word-cut",
    play_w: int,
    play_h: int,
    safe_areas: Sequence[str] = (),
    offset_y: float = 0.0,
    uppercase: bool | None = None,
    font: str | None = None,
    highlight: str | None = None,
    relative_start_ms: int = 0,
    relative_end_ms: int | None = None,
    watermark_text: str | None = None,
    watermark_span_ms: int | None = None,
    brand: Any = None,
    extras: dict[str, Any] | None = None,
    brand_extras: dict[str, Any] | None = None,
    watermark_opacity: float | None = None,
    wm_opacity: float | None = None,
    watermark_position: str | None = None,
    wm_position: str | None = None,
    caption_size: float | None = None,
    caption_size_mul: float | None = None,
    cap_size: float | None = None,
    caption_outline: float | None = None,
    cap_outline: float | None = None,
    caption_shadow: float | None = None,
    cap_shadow: float | None = None,
    caption_box: float | None = None,
    cap_box: float | None = None,
    caption_align: str | None = None,
    cap_align: str | None = None,
    social_handle: str | None = None,
    handle: str | None = None,
    cta: str | None = None,
    headline: str | None = None,
    headline_position: str | None = None,
    headline_size: float | None = None,
    keywords: Iterable[str] | None = None,
    **_kwargs: Any,
) -> CaptionPlan:
    """Compile words into a caption plan whose times start at the clip's zero."""
    tpl = resolve_template(template)
    kw = keyword_set(keywords)
    # Merge brand/extras overrides so a BrandKit drives styling.
    merged_extras: dict[str, Any] = {}
    if isinstance(brand, dict):
        merged_extras.update(brand.get("extras") or {} if isinstance(brand.get("extras"), dict) else brand)
    elif brand is not None:
        merged_extras.update(getattr(brand, "extras", {}) or {})
    if isinstance(extras, dict):
        merged_extras.update(extras)
    if isinstance(brand_extras, dict):
        merged_extras.update(brand_extras)
    # Individual overrides win over merged extras.
    def _pick(*vals, key=None):
        for v in vals:
            if v is not None:
                return v
        if key is not None:
            return merged_extras.get(key)
        return None

    _wm_opacity = _pick(watermark_opacity, wm_opacity, key="wm_opacity")
    if _wm_opacity is None:
        _wm_opacity = 0.35
    _wm_position = _pick(watermark_position, wm_position, key="wm_position")
    _cap_size = _pick(caption_size, caption_size_mul, cap_size, key="cap_size")
    _cap_outline = _pick(caption_outline, cap_outline, key="cap_outline")
    _cap_shadow = _pick(caption_shadow, cap_shadow, key="cap_shadow")
    _cap_box = _pick(caption_box, cap_box, key="cap_box")
    _cap_align = _pick(caption_align, cap_align, key="cap_align")
    _handle = _pick(social_handle, handle, key="handle")
    if _handle is None:
        _handle = merged_extras.get("social_handle")
    _cta = _pick(cta, key="cta")
    if _cta is None:
        _cta = merged_extras.get("cta")
    # Also allow handle/cta from brand extras keys used by the UI.
    if _handle is None:
        _handle = merged_extras.get("handle")
    if _cta is None:
        _cta = merged_extras.get("cta")

    use_upper = tpl.uppercase if uppercase is None else uppercase
    own_primary, own_accent = brand_colours(brand)
    primary_hex = own_primary or tpl.primary
    highlight_hex = _highlight(highlight, own_accent) or tpl.highlight
    primary_ass = ass_color(primary_hex)
    try:
        highlight_ass = ass_color(highlight_hex)
    except ValueError:
        highlight_ass = ass_color(tpl.highlight)
    margin_v = _safe_margin_v(play_h, safe_areas, offset_y)
    size = max(16, int(round(play_h * tpl.size_frac)))
    if _cap_size is not None:
        try:
            size = max(16, int(round(size * float(_cap_size))))
        except (TypeError, ValueError):
            pass
    outline_w = tpl.outline_w if _cap_outline is None else float(_cap_outline)
    shadow = tpl.shadow if _cap_shadow is None else float(_cap_shadow)
    alignment = tpl.alignment
    if _cap_align in ("bottom", "center", "top"):
        alignment = {"bottom": 2, "center": 5, "top": 8}.get(_cap_align, alignment)
    back_alpha = tpl.back_alpha
    border_style = tpl.border_style
    if _cap_box is not None:
        try:
            box = float(_cap_box)
        except (TypeError, ValueError):
            box = 0.0
        if box > 0:
            border_style = 3
            back_alpha = max(0, min(255, int(round((1.0 - box) * 255))))
        elif border_style != 3:
            back_alpha = 0
    box_ass = ass_color("#000000")
    if border_style == 3:
        # libass fills the box with the outline colour and grows it by the
        # outline width, so a width of 0 would draw no box at all.
        box_ass = ass_color("#000000", alpha=back_alpha)
        outline_w = max(outline_w, size * 0.14)
        shadow = 0.0

    base_style = CaptionStyle(
        font=font or tpl.font or DEFAULT_FONT,
        size=size,
        primary=primary_ass,
        secondary=highlight_ass,
        outline=box_ass,
        back=ass_color("#000000", alpha=back_alpha),
        bold=-1 if tpl.bold else 0,
        italic=-1 if tpl.italic else 0,
        border_style=border_style,
        outline_w=outline_w,
        shadow=shadow,
        alignment=alignment,
        margin_v=margin_v,
    )
    styles: dict[str, CaptionStyle] = {"base": base_style}

    if watermark_text or _handle or _cta:
        try:
            wm_opacity_val = float(_wm_opacity)
        except (TypeError, ValueError):
            wm_opacity_val = 0.35
        wm_opacity_val = max(0.0, min(1.0, wm_opacity_val))
        wm_alignment = 3
        if isinstance(_wm_position, str):
            wm_alignment = {
                "bottom-right": 3,
                "bottom-left": 1,
                "top-right": 9,
                "top-left": 7,
                "center": 5,
                "bottom": 2,
                "top": 8,
                "bottom-center": 2,
                "top-center": 8,
            }.get(_wm_position, wm_alignment)
        wm_margin_v = int(round(play_h * 0.04))
        if (
            wm_alignment != 5
            and branding.stamped_logo(brand)
            and branding.corner(_wm_position) == branding.stamped_logo_position(brand)
        ):
            # The logo is in the same corner: stack the text clear of it.
            wm_margin_v += int(round(play_w * branding.stamped_logo_scale(brand) + play_h * 0.05))
        tag_style = CaptionStyle(
            font=font or DEFAULT_FONT,
            size=max(16, int(round(play_h * 0.032))),
            primary=ass_color("#FFFFFF", alpha=int(round((1.0 - wm_opacity_val) * 255))),
            outline=ass_color("#000000", alpha=0x90),
            bold=-1,
            outline_w=1.6,
            shadow=1.5,
            alignment=wm_alignment,
            margin_l=int(round(play_w * 0.04)),
            margin_r=int(round(play_w * 0.04)),
            margin_v=wm_margin_v,
        )
        if _handle or _cta:
            styles["tag"] = tag_style
        if watermark_text:
            wm_px = tag_style.size * branding.wm_size(merged_extras)
            # A long name at a large size shrinks to stay on one line in the frame.
            width = estimate_text_width(watermark_text, wm_px, bold=True)
            if width > play_w * 0.9:
                wm_px *= play_w * 0.9 / width
            styles["wm"] = tag_style.model_copy(update={"size": max(10, int(round(wm_px)))})

    shift = relative_start_ms
    limit = relative_end_ms if relative_end_ms is not None else None

    ordered = sorted(words, key=lambda w: w.start_ms)
    if limit is not None:
        ordered = [w for w in ordered if w.start_ms < limit and w.end_ms > shift]
    else:
        ordered = [w for w in ordered if w.end_ms > shift]

    cues: list[CaptionCue] = []
    caption_max_width = _caption_max_width(play_w)
    for group in group_words(
        ordered,
        tpl,
        play_w=play_w,
        play_h=play_h,
        size=size,
        uppercase=use_upper,
    ):
        if not group:
            continue
        start = max(0, group[0].start_ms - shift)
        end = max(start + 120, group[-1].end_ms - shift)
        if limit is not None:
            end = min(end, max(start + 120, limit - shift))
        text = _cue_text(
            group,
            tpl,
            primary=primary_ass,
            highlight=highlight_ass,
            uppercase=use_upper,
            keywords=kw,
        )
        if not tpl.karaoke:
            plain = [w.text.upper() if use_upper else w.text for w in group]
            line_idx = _wrap_indices(
                plain,
                max_width=caption_max_width,
                size=size,
                bold=tpl.bold,
            )
            if len(line_idx) > 1:
                styled = _styled_cue_tokens(
                    group,
                    tpl,
                    primary=primary_ass,
                    highlight=highlight_ass,
                    uppercase=use_upper,
                    keywords=kw,
                )
                text = "\\N".join(
                    " ".join(styled[i] for i in indices) for indices in line_idx
                )
        cues.append(CaptionCue(start_ms=start, end_ms=end, text=text, style="base"))

    if watermark_text:
        span = watermark_span_ms or (max((c.end_ms for c in cues), default=0) or 1000)
        cues.append(
            CaptionCue(start_ms=0, end_ms=max(1000, span), text=escape_ass_text(watermark_text), style="wm")
        )

    # Social handle and CTA as persistent brand cues.
    span = watermark_span_ms or (max((c.end_ms for c in cues), default=0) or 1000)
    span = max(1000, span)
    if _handle:
        cues.append(CaptionCue(start_ms=0, end_ms=span, text=escape_ass_text(str(_handle)), style="tag"))
    if _cta:
        cues.append(CaptionCue(start_ms=0, end_ms=span, text=escape_ass_text(str(_cta)), style="tag"))

    # The headline is a separate, larger line that stays for the whole clip.
    headline_text = (headline or "").strip()
    if headline_text:
        pos = headline_position if headline_position in ("top", "center", "bottom") else "top"
        try:
            hsize = float(headline_size or 1.0)
        except (TypeError, ValueError):
            hsize = 1.0
        hsize = max(0.6, min(1.6, hsize))
        styles["headline"] = CaptionStyle(
            font=font or tpl.font or DEFAULT_FONT,
            size=max(20, int(round(play_h * 0.058 * hsize))),
            primary=ass_color("#FFFFFF"),
            outline=ass_color("#000000"),
            bold=-1,
            border_style=1,
            outline_w=3.0,
            shadow=2.0,
            alignment={"top": 8, "center": 5, "bottom": 2}[pos],
            margin_v={"top": int(round(play_h * 0.07)), "center": 0, "bottom": int(round(play_h * 0.22))}[pos],
        )
        cues.append(
            CaptionCue(start_ms=0, end_ms=span, text=escape_ass_text(headline_text), style="headline")
        )

    return CaptionPlan(
        engine="ass",
        template=tpl.name,
        play_w=play_w,
        play_h=play_h,
        styles=styles,
        cues=cues,
    )


STYLE_FORMAT = (
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
    "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
    "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
)
EVENT_FORMAT = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


def _style_line(name: str, s: CaptionStyle) -> str:
    # A font name is a comma-separated field inside the ASS style row. Strip
    # separators and line breaks so user input cannot add fields or rows.
    font = re.sub(r"[,\r\n{}]", " ", str(s.font or "")).strip()[:80] or DEFAULT_FONT
    return (
        f"Style: {name},{font},{s.size},{s.primary},{s.secondary},{s.outline},{s.back},"
        f"{s.bold},{s.italic},0,0,100,100,0,0,{s.border_style},{s.outline_w:g},{s.shadow:g},"
        f"{s.alignment},{s.margin_l},{s.margin_r},{s.margin_v},1"
    )


def build_ass(plan: CaptionPlan) -> str:
    """Serialise a caption plan to an ASS v4+ document."""
    lines: list[str] = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {plan.play_w}",
        f"PlayResY: {plan.play_h}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: None",
        "",
        "[V4+ Styles]",
        STYLE_FORMAT,
    ]
    for name, style in plan.styles.items():
        lines.append(_style_line(name, style))
    lines += ["", "[Events]", EVENT_FORMAT]

    for cue in sorted(plan.cues, key=lambda c: (c.start_ms, c.style)):
        text = cue.text.replace("\n", "\\N")
        lines.append(
            f"Dialogue: 0,{ass_time(cue.start_ms)},{ass_time(cue.end_ms)},{cue.style},,0,0,0,,{text}"
        )
    lines.append("")
    return "\n".join(lines)


def plain_text(plan: CaptionPlan) -> str:
    """Cue text without ASS override blocks — used for previews and tests."""
    out: list[str] = []
    for cue in plan.cues:
        text = re.sub(r"\{[^}]*\}", "", cue.text).replace("\\N", " / ")
        out.append(text.strip())
    return "\n".join(out)


def _stamp(ms: int, separator: str) -> str:
    total = max(0, int(ms))
    hours, rem = divmod(total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{millis:03d}"


def _cue_line(cue: CaptionCue) -> str:
    """One cue's plain text on one line: SRT and VTT have no styling payload."""
    text = re.sub(r"\{[^}]*\}", "", cue.text).replace("\\N", " ")
    return re.sub(r"\s+", " ", text).strip()


def cue_line(cue: CaptionCue) -> str:
    """Public alias: the API reuses this so a sidecar and a burn-in agree."""
    return _cue_line(cue)


def _spoken(plan: CaptionPlan) -> list[CaptionCue]:
    """Text layers are part of the picture, so subtitle files leave them out."""
    return [cue for cue in plan.cues if cue.style not in {"text", "textbox"}]


def to_srt(plan: CaptionPlan) -> str:
    """SubRip for this clip, with cue times relative to the clip's first frame."""
    blocks: list[str] = []
    for index, cue in enumerate(_spoken(plan), start=1):
        blocks.append(
            f"{index}\n"
            f"{_stamp(cue.start_ms, ',')} --> {_stamp(cue.end_ms, ',')}\n"
            f"{_cue_line(cue)}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def to_vtt(plan: CaptionPlan) -> str:
    """WebVTT for this clip. Same timings as the SRT, dot separator."""
    blocks: list[str] = ["WEBVTT"]
    for cue in _spoken(plan):
        blocks.append(
            f"{_stamp(cue.start_ms, '.')} --> {_stamp(cue.end_ms, '.')}\n{_cue_line(cue)}"
        )
    return "\n\n".join(blocks) + "\n"
