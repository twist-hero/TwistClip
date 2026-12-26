# TWISTCLIP

**Website and download: [TwistClip, the free Windows app that turns long videos into short clips](https://twistclip.site)**

Long video → captioned short clips. Owned analysis, reproducible renders, no rented-inference ceiling.

This repository is the implementation of `research/oclip/twistclip-technical-blueprint.md`, built against
the behavioural model of the reference application documented in `research/oclip/`.

---

## What works right now

Run it and you get a working product:

```powershell
python -m pip install -e .
python -m twistclip.cli serve
# open http://localhost:8080
```

### The screens

| Page | What it does |
|---|---|
| Home | Paste a link or upload a file, then **Make clips**. Shows the last project and anything still running. |
| Make clips | Shape, length, number of clips, genre and captions, with a phone preview drawn to scale. For a link you can fetch only a part, and you can type names so the captions spell them right. |
| My projects | Every clip with its score and the reason it was picked. |
| Editor | Cut words, move captions, add moving graphics, change layout, add music, undo. |
| Faceless videos | Topic to finished video. In the comic look TwistClip draws and moves the stickman itself, so he is the same in every scene. Needs one AI that draws: Pollinations, Cloudflare (free every day), Hugging Face, OpenRouter, Google Gemini, OpenAI or NVIDIA. With more than one, the next draws when the first fails. |
| Brand style | Caption colours, watermark, logo, intro and outro, previewed on a phone. |
| Settings | AI setup, exports, storage, this PC, projects and the live log. |
| Health | What works, what does not, and what to do about it. |
| Connect AI agents | Ready-made config for each MCP client. |

New users get a short tour over the real pages. The **?** button in the left bar opens the setup guide and
can start the tour again.

### Make the setup file (TwistClip-Setup.exe)

```powershell
powershell -ExecutionPolicy Bypass -File setup\build.ps1
```

This makes `dist\TwistClip-Setup.exe`, one file with TwistClip, Python and ffmpeg inside. People open it, press
**Install** and get a TwistClip icon. It installs for one Windows account in `%LOCALAPPDATA%\Programs\TwistClip`,
needs no administrator password, and can be removed under **Installed apps** in Windows. Projects and keys stay in
`%LOCALAPPDATA%\TWISTCLIP`.

- Build it from the commit that is on `main`. An installed copy compares itself with `main` each time it starts and
  updates **without asking**. So a new setup file is only needed when Python, ffmpeg or the small window changes.
- The icon opens `TwistClip.exe`, a small window that runs `scripts\start.ps1` and stops everything when it closes.
- The optional ClipsAI finder is not included. The built-in one is used.
- The file is not signed, so Windows can show a blue warning: **More info**, then **Run anyway**.
- `-KeepParts` uses the Python and ffmpeg of the last build again and is much faster.

### Make the Mac app (TwistClip-Mac-Apple.dmg and TwistClip-Mac-Intel.dmg)

A Mac app can only be made on a Mac, so GitHub makes both. Every push runs `.github/workflows/tests.yml`: all
tests on Windows, on a Mac with an Apple chip and on one with an Intel chip. The Macs also build the app, install
it, open it, let it update itself and make a clip. The finished files are under **Artifacts** on the page of that
run. On a Mac of your own, `bash setup/mac/build.sh` makes the one for that Mac.

- `scripts/start_mac.py` does on a Mac what `scripts/start.ps1` does on Windows. It looks at the same `main` branch
  when TwistClip opens and installs a new version **without asking**, so both get every change at the same time.
- A version without `scripts/start_mac.py` is never installed on a Mac.
- The code runs from `~/Library/Application Support/TwistClip App`. Projects and settings are in
  `~/Library/Application Support/TWISTCLIP`. Saved keys are encrypted, and the key for that is in the Mac's Keychain.
- The app is not registered with Apple, so the first time it needs **System Settings, Privacy & Security, Open
  Anyway**. The steps are in a text file next to the app.

### Share it with a friend (Windows one-click)

Double-click **`Make-Share-Zip.bat`**. It builds a clean zip in `dist\` (for example
`dist\TwistClip-share-20261218-1530.zip`) with everything needed to run the web app, leaving out `.git`,
`.venv`, logs, tests and developer notes. Send that zip to your friend. They unzip it and double-click
**`Start-TwistClip.bat`** (a plain-text walkthrough for friends is included in
**`HOW-TO-INSTALL-TWISTCLIP.txt`**). A Command Prompt window opens, and the launcher:

1. Reuses TwistClip if it is already running on this PC (just opens the browser), otherwise picks a free port
   starting at `8080`.
2. Checks GitHub for a newer version and installs it automatically before starting (see below).
3. On first run only: installs Python 3.12 if no Python 3.11+ is found (per-user, no admin prompt), creates
   `.venv`, and installs the Python packages with `pip install -e .`.
4. Finds `ffmpeg`/`ffprobe` on the PC; if they are missing it downloads a static build into
   `%LOCALAPPDATA%\Programs\ffmpeg\bin` (again, no admin prompt).
5. Shows a TWISTCLIP PRO startup screen with the version and build, folder, data folder and Python/ffmpeg
   status, then starts the web app and opens `http://localhost:8080/` in the default browser.

Keep the Command Prompt window open while using the app; press `Ctrl+C` or close it to stop the server.
Later runs skip the installs and start in a few seconds. On first run the launcher also offers the
optional ClipsAI scorer with a live loading line; press **C** while it installs to cancel and install
it later. Each person still enters their own AI keys (for example the Pollinations key for faceless
videos) under **Settings → AI setup**; keys are never shared. They live in `%LOCALAPPDATA%\TWISTCLIP`,
and updates never touch them.

### Use it on your phone

Open **Use on your phone** in the left bar, press **Turn on phone access** and scan the code with your
iPhone. TwistClip opens in Safari over your home Wi-Fi, and your PC does the work.

- It is off until you turn it on, and off again when TwistClip closes.
- A phone needs the one-time code from the PC. You can remove a phone at any time.
- Keys, settings, brand style and posting stay on the PC, and a phone cannot open files on it.
- The connection is plain `http` inside your network. Use it at home, not on public Wi-Fi.

**Away from home.** The same page can open TwistClip from anywhere, also on mobile data. It uses
[Tailscale](https://tailscale.com) Funnel, so nothing is opened on your router. Install Tailscale on the PC, choose a
password, turn away access on and add your phone while you are at the PC.

- Your PC must be on with TwistClip open. Away access closes when TwistClip closes.
- A phone needs both the one-time code and your password. It signs in again every 30 days.
- The connection is encrypted between the phone and your PC.

The rules are in `apps/api/phone.py` and `apps/api/away.py`. A new API route is closed to phones until it is added there.

### Send updates to friends automatically

Friends' copies check the repository configured in `scripts\update-source.json` (currently
`https://github.com/twist-hero/TwistClip.git`, branch `main`) every time they start:

- If the copy is a git clone, the launcher runs a fast-forward `git pull` (local code changes are left alone).
- If the copy came from a share zip, it downloads that branch's archive from GitHub, swaps in the new `apps\`
  and `twistclip\` code, and updates the launcher files while keeping `.venv`, `tools\yt-dlp`, and user data
  intact. Python packages are only reinstalled when `pyproject.toml` changes.

So the workflow is just: make your changes, commit them, and `git push` to `main`. Friends get the update the
next time they start TwistClip (if the app is already open, close the TWISTCLIP window first).

To tell people what changed, add a version at the top of `apps\api\news.json`. The app shows it in a small
message after the update, and in Settings under Updates. Without a new entry it only says that it was updated.

**Important:** automatic updates need the GitHub repository to stay **public** (or the friend's copy must
have git access to it). The share zip needs to include the updated launcher only once; after that, future
updates arrive automatically.

No API keys required. The heuristic scorer produces clips, transcripts come from a sidecar SRT or a
local ASR engine when one is installed, and renders run through ffmpeg. Adding a model key upgrades
the selection quality; it does not gate the product. That is a deliberate inversion of the reference,
which refuses to create a project until two provider keys are configured.

The same two free keys the reference asks for also work here, and you can paste them in the app:
**Settings → AI setup**. Paste any key in the box on top and press **Add key**: TwistClip sees whose key
it is, tests it and stores it. The clip below shows what each helper makes: an AI model picks the moments
and writes the title, a picture AI draws faceless videos and an AI that listens writes the captions.
A picture AI that costs money never draws until you turn it on, also when its key is already saved for writing.
Posting to YouTube and TikTok needs no helper: connect them on the **Social profiles** page. Each can be
connected with one press when twistclip.site offers it; the steps for the website's owner are in `docs/TIKTOK-SIGN-IN.md` and `docs/YOUTUBE-SIGN-IN.md`. Open a helper to get, change or remove its key.
They are saved in `<data dir>/settings.json`, which only your user account can read, and the browser
never gets the value back, only a mask. A saved key wins over `GROQ_API_KEY` /
`OPENROUTER_API_KEY` in the environment. Remove a key in the same page and the app falls back to
the local scorer and any sidecar transcript.

The AI model can come from OpenRouter, Claude, Google Gemini, Groq, Mistral, Cohere, NVIDIA or Kenari.
Open **Finds the best part and writes the title** to see the list. TwistClip tries it from the top, and
when a model is busy or fails, the next one takes over by itself. You can add, test, move and remove
models. The captions have a list like it, under **Listens and writes the captions**: Pollinations, Groq, Cloudflare,
Deepgram, OpenRouter and Cohere, and speech on this computer at the end. Only services that say when each
word is spoken are there. Claude needs a paid API key from Anthropic: a Claude Pro or Max plan does not include one. To
use such a plan, connect the Claude app to TwistClip on the **Connect AI agents** page instead.

**Requirements:** Python 3.11+, an `ffmpeg`/`ffprobe` binary. On Windows without ffmpeg on PATH set:

```powershell
$env:TWISTCLIP_FFMPEG = "C:\path\to\ffmpeg.exe"
$env:TWISTCLIP_FFPROBE = "C:\path\to\ffprobe.exe"
```

Link import needs `yt-dlp` on PATH or pointed at directly:

```powershell
$env:TWISTCLIP_YTDLP = "C:\path\to\yt-dlp.exe"
```

---

### Moving graphics

The editor's **Motion** tab adds animated titles, name tags, rolling numbers, quotes, follow buttons and lists.
[HyperFrames](https://github.com/heygen-com/hyperframes) (Apache-2.0) draws them for the export. It is not part of
the first install: press **Get moving graphics** in that tab once (about 150 MB of disk space, kept in
`<data dir>/motion`). It uses Node 22.19 or newer when the PC has it, and otherwise fetches its own copy. The first
export with graphics takes longer; later exports reuse the finished drawings.

---

## Layout

```
twistclip/
├── domain/          pydantic models: Word, Transcript, Clip, ClipState, RenderPlan, Entitlements
├── media/           ffprobe wrapper, render-plan compiler, ASS caption builder, audio analysis
├── pipeline/        ingest, transcribe, score, render, package, job runner
├── store/           SQLite persistence (schema mirrors the Postgres target)
├── llm/             model gateway with prompt cache; heuristic fallback
apps/
├── api/             FastAPI service: REST v1 + SSE job events + the app shell
│   └── static/      the app itself: plain JavaScript modules, one per page, no build step
└── web/             Next.js client (production front end)
tests/               golden-file renders, plan-compiler units, scoring, tenancy
infra/               Dockerfiles and compose
```

`twistclip/domain` and `twistclip/media` are the blueprint's `packages/domain` and `packages/media`,
merged into one distributable because they always deploy together. The import boundary is enforced by
tests, not by packaging.

---

## The one idea worth understanding

A render is a pure function of its inputs:

```
render = f(source_sha256, analysis_version, clip_state, brand_kit_version, output_profile)
```

`ClipState` (what the user edited) compiles to a `RenderPlan` (an explicit, versioned document —
canvas, crop keyframes, caption track, audio chain, output codec). The plan is hashed. Identical plan
hash returns the existing file. That single decision gives:

- re-export for free,
- undo as a stack of plan diffs,
- a support ticket that reproduces bytes,
- `plan` as the only contract between the editor, the API and the renderer.

The reference compiles its edits into ffmpeg argv inside a 75 KB module, so none of the above is
possible there.

---

## Commands

```powershell
python -m twistclip.cli serve                  # API + app on :8080
python -m twistclip.cli doctor                 # check ffmpeg, ffprobe, fonts, db, storage
python -m twistclip.cli probe <file>           # media metadata
python -m twistclip.cli plan <file>            # compile a plan and print the ffmpeg argv
python -m twistclip.cli clips <file>           # run analysis only, print clip candidates
python -m twistclip.cli run <file>             # full pipeline: ingest → score → render
python -m twistclip.cli demo                   # synthesise a test video and run the whole pipeline
pytest -q                                      # 40+ tests, no network, no keys
```

`demo` is the fastest proof: it generates a 40-second test clip with ffmpeg, runs analysis and render,
and prints the output path. It needs nothing but ffmpeg.

---

## MCP bridge (AI agents)

`tools/mcp_server.py` is an MCP server with two transports: stdio and HTTP. It exposes
projects, clips, renders, auto-edit, packaging, faceless videos, jobs and a status check as 20 tools.
An agent can write the story of a faceless video itself. It can never post one.
Start TWISTCLIP first. The **Connect AI agents** page in the app shows a ready-made config for every
client below, with a Copy button.

HTTP (Streamable): `http://127.0.0.1:8080/api/v1/mcp` - `POST` one JSON-RPC message.
No Python path needed. Clients: Freebuff, OpenCode, Cursor, and any other HTTP client.

stdio (a child process):

```json
{
  "mcpServers": {
    "twistclip": {
      "command": "C:\\Users\\APC\\AppData\\Local\\Programs\\Python\\Python314\\python.exe",
      "args": ["C:\\Users\\APC\\OneDrive\\Desktop\\TWISTCLIP\\tools\\mcp_server.py"],
      "env": { "TWISTCLIP_URL": "http://127.0.0.1:8080" }
    }
  }
}
```

- **Freebuff:** `.agents/mcp.json`, or Settings -> MCP -> Add server.
- **OpenCode:** the `mcp` block in `opencode.json` (`"type": "local"`).
- **Claude Code:** `claude mcp add twistclip -- "<python>" "<server>"`.
- **Codex CLI:** `[mcp_servers.twistclip]` in `~/.codex/config.toml`.

Claude Desktop, edit `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "twistclip": {
      "command": "C:\\Users\\APC\\AppData\\Local\\Programs\\Python\\Python314\\python.exe",
      "args": ["C:\\Users\\APC\\OneDrive\\Desktop\\TWISTCLIP\\tools\\mcp_server.py"],
      "env": { "TWISTCLIP_URL": "http://127.0.0.1:8080" }
    }
  }
}
```

Cursor, create or edit `.cursor/mcp.json` in the project with the same `mcpServers` block.
Restart the client after saving.

Verify a tool call from a shell (TWISTCLIP must be running):

```powershell
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_projects","arguments":{"limit":5}}}\n' | python tools/mcp_server.py
```

The second line should return `isError: false` with the project list.

## Design decisions that differ from the reference

| Decision | Reference | Here |
|---|---|---|
| Inference | rented; product refuses to run without keys | heuristic scorer ships; model is an upgrade |
| Job durability | dies on restart, work discarded | job rows persist, artifacts resume |
| Render identity | argv built inline | hashed `RenderPlan` |
| Audio | unnormalised | `loudnorm` + high-pass + de-ess + ducking |
| Captions | ASS styles only | ASS fast path + safe-area reflow per destination |
| Tenancy | one local user | `workspace_id` on every row, enforced in the store layer |
| Secrets | plaintext JSON | env/secret store, never in the DB |
| Ceiling | 1 hour, quota-driven | entitlement value, technical not commercial |

---

## Status

Phase 0, the Phase 1 parity core, and durable resume (the first Phase 2 item) of
`research/oclip/implementation-roadmap.md` are implemented: ingest, probe, transcript ingestion,
layered selection, plan compilation, render, packaging, job durability, and the API.

The loudness envelope and the face track are stored per source in `artifacts`, tagged with a
version. A retried job, a second analysis, or a second project on the same file reuses them and
recomputes only the stages that are missing. Analysis backends that need large wheels (`faster-whisper`, `pyannote`,
`insightface`) are behind the `analysis` extra and load lazily — the pipeline degrades to the
heuristic path rather than failing when they are absent.
