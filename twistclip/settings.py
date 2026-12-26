"""Process-wide configuration: saved values first, then the environment.

Paths and external binaries are still resolved here so no module guesses. A
missing binary is a startup diagnosis (``cli doctor``), not a mid-render
surprise.

API keys and model names are also saved here, in ``<data_dir>/settings.json``,
the same way the reference stores them: a small JSON file next to the database,
readable only by the user, never echoed back to the browser. On Windows every
secret is encrypted with DPAPI, so the file holds ciphertext, not the key.
Precedence is saved value > environment variable > default, so a key typed in
the app wins over an old shell variable.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _first_existing(*candidates: str | None) -> str | None:
    for c in candidates:
        if not c:
            continue
        p = Path(c)
        if p.is_file():
            return str(p)
        found = shutil.which(c)
        if found:
            return found
    return None


def _portable_ffmpeg(name: str) -> str | None:
    """Find an unpacked Windows ffmpeg build installed under the user's profile."""
    if sys.platform != "win32":
        return None
    local = os.environ.get("LOCALAPPDATA")
    roots = [Path(local) / "Programs" / "ffmpeg"] if local else []
    if local:
        roots.append(Path(local) / "Microsoft" / "WinGet" / "Links")
    for root in roots:
        if not root.is_dir():
            continue
        direct = root / name
        if direct.is_file():
            return str(direct)
        for hit in sorted(root.glob(f"*/bin/{name}")) + sorted(root.glob(f"*/{name}")):
            if hit.is_file():
                return str(hit)
    return None


def _default_ffmpeg() -> str | None:
    env = os.environ.get("TWISTCLIP_FFMPEG")
    names = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    return _first_existing(
        env,
        names,
        _portable_ffmpeg(names),
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        "/usr/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/opt/homebrew/bin/ffmpeg",
    )


def _default_ffprobe() -> str | None:
    env = os.environ.get("TWISTCLIP_FFPROBE")
    names = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
    return _first_existing(
        env,
        names,
        _portable_ffmpeg(names),
        r"C:\ffmpeg\bin\ffprobe.exe",
        r"C:\Program Files\ffmpeg\bin\ffprobe.exe",
        "/usr/bin/ffprobe",
        "/usr/local/bin/ffprobe",
        "/opt/homebrew/bin/ffprobe",
    )


def _data_dir() -> Path:
    env = os.environ.get("TWISTCLIP_DATA")
    if env:
        return Path(env).expanduser().resolve()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "TWISTCLIP"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "TWISTCLIP"
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "twistclip"


# --------------------------------------------------------------------------- #
# Values the person saved in the app
# --------------------------------------------------------------------------- #

# key: (kind, default, environment variable)
#   secret  an API key, never sent back to the browser
#   url     an API endpoint, https only
#   model   a model name; blank means "choose automatically"
#   list    names the app itself puts in order, as JSON
#   token   a sign-in the app itself keeps, encrypted like a secret, never typed in or shown
SAVED_SCHEMA: dict[str, tuple[str, str, str | None]] = {
    "groq_key": ("secret", "", "GROQ_API_KEY"),
    "groq_base": ("url", "https://api.groq.com/openai/v1", "GROQ_BASE_URL"),
    "stt_model": ("model", "whisper-large-v3-turbo", "GROQ_STT_MODEL"),
    "or_key": ("secret", "", "OPENROUTER_API_KEY"),
    "or_base": ("url", "https://openrouter.ai/api/v1", "OPENROUTER_BASE_URL"),
    "or_model": ("model", "", "OPENROUTER_MODEL"),
    # The other services that can write (see twistclip.llm.services), and the order to try them in.
    "claude_key": ("secret", "", None),
    "gemini_key": ("secret", "", None),
    "mistral_key": ("secret", "", None),
    "cohere_key": ("secret", "", None),
    "nvidia_key": ("secret", "", None),
    "kenari_key": ("secret", "", None),
    "models": ("list", "", None),
    # The services that only draw (see twistclip.llm.pictures), and which ones may draw, in order.
    "cloudflare_key": ("secret", "", None),
    "cloudflare_account": ("secret", "", None),
    "openai_key": ("secret", "", None),
    "hf_key": ("secret", "", None),
    "pictures": ("list", "", None),
    # The one that only listens (see twistclip.llm.listeners), and which ones may listen, in order.
    "deepgram_key": ("secret", "", None),
    "listeners": ("list", "", None),
    "youtube_client_id": ("secret", "", None),
    "youtube_client_secret": ("secret", "", None),
    "youtube_account": ("token", "", None),
    "tiktok_client_key": ("secret", "", None),
    "tiktok_client_secret": ("secret", "", None),
    "tiktok_account": ("token", "", None),
    "account": ("token", "", None),  # who signed in to the free TwistClip account, see twistclip.account
    "pollinations_key": ("secret", "", "POLLINATIONS_API_KEY"),
    "pollinations_base": ("url", "https://gen.pollinations.ai", "POLLINATIONS_BASE_URL"),
    "pollinations_model": ("model", "flux", "POLLINATIONS_MODEL"),
}
SAVED_FILE = "settings.json"

_saved_cache: dict[str, str] | None = None

# --------------------------------------------------------------------------- #
# Windows DPAPI: the key is encrypted for this Windows user on this PC
# --------------------------------------------------------------------------- #

_WINDOWS_PREFIX, _MAC_PREFIX = "dpapi:v1:", "keychain:v1:"
_SECRET_PREFIX = _MAC_PREFIX if sys.platform == "darwin" else _WINDOWS_PREFIX
# Saved keys the Keychain would not open this time. Saving something else must not lose them.
_unreadable: dict[str, str] = {}
_ENTROPY = b"twistclip-settings-v1"
_log = logging.getLogger("twistclip.settings")


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    """Call CryptProtectData or CryptUnprotectData through ctypes.

    No extra package is needed. The ciphertext is tied to the Windows user, so
    copying settings.json to another account or PC gives nothing readable.
    On a Mac the same job is done with the login Keychain.
    """
    if sys.platform == "darwin":
        from twistclip import mac_keys

        return mac_keys.protect(data) if protect else mac_keys.unprotect(data)

    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    buf_in = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf_in, ctypes.POINTER(ctypes.c_char)))
    buf_entropy = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    blob_entropy = DATA_BLOB(len(_ENTROPY), ctypes.cast(buf_entropy, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()

    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [
        ctypes.POINTER(DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB),
    ]
    fn.restype = wintypes.BOOL
    ok = fn(
        ctypes.byref(blob_in),
        None,
        ctypes.byref(blob_entropy),
        None,
        None,
        0,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI call failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


ENCRYPT_FAILED = (
    "The Mac's Keychain did not allow it, so this key was not saved. Try again, and choose Always Allow when your Mac asks."
    if sys.platform == "darwin"
    else "Windows could not encrypt this key on this computer, so it was not saved. Restart the app and try again."
)


def _protect(value: str) -> str:
    """Encrypt one secret. A failure stops the save; the key is never written plain."""
    if not value or value.startswith(_SECRET_PREFIX):
        return value
    if os.name != "nt" and sys.platform != "darwin":
        # Windows has DPAPI and a Mac has the Keychain. Other systems keep the old behaviour.
        return value
    try:
        blob = _dpapi(value.encode("utf-8"), protect=True)
    except (OSError, AttributeError, ValueError) as exc:
        _log.warning("could not encrypt a saved key: %s", exc)
        raise SettingsError(ENCRYPT_FAILED) from exc
    return _SECRET_PREFIX + base64.b64encode(blob).decode("ascii")


def _unprotect(value: str) -> str:
    """Decrypt one secret. A key from another user or PC reads as empty."""
    if value.startswith((_WINDOWS_PREFIX, _MAC_PREFIX)) and not value.startswith(_SECRET_PREFIX):
        _log.warning("a saved key could not be decrypted: it was saved on another kind of computer")
        return ""
    if not value or not value.startswith(_SECRET_PREFIX):
        return value
    try:
        blob = base64.b64decode(value[len(_SECRET_PREFIX) :], validate=True)
        return _dpapi(blob, protect=False).decode("utf-8")
    except (OSError, AttributeError, ValueError, UnicodeDecodeError) as exc:
        _log.warning("a saved key could not be decrypted on this account: %s", exc)
        return ""


def _is_secret(key: str) -> bool:
    return SAVED_SCHEMA.get(key, ("", "", None))[0] in {"secret", "token"}


def _encrypt_doc(doc: dict[str, str]) -> dict[str, str]:
    return {k: (_protect(v) if _is_secret(k) else v) for k, v in doc.items()}


def _decrypt_doc(doc: dict[str, str]) -> dict[str, str]:
    return {k: (_unprotect(v) if _is_secret(k) else v) for k, v in doc.items()}


def saved_path() -> Path:
    return _data_dir() / SAVED_FILE


def _saved_all() -> dict[str, str]:
    global _saved_cache
    if _saved_cache is None:
        try:
            raw = json.loads(saved_path().read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        # Older builds could post through Postiz. Its keys are no longer used, so the next save drops them.
        doc = _decrypt_doc({str(k): str(v) for k, v in raw.items() if not str(k).startswith("postiz_")})
        _saved_cache = doc
        _unreadable.clear()
        if sys.platform == "darwin":
            _unreadable.update({k: str(raw[k]) for k, v in doc.items() if _is_secret(k) and not v and raw.get(k)})
        # A file written by an older build holds plain keys. Encrypt it now.
        if any(_is_secret(k) and v and not str(raw.get(k, "")).startswith(_SECRET_PREFIX) for k, v in doc.items()):
            try:
                _write_saved(doc)
            except (OSError, SettingsError) as exc:
                _log.warning("could not encrypt the settings file: %s", exc)
    return _saved_cache


def saved(key: str) -> str:
    """The value saved in the app, or '' when it was never set."""
    value = _saved_all().get(key)
    return str(value) if value not in (None, "") else ""


def is_saved(key: str) -> bool:
    return bool(saved(key))


def configured(key: str) -> str:
    """Saved value first, then the environment variable, then the default."""
    kind, default, env_name = SAVED_SCHEMA[key]
    own = saved(key)
    if own:
        return own
    env = os.environ.get(env_name) if env_name else None
    if env and env.strip():
        return env.strip()
    return default


def mask(secret: str) -> str:
    """Show only the last four characters. The rest never leaves this process."""
    if not secret:
        return ""
    if len(secret) >= 8:
        return f"••••••••{secret[-4:]}"
    return "••••••••"


def lock_file(path: Path) -> None:
    """Let only this user read a file that holds a key."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    if os.name != "nt":
        return
    user = os.environ.get("USERNAME") or ""
    if not user:
        return
    # A bare name resolves to the computer when the PC and the user share a name,
    # which locks the user out of their own file.
    domain = os.environ.get("USERDOMAIN") or ""
    if domain:
        user = f"{domain}\\{user}"
    try:
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


class SettingsError(ValueError):
    """A saved value was refused. The message is written for the person."""


_URL = re.compile(r"^https?://", re.IGNORECASE)
_MODEL = re.compile(r"^[\w.:/~-]{1,120}$")
_SECRET = re.compile(r"^[\x21-\x7e]{8,300}$")
_TOKEN = re.compile(r"^[\x20-\x7e]{2,6000}$")
_HTTP_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def validate_endpoint(value: str) -> str:
    """Validate an HTTP API base URL, including values supplied via env.

    Remote endpoints must use https. Plain http is allowed only for this
    computer (localhost / loopback), and parsing the URL properly avoids the
    classic ``http://localhost.evil.example`` prefix bypass.
    """
    from urllib.parse import urlparse

    clean = str(value or "").strip()
    if not clean:
        raise SettingsError("The endpoint cannot be empty.")
    if len(clean) > 400:
        raise SettingsError("That value is too long.")
    if re.search(r"[\s\x00-\x1f\x7f]", clean):
        raise SettingsError("The endpoint must not contain spaces or control characters.")
    try:
        parsed = urlparse(clean)
        host = (parsed.hostname or "").lower()
    except ValueError as exc:
        raise SettingsError("That endpoint is not a valid URL.") from exc
    if parsed.scheme.lower() not in {"http", "https"} or not host:
        raise SettingsError("The endpoint must start with https://")
    if parsed.username is not None or parsed.password is not None:
        raise SettingsError("The endpoint must not contain a username or password.")
    if parsed.scheme.lower() == "http" and host not in _HTTP_LOOPBACK:
        raise SettingsError("Use https:// for a remote endpoint.")
    return clean.rstrip("/")


def validate_saved(key: str, value: str) -> str:
    if key not in SAVED_SCHEMA:
        raise SettingsError(f"Unknown setting {key!r}.")
    kind = SAVED_SCHEMA[key][0]
    clean = str(value or "").strip()
    if not clean:
        return ""
    if kind == "token":
        if not _TOKEN.match(clean):
            raise SettingsError("The sign-in could not be saved. Connect again.")
        return clean
    if kind == "list":
        if len(clean) > 4000:
            raise SettingsError("That list is too long.")
        return clean
    if len(clean) > 400:
        raise SettingsError("That value is too long.")
    if kind == "secret" and not _SECRET.match(clean):
        raise SettingsError("That does not look like an API key. Copy it again, with no spaces.")
    if kind == "model" and not _MODEL.match(clean):
        raise SettingsError("Model names may only contain letters, numbers and . : / _ - ~")
    if kind == "url":
        if not _URL.match(clean):
            raise SettingsError("The endpoint must start with https://")
        return validate_endpoint(clean)
    return clean


def save_values(changes: dict[str, str]) -> dict[str, str]:
    """Validate and save. Returns {field: message}; saves nothing when any field is wrong.

    A blank secret is ignored, so saving the form without retyping a key keeps
    the old one. Use ``clear_value`` to remove a key.
    """
    errors: dict[str, str] = {}
    clean: dict[str, str] = {}
    for key, value in (changes or {}).items():
        if key not in SAVED_SCHEMA:
            continue
        if _is_secret(key) and not str(value or "").strip():
            continue
        try:
            clean[key] = validate_saved(key, value)
        except SettingsError as exc:
            errors[key] = str(exc)
    if errors:
        return errors
    doc = dict(_saved_all())
    for key, value in clean.items():
        if value:
            doc[key] = value
        else:
            doc.pop(key, None)
    _write_saved(doc)
    return {}


def _write_saved(doc: dict[str, str]) -> None:
    global _saved_cache
    folder = _data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / SAVED_FILE
    tmp = target.with_suffix(".json.tmp")
    sealed = _encrypt_doc(doc)
    sealed.update({k: v for k, v in _unreadable.items() if k in doc and not doc[k]})
    text = json.dumps(sealed, indent=2)
    # An interrupted save can leave a temp file that can be deleted but not reopened.
    tmp.unlink(missing_ok=True)
    tmp.write_text(text, encoding="utf-8")
    lock_file(tmp)
    tmp.replace(target)
    lock_file(target)
    _saved_cache = doc


def clear_value(key: str) -> None:
    if key not in SAVED_SCHEMA:
        raise SettingsError(f"Unknown setting {key!r}.")
    doc = dict(_saved_all())
    doc.pop(key, None)
    _write_saved(doc)


def public_values() -> dict[str, dict[str, object]]:
    """Everything the settings page may see: a mask, never the key itself."""
    out: dict[str, dict[str, object]] = {}
    for key, (kind, _default, env_name) in SAVED_SCHEMA.items():
        value = configured(key)
        from_env = bool(value) and not is_saved(key) and bool(env_name and os.environ.get(env_name))
        if kind == "token":
            out[key] = {"set": bool(value)}
        elif kind == "secret":
            out[key] = {"set": bool(value), "mask": mask(value), "from_env": from_env, "env": env_name}
        else:
            out[key] = {"value": value, "from_env": from_env, "env": env_name}
    return out


def keys_ready() -> dict[str, bool]:
    from twistclip.llm import listeners, pictures, services

    return {"speech": bool(listeners.ready()), "model": bool(services.ready_entries()), "pictures": bool(pictures.ready())}


@dataclass(slots=True)
class Settings:
    data_dir: Path = field(default_factory=_data_dir)
    ffmpeg: str | None = field(default_factory=_default_ffmpeg)
    ffprobe: str | None = field(default_factory=_default_ffprobe)
    fonts_dir: Path | None = None

    # Model access is optional by design: the product works without it. A blank
    # model means "choose a free one automatically" (see twistclip.llm.gateway).
    llm_base_url: str = field(default_factory=lambda: configured("or_base"))
    llm_api_key: str | None = field(
        default_factory=lambda: os.environ.get("TWISTCLIP_LLM_KEY") or configured("or_key") or None
    )
    llm_model: str = field(
        default_factory=lambda: os.environ.get("TWISTCLIP_LLM_MODEL") or configured("or_model")
    )
    llm_timeout_s: float = field(default_factory=lambda: float(os.environ.get("TWISTCLIP_LLM_TIMEOUT", "60")))
    llm_max_candidates: int = field(default_factory=lambda: int(os.environ.get("TWISTCLIP_LLM_CANDIDATES", "24")))

    # Speech to text through Groq (OpenAI-compatible), the same service the
    # reference uses. A local engine and a sidecar subtitle still work alone.
    groq_api_key: str | None = field(default_factory=lambda: configured("groq_key") or None)
    groq_base_url: str = field(default_factory=lambda: configured("groq_base"))
    stt_model: str = field(default_factory=lambda: configured("stt_model"))

    # Pollinations (faceless image generation). Optional.
    pollinations_api_key: str | None = field(default_factory=lambda: configured("pollinations_key") or None)
    pollinations_base_url: str = field(default_factory=lambda: configured("pollinations_base"))
    pollinations_model: str = field(default_factory=lambda: configured("pollinations_model"))

    # ASR: auto discovers a local engine; SRT ingestion always works.
    asr_backend: str = field(default_factory=lambda: os.environ.get("TWISTCLIP_ASR", "auto"))

    default_workspace: str = field(default_factory=lambda: os.environ.get("TWISTCLIP_WORKSPACE", "ws_local"))
    default_plan: str = field(default_factory=lambda: os.environ.get("TWISTCLIP_PLAN", "studio"))
    concurrency: int = field(default_factory=lambda: int(os.environ.get("TWISTCLIP_CONCURRENCY", "2")))
    host: str = field(default_factory=lambda: os.environ.get("TWISTCLIP_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("TWISTCLIP_PORT", "8080")))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "twistclip.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def renders_dir(self) -> Path:
        return self.data_dir / "renders"

    @property
    def assets_dir(self) -> Path:
        return self.data_dir / "assets"

    @property
    def transcript_cache_dir(self) -> Path:
        env = os.environ.get("TWISTCLIP_TRANSCRIPT_CACHE")
        if env:
            return Path(env).expanduser().resolve()
        return self.data_dir / "transcript_cache"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.uploads_dir, self.work_dir, self.renders_dir, self.assets_dir, self.transcript_cache_dir):
            d.mkdir(parents=True, exist_ok=True)

    def media_ready(self) -> tuple[bool, list[str]]:
        missing: list[str] = []
        if not self.ffmpeg:
            missing.append("ffmpeg")
        if not self.ffprobe:
            missing.append("ffprobe")
        return (not missing, missing)


_settings: Settings | None = None


def get() -> Settings:
    global _settings
    if _settings is None:
        s = Settings()
        s.ensure_dirs()
        _settings = s
    return _settings


def refresh() -> Settings:
    """Re-read the saved values and the environment. Used after a save, by tests and by ``cli doctor``."""
    global _settings, _saved_cache
    _saved_cache = None
    _settings = None
    return get()
