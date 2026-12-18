# TWISTCLIP security and regression pass (2026-12-17)

## Scope
- Static review of the API, engine, media pipeline, MCP bridge, Postiz client, and desktop Electron sources.
- REA: inspected the bundled `tools/yt-dlp/yt-dlp.exe` PyInstaller artifact (1,585 nodes, 1,584 verified hashes, 0 integrity contradictions) and built a structure-only JavaScript application graph for `apps/api/static` (3 files, 19,725 AST nodes, 0 parse failures; Swagger UI bundle hit a member-mutation budget limit, which is a third-party vendor bundle).
- Test run: `244 passed` with ffmpeg/ffprobe configured.

## Fixed
- `apps/api/routes.py`: repaired the `IndentationError` in `patch_clip` that blocked startup.
- `twistclip/settings.py`: proper URL parsing for saved/configured endpoints (`http://localhost.evil.example` no longer passes as localhost); rejects credentials, whitespace, control characters, and non-http(s) schemes; removed hardcoded per-user ffmpeg/ffprobe paths.
- `twistclip/llm/gateway.py`, `twistclip/pipeline/transcribe.py`, `twistclip/publish/postiz.py`, `apps/api/routes.py`: validate endpoint URLs at use time, including environment-supplied values, and remove the dead imports in the Postiz key probe.
- `twistclip/publish/postiz.py`: explicit `urllib.parse` import; exact hostname matching for official Postiz OAuth endpoints; dedicated `probe_key` helper.
- `twistclip/mcp/bridge.py` + `/api/v1/mcp`: validate bridge URL scheme, attach the desktop bearer token, and route bridge calls to the current engine URL via a context variable.
- `apps/api/main.py`: gate the `testserver` host allowance to pytest runs; enforce the host allowlist on `/callback`; refuse `Sec-Fetch-Site: cross-site`/`same-site` mutations; require an http(s) Origin for browser writes and preserve the desktop `app://twistclip` exemption.
- `apps/api/routes.py`: parse MCP Origin hostnames instead of substring checks; remove the unused `suffix`; stop exposing absolute render paths in `/exports`.
- `twistclip/media/captions.py`: strict ASS colour validation, font-name sanitization, safer highlight fallback, carriage-return stripping in cue text.
- `twistclip/media/translate.py`: escape model-returned translated cue text before writing ASS.
- `twistclip/pipeline/ingest.py`: removed a hardcoded per-user yt-dlp path.
- `pyproject.toml`: added `httpx2` to dev extras required by the installed Starlette TestClient.
- `tests/test_security_hardening.py`: regression coverage for URL validation, SSRF scheme checks, ASS row injection, MCP bridge auth/URL handling, cross-site fetch metadata, and callback host checks.

## Residual notes
- The desktop Electron app is source-only in this checkout (not built); its main/preload sources were reviewed statically.
- The app runs on a loopback-only interface; `/callback` now also requires an allowlisted Host header.
