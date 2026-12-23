"""The logo that renders use when the brand kit has no logo file of its own.

The PNG is bundled with the package: a white circle with the black play mark and
wave, and the website's address under it. tools/make_logo_png.py draws it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from twistclip import settings
from twistclip.domain.models import BumperSpec

DEFAULT_LOGO_PATH = Path(__file__).resolve().parent.parent / "assets" / "logo-site.png"
# The address is wider than the round mark. The mark itself keeps the size it is set to.
DEFAULT_LOGO_WIDTH = 1.6


def default_logo() -> str | None:
    """Full path to the bundled logo, or None when the file is missing."""
    return str(DEFAULT_LOGO_PATH) if DEFAULT_LOGO_PATH.is_file() else None


def logo_asset(brand: Any | None) -> str | None:
    """The uploaded brand logo when it exists on disk, else the bundled logo."""
    own = getattr(brand, "logo_path", None) if brand is not None else None
    if own and Path(own).is_file():
        return str(own)
    return default_logo()


# The watermark size slider runs over this range; 1 is the normal size.
WM_SIZE_MIN = 0.5
WM_SIZE_MAX = 4.0


def _extras(brand: Any | None) -> dict[str, Any]:
    return (getattr(brand, "extras", None) or {}) if brand is not None else {}


def _own_logo(brand: Any | None) -> bool:
    own = getattr(brand, "logo_path", None) if brand is not None else None
    return bool(own and Path(own).is_file())


def _own_text(brand: Any | None) -> str:
    return str(getattr(brand, "watermark_text", None) or "").strip() if brand is not None else ""


def wm_size(extras: dict[str, Any] | None) -> float:
    """The watermark size multiplier, kept inside a range that still fits a frame."""
    try:
        value = float((extras or {}).get("wm_size") or 1.0)
    except (TypeError, ValueError):
        return 1.0
    if value != value:  # NaN
        return 1.0
    return max(WM_SIZE_MIN, min(WM_SIZE_MAX, value))


def captions_hidden(brand: Any | None) -> bool:
    """True when the brand kit hides the spoken-word captions on every video."""
    return bool(_extras(brand).get("hide_captions"))


def watermark_text(brand: Any | None, *, plan_watermark: bool = False) -> str | None:
    """The text to burn in as the watermark, or None.

    Text the person typed shows on every plan, unless they chose the logo as the
    watermark. The TWISTCLIP text is only the fallback for a plan that requires a
    watermark when there is no logo file to stamp.
    """
    if _extras(brand).get("wm_use_logo") and logo_asset(brand):
        return None
    own = _own_text(brand)
    if own:
        return own
    return "TWISTCLIP" if plan_watermark and not logo_asset(brand) else None


def logo_is_watermark(brand: Any | None) -> bool:
    """True when the logo sits in the watermark's place and follows its settings."""
    return bool(_extras(brand).get("wm_use_logo")) or not _own_logo(brand)


def stamped_logo(brand: Any | None) -> str | None:
    """The logo a render draws. Your own watermark text replaces the bundled logo."""
    if not _own_logo(brand) and not _extras(brand).get("wm_use_logo") and _own_text(brand):
        return None
    return logo_asset(brand)


def shows_app_logo(brand: Any | None) -> bool:
    """True when videos carry TwistClip's own logo, not one the person added."""
    return stamped_logo(brand) is not None and not _own_logo(brand)


def stamped_logo_scale(brand: Any | None) -> float:
    """Logo width as a share of the frame width."""
    try:
        scale = float(getattr(brand, "logo_scale", None) or 0.12)
    except (TypeError, ValueError):
        scale = 0.12
    if logo_is_watermark(brand):
        scale *= wm_size(_extras(brand))
    if not _own_logo(brand):
        scale *= DEFAULT_LOGO_WIDTH
    return max(0.01, min(1.0, scale))


def corner(position: Any) -> str:
    """The logo corner that matches a watermark position."""
    return {
        "bottom-right": "bottom-right",
        "bottom-left": "bottom-left",
        "top-right": "top-right",
        "top-left": "top-left",
        "center": "center",
        "bottom": "bottom-right",
        "top": "top-right",
        "bottom-center": "bottom-right",
        "top-center": "top-right",
    }.get(str(position or ""), "bottom-right")


def stamped_logo_position(brand: Any | None) -> str:
    if logo_is_watermark(brand):
        return corner(_extras(brand).get("wm_position"))
    return str(getattr(brand, "logo_position", None) or "top-right")


def bumper(brand: Any | None, kind: str) -> BumperSpec | None:
    """The saved ``intro`` or ``outro``, or None when unset or gone from disk."""
    saved = _extras(brand).get(kind)
    if not isinstance(saved, dict) or not saved.get("file"):
        return None
    # Only the name is stored, so a brand kit can never point outside the assets folder.
    path = settings.get().assets_dir / Path(str(saved["file"])).name
    try:
        duration_ms = int(saved.get("duration_ms") or 0)
    except (TypeError, ValueError):
        return None
    if duration_ms <= 0 or not path.is_file():
        return None
    return BumperSpec(path=str(path), duration_ms=duration_ms, has_audio=bool(saved.get("has_audio")))
