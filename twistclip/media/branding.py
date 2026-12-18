"""The logo that renders use when the brand kit has no logo file of its own.

The PNG is bundled with the package: a white circle with the black play mark and
wave. It is drawn by tools/make_logo_png.py from the supplied logo file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

DEFAULT_LOGO_PATH = Path(__file__).resolve().parent.parent / "assets" / "logo.png"


def default_logo() -> str | None:
    """Full path to the bundled logo, or None when the file is missing."""
    return str(DEFAULT_LOGO_PATH) if DEFAULT_LOGO_PATH.is_file() else None


def logo_asset(brand: Any | None) -> str | None:
    """The uploaded brand logo when it exists on disk, else the bundled logo."""
    own = getattr(brand, "logo_path", None) if brand is not None else None
    if own and Path(own).is_file():
        return str(own)
    return default_logo()
