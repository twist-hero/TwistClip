# TWISTCLIP DESKTOP — technical implementation plan

Status: approved for execution. Owner: operator. Author: V.
Companions: `docs/REPOSITORY-INSPECTION.md` (what exists), `research/oclip/twistclip-technical-blueprint.md` (engine design).

---

## 0. The one decision everything else follows from

**The product is two processes with one contract, not a web app in a window.**

```
┌───────────────────────────────┐        ┌──────────────────────────────────┐
│ TWISTCLIP.exe  (Electron main)│        │ twistclip-engine.exe  (Python)   │
│  window + tray + menus        │  HTTP  │  FastAPI  /api/v1/*              │
│  engine supervisor            │◀──────▶│  SQLite · ffmpeg · ASR · LLM     │
│  updater, single instance     │  SSE   │  job runner, render plans         │
│  DPAPI reads are engine-side  │        │  127.0.0.1:ephemeral             │
└──────────────┬────────────────┘        └──────────────────────────────────┘
               │ contextBridge (typed, allowlisted)
        ┌──────▼──────────────────────┐
        │ renderer: React 19 + TS + TW│   never sees Node, keys, or the token
        └─────────────────────────────┘
```

The renderer talks to the engine over `fetch` to `http://127.0.0.1:<port>/api/v1/*`.
The **main process injects the bearer token** on those requests
(`session.webRequest.onBeforeSendHeaders`, exact URL scope), so the token never
reaches renderer JS, `localStorage`, or a log line. The engine refuses anything
without both the token and a matching `Origin: app://twistclip`.

Consequences, all of them wanted:

- the engine is useful headless (CLI, MCP, CI) and the desktop app is a client of it,
- the existing 225-test engine suite keeps testing the product's core,
- a crashed renderer is a window reload, a crashed engine is a supervisor restart,
- the same engine binary can later sit behind a cloud deployment without a rewrite.

---

## 1. Process topology and lifecycle

| piece | owner | binary | path (installed) |
|---|---|---|---|
| shell | Electron 3x | `TWISTCLIP.exe` | `%LOCALAPPDATA%\Programs\TWISTCLIP\` |
| engine | PyInstaller onedir | `twistclip-engine.exe` | `<install>\resources\engine\` |
| ffmpeg / ffprobe | shipped, LGPL build | `ffmpeg.exe`, `ffprobe.exe` | `<install>\resources\engine\bin\` |
| app data | user | — | `%LOCALAPPDATA%\TWISTCLIP\` |
| logs | user | — | `%LOCALAPPDATA%\TWISTCLIP\logs\` |
| update cache | Electron | — | `%LOCALAPPDATA%\twistclip-updater\` |

Startup sequence (main process, in order):

1. `app.requestSingleInstanceLock()`; a second launch focuses the first window.
2. Read `%LOCALAPPDATA%\TWISTCLIP\desktop.json` (window bounds, theme, channel, last route).
3. Pick a free port on `127.0.0.1`; generate a 32-byte token.
4. Spawn the engine: `--port <p> --token <t> --data <dir> --parent-pid <pid>`.
5. Wait for `TWISTCLIP_READY {"port":…,"version":…}` on stdout, bounded (25 s cold,
   +40 s if the frozen binary self-extracts on first run), then poll `/health`.
6. Create the `BrowserWindow` (hidden until `ready-to-show` → no white flash), apply
   the token injector, load `app://twistclip/index.html`.
7. Register the update check (delayed 20 s; manual from menu and Settings).

Crash handling:

- engine exit ≠ 0 → exponential backoff restart (1 s, 2 s, 5 s, 10 s, 30 s, cap 5 tries),
  a renderer banner "engine restarted, your projects are intact", and one log line.
- 5 failures → window stays up in a diagnostic state that shows the engine's last 40
  stderr lines with a Copy button and a Restart action. No silent death.
- renderer crash (`render-process-gone`) → reload once, then a crash card.
- app quit → `POST /__shutdown` then `SIGTERM` then `taskkill /T` after 5 s.
  The engine also watches `--parent-pid` and exits if the parent dies (no orphans).

---

## 2. Security model (desktop)

| control | implementation |
|---|---|
| renderer privilege | `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, no `webviewTag` |
| preload surface | one frozen object `window.twistclip` with 14 methods, each a fixed channel; no dynamic channel names |
| IPC validation | every handler parses its payload with a zod schema; unknown keys rejected |
| navigation | `will-navigate` blocked, `setWindowOpenHandler` → `deny`, external links via `shell.openExternal` after an `https:` check |
| CSP | `default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: http://127.0.0.1:*; media-src 'self' blob: http://127.0.0.1:*; connect-src http://127.0.0.1:*; font-src 'self'` |
| custom protocol | `app://` registered as privileged, `standard`, `secure`; served from the read-only `renderer` dir with a path-traversal guard |
| engine auth | per-launch bearer token + `Origin: app://twistclip`; token compared with `secrets.compare_digest` |
| keys | engine-side DPAPI (`settings._protect`), never returned to any client in clear; renderer sees `set: true` + last 4 |
| file writes | engine owns all paths; the renderer can only name relative keys, never absolute paths |
| permissions | `setPermissionRequestHandler` denies everything except `clipboard-sanitized-write` |
| shell | no `exec` of user text anywhere; engine calls ffmpeg through an argv array, never a shell string |
| updates | signed NSIS only, `publisherName` pin, digest verify, `allowDowngrade` gated to the previous known version |

Deviation from the reference REA'd last turn: we do **not** enable
`NODE_OPTIONS`, we do **not** ship source maps in the release build
(`build.sourcemap: false`), and `OnlyLoadAppFromAsar` stays at its default (enabled)
so the packaged app cannot be swapped for a directory.

---

## 3. Data model delta (SQLite now, Postgres later)

Existing tables stay. Additions, all additive migrations:

```sql
-- desktop-only
CREATE TABLE app_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);         -- schema_version, install_id
CREATE TABLE update_history(id INTEGER PK, from_version, to_version, channel,
                            installed_at, outcome, detail);
CREATE TABLE batch_queue(id TEXT PK, project_id TEXT, preset_json TEXT,
                         state TEXT, attempts INT, created_at INT);
-- commercial, local mirror of the cloud truth
CREATE TABLE account(id TEXT PK, email TEXT, plan TEXT, credits_ms INT,
                     jwt_cache TEXT, synced_at INT);
CREATE TABLE cloud_sync(object_type TEXT, object_id TEXT, rev INT,
                        state TEXT, last_error TEXT, PRIMARY KEY(object_type, object_id));
```

Rules: no destructive `ALTER`; migrations run in `db.migrate()` under one
transaction; `schema_version` in `app_meta` gates forward migrations and refuses
to open a DB written by a newer build (with a "this project was made with a newer
version" dialog, not a crash).

---

## 4. Packaging and release

`electron-builder` produces, per channel:

| artifact | target | notes |
|---|---|---|
| `TWISTCLIP-Setup-<ver>.exe` | NSIS x64 | per-user install (no admin prompt), shortcut + file association, `oneClick: false` |
| `TWISTCLIP-<ver>-portable.exe` | portable | writes data beside itself only if `--portable-data` passed |
| `latest.yml` | update manifest | generated by electron-builder, signed payload |

Signing: `CSC_LINK` / `CSC_KEY_PASSWORD` (or a hardware token via `signtoolOptions`);
when `TWISTCLIP_REQUIRE_SIGNING=1` and no cert is configured, **the build fails**.
Version comes from `package.json`; `app.getVersion()` is the single source in the UI.

Update channel topology:

```
https://updates.twistclip.app/desktop/stable/latest.yml
                                     /beta/latest.yml
                                     /dev/latest.yml
```

Channels are separate directories with separate `latest.yml`; the client stores
`channel` in `desktop.json` and calls `setFeedURL` accordingly. `beta`/`dev` set
`allowPrerelease`. Rollback: the previous installer is kept in the update cache and
`update_history` records the version pair; Settings → Updates → "Go back to <ver>"
downloads that exact version with `allowDowngrade: true` for one run.

Developer release workflow (Phase 11, documented properly then):

```
npm run release -- --channel beta --bump minor
  → bump version, build engine (PyInstaller), build shell, sign, publish artifacts
  → write latest.yml + release notes (CHANGELOG fragment)
  → upload via `npm run publish:beta` (generic provider; HTTPS + token)
```

Every release records: version, channel, engine version, minimum supported engine
schema, notes. Compatibility check on launch: `minShellVersion` in the engine's
`/health` reply; mismatch → non-blocking banner naming the required update.

---

## 5. Phases, with acceptance gates

Each phase ends with: `pytest -q` green, `npm run typecheck` green, `npm run test`
green, a screenshot or transcript proving the new surface, and a doc update.
Nothing is called finished without that evidence.

### Phase 1 — Desktop foundation and design system *(this turn)*
Electron shell, engine supervisor with token auth, typed preload, React+TS+Tailwind,
design tokens, dark/light, rail navigation, title bar, toasts, command palette,
Home + Projects + Create reading real engine data, smoke harness that screenshots
the window, `pytest` + `vitest` green.
**Gate:** `npm run build` produces `dist/electron` and `dist/renderer`; smoke PNG
shows the real project list from SQLite; killing the engine restarts it.

### Phase 2 — Auth, database, project management
Local account table + optional cloud login (JWT), workspace scoping in the UI,
project CRUD parity with the browser SPA, import history, autosave of window state.
**Gate:** create/rename/delete survives restart; a second workspace cannot read the
first's rows (store-layer test).

### Phase 3 — Video import and FFmpeg processing
Drag-and-drop, multi-file queue, progress over SSE, metadata panel, thumbnails,
frozen engine with bundled ffmpeg, first-run asset verification.
**Gate:** import MP4/MOV/MKV/WebM from the window; `doctor` passes inside the frozen
engine; a 4K/60 file is probed and thumbnail'd without a browser.

### Phase 4 — Transcription and automatic clipping
Desktop surface for analyse, clip list with score breakdown, duration controls,
re-rank, keep/discard; Groq/Whisper settings with a real connection test.
**Gate:** 40-second fixture yields ≥3 clips with reasons; keys never appear in a
network response body.

### Phase 5 — Captions and talking-video editing
Template gallery with live preview, word-level editor, per-clip style overrides,
auto-edit presets, filler/pause review with before/after.
**Gate:** caption edit changes the plan hash and the next render shows the change.

### Phase 6 — Reframing and audio cleanup
Face/subject track overlay on the preview, manual keyframes, 9:16 / 1:1 / 16:9,
cleanup chain toggles with audible A/B.
**Gate:** portrait render on a landscape source keeps the tracked subject in frame.

### Phase 7 — B-roll, upscaling, dubbing
Stock provider adapters behind flags, same-file cutaways (already real), upscale with
honest labelling, translate/dub with voice picker and consent gate for cloning.
**Gate:** a French dub renders with synchronised cues; upscale is labelled "sharpen".

### Phase 8 — Professional timeline
Track model (video/text/audio/subtitle), trim/split/merge/crop, waveform, drag and
drop, undo/redo stack over plan diffs, export configuration.
**Gate:** timeline edit round-trips through save → close → open → render, identical
plan hash.

### Phase 9 — Copilot and creator tools
Instruction → structured `EditOperation[]` → preview diff → approval → apply.
Title/description/hashtag/hook generation from the transcript.
**Gate:** "remove pauses and reframe on the speaker" produces exactly two operations,
previewed before any write.

### Phase 10 — Subscriptions, cloud, publishing
Postgres schema mirror, object storage with signed URLs, JWT auth, plan/credit
enforcement, Ghanaian + international payment providers with server-side webhook
verification, Postiz OAuth onboarding, analytics page from real rows.
**Gate:** webhook replay is idempotent; a cancelled subscription loses cloud renders
but keeps local projects.

### Phase 11 — Updates and release infrastructure
electron-updater wired to the three channels, download progress UI, release notes,
rollback, update history, failed-download recovery, `npm run release`.
**Gate:** install vN, publish vN+1 to a local update server, app detects, downloads,
installs, relaunches, projects and keys intact; interrupted download recovers.

### Phase 12 — Testing, optimisation, commercial release
Installer test on a clean Windows 11 VM, upgrade test N→N+1, crash-loop recovery,
cold-start budget (< 2.5 s to interactive with a warm engine cache), memory ceiling,
accessibility pass, docs set, deployment guide.
**Gate:** a clean VM installs from the signed installer, imports, clips, renders,
publishes, updates, and uninstalls without leaving credentials behind.

---

## 6. Deliverable matrix (brief §28 → where it lands)

| # | deliverable | phase | path |
|---|---|---|---|
| 1 | source code | all | repo root |
| 2 | desktop application | 1 | `desktop/` |
| 3 | installable exe | 1 (unsigned) / 11 (signed) | `desktop/release/` |
| 4 | local processing engine | 3 | frozen from `twistclip/` |
| 5 | DB migrations | 2 | `twistclip/store/schema.sql` + `migrate()` |
| 6 | API documentation | 4 | `docs/API.md` generated from OpenAPI |
| 7 | env template | 1 | `.env.example` |
| 8 | Docker config | 10 | `infra/` |
| 9 | tests | all | `tests/` + `desktop/tests/` |
| 10 | update infrastructure | 11 | `desktop/src/main/updates/` |
| 11 | release workflow | 11 | `docs/RELEASING.md` |
| 12 | installation guide | 12 | `docs/INSTALL.md` |
| 13 | developer docs | 12 | `docs/DEVELOPING.md` |
| 14 | deployment guide | 12 | `docs/DEPLOYMENT.md` |

---

## 7. What is explicitly *not* being faked

- No button ships before its action is wired. A section that belongs to a later phase
  is **absent from the rail**, not a disabled icon with a "coming soon" toast.
- No statistic is displayed that is not a row in SQLite or a provider response.
- "AI upscaling" is never claimed for Lanczos+CAS; the UI says "sharpen + scale".
- The clip score is labelled a heuristic 0–100 potential, with its four components
  shown — no engagement prediction, no promise.
- A provider integration without a key shows "not configured", never a demo result.

## 8. Verification harness (built in Phase 1, used by every later phase)

1. `pytest -q` — engine, 225 tests, extended each phase.
2. `npm run typecheck` — `tsc --noEmit` across main, preload, renderer.
3. `npm run test` — vitest: units for supervisor backoff, token signing, paths,
   updater channel resolution, zod schemas.
4. `npm run smoke` — launches the real Electron binary with `TWISTCLIP_SMOKE=<out>.png`,
   which waits for `did-finish-load` + first paint, captures the window to PNG
   via `webContents.capturePage()`, writes a JSON report (engine pid, port, health,
   route, console errors) and quits. This is how "the app starts" is proven, not asserted.
5. `npm run package` — electron-builder, then `sigcheck`-equivalent version read of the
   produced exe.

The screenshot and JSON report from step 4 are the evidence attached to every phase
report.

---

## 9. Open questions for the operator (non-blocking; defaults chosen)

1. **Update host** — assume `https://updates.twistclip.app`; a generic HTTPS host works
   until DNS exists. Default taken.
2. **Signing cert** — none on this machine. Builds stay unsigned locally and the
   release job refuses to publish unsigned when `TWISTCLIP_REQUIRE_SIGNING=1`.
3. **Payment providers** — Paystack + Flutterwave (Ghana) and Stripe (international),
   all server-side webhook verified. Phase 10.
4. **Cloud vendor** — provider-agnostic S3-compatible storage + Postgres; concrete host
   chosen in Phase 10.
5. **Repo history** — `git init` and commit the current green state before Phase 1
   writes anything, unless the operator says otherwise.
