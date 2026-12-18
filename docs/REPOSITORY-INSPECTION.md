# Repository inspection — 2026-12-12

Read-only survey of `C:\Users\APC\OneDrive\Desktop\TWISTCLIP` before any desktop work.
Every number below was measured on this machine during this inspection; nothing here
is aspirational.

## 1. What exists

| area | files | lines | state |
|---|---|---|---|
| `twistclip/` (engine) | 37 `.py` | 8,185 | working, tested |
| `apps/api/` | 5 `.py` | 1,938 | working, served over HTTP and verified |
| `tests/` | 13 `.py` | 2,206 | **225 passing**, exit 0 |
| `apps/api/static/` | 5 files | `app.js` 2,927 lines | working zero-build SPA |
| `research/oclip/` | 22 `.md` | ~192 KB | reference study, complete |
| `reports/` | 1 `.md` | 12 KB | REA check of OpenCode 2.5.1 |
| `tools/` | `mcp_server.py`, `yt-dlp/` | — | MCP bridge + vendored downloader |

No `package.json`, no `tsconfig.json`, no Electron, no React, no Tailwind, no
`node_modules` anywhere in the repo. **The desktop application does not exist yet.**
Node 26.13.1 / npm 11.20.0 are installed and `registry.npmjs.org` answers in ~460 ms;
121 GB free on `C:`.

The repo is **not a git repository**. There is no history to protect and no branch
to work on. Any VCS decision is open (see plan §12).

## 2. Engine capability, as built

Verified against source and the passing suite, not against the README:

| capability | where | real? |
|---|---|---|
| media probe | `media/probe.py` | yes — ffprobe JSON, duration/size/fps/audio |
| audio envelope | `media/audio.py` | yes — 4 kHz mono s16le streamed from ffmpeg, RMS in pure Python |
| silence + speech mask | `media/audio.py` | yes |
| transcript ingest | `pipeline/transcribe.py` | yes — SRT / VTT / JSON sidecar, Groq Whisper when keyed, optional faster-whisper |
| heuristic clip scoring | `pipeline/score.py` | yes — 4-layer, 0–100, LLM optional refinement |
| face / subject tracking | `media/tracking.py` | yes — optional insightface, sampled frames |
| render-plan compiler | `media/plans.py` | yes — canvas, crop keyframes, audio chain, output profile, hashed |
| ASS captions | `media/captions.py` | yes — 8 templates, word cues, safe areas, karaoke, headline |
| render | `pipeline/render.py` | yes — plan-hash cache, ffmpeg, duration assertion |
| packaging | `pipeline/package.py` | yes — join (geometry-inferred) + zip |
| durable jobs | `store/`, `pipeline/runner.py` | yes — SQLite rows, `requeue_running()` |
| auto-edit | `pipeline/autoedit.py` | yes — pause/filler cut with re-timed captions |
| translate + dub | `media/translate.py`, `media/dubbing.py` | yes — model translation, SAPI voice, cue-timed mix |
| upscale | plan effects | yes — Lanczos + CAS, labelled as sharpening, not invention |
| brand kit | `domain/models.py`, `store` | yes — logo/watermark/colors/fonts/extras |
| publishing | `publish/postiz.py` | partial — real Postiz API, needs per-account token |
| MCP bridge | `twistclip/mcp/bridge.py` | yes — 16 tools over stdio + HTTP |
| API keys at rest | `settings.py` | yes — **Windows DPAPI** (`CryptProtectData`, user-scoped, entropy-tagged) |

## 3. API surface

59 routes under `/api/v1`: projects, uploads, assets, analyse, clips, renders,
poster, exports, brand, jobs + SSE events, diagnostics, storage, settings/keys,
usage, system, logs + stream, health, Postiz status/oauth/integrations/publish,
MCP GET/POST.

Guards already in `apps/api/main.py`: host allowlist, `x-twistclip: 1` CSRF header,
CSP, typed error handler. No token auth — anything that can reach the port and
read the UI can drive it.

## 4. Existing front end

`apps/api/static/app.js` is a hash-router SPA, 2,927 lines, views:
`#/home`, `#/new`, `#/options`, `#/projects`, `#/project/:id`, `#/brand`,
`#/library`, `#/settings/*`, `#/logs`, `#/health`, `#/agents`, plus `edit`,
`timeline`, `tools`, `join`, `pack`, `zip`, `soon` sub-modes.

It is a **real** product shell — not a mock — but it is browser-only, untyped, and
has no window chrome, no native menus, no tray, no updater, no packaging. It is the
behavioural reference for the React client, and it stays in the repo as the
fallback HTTP UI for MCP/agent users.

## 5. Storage facts that constrain the desktop build

- Data root already resolves to `%LOCALAPPDATA%\TWISTCLIP` (`settings._data_dir()`),
  overridable with `TWISTCLIP_DATA`. `db_path`, `uploads_dir`, `work_dir`,
  `renders_dir`, `assets_dir` hang off it.
- Secrets are DPAPI-encrypted per Windows user; a copied `settings.json` is inert.
  This satisfies the "never expose keys in the renderer" rule at the storage layer
  before the desktop app exists.
- SQLite schema (6 KB) already models workspaces, projects, sources, clips, renders,
  jobs, events, brand kits, assets, transcript words.
- `ensure_workspace` is insert-only; plan changes go through `set_workspace_plan`.

## 6. Gaps against the TWISTCLIP DESKTOP brief

| brief section | state |
|---|---|
| §1 Electron/React/TS/Tailwind shell, installer, icon, updater | **absent** |
| §2 premium desktop UI, 12 nav sections, themes, shortcuts | absent (browser SPA instead) |
| §3 Google Drive, live-stream ingest | absent (local file + yt-dlp present) |
| §5–7 cleanup/auto-edit/captions | engine present, desktop surface absent |
| §8 reframing | engine present |
| §9 upscaling | present as resize+sharpen, labelled honestly |
| §10 stock B-roll | absent (same-file cutaways only) |
| §13 timeline editor | partial (reorder/split/join), no tracks or drag |
| §16 batch queue | absent (single job runner) |
| §17 social publishing | Postiz adapter, no OAuth onboarding UI |
| §18 analytics | local usage numbers only, no dashboard page |
| §19 provider settings | present in browser UI, needs desktop surface |
| §20 cloud sync / Postgres / object storage | absent by design (local-first) |
| §21 accounts, plans, billing, webhooks | absent |
| §22 updates | absent |
| §23 plugin architecture | absent |
| §25 tests | engine 225; no desktop/installer/update tests |
| §26 exe/installer/portable/signing | absent |

## 7. Risks carried into the build

1. **No VCS.** Twelve phases of work with no history is unacceptable for a
   commercial product. Initialise git and commit the current green state first.
2. **Python as a runtime dependency.** Customers cannot be asked to install
   Python 3.14, ffmpeg, or pip packages. The engine must ship frozen inside the
   installer (PyInstaller onedir) with ffmpeg/ffprobe beside it.
3. **Unauthenticated loopback API.** Today any local process can call it.
   The desktop build must add a per-launch bearer token and an origin gate before
   the window exists.
4. **`apps/web` is claimed in the README and does not exist.** Either build it or
   delete the claim; a commercial README must not describe absent directories.
5. **Signing certificate not on this machine.** Updates can be built and tested
   unsigned here; shipping signed installers needs the operator's cert. The build
   must fail loudly when signing is required and absent, never silently ship
   unsigned.
6. **Python 3.14 wheels.** `pyannote`, `insightface`, `onnxruntime` may not have
   3.14 wheels; the frozen engine should pin 3.12 for the shipped runtime while
   development stays on 3.14. Verified during Phase 3, not assumed.
