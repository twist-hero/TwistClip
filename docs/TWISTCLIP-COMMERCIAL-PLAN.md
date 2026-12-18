# TWISTCLIP DESKTOP — commercial implementation plan
# Rewritten from the 28-point brief into a buildable product plan.

Status: draft for the owner to approve or cut.
Root spec: the 28-point TWISTCLIP DESKTOP brief.
Real starting point: `docs/IMPLEMENTATION-PLAN.md`, `docs/REPOSITORY-INSPECTION.md`,
and the existing `desktop/` Electron + TypeScript + Tailwind build.
This file does **not** replace those. It turns the brief into a sequence that can
actually ship, with honest cuts.

---

## 0. What this plan is and is not

This plan is for a commercial Windows desktop application, not a browser page.
It keeps the brief’s goals:
- own window and installer,
- offline local projects,
- secure key storage,
- real video processing,
- update path,
- later cloud and billing.

This plan is **not** a promise to build all 28 brief sections at once.
That scope is a full commercial platform, not one build.
The first shipped version is a believable commercial desktop app with real
processing and a real installer, then cloud, billing, and publishing added after.

---

## 1. The product shape we are building

Two processes, one contract:
- `TWISTCLIP.exe` — Electron main window, tray, menus, updater, supervisor.
- `twistclip-engine.exe` — Python FastAPI engine, SQLite, ffmpeg, ASR, LLM, SAPI dubbing.

The renderer talks to the engine over `http://127.0.0.1:<port>/api/v1/*`.
The main process injects the bearer token on those requests.
The renderer never sees Node, keys, or the token.

This shape already exists in the approved `docs/IMPLEMENTATION-PLAN.md`.
The desktop build does not reinvent the engine. It wraps the engine we already have.

---

## 2. The real scope for the first commercial build

### In scope for V1
- Electron + React + TypeScript + Tailwind desktop shell.
- Dark professional UI, collapsible rail, keyboard shortcuts, notifications, context menus.
- Import local video, drag-and-drop, multiple files, metadata, preview, project organization.
- Real engine features that already exist and already work:
  - probe, audio envelope, silence/speech mask,
  - transcription ingest,
  - heuristic clip scoring 0–100,
  - ASS captions with templates,
  - auto-edit pause/filler cut with re-timed captions,
  - translate + dub through the existing gateway,
  - upscale as Lanczos + sharpen, labelled honestly,
  - same-file B-roll cutaways, not stock,
  - render, plan cache, packaging.
- Local SQLite projects, offline-first.
- DPAPI-encrypted keys, never returned to the renderer in clear.
- One real export path with real FFmpeg output.
- Authenticated local loopback API with per-launch token + origin gate.
- Installer scaffolding, icon, version info, portable + NSIS concepts,
  signed only when a cert is present.

### Deferred to later versions
- Google Drive and live-stream ingest.
- Stock B-roll and AI-generated supporting visuals.
- Full multi-track timeline with drag-on-cards and a real playhead.
- Batch queue UI.
- Social publishing OAuth onboarding UI and scheduled publishing.
- Cloud sync, PostgreSQL, object storage, accounts, plans, billing, webhooks.
- Plugin architecture.
- Automatic signed updates from a release channel.
- Full commercial analytics dashboard.

Deferred items are not thrown away. They are moved out of V1 so V1 can be real.

---

## 3. Shipping order

### Phase 1 — Desktop foundation and design system
Deliverable: a windowed Electron app that launches, shows a dark professional UI,
has the 12-section rail, theme toggle, keyboard shortcuts, notifications, context
menus, and talks to the engine through the typed bridge.

### Phase 2 — Authentication, database, project management
Deliverable: a real desktop data layer with SQLite, an install ID, account/local
mirror tables, project create/open/delete, and a guarded local API.
No cloud accounts yet. The local layer must be ready to mirror cloud truth later.

### Phase 3 — Video import and FFmpeg processing
Deliverable: local import, drag-and-drop, metadata, preview, and the engine
shipped frozen beside the app so customers do not install Python or FFmpeg.
This is the phase that makes the app real for a user.

### Phase 4 — AI transcription and automatic clipping
Deliverable: transcription ingest and heuristic scoring 0–100 in the desktop UI,
with the honest rule that the score is a potential indicator, not a guarantee.

### Phase 5 — Captions and talking-video editing
Deliverable: caption templates, word cues, preview, and auto-edit cut controls
in the app.

### Phase 6 — Reframing and audio cleanup
Deliverable: aspect-ratio reframe controls and audio cleanup preview in the app,
using the engine capabilities that already exist.

### Phase 7 — AI B-roll, upscaling, dubbing
Deliverable: same-file B-roll placement, honest upscale labelling, and
translate + dub in the app where a working translator key exists.

### Phase 8 — Professional timeline editor
Deliverable: a real timeline surface with clip trimming, split, join, and
reorder, then tracks and drag later.
A partial editor is not marketed as a full editor.

### Phase 9 — AI copilot and creator tools
Deliverable: an in-app copilot that turns plain instructions into structured
edit operations, with preview and approval before destructive edits, plus title
and caption content generation.

### Phase 10 — Subscriptions, cloud, publishing
Deliverable: only after the local product is real.
This is where PostgreSQL, object storage, OAuth social publishing, billing,
and usage quotas enter.
Do not build billing mocks and call them working.

### Phase 11 — Automatic updates and release infrastructure
Deliverable: signed NSIS installer concepts, update channel config,
version check, and a real release workflow.
Unsigned local builds can be tested; shipping signed updates needs the operator’s
certificate. The build must refuse to publish unsigned when signing is required.

### Phase 12 — Testing, optimization, commercial release
Deliverable: engine tests preserved, desktop tests added, installer and update
tests where possible, release packaging, and a commercial deployment guide.

---

## 4. Commercial meaning of each deferred item

- Stock B-roll and AI B-roll providers: not in V1 because the current engine
  uses same-file cutaways. External stock means licensing and attribution work.
- Cloud sync and Postgres: not in V1 because the product is local-first now.
  Cloud becomes a separate deployment and account layer later.
- Billing and plans: not in V1 because billing without a working product is
  just a payment screen.
- Signed updates: not in V1 unless the release environment supplies a cert.
  Otherwise V1 ships a real installer that can update later once signing is in place.

---

## 5. What “done” means for each phase

A phase is done when:
- the feature exists in the windowed app, not only in the engine,
- it works against a real file or real project,
- it is not advertised as more than it is,
- the existing engine tests still pass,
- the desktop build still compiles and packages.

---

## 6. Risks the owner must accept for a real commercial build

1. No VCS yet. A commercial product should be in git before Phase 2.
2. Customers cannot be asked to install Python, FFmpeg, or pip packages.
   The engine must ship frozen.
3. The local API must be authenticated before the window exists.
4. The README must stop claiming directories and features that do not exist.
5. Signed installers and signed updates need a certificate.
   This machine may not have one.
6. Some Python wheels may not exist for the frozen runtime Python.
   The shipped runtime may need to be pinned separately from dev Python.

---

## 7. Owner decisions this plan needs

1. Is this V1 sold to paying customers, or is it a believable commercial demo?
2. Is the first shipped thing a local desktop app, or a full install + update +
   cloud + billing stack?
3. Is external stock B-roll in scope, or is same-file cutaway the honest V1?
4. Is the frozen engine runtime Python pinned separately from the dev Python?
5. Does the owner have a signing certificate for the installer and updates,
   or do we ship unsigned locally first and sign later?

If the owner answers those, I can turn this plan into the next concrete phase
with explicit files, tests, and a real packaging path.
