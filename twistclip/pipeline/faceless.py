"""Faceless videos: a guided short-form video generator.

The operator answers seven questions (topic, voice & language, soundtrack,
visual look, caption style, extras, name & schedule). This module turns those
choices into a real MP4: a script, one generated image per scene, a voiceover
clip per scene, a synthesized soundtrack bed, styled burned-in captions and
the selected motion / glitch extras.

Everything runs locally through ffmpeg after the optional Pollinations calls
(text script, images, speech). When Pollinations text or speech is unavailable
the script falls back to a deterministic template and the voice falls back to
Windows speech, so a missing secondary capability degrades instead of failing
the whole video.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from twistclip import settings
from twistclip.domain.errors import MediaError, NotFound, ValidationError
from twistclip.domain.models import FacelessVideo, Word
from twistclip.media import captions as cap
from twistclip.media import branding, comic, ffmpeg, mac_voice, probe
from twistclip.store import db, repo

log = logging.getLogger("twistclip")

# --------------------------------------------------------------------------- #
# Catalog (the seven questions)
# --------------------------------------------------------------------------- #

VOICES: list[dict[str, Any]] = [
    {"id": "nova", "label": "Nova", "desc": "Warm, upbeat and easy to follow"},
    {"id": "alloy", "label": "Alloy", "desc": "Balanced, clear and neutral"},
    {"id": "echo", "label": "Echo", "desc": "Calm, steady male narrator"},
    {"id": "onyx", "label": "Onyx", "desc": "Deep, cinematic and authoritative"},
    {"id": "fable", "label": "Fable", "desc": "Expressive storyteller"},
    {"id": "shimmer", "label": "Shimmer", "desc": "Bright, crisp and energetic"},
]

LANGUAGES: list[dict[str, Any]] = [
    {"id": "en", "label": "English"},
    {"id": "es", "label": "Spanish"},
    {"id": "fr", "label": "French"},
    {"id": "de", "label": "German"},
    {"id": "pt", "label": "Portuguese"},
    {"id": "it", "label": "Italian"},
    {"id": "id", "label": "Indonesian"},
    {"id": "hi", "label": "Hindi"},
    {"id": "ja", "label": "Japanese"},
    {"id": "ko", "label": "Korean"},
    {"id": "zh", "label": "Chinese"},
    {"id": "ar", "label": "Arabic"},
]

SOUNDTRACKS: list[dict[str, Any]] = [
    {"id": "none", "label": "No music", "desc": "Voiceover only"},
    {"id": "oppenheimer", "label": "Oppenheimer", "desc": "Storytelling · tense ticking pulse and rising strings"},
    {"id": "broken-heart", "label": "Good Man with a Broken Heart", "desc": "Storytelling · slow sad piano and soft pad"},
    {"id": "runaway", "label": "Kanye West - Runaway", "desc": "Storytelling · warm piano arpeggio and pad"},
    {"id": "new-home", "label": "New Home", "desc": "Emotion · gentle piano and warm air"},
    {"id": "karen-3", "label": "Karen 3", "desc": "Emotion · dreamy floating pad and chimes"},
    {"id": "strawberry-guy", "label": "Strawberry Guy", "desc": "Emotion · hazy lo-fi plucks and soft beat"},
    {"id": "steve-lacy", "label": "Steve Lacy", "desc": "Education · groovy bass and offbeat chords"},
    {"id": "thank-u", "label": "The Creator - Thank U", "desc": "Education · bouncy bright plucks and beat"},
    {"id": "money-so-big", "label": "Money So Big", "desc": "Education · heavy 808 bass and fast hats"},
    {"id": "timeless-instrumental", "label": "Timeless Instrumental", "desc": "Day in a life · bright flowing arpeggio and pad"},
    {"id": "paper-planes", "label": "M.I.A - Paper Planes", "desc": "Day in a life · rhythmic percussive riff and claps"},
    {"id": "rule-the-world", "label": "Everybody Wants to Rule the World", "desc": "Day in a life · 80s synth arpeggio and beat"},
]

# Old soundtrack ids map to the closest new track so saved projects still render.
LEGACY_SOUNDTRACKS: dict[str, str] = {
    "cinematic": "oppenheimer",
    "suspense": "karen-3",
    "upbeat": "thank-u",
    "lofi": "strawberry-guy",
    "ambient": "timeless-instrumental",
}

# A user-uploaded music file. Files are stored in <data_dir>/music by the API.
CUSTOM_SOUNDTRACK_ID = "custom"
CUSTOM_MUSIC_EXTS: tuple[str, ...] = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
CUSTOM_MUSIC_RE = re.compile(r"^[0-9a-f]{32}\.(?:mp3|wav|m4a|aac|ogg|flac)$", re.IGNORECASE)

VISUAL_LOOKS: list[dict[str, Any]] = [
    {
        "id": "comic-stickman",
        "label": "Comic stickman",
        "desc": "The same stickman acts out every scene, in comic panels",
        "tint": "#FFD43B",
        # TwistClip draws and moves the stickman (media/comic.py). The model only paints the place.
        "comic": "hero",
        "prompt": (
            "bold black ink outlines, flat bright cel colours, halftone dots, deep spot blacks, detailed foreground and far distance, "
            "dramatic light, open flat ground across the lower middle, printed 1980s comic book background art"
        ),
    },
    {
        "id": "creepy-comic",
        "label": "Creepy comic",
        "desc": "Ink shadows, flickering light, panels that slide in",
        "tint": "#7C3AED",
        "comic": "creepy",
        "prompt": (
            "horror comic book panel inked by hand, heavy black shadows, scratchy cross hatching, sickly green and deep violet with one blood red accent, "
            "old yellowed paper grain, fog, strong contrast, low tilted camera, figures only from behind or as dark silhouettes"
        ),
    },
    {
        "id": "lego",
        "label": "LEGO",
        "desc": "Glossy toy minifigures and brick dioramas",
        "tint": "#FF5C5C",
        "prompt": "toy LEGO minifigure style, plastic bricks, glossy studs, bright primary colors, detailed brick diorama, faceless minifigure, no visible face",
    },
    {
        "id": "modern-cartoon",
        "label": "Modern cartoon",
        "desc": "Clean vector shapes, vibrant colours",
        "tint": "#3BC9FF",
        "prompt": "modern flat cartoon illustration, clean vector shapes, vibrant colors, bold shapes, expressive composition, faceless character, no visible face",
    },
    {
        "id": "anime",
        "label": "Anime",
        "desc": "Cel shading, dramatic lighting, detailed scenery",
        "tint": "#FF8FD8",
        "prompt": "anime illustration style, cel shading, dramatic lighting, detailed background, dynamic composition, faceless character, no visible face",
    },
    {
        "id": "clay-3d",
        "label": "Clay 3D",
        "desc": "Soft stylized 3D render with clay textures",
        "tint": "#7CF2B0",
        "prompt": "stylized 3D clay render, soft studio lighting, tactile clay material, cinematic depth of field, faceless character, no visible face",
    },
    {
        "id": "pixel-art",
        "label": "Pixel art",
        "desc": "Retro 16-bit game aesthetic",
        "tint": "#F97316",
        "prompt": "retro pixel art scene, 16-bit game aesthetic, crisp pixels, vivid palette, faceless character, no visible face",
    },
    {
        "id": "cinematic",
        "label": "Cinematic realistic",
        "desc": "Photoreal film frame with moody lighting",
        "tint": "#94A3B8",
        "prompt": "cinematic photorealistic scene, film grain, moody dramatic lighting, shallow depth of field, person seen from behind or silhouette, faceless, no visible face",
    },
]

NO_CAPTIONS_ID = "none"

CAPTION_STYLES: list[dict[str, Any]] = [
    {"id": "lime-pop", "label": "Lime pop", "desc": "Bold white words with electric lime emphasis", "template": "lime-pop"},
    {"id": "punch", "label": "Punch", "desc": "Big yellow lettering with red punch words", "template": "punch"},
    {"id": "impact", "label": "Impact", "desc": "Huge one-word slams", "template": "impact"},
    {"id": "neon", "label": "Neon", "desc": "Glowing cyan and magenta", "template": "neon"},
    {"id": "karaoke", "label": "Karaoke", "desc": "Word-by-word fill in sync", "template": "karaoke"},
    {"id": "clean", "label": "Clean white", "desc": "Minimal readable subtitles", "template": "minimal"},
    {"id": NO_CAPTIONS_ID, "label": "No captions", "desc": "Clean picture with the voiceover only", "template": "minimal"},
]

EXTRAS: list[dict[str, Any]] = [
    {"id": "zoom-pan", "label": "Zoom & pan", "desc": "Slow cinematic Ken Burns push and pan on every scene"},
    {"id": "animated-scenes", "label": "Animated scenes", "desc": "Drifting motion with a breathing zoom for livelier visuals"},
    {"id": "shake-glitch", "label": "Shake & glitch", "desc": "Short camera shakes with RGB split glitch bursts"},
]

TOPIC_IDEAS: list[str] = [
    "3 creepy history facts that sound fake",
    "Why your brain can't stop scrolling short videos",
    "A day in the life of a faceless creator",
    "5 money habits nobody taught you",
    "The deepest ocean mystery scientists still can't solve",
    "How AI is changing storytelling forever",
    "The weird history of Saturday morning cartoons",
    "A quick guide to beating procrastination",
]

RATIOS: list[dict[str, Any]] = [
    {"id": "9:16", "label": "9:16 Vertical", "w": 1080, "h": 1920},
    {"id": "1:1", "label": "1:1 Square", "w": 1080, "h": 1080},
    {"id": "16:9", "label": "16:9 Wide", "w": 1920, "h": 1080},
]

SCENE_COUNTS: list[int] = [3, 4, 5, 6]
SHORT_SIDES: tuple[int, ...] = (360, 480, 720, 1080)
SCHEDULE_MODES: tuple[str, ...] = ("draft", "now", "schedule")


def _ids(items: Iterable[dict[str, Any]]) -> set[str]:
    return {str(item["id"]) for item in items}


def _entry(items: Iterable[dict[str, Any]], key: str) -> dict[str, Any]:
    for item in items:
        if item["id"] == key:
            return item
    return {}


def catalog() -> dict[str, Any]:
    """Everything the wizard needs to render its seven questions."""
    return {
        "voices": [dict(v) for v in VOICES],
        "languages": [dict(v) for v in LANGUAGES],
        "soundtracks": [dict(v) for v in SOUNDTRACKS],
        "looks": [dict(v, preview=f"/static/faceless-looks/{v['id']}.jpg", rules=_picture_rules(v).strip()) for v in VISUAL_LOOKS],
        "caption_styles": [dict(v) for v in CAPTION_STYLES],
        "extras": [dict(v) for v in EXTRAS],
        "topic_ideas": list(TOPIC_IDEAS),
        "ratios": [dict(r) for r in RATIOS],
        "scene_counts": list(SCENE_COUNTS),
        "steps": [
            {"id": "topic", "label": "Pick a topic"},
            {"id": "voice", "label": "Voice & language"},
            {"id": "soundtrack", "label": "Soundtrack"},
            {"id": "look", "label": "Visual look"},
            {"id": "captions", "label": "Caption style"},
            {"id": "extras", "label": "Extras"},
            {"id": "schedule", "label": "Name & schedule"},
        ],
    }


def _clean(value: Any, limit: int = 400) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _parse_schedule_at(value: Any) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise ValidationError("Schedule time must be a date and time.", code="bad_schedule_at")
    if isinstance(value, (int, float)):
        ms = int(value)
    else:
        raw = str(value).strip()
        if re.fullmatch(r"\d{10,16}", raw):
            ms = int(raw)
            if ms < 10_000_000_000:
                ms *= 1000
        else:
            text = raw.replace("Z", "+00:00")
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError as exc:
                raise ValidationError("Could not read the schedule date.", code="bad_schedule_at") from exc
            ms = int(parsed.timestamp() * 1000)
    return ms


def spec_signature(spec: dict[str, Any]) -> str:
    """A stable key for a spec so identical generations can be detected."""
    import hashlib
    keys = ("topic", "scenes", "voice", "language", "soundtrack", "soundtrack_file",
            "look", "caption_style", "extras", "ratio")
    parts = []
    for key in keys:
        value = spec.get(key)
        if isinstance(value, (list, tuple)):
            value = ",".join(str(x) for x in value)
        parts.append(f"{key}={value}")
    if spec.get("script"):  # left out when empty, so older videos keep their key
        parts.append("script=" + json.dumps(spec["script"], sort_keys=True))
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


def _own_script(value: Any) -> dict[str, Any] | None:
    """A story someone already wrote, for example an AI agent. Refused, never silently cut."""
    if not value:
        return None
    raw = value.get("scenes") if isinstance(value, dict) else None
    if not isinstance(raw, list) or not 3 <= len(raw) <= 6:
        raise ValidationError("A story needs between 3 and 6 scenes.", code="bad_script")
    scenes: list[dict[str, str]] = []
    for number, item in enumerate(raw, start=1):
        item = item if isinstance(item, dict) else {}
        scene = {}
        for field, label in (("narration", "spoken words"), ("image_prompt", "a picture description")):
            text = _clean(item.get(field), 10_000)
            if not text:
                raise ValidationError(f"Scene {number} needs {label}.", code="bad_script")
            if len(text) > 400:
                raise ValidationError(f"Scene {number}: {label} can be 400 characters at most.", code="bad_script")
            scene[field] = text
        scene["action"] = _clean(item.get("action"), 20)
        scenes.append(scene)
    return {"title": _clean(value.get("title"), 70), "scenes": scenes}


def _script_seconds(script: dict[str, Any]) -> int:
    """The length to aim for, from the number of words to speak."""
    seconds = sum(len(s["narration"].split()) for s in script["scenes"]) / 2.7
    return 30 if seconds <= 45 else 60 if seconds <= 90 else 120


def normalize_spec(body: dict[str, Any] | None, *, strict_schedule: bool = True) -> dict[str, Any]:
    """Validate and normalise the wizard answers. Never accepts unknown looks."""
    body = body or {}
    topic = _clean(body.get("topic"), 400)
    if not topic:
        raise ValidationError("Pick a topic first.", code="topic_required")

    script = _own_script(body.get("script"))
    try:
        scenes = len(script["scenes"]) if script else int(body.get("scenes", 4))
    except (TypeError, ValueError) as exc:
        raise ValidationError("Scene count must be a number.", code="bad_scenes") from exc
    if scenes < 3 or scenes > 6:
        raise ValidationError("Choose between 3 and 6 scenes.", code="bad_scenes")

    try:
        target_duration = int(body.get("target_duration") or body.get("duration") or (_script_seconds(script) if script else 30))
    except (TypeError, ValueError) as exc:
        raise ValidationError("Duration must be a number.", code="bad_duration") from exc
    if target_duration not in (30, 60, 120):
        raise ValidationError("Choose 30s, 60s or 2min.", code="bad_duration")

    voice = _clean(body.get("voice") or "nova", 40).lower()
    if voice not in _ids(VOICES):
        raise ValidationError("Choose one of the available voices.", code="bad_voice")

    language = _clean(body.get("language") or "en", 16).lower()
    if language not in _ids(LANGUAGES):
        raise ValidationError("Choose one of the available languages.", code="bad_language")

    soundtrack = _clean(body.get("soundtrack") or "oppenheimer", 40).lower()
    soundtrack = LEGACY_SOUNDTRACKS.get(soundtrack, soundtrack)
    soundtrack_file = ""
    soundtrack_name = ""
    if soundtrack == CUSTOM_SOUNDTRACK_ID:
        soundtrack_file = _clean(body.get("soundtrack_file"), 120)
        soundtrack_name = _clean(body.get("soundtrack_name"), 120)
        if not CUSTOM_MUSIC_RE.fullmatch(soundtrack_file):
            raise ValidationError("Upload a music file for your own soundtrack.", code="bad_soundtrack_file")
    elif soundtrack not in _ids(SOUNDTRACKS):
        raise ValidationError("Choose one of the soundtracks.", code="bad_soundtrack")

    look = _clean(body.get("look") or "comic-stickman", 40).lower()
    if look not in _ids(VISUAL_LOOKS):
        raise ValidationError("Choose one of the visual looks.", code="bad_look")

    caption_style = _clean(body.get("caption_style") or "lime-pop", 40).lower()
    if caption_style not in _ids(CAPTION_STYLES):
        raise ValidationError("Choose one of the caption styles.", code="bad_caption_style")

    raw_extras = body.get("extras")
    if raw_extras is None:
        raw_extras = []
    if isinstance(raw_extras, str):
        raw_extras = [raw_extras]
    if not isinstance(raw_extras, list):
        raise ValidationError("Extras must be a list.", code="bad_extras")
    wanted = {_clean(x, 40).lower() for x in raw_extras if _clean(x, 40)}
    unknown = wanted - _ids(EXTRAS)
    if unknown:
        raise ValidationError(f"Unknown extra: {sorted(unknown)[0]}", code="bad_extra")
    extras = [str(item["id"]) for item in EXTRAS if item["id"] in wanted]

    ratio = _clean(body.get("ratio") or "9:16", 10)
    if ratio not in _ids(RATIOS):
        raise ValidationError("Choose 9:16, 1:1 or 16:9.", code="bad_ratio")

    try:
        short_side = int(body.get("short_side") or 1080)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Output size is not valid.", code="bad_size") from exc
    if short_side not in SHORT_SIDES:
        raise ValidationError("Output size is not supported.", code="bad_size")

    name = _clean(body.get("name"), 80) or topic[:60].rstrip()
    schedule_mode = _clean(body.get("schedule_mode") or "draft", 16).lower()
    if schedule_mode not in SCHEDULE_MODES:
        raise ValidationError("Schedule mode must be draft, now or schedule.", code="bad_schedule_mode")
    schedule_at = _parse_schedule_at(body.get("schedule_at")) if schedule_mode == "schedule" else None
    if schedule_mode == "schedule":
        if not schedule_at:
            raise ValidationError("Pick a date and time for the schedule.", code="schedule_required")
        if strict_schedule and schedule_at <= db.now_ms() - 60_000:
            raise ValidationError("Pick a future date and time for the schedule.", code="schedule_in_past")

    raw_integrations = body.get("integration_ids") or []
    if isinstance(raw_integrations, str):
        raw_integrations = [raw_integrations]
    if not isinstance(raw_integrations, list):
        raise ValidationError("Integration ids must be a list.", code="bad_integrations")
    integration_ids = []
    for item in raw_integrations[:20]:
        value = _clean(item, 120)
        if value and value not in integration_ids:
            integration_ids.append(value)

    spec = {
        "topic": topic,
        "scenes": scenes,
        "voice": voice,
        "language": language,
        "soundtrack": soundtrack,
        "soundtrack_file": soundtrack_file,
        "soundtrack_name": soundtrack_name,
        "look": look,
        "caption_style": caption_style,
        "extras": extras,
        "ratio": ratio,
        "short_side": short_side,
        "name": name,
        "target_duration": target_duration,
        "schedule_mode": schedule_mode,
        "schedule_at": schedule_at,
        "integration_ids": integration_ids,
    }
    if script:
        spec["script"] = script
    return spec


def _min_scene_ms(spec: dict[str, Any]) -> int:
    """Minimum duration for one scene, scaled to the requested total length."""
    try:
        target = int((spec or {}).get("target_duration") or 30)
    except (TypeError, ValueError):
        target = 30
    try:
        scenes = max(1, int((spec or {}).get("scenes") or 4))
    except (TypeError, ValueError):
        scenes = 4
    # Scale the floor with the target, but cap it so audio fills most of each scene.
    return min(max(4000, (target * 1000) // scenes), 12000)


def canvas_size(ratio: str, short_side: int) -> tuple[int, int]:
    side = max(2, int(short_side))
    if ratio == "9:16":
        width, height = side, side * 16 // 9
    elif ratio == "16:9":
        width, height = side * 16 // 9, side
    else:
        width = height = side
    width += width % 2
    height += height % 2
    return width, height


# --------------------------------------------------------------------------- #
# Deterministic fallback script (used when the text model is unreachable)
# --------------------------------------------------------------------------- #

FALLBACK_LINES: dict[str, list[str]] = {
    "en": [
        "Here is the truth about {topic} that almost nobody talks about.",
        "Once you notice this, you start seeing it everywhere around you.",
        "The small details are what make {topic} so fascinating.",
        "Save this and follow for more quick stories like this one.",
    ],
    "es": [
        "Esto es lo que casi nadie te cuenta sobre {topic}.",
        "Cuando lo notas, empiezas a verlo en todas partes.",
        "Los pequeños detalles son lo que hace fascinante a {topic}.",
        "Guarda este video y sígueme para más historias como esta.",
    ],
    "fr": [
        "Voici la vérité sur {topic} dont presque personne ne parle.",
        "Quand tu le remarques, tu le vois partout autour de toi.",
        "Ce sont les petits détails qui rendent {topic} si fascinant.",
        "Enregistre ceci et abonne-toi pour plus d'histoires comme celle-ci.",
    ],
    "de": [
        "Das ist die Wahrheit über {topic}, über die kaum jemand spricht.",
        "Sobald du es bemerkst, siehst du es überall um dich herum.",
        "Die kleinen Details machen {topic} so faszinierend.",
        "Speichere das und folge für mehr kurze Geschichten wie diese.",
    ],
    "pt": [
        "Esta é a verdade sobre {topic} que quase ninguém conta.",
        "Quando você percebe, começa a ver isso em todo lugar.",
        "Os pequenos detalhes são o que torna {topic} tão fascinante.",
        "Salve este vídeo e siga para mais histórias como esta.",
    ],
    "it": [
        "Questa è la verità su {topic} di cui quasi nessuno parla.",
        "Quando lo noti, inizi a vederlo ovunque intorno a te.",
        "Sono i piccoli dettagli a rendere {topic} così affascinante.",
        "Salva questo video e seguimi per altre storie come questa.",
    ],
    "id": [
        "Inilah kebenaran tentang {topic} yang hampir tidak pernah dibahas.",
        "Begitu kamu menyadarinya, kamu akan melihatnya di mana-mana.",
        "Detail kecil itulah yang membuat {topic} begitu menarik.",
        "Simpan video ini dan ikuti untuk cerita singkat lainnya.",
    ],
    "hi": [
        "यह {topic} की वह सच्चाई है जिसके बारे में लगभग कोई बात नहीं करता।",
        "जैसे ही आप इसे नोटिस करते हैं, यह हर जगह दिखने लगता है।",
        "छोटी-छोटी बातें ही {topic} को इतना दिलचस्प बनाती हैं।",
        "इसे सेव करें और ऐसी और कहानियों के लिए फॉलो करें।",
    ],
}

FALLBACK_BEATS = [
    "dramatic opening visual illustrating {topic}, strong focal point, cinematic composition",
    "close-up detail moment revealing something surprising about {topic}",
    "wide atmospheric scene showing the heart of {topic}",
    "closing thought-provoking image about {topic}, bold final beat",
    "extra detail shot adding one more layer to {topic}",
    "final lingering image summarizing {topic}",
]


def fallback_script(spec: dict[str, Any]) -> dict[str, Any]:
    topic = spec["topic"]
    language = spec.get("language", "en")
    lines = FALLBACK_LINES.get(language) or FALLBACK_LINES["en"]
    count = int(spec.get("scenes", 4))
    scenes: list[dict[str, str]] = []
    for i in range(count):
        narration = lines[i % len(lines)].format(topic=topic)
        beat = FALLBACK_BEATS[i % len(FALLBACK_BEATS)].format(topic=topic)
        scenes.append({"narration": narration, "image_prompt": beat})
    title = topic[:1].upper() + topic[1:] if topic else "Untitled faceless video"
    return {"title": title[:70], "scenes": scenes, "source": "template"}


FALLBACK_FILLER: dict[str, list[str]] = {
    "en": [
        "What makes {topic} so strange is how much of it hides in plain sight.",
        "Most people walk past this detail without ever pausing to ask why.",
        "The story behind {topic} keeps growing the closer you look.",
        "Every piece you uncover adds a new layer to the picture.",
        "Historians and researchers still argue about what really happened here.",
        "The clues are small, but together they tell a much bigger story.",
        "Look closely at the pattern, and you begin to see where it leads.",
        "It is the kind of thing that stays with you long after you hear it.",
        "There is a reason so few people ever talk about this out loud.",
        "The truth about {topic} is stranger than most people expect.",
        "And once you understand it, the whole puzzle starts to click into place.",
        "That is why {topic} is still worth talking about today.",
        "Names change and dates fade, yet the core mystery refuses to go away.",
        "A single overlooked detail can change everything you thought you knew.",
        "People have tried to explain it for years, and the answer keeps slipping away.",
        "That is the part that keeps pulling you back for one more look.",
    ],
    "es": [
        "Lo más extraño de {topic} es cuánto de eso pasa desapercibido.",
        "Casi nadie se detiene a preguntar por qué ocurre esto.",
        "La historia detrás de {topic} se vuelve más interesante cuanto más la miras.",
        "Cada detalle nuevo añade una capa más al misterio.",
        "Los expertos todavía discuten qué fue lo que realmente pasó.",
        "Las pistas son pequeñas, pero juntas cuentan una historia mucho más grande.",
        "Hay una razón por la que tan pocos hablan de esto en voz alta.",
        "La verdad sobre {topic} es más rara de lo que la gente imagina.",
    ],
    "fr": [
        "Ce qui rend {topic} si étrange, c'est tout ce qui passe inaperçu.",
        "Presque personne ne s'arrête pour se demander pourquoi.",
        "L'histoire derrière {topic} devient plus intéressante à mesure qu'on la regarde.",
        "Chaque détail découvert ajoute une couche au mystère.",
        "Les experts discutent encore de ce qui s'est réellement passé.",
        "Les indices sont petits, mais ensemble ils racontent une histoire bien plus grande.",
        "Il y a une raison pour laquelle si peu de gens en parlent ouvertement.",
        "La vérité sur {topic} est plus étrange que la plupart des gens ne l'imaginent.",
    ],
    "de": [
        "Das Seltsame an {topic} ist, wie viel davon im Verborgenen bleibt.",
        "Kaum jemand bleibt stehen und fragt sich, warum das so ist.",
        "Die Geschichte hinter {topic} wird interessanter, je genauer man hinsieht.",
        "Jedes neue Detail fügt dem Rätsel eine weitere Schicht hinzu.",
        "Fachleute streiten noch immer darüber, was wirklich passiert ist.",
        "Die Hinweise sind klein, aber zusammen erzählen sie eine viel größere Geschichte.",
        "Es gibt einen Grund, warum so wenige offen darüber sprechen.",
        "Die Wahrheit über {topic} ist seltsamer, als die meisten Menschen denken.",
    ],
    "pt": [
        "O mais estranho em {topic} é quanto disso passa despercebido.",
        "Quase ninguém para para perguntar por que isso acontece.",
        "A história por trás de {topic} fica mais interessante quanto mais você olha.",
        "Cada detalhe novo acrescenta uma camada ao mistério.",
        "Especialistas ainda discutem o que realmente aconteceu.",
        "As pistas são pequenas, mas juntas contam uma história muito maior.",
        "Há um motivo pelo qual tão poucos falam disso em voz alta.",
        "A verdade sobre {topic} é mais estranha do que a maioria imagina.",
    ],
    "it": [
        "La cosa più strana di {topic} è quanto di esso passi inosservato.",
        "Quasi nessuno si ferma a chiedersi perché accada.",
        "La storia dietro {topic} diventa più interessante più la si guarda.",
        "Ogni nuovo dettaglio aggiunge un livello al mistero.",
        "Gli esperti discutono ancora di cosa sia successo davvero.",
        "Gli indizi sono piccoli, ma insieme raccontano una storia molto più grande.",
        "C'è un motivo per cui così pochi ne parlano apertamente.",
        "La verità su {topic} è più strana di quanto la maggior parte immagini.",
    ],
    "id": [
        "Yang paling aneh dari {topic} adalah betapa banyaknya yang terlewat.",
        "Hampir tidak ada yang berhenti untuk bertanya mengapa hal ini terjadi.",
        "Kisah di balik {topic} semakin menarik semakin dekat kita melihatnya.",
        "Setiap detail baru menambah lapisan pada misteri ini.",
        "Para ahli masih memperdebatkan apa yang sebenarnya terjadi.",
        "Petunjuknya kecil, tetapi bersama-sama menceritakan kisah yang jauh lebih besar.",
        "Ada alasan mengapa sangat sedikit orang membicarakannya dengan terbuka.",
        "Kebenaran tentang {topic} lebih aneh daripada yang dibayangkan kebanyakan orang.",
    ],
    "hi": [
        "{topic} में सबसे अजीब बात यह है कि इसका बहुत कुछ नज़र नहीं आता।",
        "लगभग कोई भी रुककर यह नहीं पूछता कि ऐसा क्यों होता है।",
        "{topic} की कहानी जितनी गहराई से देखते हैं, उतनी ही दिलचस्प लगती है।",
        "हर नया सुराग इस रहस्य में एक और परत जोड़ता है।",
        "विशेषज्ञ आज भी बहस करते हैं कि असल में क्या हुआ था।",
        "सुराग छोटे हैं, लेकिन मिलकर एक बहुत बड़ी कहानी कहते हैं।",
        "ऐसा बहुत कम लोग खुलकर क्यों बात करते हैं, इसकी एक वजह है।",
        "{topic} का सच जितना ज़्यादातर लोग सोचते हैं, उससे कहीं अजीब है।",
    ],
}


def _pad_narration_to(text: str, target_words: int, topic: str = "this topic", language: str = "en", start: int = 0) -> str:
    """Extend a narration with varied topic detail until it reaches the target length."""
    words = str(text or "").split()
    if len(words) >= target_words:
        return " ".join(words)
    fillers = FALLBACK_FILLER.get(language) or FALLBACK_FILLER["en"]
    n = len(fillers)
    i = 0
    while len(words) < target_words and i < n * 4:
        sentence = fillers[(start + i) % n].format(topic=topic)
        words.extend(sentence.split())
        i += 1
    return " ".join(words)


def _long_fallback_script(spec: dict[str, Any]) -> dict[str, Any]:
    """Fallback script whose narrations are padded to the requested duration."""
    base = fallback_script(spec)
    scenes = [dict(s) for s in base.get("scenes", [])]
    count = max(1, len(scenes))
    target_total = int((spec.get("target_duration") or 30) * 2.7)
    per_scene = max(8, round(target_total / count))
    topic = spec.get("topic", "this topic")
    language = spec.get("language", "en")
    for i, s in enumerate(scenes):
        s["narration"] = _pad_narration_to(s.get("narration", ""), per_scene, topic, language, start=i)
    return {"title": base.get("title", ""), "scenes": scenes, "source": "template"}


# --------------------------------------------------------------------------- #
# HTTP helpers (Pollinations)
# --------------------------------------------------------------------------- #

DEFAULT_TEXT_MODEL = "openai/gpt-5.4-nano"


def _base_and_key(cfg: Any) -> tuple[str, str]:
    key = (cfg.pollinations_api_key or "").strip()
    if not key:
        raise ValidationError(
            "Add a Pollinations key in Settings, AI setup.",
            code="no_pollinations_key",
        )
    try:
        base = settings.validate_endpoint(cfg.pollinations_base_url)
    except settings.SettingsError as exc:
        raise ValidationError(str(exc), code="bad_endpoint") from exc
    return base.rstrip("/"), key


def _http_post_json(url: str, key: str, payload: dict[str, Any], timeout: float = 60) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        raw = resp.read()
    try:
        doc = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise MediaError("Pollinations returned unreadable JSON.", code="pollinations_bad_json") from exc
    if not isinstance(doc, dict):
        raise MediaError("Pollinations returned an unexpected response.", code="pollinations_bad_response")
    return doc


def _http_post_bytes(url: str, key: str, payload: dict[str, Any], timeout: float = 120) -> tuple[bytes, str]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        data = resp.read()
        mime = (resp.headers.get("Content-Type") or "application/octet-stream").split(";")[0].strip()
    return data, mime


def _http_get_bytes(url: str, key: str, timeout: float = 180) -> tuple[bytes, str]:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        data = resp.read()
        mime = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
    return data, mime


def _http_get_bytes_free(url: str, timeout: float = 180) -> tuple[bytes, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "TwistClip/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        data = resp.read()
        mime = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
    return data, mime


def _http_error_text(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return "Pollinations rejected this key. Copy it again from enter.pollinations.ai/keys."
        return f"Pollinations answered with an error ({exc.code})."
    return f"Could not reach Pollinations: {exc}"


# --------------------------------------------------------------------------- #
# Script
# --------------------------------------------------------------------------- #

def _extract_json_object(text: str) -> dict[str, Any] | None:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        doc = json.loads(raw[start : end + 1])
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def _script_from_text(text: str, spec: dict[str, Any]) -> dict[str, Any] | None:
    doc = _extract_json_object(text)
    if not doc:
        return None
    raw_scenes = doc.get("scenes")
    if not isinstance(raw_scenes, list):
        return None
    scenes: list[dict[str, str]] = []
    for item in raw_scenes:
        if not isinstance(item, dict):
            continue
        narration = _clean(item.get("narration"), 400)
        prompt = _clean(item.get("image_prompt") or item.get("image") or item.get("visual"), 400)
        if not narration or not prompt:
            continue
        scenes.append({"narration": narration, "image_prompt": prompt, "act": _clean(item.get("action"), 20)})
    if len(scenes) < 3:
        return None
    count = int(spec.get("scenes", 4))
    if len(scenes) > count:
        # Keep the opening and the ending, drop the middle when the model over-delivers.
        head = scenes[: count - 1]
        scenes = head + [scenes[-1]]
    # Pad when the model under-delivers so the chosen scene count is honoured.
    if len(scenes) < count:
        language = spec.get("language", "en")
        lines = FALLBACK_LINES.get(language) or FALLBACK_LINES["en"]
        topic = spec["topic"]
        for i in range(len(scenes), count):
            narration = lines[i % len(lines)].format(topic=topic)
            beat = FALLBACK_BEATS[i % len(FALLBACK_BEATS)].format(topic=topic)
            scenes.append({"narration": narration, "image_prompt": beat})
    title = _clean(doc.get("title"), 70) or spec["name"]
    return {"title": title, "scenes": scenes, "source": "pollinations"}


def _picture_rules(look: dict[str, Any]) -> str:
    """What the script writer is told about the pictures of a look."""
    if look.get("comic") != "hero":
        return (
            f"Each image_prompt describes ONE vivid visual moment in the {look.get('label')} style "
            f"({look.get('prompt')}). Image prompts must explicitly say no text, no captions, no letters, no watermark, no visible face. "
        )
    acts = ", ".join(f"{name} ({act.says})" for name, act in comic.ACTS.items())
    return (
        "The video is a comic. The app itself draws a stickman hero in front of every picture, so each image_prompt describes ONLY the place "
        "behind him: a different real location for every scene, with big things that belong to the story in it, near and far. "
        "Never write a person, a character or a stickman in an image_prompt. "
        f'Give every scene one more field, "action", with what the hero does there. Use exactly one of these words: {acts}. '
        "Choose the action that fits the narration and do not use the same one twice in a row. "
    )


def generate_script(spec: dict[str, Any], cfg: Any) -> dict[str, Any]:
    """Ask the text model for a scene-by-scene script; fall back deterministically."""
    own = spec.get("script")
    if own:
        scenes = [{"narration": s["narration"], "image_prompt": s["image_prompt"], "act": s.get("action", "")} for s in own["scenes"]]
        return {"title": own.get("title") or spec["name"], "scenes": scenes, "source": "own"}
    language = _entry(LANGUAGES, spec["language"]).get("label", "English")
    look = _entry(VISUAL_LOOKS, spec["look"])
    _scene_count = max(3, int(spec.get("scenes", 4)))
    _target_duration = int(spec.get("target_duration") or 30)
    _total_words = max(8, round(_target_duration * 2.7))
    _target_words = max(8, round(_total_words / _scene_count))
    _lo = max(8, _target_words - 4)
    _hi = _target_words + 4
    _aim_s = round(_target_duration / _scene_count, 1)
    system = (
        "You write short faceless short-form video scripts. Return ONLY strict JSON with this shape: "
        '{"title": "short title", "scenes": [{"narration": "spoken line", "image_prompt": "visual description"}]}. '
        f"Write exactly {spec['scenes']} scenes. "
        f"Each narration MUST be between {_lo} and {_hi} words. Count the words before you finish each line; "
        f"if a line has fewer than {_lo} words, extend it with concrete detail about {spec['topic']}. "
        f"Spoken in {language}, with a strong hook in scene 1 and a clear closing line. "
        f"Aim for roughly {_aim_s} seconds of speech per scene so the finished video lands near {_target_duration} seconds. "
        f"{_picture_rules(look)}"
        "Keep each image_prompt under 45 words. Do not include anything except the JSON object."
    )
    user = (
        f"Topic: {spec['topic']}\nLanguage: {language}\nVisual look: {look.get('label')}\n"
        f"Number of scenes: {spec['scenes']}"
    )
    stronger = system + (
        f" CRITICAL: a previous attempt was too short. Every narration MUST contain AT LEAST {_lo} words. "
        f"Write complete sentences and do not stop early. Count the words in every narration before you answer."
    )
    target_total = max(8, int(_target_duration * 2.7))
    required_total = max(8, int(target_total * 0.9))

    def from_list() -> dict[str, Any] | None:
        """The story from the person's own AI models, or nothing."""
        from twistclip.llm.gateway import Gateway

        try:
            gateway = Gateway()
            if not gateway.available:
                return None
            for prompt_text in (system, stronger):
                parsed = _script_from_text(gateway.complete(system=prompt_text, user=user, max_tokens=2000), spec)
                if parsed and sum(len(str(s.get("narration", "")).split()) for s in parsed["scenes"]) >= required_total:
                    return parsed
        except Exception as exc:  # noqa: BLE001 - there is always another writer
            log.info("faceless: the AI models list did not write the story (%s)", exc)
        return None

    # Someone who made their own list wants those models to write. Otherwise
    # Pollinations writes, and the list is the spare.
    from twistclip.llm import services

    own_list = bool(services.saved_entries())
    story = from_list() if own_list else None
    if story is not None:
        return story
    try:
        base, key = _base_and_key(cfg)
        model = (os.environ.get("TWISTCLIP_FACELESS_TEXT_MODEL") or DEFAULT_TEXT_MODEL).strip()
        for attempt, prompt_text in enumerate((system, stronger)):
            doc = _http_post_json(
                f"{base}/v1/chat/completions",
                key,
                {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": prompt_text},
                        {"role": "user", "content": user},
                    ],
                    "max_tokens": 1100,
                },
                timeout=60,
            )
            choices = doc.get("choices") or []
            content = ""
            if choices and isinstance(choices[0], dict):
                message = choices[0].get("message") or {}
                content = str(message.get("content") or "")
            parsed = _script_from_text(content, spec)
            if parsed is not None:
                actual_total = sum(len(str(s.get("narration", "")).split()) for s in parsed.get("scenes", []))
                if actual_total >= required_total:
                    return parsed
                log.info(
                    "faceless: script under-delivered on attempt %d (%d < %d words)",
                    attempt + 1,
                    actual_total,
                    target_total,
                )
            else:
                log.info("faceless: text model returned no usable script on attempt %d", attempt + 1)
        log.info("faceless: retry still under-delivered, using long fallback")
    except Exception as exc:  # noqa: BLE001 - fallback script is always available
        log.info("faceless: text model unavailable (%s), using fallback", exc)
    story = None if own_list else from_list()
    if story is not None:
        return story
    return _long_fallback_script(spec)


# --------------------------------------------------------------------------- #
# Images
# --------------------------------------------------------------------------- #

def _image_ext(mime: str) -> str:
    m = (mime or "").lower()
    if "png" in m:
        return ".png"
    if "webp" in m:
        return ".webp"
    if "gif" in m:
        return ".gif"
    return ".jpg"


FREE_IMAGE_BASE = "https://image.pollinations.ai"
_PAYMENT_QUOTA_CODES = (402, 429)
_PAYMENT_QUOTA_HINTS = (
    "free_limit",
    "free limit",
    "quota",
    "insufficient",
    "balance",
    "payment",
    "credit",
    "rate limit",
    "too many requests",
    "exceeded",
)


def _http_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read()
    except Exception:  # noqa: BLE001 - body is only used for a better message
        return ""
    return raw.decode("utf-8", "replace") if raw else ""


def _is_payment_or_quota_error(exc: urllib.error.HTTPError, body: str = "") -> bool:
    """True when the paid endpoint refused the image because of money or quota."""
    if exc.code in _PAYMENT_QUOTA_CODES:
        return True
    low = (body or "").lower()
    return any(hint in low for hint in _PAYMENT_QUOTA_HINTS)


def _retry_after_header(exc: urllib.error.HTTPError) -> str | None:
    try:
        return exc.headers.get("Retry-After") if exc.headers else None
    except Exception:  # noqa: BLE001
        return None


_FREE_IMAGE_LOCK = threading.Lock()
_FREE_IMAGE_MAX_ATTEMPTS = 8


def _fetch_free_image(free_url: str) -> tuple[bytes, str]:
    """Fetch from the free endpoint and wait out its 1-image-per-45s limit."""
    with _FREE_IMAGE_LOCK:
        for attempt in range(_FREE_IMAGE_MAX_ATTEMPTS):
            try:
                return _http_get_bytes_free(free_url, timeout=180)
            except urllib.error.HTTPError as exc:
                body = _http_error_body(exc)
                if _is_payment_or_quota_error(exc, body):
                    if attempt < _FREE_IMAGE_MAX_ATTEMPTS - 1:
                        wait_raw = _retry_after_header(exc)
                        try:
                            wait = float(wait_raw) if wait_raw else 45.0
                        except (TypeError, ValueError):
                            wait = 45.0
                        wait = max(1.0, min(wait, 60.0))
                        log.info("faceless: free image rate limited, waiting %.1fs", wait)
                        time.sleep(wait + 0.5)
                        continue
                    wait_text = _retry_after_header(exc) or "45"
                    raise ValidationError(
                        "The free Pollinations image service allows 1 image every 45 seconds. "
                        f"Wait about {wait_text} seconds and try again, or add balance to your Pollinations key for unlimited images.",
                        code="pollinations_rate_limited",
                        retryable=True,
                    ) from exc
                raise ValidationError(
                    f"Pollinations answered with an error ({exc.code}).", code="pollinations_error"
                ) from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise ValidationError(f"Could not reach Pollinations: {exc}", code="network_error") from exc
    raise ValidationError(
        "The free Pollinations image service is still rate limited. Wait about 45 seconds and try again.",
        code="pollinations_rate_limited",
        retryable=True,
    )


def _pollinations_image(prompt: str, *, width: int, height: int, cfg: Any, model: str = "", seed: int | None = None) -> tuple[bytes, str]:
    """One picture with the person's Pollinations key."""
    base, key = _base_and_key(cfg)
    query: dict[str, Any] = {"model": model or (cfg.pollinations_model or "flux").strip(), "width": width, "height": height}
    if seed is not None:
        query["seed"] = seed
    url = f"{base}/image/{urllib.parse.quote(prompt, safe='')}?{urllib.parse.urlencode(query)}"
    try:
        data, mime = _http_get_bytes(url, key, timeout=180)
    except urllib.error.HTTPError as exc:
        if _is_payment_or_quota_error(exc, _http_error_body(exc)):
            raise ValidationError("Pollinations has no credit left for pictures.", code="picture_credit") from exc
        if exc.code in (401, 403):
            raise ValidationError(
                "Pollinations rejected this key. Copy it again from enter.pollinations.ai/keys.",
                code="bad_key",
            ) from exc
        raise ValidationError(
            f"Pollinations answered with an error ({exc.code}).", code="pollinations_error"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ValidationError(f"Could not reach Pollinations: {exc}", code="network_error") from exc
    if not data:
        raise ValidationError("Pollinations returned an empty image.", code="empty_image")
    return data, mime


def _spare_image(prompt: str, *, width: int, height: int) -> tuple[bytes, str]:
    """The slow Pollinations address that needs no credit."""
    query = urllib.parse.urlencode({"model": "flux", "width": width, "height": height, "nologo": "true"})
    data, mime = _fetch_free_image(f"{FREE_IMAGE_BASE}/prompt/{urllib.parse.quote(prompt, safe='')}?{query}")
    if not data:
        raise ValidationError("Pollinations returned an empty image.", code="empty_image")
    return data, mime


def draw_with(who: Any, prompt: str, *, width: int, height: int, cfg: Any, model: str = "", seed: int | None = None) -> tuple[bytes, str]:
    """One picture from this service only, and a note of how it went."""
    from twistclip.llm import pictures

    try:
        if who.id == "pollinations":
            found = _pollinations_image(prompt, width=width, height=height, cfg=cfg, model=model, seed=seed)
        else:
            found = pictures.draw(who, prompt, width, height)
    except ValidationError as exc:
        pictures.note(who.id, False, exc.message)
        raise
    pictures.note(who.id, True, "Works")
    return found


# How long a service that failed is asked last. A key or credit does not heal by itself.
_REST_S = {"picture_busy": 20.0, "picture_refused": 0.0, "picture_key": 600.0, "bad_key": 600.0, "picture_credit": 600.0}
_BUSY_WAITS_S = (20.0, 40.0)


def draw_picture(prompt: str, *, width: int, height: int, cfg: Any, model: str = "", patient: bool = True) -> tuple[bytes, str, str]:
    """A picture from the first service that can draw it: its bytes, its type and who drew it.

    ``patient`` waits for a busy service and for the slow free address. A video
    can wait for that. A person looking at a button cannot.
    """
    from twistclip.llm import pictures

    ready = pictures.ready()
    if not ready:
        raise ValidationError("Add an AI that draws pictures in Settings, AI setup.", code="no_picture_key")
    failed: dict[str, ValidationError] = {}
    turn = pictures.awake_first(ready)
    for wait in (*(_BUSY_WAITS_S if patient else ()), None):
        for who in turn:
            try:
                data, mime = draw_with(who, prompt, width=width, height=height, cfg=cfg, model=model)
                return data, mime, who.name
            except ValidationError as exc:
                failed[who.id] = exc
                pictures.rest(who.id, _REST_S.get(exc.code, 60.0))
                log.info("faceless: %s did not draw the picture (%s)", who.name, exc.code)
        turn = [who for who in ready if failed[who.id].code == "picture_busy"]
        if wait is None or not turn:
            break
        time.sleep(wait)

    spent = failed.get("pollinations")
    if patient and spent is not None and spent.code == "picture_credit":
        try:
            return (*_spare_image(prompt, width=width, height=height), "Pollinations")
        except ValidationError as exc:
            failed["pollinations"] = exc
    if len(failed) == 1:
        raise next(iter(failed.values()))
    raise ValidationError(
        "No picture AI could draw this. " + " ".join(failed[who.id].message for who in ready),
        code="picture_failed",
        retryable=any(exc.retryable for exc in failed.values()),
    )


def generate_scene_image(
    prompt: str,
    *,
    width: int,
    height: int,
    cfg: Any,
) -> dict[str, Any]:
    data, mime, by = draw_picture(prompt, width=width, height=height, cfg=cfg)
    out_dir = cfg.data_dir / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f"faceless-scene-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}{_image_ext(mime)}"
    target = out_dir / filename
    target.write_bytes(data)
    return {
        "filename": filename,
        "path": str(target),
        "url": f"/api/v1/faceless/image/{filename}",
        "bytes": len(data),
        "mime": mime,
        "by": by,
    }


_STICKMAN = re.compile(r"[^.,;]*\b(?:stick[ -]?(?:man|men|figures?)|faceless|no visible face)\b[^.,;]*[.,;]?", re.IGNORECASE)


def scene_image_prompt(base_prompt: str, spec: dict[str, Any]) -> str:
    look = _entry(VISUAL_LOOKS, spec["look"])
    if look.get("comic") == "hero":
        # He is drawn on top, so a second one in the picture would be in the way.
        place = _STICKMAN.sub("", base_prompt).strip(" .,;") or f"a place that fits the story: {spec['topic']}"
        return f"Comic book background art, an empty place with nobody in it: {place}. {look['prompt']}, no people, no text, no letters, no watermark"
    return (
        f"{base_prompt}, {look.get('prompt', '')}, clean composition, "
        "no text, no captions, no letters, no watermark, faceless, no visible face"
    )


# --------------------------------------------------------------------------- #
# Speech
# --------------------------------------------------------------------------- #

SPEAK_PS1 = r"""
Add-Type -AssemblyName System.Speech
$text = [Console]::In.ReadToEnd()
if ([string]::IsNullOrWhiteSpace($text)) { exit 1 }
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  if ($args.Length -gt 1 -and $args[1] -eq 'female') { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female) }
  elseif ($args.Length -gt 1 -and $args[1] -eq 'male') { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Male) }
} catch {}
$s.SetOutputToWaveFile($args[0])
$s.Speak($text)
$s.Dispose()
"""

VOICE_GENDER = {"nova": "female", "shimmer": "female", "echo": "male", "onyx": "male"}


def _sapi_speech(text: str, out_wav: Path, voice: str, workdir: Path) -> bool:
    if os.name != "nt":
        return False
    script = workdir / "speak.ps1"
    try:
        script.write_text(SPEAK_PS1, encoding="utf-8")
        gender = VOICE_GENDER.get(voice, "")
        argv = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(out_wav)]
        if gender:
            argv.append(gender)
        subprocess.run(  # noqa: S603 - fixed argv, text goes through stdin
            argv,
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return out_wav.is_file() and out_wav.stat().st_size > 0


def generate_voiceover(
    text: str,
    *,
    voice: str,
    workdir: Path,
    index: int,
    cfg: Any,
) -> tuple[Path, str]:
    """Return (audio path, provider). Pollinations TTS first, Windows speech second."""
    clean = _clean(text, 900)
    if not clean:
        raise ValidationError("A scene has no narration to speak.", code="empty_narration")
    pollinations_error = ""
    try:
        base, key = _base_and_key(cfg)
        data, mime = _http_post_bytes(
            f"{base}/v1/audio/speech",
            key,
            {
                "model": "openai/tts-1",
                "voice": voice,
                "input": clean,
                "response_format": "mp3",
            },
            timeout=90,
        )
        if data and (
            (mime or "").lower().startswith("audio/")
            or (mime or "").lower() in {"application/ogg", "application/octet-stream"}
            or data[:4] in {b"ID3\x04", b"RIFF", b"OggS"}
            or data[:1] == b"\xff"
        ):
            ext = ".wav" if "wav" in (mime or "").lower() or data[:4] == b"RIFF" else ".mp3"
            target = workdir / f"voice-{index:02d}{ext}"
            target.write_bytes(data)
            return target, "pollinations"
        pollinations_error = "unexpected audio response"
    except Exception as exc:  # noqa: BLE001 - Windows speech is the fallback
        pollinations_error = _http_error_text(exc)
        log.info("faceless: Pollinations speech failed (%s), trying Windows speech", pollinations_error)

    wav = workdir / f"voice-{index:02d}.wav"
    if _sapi_speech(clean, wav, voice, workdir):
        return wav, "windows"
    if mac_voice.speak(clean, wav, VOICE_GENDER.get(voice, "")):
        return wav, "mac"

    if not (cfg.pollinations_api_key or "").strip():
        raise ValidationError("This computer cannot speak the voice by itself. Add a Pollinations key in Settings, AI setup.", code="tts_failed")
    raise ValidationError(
        "Could not make the voiceover. Pollinations speech failed"
        + (f" ({pollinations_error})" if pollinations_error else "")
        + " and the voice of this computer is not available.",
        code="tts_failed",
    )


def audio_duration_ms(path: str | Path) -> int:
    """Duration of an audio-only file through ffprobe's format section."""
    try:
        proc = ffmpeg.ffprobe(
            [
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nw=1:nk=1",
                str(path),
            ],
            timeout=60,
        )
        value = proc.stdout.decode("utf-8", "replace").strip().splitlines()
        seconds = float(value[0]) if value else 0.0
        if seconds > 0:
            return int(round(seconds * 1000))
    except Exception as exc:  # noqa: BLE001 - fall back to a word estimate
        log.info("faceless: could not probe audio %s (%s)", path, exc)
    return 0


def word_timings(text: str, start_ms: int, end_ms: int) -> list[Word]:
    """Spread words across a spoken span, weighted by word length."""
    tokens = [tok for tok in re.split(r"\s+", str(text or "").strip()) if tok]
    if not tokens or end_ms <= start_ms:
        return []
    weights = [max(1, len(re.sub(r"[^\w']", "", tok))) + 1 for tok in tokens]
    total = sum(weights)
    words: list[Word] = []
    acc = 0
    cursor = start_ms
    for idx, (token, weight) in enumerate(zip(tokens, weights)):
        acc += weight
        if idx == len(tokens) - 1:
            end = end_ms
        else:
            end = start_ms + int(round((end_ms - start_ms) * acc / total))
        end = min(end_ms, max(cursor + 1, end))
        if end <= cursor:
            # Ran out of span because rounding consumed it; keep the word minimal.
            end = cursor + 1
        words.append(Word(text=token, start_ms=cursor, end_ms=end))
        cursor = end
    return words


# --------------------------------------------------------------------------- #
# Soundtrack (synthesized locally with ffmpeg, deterministic)
# --------------------------------------------------------------------------- #

def _seq(freqs, *, period, step, dur, amp, decay=0.0, detune=1.0, phase=0.0, start=0.0):
    """One repeating note pattern. Each entry is Hz or 0 for a rest."""
    m = f"mod(t+{phase:.3f},{period:.3f})"
    parts: list[str] = []
    for i, f in enumerate(freqs):
        if not f:
            continue
        s = start + i * step
        e = s + dur
        env = f"between({m},{s:.3f},{e:.3f})"
        if decay:
            env = f"({env})*exp(-{decay:.3f}*({m}-{s:.3f}))"
        parts.append(f"{amp:.3f}*sin(2*PI*{f * detune:.3f}*t)*{env}")
    return "+".join(parts) or "0"


def _pulse(freq, *, period, gate, amp, decay, phase=0.0, detune=1.0):
    """Short decaying hit repeated every period (kick, hat, tick)."""
    m = f"mod(t+{phase:.3f},{period:.3f})"
    return f"{amp:.3f}*sin(2*PI*{freq * detune:.3f}*t)*if(lt({m},{gate:.3f}),exp(-{decay:.3f}*{m}),0)"


def _pad(freqs, *, amp, lfo=0.1, detune=1.0, phase=0.0):
    """Sustained chord with a slow breathing swell."""
    parts = []
    for i, f in enumerate(freqs):
        w = f"0.62+0.38*sin(2*PI*{lfo:.3f}*t+{phase + i * 0.9:.2f})"
        parts.append(f"{amp:.3f}*sin(2*PI*{f * detune:.3f}*t)*({w})")
    return "+".join(parts)


def _mix(*parts: str) -> str:
    return "+".join(f"({p})" for p in parts if p and p != "0") or "0"


def _stereo(build) -> tuple[str, str]:
    return build(0.0, 1.0), build(0.45, 1.006)


def _soundtrack_beds() -> dict[str, tuple[str, str]]:
    beds: dict[str, tuple[str, str]] = {}

    beds["oppenheimer"] = _stereo(lambda p, d: _mix(
        _pad([55.0, 82.41], amp=0.10, lfo=0.08, detune=d, phase=p),
        _pad([220.0, 261.63, 329.63], amp=0.032, lfo=0.12, detune=d, phase=p),
        _pulse(1568.0, period=0.5, gate=0.045, amp=0.05, decay=70.0, phase=p, detune=d),
        _pulse(196.0, period=1.0, gate=0.25, amp=0.05, decay=6.0, phase=p, detune=d),
    ))
    beds["broken-heart"] = _stereo(lambda p, d: _mix(
        _seq([220.0, 261.63, 329.63, 293.66, 220.0, 196.0, 261.63, 329.63], period=8.0, step=0.9, dur=1.4, amp=0.14, decay=1.3, detune=d, phase=p),
        _pad([110.0, 164.81], amp=0.055, lfo=0.06, detune=d, phase=p),
    ))
    beds["runaway"] = _stereo(lambda p, d: _mix(
        _seq([329.63, 392.0, 523.25, 440.0, 349.23, 440.0, 523.25, 587.33], period=4.0, step=0.5, dur=0.48, amp=0.12, decay=2.6, detune=d, phase=p),
        _pad([130.81, 164.81, 196.0], amp=0.05, lfo=0.09, detune=d, phase=p),
        _pulse(55.0, period=0.5, gate=0.2, amp=0.10, decay=14.0, phase=p, detune=d),
    ))
    beds["new-home"] = _stereo(lambda p, d: _mix(
        _seq([261.63, 329.63, 392.0, 523.25, 440.0, 392.0, 329.63, 293.66], period=8.0, step=0.95, dur=1.3, amp=0.13, decay=1.1, detune=d, phase=p),
        _pad([130.81, 196.0], amp=0.05, lfo=0.07, detune=d, phase=p),
    ))
    beds["karen-3"] = _stereo(lambda p, d: _mix(
        _pad([220.0, 261.63, 329.63, 392.0], amp=0.042, lfo=0.07, detune=d, phase=p),
        _seq([880.0, 0, 783.99, 0, 987.77, 0, 659.25, 0], period=8.0, step=1.0, dur=1.6, amp=0.05, decay=1.6, detune=d, phase=p),
        _pad([110.0], amp=0.06, lfo=0.05, detune=d, phase=p),
    ))
    beds["strawberry-guy"] = _stereo(lambda p, d: _mix(
        _seq([261.63, 329.63, 392.0, 493.88, 523.25, 392.0, 329.63, 293.66], period=6.0, step=0.75, dur=0.65, amp=0.11, decay=2.0, detune=d, phase=p),
        _pad([130.81, 196.0, 261.63], amp=0.042, lfo=0.11, detune=d, phase=p),
        _pulse(52.0, period=0.75, gate=0.22, amp=0.10, decay=13.0, phase=p, detune=d),
        _pulse(5800.0, period=0.375, gate=0.04, amp=0.012, decay=70.0, phase=p, detune=d),
    ))
    beds["steve-lacy"] = _stereo(lambda p, d: _mix(
        _seq([110.0, 110.0, 130.81, 146.83, 110.0, 110.0, 164.81, 146.83], period=4.0, step=0.5, dur=0.32, amp=0.16, decay=5.0, detune=d, phase=p),
        _seq([440.0, 523.25, 659.25], period=0.5, step=0.0, dur=0.16, amp=0.05, decay=9.0, detune=d, phase=p, start=0.25),
        _pulse(55.0, period=0.5, gate=0.2, amp=0.09, decay=16.0, phase=p, detune=d),
        _pulse(6000.0, period=0.25, gate=0.035, amp=0.012, decay=80.0, phase=p, detune=d),
    ))
    beds["thank-u"] = _stereo(lambda p, d: _mix(
        _seq([523.25, 659.25, 783.99, 659.25, 587.33, 783.99, 880.0, 783.99], period=2.0, step=0.25, dur=0.22, amp=0.09, decay=7.0, detune=d, phase=p),
        _pad([130.81, 196.0, 261.63], amp=0.038, lfo=0.15, detune=d, phase=p),
        _pulse(55.0, period=0.5, gate=0.18, amp=0.11, decay=15.0, phase=p, detune=d),
        _pulse(5200.0, period=0.25, gate=0.04, amp=0.014, decay=65.0, phase=p, detune=d),
    ))
    beds["money-so-big"] = _stereo(lambda p, d: _mix(
        _seq([49.0, 49.0, 61.74, 55.0], period=4.0, step=1.0, dur=0.85, amp=0.20, decay=0.9, detune=d, phase=p),
        _pad([146.83, 174.61], amp=0.038, lfo=0.2, detune=d, phase=p),
        _pulse(58.0, period=0.5, gate=0.2, amp=0.10, decay=14.0, phase=p, detune=d),
        _pulse(6800.0, period=0.125, gate=0.03, amp=0.012, decay=90.0, phase=p, detune=d),
        _pulse(1400.0, period=1.0, gate=0.06, amp=0.028, decay=55.0, phase=p, detune=d),
    ))
    beds["timeless-instrumental"] = _stereo(lambda p, d: _mix(
        _seq([261.63, 329.63, 392.0, 523.25, 587.33, 523.25, 392.0, 329.63], period=2.0, step=0.25, dur=0.3, amp=0.085, decay=4.5, detune=d, phase=p),
        _pad([130.81, 196.0, 261.63], amp=0.048, lfo=0.1, detune=d, phase=p),
        _pulse(55.0, period=0.5, gate=0.18, amp=0.11, decay=15.0, phase=p, detune=d),
        _pulse(5600.0, period=0.25, gate=0.035, amp=0.012, decay=75.0, phase=p, detune=d),
    ))
    beds["paper-planes"] = _stereo(lambda p, d: _mix(
        _seq([880.0, 0, 659.25, 880.0, 0, 659.25, 880.0, 0], period=1.0, step=0.125, dur=0.1, amp=0.10, decay=22.0, detune=d, phase=p),
        _pulse(110.0, period=0.5, gate=0.22, amp=0.12, decay=12.0, phase=p, detune=d),
        _pulse(3200.0, period=0.5, gate=0.05, amp=0.03, decay=45.0, phase=p, detune=d),
        _pulse(800.0, period=1.0, gate=0.05, amp=0.035, decay=40.0, phase=p, detune=d),
    ))
    beds["rule-the-world"] = _stereo(lambda p, d: _mix(
        _seq([261.63, 392.0, 523.25, 392.0, 329.63, 440.0, 587.33, 440.0], period=2.0, step=0.25, dur=0.24, amp=0.085, decay=3.5, detune=d, phase=p),
        _pad([130.81, 196.0, 261.63], amp=0.052, lfo=0.12, detune=d, phase=p),
        _pulse(55.0, period=0.5, gate=0.18, amp=0.11, decay=15.0, phase=p, detune=d),
        _pulse(5400.0, period=0.25, gate=0.035, amp=0.013, decay=70.0, phase=p, detune=d),
    ))
    return beds


SOUNDTRACK_EXPRS: dict[str, tuple[str, str]] = _soundtrack_beds()


def make_soundtrack(mood: str, duration_s: float, out_path: Path) -> Path | None:
    """Create a small synthesized music bed; returns None if mood is none or it fails."""
    if mood == "none" or mood not in SOUNDTRACK_EXPRS:
        return None
    left, right = SOUNDTRACK_EXPRS[mood]
    expr = f"{left}|{right}"
    try:
        ffmpeg.run(
            [
                ffmpeg.MediaBinaries().require_ffmpeg(),
                "-y",
                "-hide_banner",
                "-nostdin",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc='{expr}':s=48000:d={max(1.0, duration_s):.3f}",
                "-c:a",
                "pcm_s16le",
                str(out_path),
            ],
            timeout=180,
        )
    except MediaError as exc:
        log.warning("faceless: soundtrack %s failed (%s); continuing without music", mood, exc.message)
        return None
    return out_path if out_path.is_file() and out_path.stat().st_size > 0 else None


def probe_audio_ms(path: str | Path) -> int:
    """Return the duration of an audio file in ms; reject anything without audio."""
    from twistclip.media import ffmpeg as media_ffmpeg
    from twistclip.domain.errors import MediaError
    from twistclip.media.probe import require_media

    require_media(path)
    proc = media_ffmpeg.ffprobe(
        ["-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        timeout=120,
    )
    try:
        doc = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError as exc:
        raise MediaError("Could not read that audio file.", code="bad_audio_file") from exc
    streams = doc.get("streams") or []
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if audio is None:
        raise MediaError("That file has no audio.", code="bad_audio_file")
    try:
        duration = float((doc.get("format") or {}).get("duration") or audio.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0:
        raise MediaError("That audio file has no length.", code="bad_audio_file")
    return int(round(duration * 1000))


def prepare_custom_soundtrack(source: str | Path, duration_s: float, out_path: Path) -> Path:
    """Turn an uploaded song into a stable music bed: looped, levelled, 48 kHz stereo WAV."""
    from twistclip.domain.errors import MediaError

    src = Path(source)
    if not src.is_file() or src.stat().st_size == 0:
        raise ValidationError(
            "The uploaded music file is missing from disk. Upload it again in Step 3.",
            code="custom_music_missing",
        )
    dur = max(1.0, float(duration_s))
    try:
        ffmpeg.run(
            [
                ffmpeg.MediaBinaries().require_ffmpeg(),
                "-y",
                "-hide_banner",
                "-nostdin",
                "-loglevel",
                "error",
                "-stream_loop",
                "-1",
                "-i",
                str(src),
                "-t",
                f"{dur:.3f}",
                "-vn",
                "-af",
                "loudnorm=I=-23:TP=-2:LRA=11,aresample=48000",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(out_path),
            ],
            timeout=max(180, int(dur * 2) + 120),
        )
    except MediaError as exc:
        raise MediaError(f"Could not use the uploaded music file: {exc.message}", code="custom_music_failed") from exc
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise MediaError("Could not use the uploaded music file.", code="custom_music_failed")
    return out_path


# --------------------------------------------------------------------------- #
# Scene video
# --------------------------------------------------------------------------- #

def scene_filter(*, width: int, height: int, fps: int, duration_s: float, extras: Iterable[str], index: int) -> str:
    """Build the ffmpeg -vf chain for one image scene with optional motion extras."""
    extra_set = set(extras or ())
    zoom_pan = "zoom-pan" in extra_set
    animated = "animated-scenes" in extra_set
    shake = "shake-glitch" in extra_set
    margin = 48
    inner_w = width + margin * 2
    inner_h = height + margin * 2
    frames = max(1, int(round(fps * duration_s)))

    if zoom_pan and animated:
        z = f"1.06+0.08*(in/{frames})+0.025*sin(2*PI*in/{fps * 2.2:.2f})"
        x = f"(iw-iw/zoom)/2+(iw-iw/zoom)*0.40*sin(2*PI*in/{fps * 2.8:.2f})"
        y = f"(ih-ih/zoom)/2+(ih-ih/zoom)*0.32*cos(2*PI*in/{fps * 3.1:.2f})"
    elif zoom_pan:
        if index % 2 == 0:
            x = f"(iw-iw/zoom)*in/{frames}"
        else:
            x = f"(iw-iw/zoom)*(1-in/{frames})"
        z = f"1.05+0.12*in/{frames}"
        y = "(ih-ih/zoom)/2"
    elif animated:
        z = f"1.07+0.04*sin(2*PI*in/{fps * 2.4:.2f})"
        x = f"(iw-iw/zoom)*(0.5+0.40*sin(2*PI*in/{fps * 3.0:.2f}))"
        y = f"(ih-ih/zoom)*(0.5+0.34*cos(2*PI*in/{fps * 2.6:.2f}))"
    else:
        z = f"min(1.0+0.04*in/{frames},1.05)"
        x = "(iw-iw/zoom)/2"
        y = "(ih-ih/zoom)/2"

    if shake:
        crop_x = f"{margin}+if(lt(mod(t,3.1),0.22),12*sin(t*95)+6*sin(t*151),0)"
        crop_y = f"{margin}+if(lt(mod(t,3.1),0.22),9*cos(t*83),0)"
    else:
        crop_x = str(margin)
        crop_y = str(margin)

    chain = [
        f"scale={inner_w}:{inner_h}:force_original_aspect_ratio=increase:flags=lanczos",
        f"crop={inner_w}:{inner_h}",
        f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={inner_w}x{inner_h}:fps={fps}",
        f"crop={width}:{height}:'{crop_x}':'{crop_y}'",
        "setsar=1",
    ]
    if shake:
        chain += [
            "rgbashift=rh=8:bh=-6:edge=wrap:enable='lt(mod(t,3.1),0.20)'",
            "noise=alls=14:allf=t:enable='lt(mod(t,3.1),0.20)'",
        ]
    chain.append("format=yuv420p")
    return ",".join(chain)


def render_scene_video(
    image_path: str | Path,
    out_path: str | Path,
    *,
    width: int,
    height: int,
    duration_ms: int,
    extras: Iterable[str],
    index: int,
    fps: int = 30,
) -> None:
    duration_s = max(0.5, duration_ms / 1000.0)
    vf = scene_filter(width=width, height=height, fps=fps, duration_s=duration_s, extras=extras, index=index)
    argv = [
        ffmpeg.MediaBinaries().require_ffmpeg(),
        "-y",
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-loop",
        "1",
        "-framerate",
        str(fps),
        "-t",
        f"{duration_s:.3f}",
        "-i",
        str(image_path),
        "-vf",
        vf,
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-t",
        f"{duration_s:.3f}",
        str(out_path),
    ]
    ffmpeg.run(argv, timeout=240)
    if not Path(out_path).is_file() or Path(out_path).stat().st_size == 0:
        raise MediaError(f"ffmpeg produced no video for scene {index + 1}.", code="scene_render_failed")


def cast_scenes(scenes: list[dict[str, Any]], spec: dict[str, Any]) -> None:
    """Decide what the stickman does in every scene, when the look has one."""
    if _entry(VISUAL_LOOKS, spec["look"]).get("comic") != "hero":
        for scene in scenes:
            scene.pop("act", None)
        return
    used: list[str] = []
    for i, scene in enumerate(scenes):
        scene["act"] = comic.choose_act(scene.get("act"), scene["narration"], i, used)
        used.append(scene["act"])


def film_scene(scene: dict[str, Any], image_path: str | Path, spec: dict[str, Any], *, width: int, height: int, duration_ms: int, index: int, fps: int, cfg: Any) -> None:
    """Turn one picture into the moving scene, in the way its look asks for."""
    kind = _entry(VISUAL_LOOKS, spec["look"]).get("comic")
    # Comic videos from before this look was redrawn have the stickman inside the picture.
    if not kind or (kind == "hero" and not scene.get("act")):
        render_scene_video(
            image_path, scene["scene_path"], width=width, height=height, duration_ms=duration_ms, extras=spec["extras"], index=index, fps=fps,
        )
        return
    comic.render_scene(
        image_path, scene["scene_path"], width=width, height=height, duration_ms=duration_ms, extras=spec["extras"], index=index, fps=fps,
        act=scene.get("act"), creepy=kind == "creepy",
    )
    if kind == "hero":  # the painted place alone would be a dull cover
        name = f"comic-still-{uuid.uuid4().hex[:16]}.jpg"
        comic.still(scene["scene_path"], cfg.data_dir / "images" / name)
        scene["still"] = name


def _show_still(scene: dict[str, Any]) -> None:
    if name := scene.pop("still", None):
        scene["image_url"] = f"/api/v1/faceless/image/{name}"


def _scene_picture(scene: dict[str, Any]) -> str:
    return str(scene.get("still") or scene["image"]["filename"])


# --------------------------------------------------------------------------- #
# Final assembly
# --------------------------------------------------------------------------- #

def build_caption_file(
    words: list[Word],
    *,
    caption_style: str,
    ratio: str,
    width: int,
    height: int,
    workdir: Path,
) -> tuple[Path, cap.CaptionPlan]:
    style = _entry(CAPTION_STYLES, caption_style)
    template = str(style.get("template") or caption_style)
    safe = ("tiktok",) if ratio == "9:16" else ()
    plan = cap.build_caption_plan(
        words,
        template=template,
        play_w=width,
        play_h=height,
        safe_areas=safe,
    )
    target = workdir / "captions.ass"
    target.write_text(cap.build_ass(plan), encoding="utf-8")
    return target, plan


def assemble_video(
    *,
    workdir: Path,
    scene_files: list[Path],
    voice_files: list[tuple[Path, int]],
    ass_file: Path,
    music_file: Path | None,
    total_ms: int,
    out_path: Path,
    fps: int = 30,
    on_progress: Callable[[float, str], None] | None = None,
) -> None:
    """Concatenate scene clips, burn captions, mix voiceover + music into one MP4."""
    concat_list = workdir / "scenes.txt"
    concat_list.write_text(
        "\n".join(f"file '{scene.name}'" for scene in scene_files) + "\n",
        encoding="utf-8",
    )
    silent = workdir / "silent.mp4"
    ffmpeg.run(
        [
            ffmpeg.MediaBinaries().require_ffmpeg(),
            "-y",
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_list.name,
            "-c",
            "copy",
            silent.name,
        ],
        cwd=workdir,
        timeout=180,
    )

    total_s = max(0.5, total_ms / 1000.0)
    inputs = ["-i", silent.name]
    for voice, _offset in voice_files:
        inputs += ["-i", voice.name]
    music_idx: int | None = None
    if music_file is not None and music_file.is_file():
        music_idx = 1 + len(voice_files)
        inputs += ["-stream_loop", "-1", "-i", music_file.name]

    parts: list[str] = [f"[0:v]ass={ass_file.name}[vout]"]
    voice_labels: list[str] = []
    for n, (_voice, offset) in enumerate(voice_files):
        idx = 1 + n
        delay = max(0, int(offset))
        parts.append(f"[{idx}:a]aresample=48000,adelay={delay}:all=1[a{n}]")
        voice_labels.append(f"[a{n}]")
    if len(voice_labels) == 1:
        parts.append(f"{voice_labels[0]}apad[narr]")
    else:
        parts.append(
            f"{''.join(voice_labels)}amix=inputs={len(voice_labels)}:duration=longest:normalize=0,apad[narr]"
        )

    if music_idx is not None:
        fade_out_start = max(0.0, total_s - 1.4)
        parts.append(
            f"[{music_idx}:a]aresample=48000,volume=0.55,atrim=0:{total_s:.3f},"
            f"afade=t=in:st=0:d=0.7,afade=t=out:st={fade_out_start:.3f}:d=1.4[mus]"
        )
        parts.append(
            f"[narr][mus]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95,"
            f"atrim=0:{total_s:.3f}[aout]"
        )
    else:
        parts.append(f"[narr]alimiter=limit=0.95,atrim=0:{total_s:.3f}[aout]")

    argv = [
        ffmpeg.MediaBinaries().require_ffmpeg(),
        "-y",
        "-hide_banner",
        "-nostdin",
        *inputs,
        "-filter_complex",
        ";".join(parts),
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        "-t",
        f"{total_s:.3f}",
        str(out_path),
    ]
    last = [-1.0]

    def progress(frac: float, message: str) -> None:
        if on_progress is None:
            return
        if frac >= 1.0 or frac - last[0] >= 0.02:
            last[0] = frac
            on_progress(frac, message)

    ffmpeg.run_with_progress(
        argv,
        total_ms=total_ms,
        on_progress=progress,
        timeout=max(300.0, total_s * 5.0 + 120.0),
        cwd=workdir,
    )


# --------------------------------------------------------------------------- #
# Scene-level regeneration
# --------------------------------------------------------------------------- #


def _assemble_from_result(video_id: str, spec: dict[str, Any], cfg: Any, result: dict[str, Any]) -> dict[str, Any]:
    """Re-run only the final assembly from persisted intermediate files."""
    from twistclip.media import probe

    workdir = Path(result.get("work_dir") or (cfg.renders_dir / "faceless" / video_id / "work"))
    workdir.mkdir(parents=True, exist_ok=True)
    scenes = result.get("scenes") or []
    width, height = canvas_size(spec["ratio"], spec["short_side"])
    fps = 30
    scene_files = [Path(s["scene_path"]) for s in scenes]
    voice_files = [(Path(s["voice_path"]), int(s.get("voice_start_ms") or 0)) for s in scenes]
    ass_file = Path(result.get("ass_path") or (workdir / "captions.ass"))
    music_path = result.get("music_path")
    music_file = Path(music_path) if music_path else None
    total_ms = int(result.get("total_ms") or 0)
    out_dir = cfg.renders_dir / "faceless"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{video_id}.mp4"
    assemble_video(
        workdir=workdir,
        scene_files=scene_files,
        voice_files=voice_files,
        ass_file=ass_file,
        music_file=music_file,
        total_ms=total_ms,
        out_path=out_path,
        fps=fps,
        on_progress=None,
    )
    meta = probe.probe(out_path)
    actual_ms = meta["duration_ms"]
    result["video_path"] = str(out_path)
    result["bytes"] = out_path.stat().st_size
    result["duration_ms"] = actual_ms
    result["width"] = meta["width"]
    result["height"] = meta["height"]
    result["fps"] = meta["fps"]
    return result


def regenerate_scene_image(
    video_id: str,
    index: int,
    *,
    prompt: str | None = None,
    cfg: Any = None,
) -> dict[str, Any]:
    """Regenerate one scene's image and re-assemble the video."""
    cfg = cfg or settings.get()
    cfg.ensure_dirs()
    video = repo.get_faceless_video(video_id)
    if video is None:
        raise NotFound("The faceless video record no longer exists.", code="faceless_video_not_found")
    spec = normalize_spec(video.spec, strict_schedule=False)
    result = dict(video.result or {})
    scenes = list(result.get("scenes") or [])
    if index < 0 or index >= len(scenes):
        raise ValidationError("Scene index out of range.", code="bad_scene_index")
    width, height = canvas_size(spec["ratio"], spec["short_side"])
    scene = scenes[index]
    if prompt:
        cleaned = _clean(prompt, 400)
        if cleaned:
            scene["image_prompt"] = cleaned
    if not scene.get("act"):
        cast_scenes([scene], spec)
    full_prompt = scene_image_prompt(scene["image_prompt"], spec)
    image = generate_scene_image(full_prompt, width=width, height=height, cfg=cfg)
    scene["image_filename"] = image["filename"]
    scene["image_url"] = image["url"]
    scene["prompt_full"] = full_prompt
    # re-render that scene's clip
    workdir = Path(result.get("work_dir") or (cfg.renders_dir / "faceless" / video_id / "work"))
    workdir.mkdir(parents=True, exist_ok=True)
    scene_path = workdir / f"scene-{index:02d}.mp4"
    scene["scene_path"] = str(scene_path)
    film_scene(
        scene,
        image["path"],
        spec,
        width=width,
        height=height,
        duration_ms=int(scene["end_ms"]) - int(scene["start_ms"]),
        index=index,
        fps=30,
        cfg=cfg,
    )
    _show_still(scene)
    if index == 0 and scene.get("act"):
        result["poster_url"] = scene["image_url"]
    result["scenes"] = scenes
    result = _assemble_from_result(video_id, spec, cfg, result)
    repo.update_faceless_video(video_id, result=result, updated_at=db.now_ms())
    return result


def regenerate_scene_voice(
    video_id: str,
    index: int,
    *,
    cfg: Any = None,
) -> dict[str, Any]:
    """Regenerate one scene's voiceover, recompute timings, and re-assemble."""
    cfg = cfg or settings.get()
    cfg.ensure_dirs()
    video = repo.get_faceless_video(video_id)
    if video is None:
        raise NotFound("The faceless video record no longer exists.", code="faceless_video_not_found")
    spec = normalize_spec(video.spec, strict_schedule=False)
    result = dict(video.result or {})
    scenes = [dict(s) for s in (result.get("scenes") or [])]
    if index < 0 or index >= len(scenes):
        raise ValidationError("Scene index out of range.", code="bad_scene_index")
    lead_ms = 350
    tail_ms = 500
    fps = 30
    frame_ms = 1000.0 / fps
    workdir = Path(result.get("work_dir") or (cfg.renders_dir / "faceless" / video_id / "work"))
    workdir.mkdir(parents=True, exist_ok=True)
    # regenerate only the target voice
    new_voice_path, _provider = generate_voiceover(
        scenes[index]["narration"],
        voice=spec["voice"],
        workdir=workdir,
        index=index,
        cfg=cfg,
    )
    new_audio_ms = audio_duration_ms(new_voice_path)
    if new_audio_ms <= 0:
        new_audio_ms = max(1500, int(len(scenes[index]["narration"].split()) / 2.6 * 1000))
    # rebuild timeline
    cursor = 0
    voice_files: list[tuple[Path, int]] = []
    for i, scene in enumerate(scenes):
        if i == index:
            audio_ms = new_audio_ms
            voice_path = new_voice_path
        else:
            audio_ms = int(scene.get("audio_ms") or 0)
            if audio_ms <= 0:
                audio_ms = max(1500, int(len(scene["narration"].split()) / 2.6 * 1000))
            voice_path = Path(scene["voice_path"])
        raw_ms = max(lead_ms + audio_ms + tail_ms, _min_scene_ms(spec))
        frames = max(1, int(math.ceil(raw_ms / frame_ms)))
        scene_ms = int(round(frames * frame_ms))
        voice_start = cursor + lead_ms
        scenes[i]["start_ms"] = cursor
        scenes[i]["end_ms"] = cursor + scene_ms
        scenes[i]["audio_ms"] = audio_ms
        scenes[i]["voice_start_ms"] = voice_start
        scenes[i]["voice_path"] = str(voice_path)
        voice_files.append((voice_path, voice_start))
        cursor += scene_ms
    result["total_ms"] = cursor
    # re-render all scene clips (durations may have shifted)
    width, height = canvas_size(spec["ratio"], spec["short_side"])
    for i, scene in enumerate(scenes):
        image_path = None
        # find image path from stored filename
        img_name = scene.get("image_filename")
        # images live in data/images
        if img_name:
            image_path = cfg.data_dir / "images" / img_name
        if image_path is None or not Path(image_path).is_file():
            raise ValidationError("Scene image is missing; regenerate the image first.", code="image_missing")
        scene_path = workdir / f"scene-{i:02d}.mp4"
        scene["scene_path"] = str(scene_path)
        film_scene(
            scene,
            image_path,
            spec,
            width=width,
            height=height,
            duration_ms=int(scene["end_ms"]) - int(scene["start_ms"]),
            index=i,
            fps=30,
            cfg=cfg,
        )
        _show_still(scene)
    result["scenes"] = scenes
    result = _assemble_from_result(video_id, spec, cfg, result)
    repo.update_faceless_video(video_id, result=result, updated_at=db.now_ms())
    return result


# --------------------------------------------------------------------------- #
# Scheduling (optional, needs a connected account)
# --------------------------------------------------------------------------- #

def schedule_video(spec: dict[str, Any], out_path: Path, cfg: Any) -> dict[str, Any]:
    mode = spec.get("schedule_mode", "draft")
    at = spec.get("schedule_at")
    integration_ids = spec.get("integration_ids") or []
    info: dict[str, Any] = {
        "mode": mode,
        "at": at,
        "posted": False,
        "error": None,
        "integration_ids": list(integration_ids),
    }
    if mode in ("now", "schedule") and integration_ids:
        try:
            from twistclip.publish import accounts

            if not accounts.available():
                raise RuntimeError("No account is connected. Open Social profiles and connect one.")
            date = None
            if mode == "schedule":
                if not at:
                    raise RuntimeError("A schedule date is required.")
                date = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(int(at) / 1000))
            response = accounts.publish(
                out_path,
                account_ids=[str(x) for x in integration_ids],
                content=f"{spec.get('name') or spec.get('topic')} #shorts #faceless",
                title=str(spec.get("name") or spec.get("topic") or ""),
                when=mode,
                date=date,
            )
            info["posted"] = True
            info["note"] = " ".join(d["note"] for d in response["direct"])
        except Exception as exc:  # noqa: BLE001 - a scheduling failure must not lose the video
            info["error"] = str(exc)
    elif mode == "schedule" and not integration_ids:
        info["note"] = (
            "Saved locally. Connect an account on the Social profiles page to auto-post at the scheduled time."
        )
    elif mode == "now" and not integration_ids:
        info["note"] = "Saved locally. Pick a connected account to publish automatically."
    return info


# --------------------------------------------------------------------------- #
# Job orchestration
# --------------------------------------------------------------------------- #

def _speak_plan(
    scenes: list[dict[str, Any]],
    *,
    spec: dict[str, Any],
    cfg: Any,
    workdir: Path,
    on_stage: Callable[[str, float, str], None],
) -> tuple[list[dict[str, Any]], list[Word], list[tuple[Path, int]], int]:
    """Generate one voice clip per scene and compute the timeline."""
    lead_ms = 350
    tail_ms = 500
    fps = 30
    frame_ms = 1000.0 / fps
    spoken: list[dict[str, Any]] = []
    words: list[Word] = []
    voice_files: list[tuple[Path, int]] = []
    cursor = 0
    total = len(scenes)
    # Generate voiceovers in parallel (each is an independent network/subprocess call).
    voice_results: list[tuple[Path, str] | None] = [None] * total
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(total, 2)) as pool:
        futures = {
            pool.submit(
                generate_voiceover,
                scene["narration"],
                voice=spec["voice"],
                workdir=workdir,
                index=i,
                cfg=cfg,
            ): i
            for i, scene in enumerate(scenes)
        }
        done = 0
        for fut in concurrent.futures.as_completed(futures):
            i = futures[fut]
            voice_results[i] = fut.result()
            done += 1
            on_stage("voice", 0.46 + 0.12 * (done / max(1, total)), f"Voiceover scene {done} of {total}")
    for i, scene in enumerate(scenes):
        voice_path, provider = voice_results[i]  # type: ignore[misc]
        audio_ms = audio_duration_ms(voice_path)
        if audio_ms <= 0:
            # Estimate from the narration so a probe hiccup does not collapse the scene.
            audio_ms = max(1500, int(len(scene["narration"].split()) / 2.6 * 1000))
        raw_ms = max(lead_ms + audio_ms + tail_ms, _min_scene_ms(spec))
        frames = max(1, int(math.ceil(raw_ms / frame_ms)))
        scene_ms = int(round(frames * frame_ms))
        voice_start = cursor + lead_ms
        words.extend(word_timings(scene["narration"], voice_start, voice_start + audio_ms))
        spoken.append(
            {
                "start_ms": cursor,
                "end_ms": cursor + scene_ms,
                "audio_ms": audio_ms,
                "voice_start_ms": voice_start,
                "voice_provider": provider,
                "voice_path": voice_path,
            }
        )
        voice_files.append((voice_path, voice_start))
        cursor += scene_ms
    return spoken, words, voice_files, cursor


def run_faceless_regen_job(
    payload: dict[str, Any],
    *,
    on_stage: Callable[[str, float, str], None],
) -> dict[str, Any]:
    """Regenerate one scene's image or voiceover as a background job."""
    video_id = str(payload.get("video_id") or "")
    kind = str(payload.get("type") or "image")
    index = int(payload.get("index") or 0)
    prompt = payload.get("prompt")
    video = repo.get_faceless_video(video_id)
    if video is None:
        raise NotFound("The faceless video record no longer exists.", code="faceless_video_not_found")
    cfg = settings.get()
    cfg.ensure_dirs()
    repo.update_faceless_video(video_id, status="running", updated_at=db.now_ms())
    on_stage("regen", 0.1, f"Regenerating scene {index + 1}")
    try:
        if kind == "voice":
            result = regenerate_scene_voice(video_id, index, cfg=cfg)
        else:
            result = regenerate_scene_image(video_id, index, prompt=prompt, cfg=cfg)
        repo.update_faceless_video(
            video_id,
            status="done",
            video_path=result.get("video_path"),
            result=result,
            updated_at=db.now_ms(),
        )
        on_stage("done", 1.0, "Done")
        return result
    except Exception as exc:  # noqa: BLE001
        repo.update_faceless_video(
            video_id,
            status="failed",
            result={"error": getattr(exc, "message", str(exc)), "code": getattr(exc, "code", "regen_failed")},
            updated_at=db.now_ms(),
        )
        raise


def run_faceless_job(
    payload: dict[str, Any],
    *,
    on_stage: Callable[[str, float, str], None],
) -> dict[str, Any]:
    """Execute one queued faceless-video job and persist its result."""
    video_id = str(payload.get("video_id") or "")
    video = repo.get_faceless_video(video_id)
    if video is None:
        raise NotFound("The faceless video record no longer exists.", code="faceless_video_not_found")
    spec = normalize_spec(video.spec, strict_schedule=False)
    cfg = settings.get()
    cfg.ensure_dirs()
    repo.update_faceless_video(video_id, status="running", updated_at=db.now_ms())
    workdir = cfg.renders_dir / "faceless" / video_id / "work"
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        result = _produce(video_id, spec, cfg, workdir, on_stage)
        repo.update_faceless_video(
            video_id,
            status="done",
            title=result["title"],
            video_path=result["video_path"],
            result=result,
            updated_at=db.now_ms(),
        )
        return result
    except Exception as exc:  # noqa: BLE001 - record the failure before the runner marks the job
        repo.update_faceless_video(
            video_id,
            status="failed",
            result={
                "error": getattr(exc, "message", str(exc)),
                "code": getattr(exc, "code", "faceless_failed"),
            },
            updated_at=db.now_ms(),
        )
        raise
    # Keep the work directory so individual scenes can be regenerated later.


def _produce(
    video_id: str,
    spec: dict[str, Any],
    cfg: Any,
    workdir: Path,
    on_stage: Callable[[str, float, str], None],
) -> dict[str, Any]:
    width, height = canvas_size(spec["ratio"], spec["short_side"])
    fps = 30
    look = _entry(VISUAL_LOOKS, spec["look"])
    caption_style = _entry(CAPTION_STYLES, spec["caption_style"])
    language = _entry(LANGUAGES, spec["language"])
    voice = _entry(VOICES, spec["voice"])

    on_stage("script", 0.04, "Writing the faceless script")
    script = generate_script(spec, cfg)
    scenes: list[dict[str, Any]] = [dict(s) for s in script["scenes"]]
    title = str(spec.get("name") or script.get("title") or spec["topic"]).strip()[:80]
    total = len(scenes)
    cast_scenes(scenes, spec)

    # Scene images (parallel: each image is an independent network call)
    image_prompts = [scene_image_prompt(s["image_prompt"], spec) for s in scenes]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(total, 4)) as pool:
        futures = {
            pool.submit(generate_scene_image, p, width=width, height=height, cfg=cfg): i
            for i, p in enumerate(image_prompts)
        }
        done = 0
        for fut in concurrent.futures.as_completed(futures):
            i = futures[fut]
            image = fut.result()
            scenes[i]["image"] = image
            scenes[i]["prompt_full"] = image_prompts[i]
            done += 1
            on_stage("visuals", 0.10 + 0.32 * (done / max(1, total)), f"Generating visual {done} of {total}")

    # Voiceover + timeline
    spoken, words, voice_files, total_ms = _speak_plan(
        scenes, spec=spec, cfg=cfg, workdir=workdir, on_stage=on_stage
    )

    # Per-scene video clips (parallel: each scene renders independently)
    scene_files: list[Path | None] = [None] * total
    for i, (scene, timing) in enumerate(zip(scenes, spoken)):
        scene["start_ms"] = timing["start_ms"]
        scene["end_ms"] = timing["end_ms"]
        scene["audio_ms"] = timing["audio_ms"]
        scene["voice_start_ms"] = timing["voice_start_ms"]
        scene["voice_provider"] = timing["voice_provider"]
        scene["voice_path"] = str(timing["voice_path"])
        scene["scene_path"] = str(workdir / f"scene-{i:02d}.mp4")
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(total, 4)) as pool:
        futures = {}
        for i, (scene, timing) in enumerate(zip(scenes, spoken)):
            scene_path = workdir / f"scene-{i:02d}.mp4"
            futures[pool.submit(
                film_scene,
                scene,
                scene["image"]["path"],
                spec,
                width=width,
                height=height,
                duration_ms=timing["end_ms"] - timing["start_ms"],
                index=i,
                fps=fps,
                cfg=cfg,
            )] = (i, scene_path)
        done = 0
        for fut in concurrent.futures.as_completed(futures):
            i, scene_path = futures[fut]
            fut.result()
            scene_files[i] = scene_path
            done += 1
            on_stage("scenes", 0.59 + 0.25 * (done / max(1, total)), f"Animating scene {done} of {total}")
    scene_files = [p for p in scene_files if p is not None]

    # Captions
    on_stage("captions", 0.86, "Styling captions")
    video = repo.get_faceless_video(video_id)
    hidden = spec["caption_style"] == NO_CAPTIONS_ID or (
        video is not None and branding.captions_hidden(repo.get_brand_kit(video.workspace_id))
    )
    ass_file, caption_plan = build_caption_file(
        [] if hidden else words,
        caption_style=spec["caption_style"],
        ratio=spec["ratio"],
        width=width,
        height=height,
        workdir=workdir,
    )

    # Soundtrack
    on_stage("soundtrack", 0.89, "Building the soundtrack")
    if spec.get("soundtrack") == CUSTOM_SOUNDTRACK_ID:
        music_file = prepare_custom_soundtrack(
            cfg.data_dir / "music" / str(spec.get("soundtrack_file") or ""),
            total_ms / 1000.0,
            workdir / "music.wav",
        )
    else:
        music_file = make_soundtrack(spec["soundtrack"], total_ms / 1000.0, workdir / "music.wav")

    # Final assembly
    on_stage("assemble", 0.92, "Rendering the final faceless video")
    out_dir = cfg.renders_dir / "faceless"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{video_id}.mp4"
    last_frac = [-1.0]

    def on_render(frac: float, message: str) -> None:
        if frac - last_frac[0] >= 0.02 or frac >= 1.0:
            last_frac[0] = frac
            on_stage("assemble", 0.92 + 0.07 * max(0.0, min(1.0, frac)), message or "Rendering the final faceless video")

    assemble_video(
        workdir=workdir,
        scene_files=scene_files,
        voice_files=voice_files,
        ass_file=ass_file,
        music_file=music_file,
        total_ms=total_ms,
        out_path=out_path,
        fps=fps,
        on_progress=on_render,
    )

    meta = probe.probe(out_path)
    actual_ms = meta["duration_ms"]
    if actual_ms <= 0:
        raise MediaError("The rendered faceless video has no duration.", code="render_failed")
    if abs(actual_ms - total_ms) > max(1500, total_ms * 0.3):
        raise MediaError(
            f"The faceless video is {actual_ms / 1000:.1f}s but {total_ms / 1000:.1f}s was planned.",
            code="render_duration_mismatch",
            detail={"expected_ms": total_ms, "actual_ms": actual_ms},
        )

    schedule = schedule_video(spec, out_path, cfg)
    poster = _scene_picture(scenes[0]) if scenes else None
    result = {
        "work_dir": str(workdir),
        "ass_path": str(ass_file),
        "music_path": str(music_file) if music_file else None,
        "total_ms": total_ms,
        "video_id": video_id,
        "title": title,
        "topic": spec["topic"],
        "status": "done",
        "video_path": str(out_path),
        "url": f"/api/v1/faceless/videos/{video_id}/file",
        "poster_url": f"/api/v1/faceless/image/{poster}" if poster else None,
        "bytes": out_path.stat().st_size,
        "duration_ms": actual_ms,
        "width": meta["width"],
        "height": meta["height"],
        "fps": meta["fps"],
        "ratio": spec["ratio"],
        "extras": list(spec["extras"]),
        "scenes": [
            {
                "narration": scene["narration"],
                "image_prompt": scene["image_prompt"],
                "prompt_full": scene["prompt_full"],
                "image_filename": scene["image"]["filename"],
                "image_url": f"/api/v1/faceless/image/{_scene_picture(scene)}",
                "act": scene.get("act"),
                "start_ms": scene["start_ms"],
                "end_ms": scene["end_ms"],
                "audio_ms": scene["audio_ms"],
                "voice_start_ms": scene["voice_start_ms"],
                "voice_path": scene["voice_path"],
                "scene_path": scene["scene_path"],
            }
            for scene in scenes
        ],
        "captions": {
            "style": caption_style["label"],
            "style_id": spec["caption_style"],
            "template": caption_plan.template,
            "cues": len(caption_plan.cues),
            "preview": [
                re.sub(r"\{[^}]*\}", "", cue.text).replace("\\N", " ")
                for cue in caption_plan.cues[:6]
            ],
        },
        "voice": {"id": spec["voice"], "label": voice.get("label", spec["voice"])},
        "language": {"id": spec["language"], "label": language.get("label", spec["language"])},
        "look": {"id": spec["look"], "label": look.get("label", spec["look"])},
        "soundtrack": spec["soundtrack"],
        "soundtrack_name": spec.get("soundtrack_name") or "",
        "script_source": script.get("source", "template"),
        "schedule": schedule,
    }
    return result
