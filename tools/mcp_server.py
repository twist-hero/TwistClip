#!/usr/bin/env python3
"""TWISTCLIP MCP server (stdio).

Speaks MCP JSON-RPC on stdin/stdout and proxies tool calls to a running
TWISTCLIP engine at TWISTCLIP_URL (default http://127.0.0.1:8080).

    python tools/mcp_server.py

Every client (Claude Code, Freebuff, OpenCode, Codex, Cursor, ...) starts this
same file. Start TWISTCLIP first. Logs go to stderr, never stdout, so the
protocol stream stays clean.
"""

import json
import os
import sys
from pathlib import Path


def _load_bridge():
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from twistclip.mcp import bridge

    return bridge


def _read_messages(stream):
    """Yield JSON bodies from newline-delimited or Content-Length framed input."""
    pending = None
    for line in stream:
        if pending is not None:
            pending.append(line)
            if line.strip():
                try:
                    yield json.loads("".join(pending))
                except ValueError:
                    print("twistclip-mcp: bad JSON body, skipped", file=sys.stderr)
                pending = None
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("content-length:"):
            pending = []
            continue
        try:
            yield json.loads(stripped)
        except ValueError:
            print("twistclip-mcp: bad JSON line, skipped", file=sys.stderr)


def main() -> None:
    bridge = _load_bridge()
    print(f"twistclip-mcp {bridge.SERVER_VERSION} -> {bridge.base_url()}", file=sys.stderr)
    for message in _read_messages(sys.stdin):
        try:
            reply = bridge.respond(message)
        except Exception as exc:  # noqa: BLE001 - never kill the stream
            print(f"twistclip-mcp: {exc}", file=sys.stderr)
            reply = {"jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None,
                     "error": {"code": -32000, "message": str(exc)}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
