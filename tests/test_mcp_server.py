import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MCP_PATH = ROOT / "tools" / "mcp_server.py"

from twistclip.mcp import bridge


def load_server():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location("twistclip_mcp_server", MCP_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fake_api(method, path, body=None):
    if path.startswith("/health"):
        return {"ok": True, "engine": {"version": "0.1.0"}}
    if path.startswith("/projects?"):
        return {"items": [{"id": "p1", "title": "demo"}]}
    if path == "/projects/p1":
        return {"id": "p1", "title": "demo", "clips": []}
    raise RuntimeError("upstream failed")


@pytest.fixture()
def mcp(monkeypatch):
    monkeypatch.setattr(bridge, "api", fake_api)
    return load_server()


def run(mod, lines):
    inp = io.StringIO("".join(line + "\n" for line in lines))
    out = io.StringIO()
    old_stdin, old_stdout = sys.stdin, sys.stdout
    sys.stdin, sys.stdout = inp, out
    try:
        mod.main()
    finally:
        sys.stdin, sys.stdout = old_stdin, old_stdout
    return [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]


def test_initialize(mcp):
    res = run(mcp, ['{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05"}}'])
    assert len(res) == 1
    r = res[0]
    assert r["id"] == 1
    assert r["result"]["protocolVersion"] == "2024-11-05"
    assert r["result"]["serverInfo"]["name"] == "twistclip"
    assert "tools" in r["result"]["capabilities"]


def test_initialize_echoes_newer_version(mcp):
    res = run(mcp, ['{"jsonrpc":"2.0","id":9,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}'])
    assert res[0]["result"]["protocolVersion"] == "2025-06-18"


def test_tools_list(mcp):
    res = run(mcp, ['{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'])
    assert len(res) == 1
    names = [t["name"] for t in res[0]["result"]["tools"]]
    assert "list_projects" in names
    assert "get_project" in names
    assert "create_project" in names
    assert "twistclip_status" in names


def test_tools_call_success(mcp):
    req = '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"list_projects","arguments":{"limit":5}}}'
    res = run(mcp, [req])
    assert len(res) == 1
    r = res[0]["result"]
    assert r["isError"] is False
    text = r["content"][0]["text"]
    assert "p1" in text and "demo" in text


def test_tools_call_error(mcp):
    req = '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"get_project","arguments":{"project_id":"missing"}}}'
    res = run(mcp, [req])
    assert len(res) == 1
    r = res[0]["result"]
    assert r["isError"] is True
    assert "upstream failed" in r["content"][0]["text"]


def test_notification_gets_no_reply(mcp):
    res = run(mcp, ['{"jsonrpc":"2.0","method":"notifications/initialized"}'])
    assert res == []


def test_unknown_method_is_an_error(mcp):
    res = run(mcp, ['{"jsonrpc":"2.0","id":5,"method":"nope/nope","params":{}}'])
    assert res[0]["error"]["code"] == -32601


def test_content_length_framing(mcp):
    body = '{"jsonrpc":"2.0","id":6,"method":"ping","params":{}}'
    lines = [f"Content-Length: {len(body)}", "", body, ""]
    res = run(mcp, lines)
    assert res and res[0]["id"] == 6
