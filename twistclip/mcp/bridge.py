"""MCP tool bridge shared by the stdio server and the HTTP endpoint.

The tools call the local TWISTCLIP API over HTTP, so one definition works from a
child process (stdio clients) and from inside the app (HTTP clients).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

SERVER_NAME = "twistclip"
SERVER_VERSION = "1.0.0"
KNOWN_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
LATEST_VERSION = KNOWN_VERSIONS[0]

INSTRUCTIONS = (
    "TWISTCLIP makes short vertical clips from long videos on this computer. "
    "Start with twistclip_status, then list_projects. To make a new clip set: "
    "create_project with a local path or a video URL, wait on the job with get_job, "
    "then render_project. To make a faceless video: read faceless_options, write the story "
    "yourself following the rules of the chosen look, call create_faceless_video, then "
    "get_faceless_video until its status is done. Tools return JSON."
)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "twistclip_status",
        "description": "Check that the TWISTCLIP engine is running, with its version and tool count.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_projects",
        "description": "List TWISTCLIP projects.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 50}},
        },
    },
    {
        "name": "get_project",
        "description": "Get a project with its clips.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}},
            "required": ["project_id"],
        },
    },
    {
        "name": "create_project",
        "description": "Create a project from a local file path or a URL and optionally analyse it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "path": {"type": "string"},
                "url": {"type": "string"},
                "analyse": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "delete_project",
        "description": "Delete a project and its rendered files.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}},
            "required": ["project_id"],
        },
    },
    {
        "name": "patch_project",
        "description": "Update a project title.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}, "title": {"type": "string"}},
            "required": ["project_id"],
        },
    },
    {
        "name": "reanalyse",
        "description": "Re-run analysis on a project.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}},
            "required": ["project_id"],
        },
    },
    {
        "name": "list_clips",
        "description": "List clips for a project.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}},
            "required": ["project_id"],
        },
    },
    {
        "name": "get_clip",
        "description": "Get one clip.",
        "inputSchema": {
            "type": "object",
            "properties": {"clip_id": {"type": "string"}},
            "required": ["clip_id"],
        },
    },
    {
        "name": "update_clip",
        "description": "Update a clip title, headline, or state. The headline is drawn on the video only when state.show_headline is true.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "clip_id": {"type": "string"},
                "title": {"type": "string"},
                "headline": {"type": "string"},
                "state": {"type": "string"},
            },
            "required": ["clip_id"],
        },
    },
    {
        "name": "render_project",
        "description": "Render all or selected clips of a project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "clip_ids": {"type": "array", "items": {"type": "string"}},
                "short_side": {"type": "integer"},
                "preview": {"type": "boolean"},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "render_clip",
        "description": "Render one clip.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "clip_id": {"type": "string"},
                "short_side": {"type": "integer"},
                "preview": {"type": "boolean"},
            },
            "required": ["clip_id"],
        },
    },
    {
        "name": "auto_edit",
        "description": "Run auto-edit on a project's talking video.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "silence": {"type": "boolean", "default": True},
                "fillers": {"type": "boolean", "default": True},
                "clean_audio": {"type": "boolean", "default": True},
                "headline": {"type": "boolean", "default": True},
                "caption_template": {"type": "string", "default": "word-cut"},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "package_project",
        "description": "Package rendered clips as a zip or a joined video.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "mode": {"type": "string", "enum": ["zip", "join"], "default": "zip"},
                "clip_ids": {"type": "array", "items": {"type": "string"}},
                "short_side": {"type": "integer"},
                "name": {"type": "string"},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "faceless_options",
        "description": "Voices, languages, music, looks, caption styles and shapes for a faceless video, with the picture rules of every look. Read it before create_faceless_video.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "create_faceless_video",
        "description": (
            "Make a faceless video with a voice, pictures, captions and music. Write the story yourself in scenes, "
            "with about 2.7 spoken words for every second. Without scenes, TWISTCLIP writes the story. "
            "It is saved in TWISTCLIP and never posted anywhere. Follow it with get_faceless_video. "
            "The pictures are drawn with the person's own AI accounts, which can cost money, so make one at a time unless they ask for more."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "What the video is about."},
                "title": {"type": "string"},
                "scenes": {
                    "type": "array",
                    "minItems": 3,
                    "maxItems": 6,
                    "items": {
                        "type": "object",
                        "properties": {
                            "narration": {"type": "string", "maxLength": 400, "description": "The words the voice says."},
                            "image_prompt": {"type": "string", "maxLength": 400, "description": "The picture, following the rules of the look."},
                            "action": {"type": "string", "description": "Comic stickman look only: what the hero does."},
                        },
                        "required": ["narration", "image_prompt"],
                    },
                },
                "duration": {"type": "integer", "enum": [30, 60, 120], "description": "Seconds. Left out, it follows the length of the story."},
                "look": {"type": "string", "default": "comic-stickman"},
                "voice": {"type": "string", "default": "nova"},
                "language": {"type": "string", "default": "en"},
                "soundtrack": {"type": "string", "default": "oppenheimer"},
                "caption_style": {"type": "string", "default": "lime-pop"},
                "extras": {"type": "array", "items": {"type": "string"}},
                "ratio": {"type": "string", "enum": ["9:16", "1:1", "16:9"], "default": "9:16"},
            },
            "required": ["topic"],
        },
    },
    {
        "name": "list_faceless_videos",
        "description": "List the newest faceless videos and how far each one is.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 20}},
        },
    },
    {
        "name": "get_faceless_video",
        "description": "See how a faceless video is going, and where its file is when it is done.",
        "inputSchema": {
            "type": "object",
            "properties": {"video_id": {"type": "string"}},
            "required": ["video_id"],
        },
    },
    {
        "name": "get_job",
        "description": "Get a job status and result.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
        },
    },
    {
        "name": "cancel_job",
        "description": "Cancel a job.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
        },
    },
]


_ENGINE_URL: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "twistclip_mcp_engine_url", default=None
)


@contextlib.contextmanager
def engine_url(url: str) -> Iterator[None]:
    """Point tool calls at the current engine while inside this context."""
    token = _ENGINE_URL.set(url)
    try:
        yield
    finally:
        _ENGINE_URL.reset(token)


def base_url() -> str:
    raw = (_ENGINE_URL.get() or os.environ.get("TWISTCLIP_URL") or "http://127.0.0.1:8080").strip()
    try:
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower()
    except ValueError:
        parsed = None
        host = ""
    if (
        parsed is None
        or parsed.scheme.lower() not in {"http", "https"}
        or not host
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise RuntimeError("TWISTCLIP_URL must be an http(s) URL without credentials.")
    return raw.rstrip("/")


def api(method: str, path: str, body: Any = None) -> Any:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"x-twistclip": "1", "content-type": "application/json"}
    token = os.environ.get("TWISTCLIP_TOKEN", "").strip()
    if token:
        headers["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(base_url() + "/api/v1" + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(raw)
        except ValueError:
            detail = {"error": raw or str(exc)}
        message = detail.get("message") or detail.get("error") or detail
        raise RuntimeError(f"TWISTCLIP said: {message}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(
            "The TWISTCLIP engine is not running. Start it, then try again."
        ) from exc


def _faceless(video: dict[str, Any]) -> dict[str, Any]:
    """The parts of a faceless video an agent can use."""
    job = video.get("job") or {}
    result = video.get("result") or {}
    return {
        "video_id": video.get("id"),
        "title": video.get("title"),
        "status": video.get("status"),
        "progress": job.get("progress"),
        "doing": job.get("message") or job.get("stage"),
        "error": result.get("error"),
        "file": video.get("video_path") if video.get("present") else None,
        "story": [s.get("narration") for s in result.get("scenes") or []],
    }


def _faceless_options() -> dict[str, Any]:
    found = api("GET", "/faceless/catalog")

    def short(key: str, *fields: str) -> list[dict[str, Any]]:
        return [{f: item[f] for f in ("id", "label", *fields) if f in item} for item in found.get(key, [])]

    return {
        "looks": short("looks", "desc", "rules"),
        "voices": short("voices", "desc"),
        "languages": short("languages"),
        "soundtracks": [s for s in short("soundtracks", "desc") if s["id"] != "custom"],
        "caption_styles": short("caption_styles", "desc"),
        "extras": short("extras", "desc"),
        "ratios": short("ratios"),
        "ready": found.get("ready", {}),
    }


def handle_tool(name: str, args: dict[str, Any] | None = None) -> Any:
    args = args or {}
    if name == "twistclip_status":
        return api("GET", "/health")
    if name == "list_projects":
        return api("GET", f"/projects?limit={int(args.get('limit', 50))}")
    if name == "get_project":
        return api("GET", f"/projects/{args['project_id']}")
    if name == "create_project":
        body = {
            "title": args.get("title"),
            "path": args.get("path"),
            "url": args.get("url"),
            "analyse": args.get("analyse", True),
            "options": {},
        }
        return api("POST", "/projects", body)
    if name == "delete_project":
        return api("DELETE", f"/projects/{args['project_id']}")
    if name == "patch_project":
        body = {}
        if "title" in args:
            body["title"] = args["title"]
        return api("PATCH", f"/projects/{args['project_id']}", body)
    if name == "reanalyse":
        return api("POST", f"/projects/{args['project_id']}/analyse", {})
    if name == "list_clips":
        project = api("GET", f"/projects/{args['project_id']}")
        return {"clips": project.get("clips", [])}
    if name == "get_clip":
        return api("GET", f"/clips/{args['clip_id']}")
    if name == "update_clip":
        body = {}
        for key in ("title", "headline", "state"):
            if key in args:
                body[key] = args[key]
        return api("PATCH", f"/clips/{args['clip_id']}", body)
    if name == "render_project":
        body = {
            "clip_ids": args.get("clip_ids"),
            "short_side": args.get("short_side"),
            "preview": args.get("preview"),
        }
        return api("POST", f"/projects/{args['project_id']}/render", body)
    if name == "render_clip":
        body = {"short_side": args.get("short_side"), "preview": args.get("preview")}
        return api("POST", f"/clips/{args['clip_id']}/render", body)
    if name == "auto_edit":
        body = {
            "silence": args.get("silence", True),
            "fillers": args.get("fillers", True),
            "clean_audio": args.get("clean_audio", True),
            "headline": args.get("headline", True),
            "caption_template": args.get("caption_template", "word-cut"),
        }
        return api("POST", f"/projects/{args['project_id']}/auto-edit", body)
    if name == "package_project":
        body = {
            "mode": args.get("mode", "zip"),
            "clip_ids": args.get("clip_ids") or [],
            "short_side": args.get("short_side"),
            "name": args.get("name"),
        }
        return api("POST", f"/projects/{args['project_id']}/package", body)
    if name == "faceless_options":
        return _faceless_options()
    if name == "create_faceless_video":
        # A field it does not know is refused: dropping it would spend credit on another video.
        known = next(t for t in TOOLS if t["name"] == name)["inputSchema"]["properties"]
        unknown = sorted(set(args) - set(known))
        if unknown:
            raise ValueError(f"create_faceless_video has no {', '.join(unknown)}. It takes: {', '.join(known)}.")
        # Only these fields: a post or a schedule is never passed on from here.
        spec = {key: args[key] for key in ("topic", "look", "voice", "language", "soundtrack", "caption_style", "extras", "ratio") if args.get(key)}
        if args.get("title"):
            spec["name"] = args["title"]
        if args.get("duration"):
            spec["target_duration"] = args["duration"]
        if "scenes" in args:
            spec["script"] = {"title": args.get("title"), "scenes": args["scenes"]}
        return _faceless(api("POST", "/faceless/videos", {"spec": spec})["video"])
    if name == "list_faceless_videos":
        found = api("GET", f"/faceless/videos?limit={int(args.get('limit', 20))}")
        return {"videos": [_faceless(v) for v in found.get("items", [])]}
    if name == "get_faceless_video":
        return _faceless(api("GET", f"/faceless/videos/{args['video_id']}"))
    if name == "get_job":
        return api("GET", f"/jobs/{args['job_id']}")
    if name == "cancel_job":
        return api("POST", f"/jobs/{args['job_id']}/cancel", {})
    raise ValueError(f"Unknown tool: {name}")


def respond(message: Any) -> dict[str, Any] | None:
    """Turn one JSON-RPC message into one reply, or None for a notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}

    method = message.get("method")
    rid = message.get("id")
    params = message.get("params") or {}

    if not isinstance(params, dict):
        params = {}

    if rid is None and isinstance(method, str) and method.startswith(("notifications/", "$/")):
        return None

    def ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def fail(code: int, text: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": text}}

    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in KNOWN_VERSIONS else LATEST_VERSION
        return ok(
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": INSTRUCTIONS,
            }
        )
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        if not name:
            return fail(-32602, "Missing tool name")
        try:
            out = handle_tool(str(name), params.get("arguments") or {})
        except Exception as exc:  # noqa: BLE001 - the message is the result
            return ok({"content": [{"type": "text", "text": str(exc)}], "isError": True})
        return ok(
            {
                "content": [{"type": "text", "text": json.dumps(out, indent=2)}],
                "isError": False,
            }
        )
    if method in {"resources/list", "prompts/list"}:
        key = "resources" if method.startswith("resources") else "prompts"
        return ok({key: []})
    return fail(-32601, f"Method not found: {method}")


def describe() -> dict[str, Any]:
    return {
        "name": SERVER_NAME,
        "version": SERVER_VERSION,
        "protocol": LATEST_VERSION,
        "transports": ["stdio", "http"],
        "tools": [tool["name"] for tool in TOOLS],
        "running_python": sys.executable,
    }
