# MyFacelessAI dashboard (localhost:4601) analysis

Source: reverse-engineered via REA web bundle capture on 2026-12-17.
Evidence bundle: `rea-dashboard.evidence.json` in the TwistClip project root.

## App summary
- Name: MyFacelessAI Personal, by coding180.
- Type: client-side dashboard for a faceless video series generator.
- Base URL tested: `http://localhost:4601/dashboard/create`.
- Edition: Personal. One person, no sign-in, no plans, no billing.
- Free vs Premium: Free has limits (3 voices, 2 looks, 2 soundtracks, 30-second videos, English only). Premium unlocks more.
- AI access: own API keys or coding180 credits.

## Routes found
- `/activate`
- `/admin` (AI keys and setup; admin only)
- `/admin#youtube`
- `/dashboard`
- `/dashboard/billing` (redirects to series list in this edition)
- `/dashboard/create`
- `/dashboard/guides`
- `/dashboard/series`
- `/dashboard/series/:id` (detail)
- `/dashboard/series/:id/add` (add one video)
- `/dashboard/series/:id/edit` (edit series)
- `/dashboard/settings`
- `/dashboard/videos`

## Front-end modules
- `js/app.js`: shell, navigation, user menu, theme, setup modal, credits modal.
- `js/ui.js`: shared UI helpers, API calls, sheets, menus.
- `js/data.js`: niches, voices, art styles, caption styles, music, languages, formats, frequencies, references.
- `js/create.js`: 8-step "Create New Series" wizard.
- `js/caption.js`: caption preview.
- `js/premium.js`: free/premium locks and dialogs.
- `js/updates.js`, `js/support.js`, `js/aicheck.js`: updates, support tickets, setup test.
- `js/pages/*.js`: series list/detail, videos, guides, settings, video viewer, schedule, common helpers.
- `js/components/*.js`: shell, core, overlay, video.

## Wizard steps (`/dashboard/create`)
1. Pick a topic
2. Voice & language
3. Soundtrack
4. Visual look
5. Captions
6. Extras
7. Where to post
8. Name & schedule

Wizard modes:
- New series
- Edit series
- Add one video to an existing series
- One video vs series
- From a ready-made topic, custom topic, or from a video reference

## Main concepts
- Series (campaigns): name, topic, format, language, voice, art style, caption style, music, schedule, frequency, video duration.
- Videos: generated from a series, can be scheduled, retried, stopped, reported.
- Looks: built-in plus admin-added visual styles.
- References: upload a video, extract its story, write a new video from it.
- Credits: coding180 credits pay for AI; low balance warning at under 2.
- Premium: unlocks voices, looks, soundtracks, longer videos, more languages, posting.

## API endpoints observed in client code
- Auth/setup: `POST /auth/logout`, `POST /register`, `POST /quit`, `GET /me`, `GET /looks`, `POST /admin/check`, `POST /admin/settings`, `POST /admin/credits/link`, `GET /admin/report`.
- Series: `GET /campaigns`, `GET /campaigns/:id`, `POST /campaigns`, `PATCH /campaigns/:id`, `DELETE /campaigns/:id`.
- Videos: `GET /videos`, `GET /videos/:id`, `DELETE /videos/:id`, `POST /videos/schedule`.
- References: `GET /reference/:id`, `POST /reference?name=`, `DELETE /reference/:id`.
- Uploads: `POST /upload?filename=`.
- YouTube: `GET /youtube/connect`, `DELETE /youtube`.
- Support: `GET /support/tickets`, `GET /support/tickets/:id`, `POST /support`, `GET /support/report`.
- Updates: `GET /updates`, `GET /updates?check=0`, `POST /updates/seen`, `POST /updates/dismiss`.
- License: `DELETE /license`.

## Notes for TwistClip
- This app is a good reference for a guided creation wizard, free/premium gating, and credits.
- Its dashboard uses a stable shell with a fresh `<main>` per page and a client-side router.
- API calls are simple REST calls from the browser; no sign-in in the Personal edition.
- Store this file as project knowledge; do not treat it as TwistClip source code.