# TWISTCLIP DESKTOP — commercial scope decision

This file records the scope of the first commercial build, not the whole 28-point
brief. The brief is the target. This file is the cut that makes the target reachable.

---

## 1. The first commercial build is a real desktop app, not a full platform

The 28-point brief describes a commercial platform:
- installer,
- offline local editing,
- AI clipping, captions, reframe, upscale, dubbing,
- cloud, accounts, billing, publishing,
- updates,
- plugins.

Building all of that in one pass is not a believable commercial release.
It is a suite of products.

So the first commercial build is:
- a windowed Electron desktop app,
- with real local video import,
- real local editing powered by the existing engine,
- a real installer concept,
- honest labelling of what each AI feature does,
- no fake buttons and no simulated functionality.

Cloud, billing, signing, and publishing are deferred until the local app is real.

---

## 2. In scope for V1

- Electron + React + TypeScript + Tailwind desktop shell.
- Professional dark UI, collapsible rail, keyboard shortcuts, notifications,
  context menus, spans, and resize-aware layouts.
- Local video import: drag-and-drop, multiple files, metadata, preview,
  project organization.
- Real engine features already working and surfaced in the app:
  probe, transcription ingest, heuristic 0–100 clip scoring,
  ASS captions with templates, auto-edit cut with re-timed captions,
  translate + dub, honest upscale, same-file B-roll cutaways, render, packaging.
- Local SQLite projects, offline-first.
- DPAPI-encrypted keys, never returned to the renderer in clear.
- One real export path with real FFmpeg output.
- Authenticated local loopback API with per-launch token and origin gate.
- Installer scaffolding, icon, version info, NSIS and portable concepts,
  signed only when a certificate is present.

---

## 3. Deferred to later builds

- Google Drive and live-stream ingest.
- Stock B-roll and AI-generated supporting visuals.
- Full multi-track timeline with drag-on-cards and a real playhead.
- Batch queue UI.
- Social publishing OAuth onboarding and scheduled publishing.
- Cloud sync, PostgreSQL, object storage, accounts, plans, billing, webhooks.
- Plugin architecture.
- Signed automatic updates from a release channel.
- Full commercial analytics dashboard.

Deferred items are still part of the product goal. They are not deleted.
They are moved out of V1 so V1 can actually ship.

---

## 4. Honest labelling rules

These are product rules, not just engineering rules:

- Clip potential score is a 0–100 indicator. It is not a guarantee of engagement.
- Upscale is Lanczos scale plus sharpen when the source is smaller than the output.
  It is not advertised as AI super-resolution.
- B-roll in V1 is cutaways from other parts of the same source file.
  It is not stock and not an image API.
- Dubbing is a Windows SAPI voice mixed at cue times.
  It is offline and robotic; that is the current reality.
- Translation uses the existing translator gateway.
  If the key is not working, the feature says so in plain words.
- A partial editor is not marketed as a full editor.

---

## 5. Commercial release criteria

V1 is ready to be called a commercial desktop build when:
- it installs or runs as a real app,
- it imports and renders real media,
- it stores projects locally,
- it keeps keys safe,
- it does not fake any visible feature,
- the existing engine tests still pass.

Signed installers and signed updates are a release-environment concern.
If the certificate is not available, V1 ships the local installable build
and the update path is wired but unsigned until signing is in place.

---

## 6. What V1 is not

V1 is not:
- a cloud SaaS product,
- a billing product,
- a stock footage product,
- a full timeline editor,
- a signed release with an update channel,
- a plugin platform.

If any of those is required right now, the scope must be rewritten before
work continues.
