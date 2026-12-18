# OpenCode desktop 2.5.1 — REA check of the new update

Subject: `C:\Users\APC\AppData\Local\Programs\ai.opencode.desktop` (installed 2026-12-09 19:34)
Method: REA `inspect_electron_fuses`, `inspect_artifact`, `audit_release_exposure`,
`analyze_javascript_application` (structure-only), plus direct container reads of
`resources/app.asar` for facts REA reports as containing rather than parsing.
Nothing was executed. Every claim below is tagged **[observed]** (bytes on disk /
provider output) or **[derived]** (static inference from those bytes).

---

## 1. Identity

| item | value |
|---|---|
| `OpenCode.exe` | 246,614,920 B · PE x86_64 · ProductVersion **2.5.1** · sha256 `4c98c6dcb8c6778f7bfea32cdf7b38442383258efcba98ebf9250a0a6d7aeaaa` **[observed]** |
| `resources\app.asar` | 256,552,764 B · sha256 `afd79a2f8b28a2ba960f0a9ba06b93ae4d96e56afd4b14d144a87e98a844ac56` **[observed]** |
| `resources\opencode-cli.exe` | 263.6 MB · same version marker (`opencode-cli.version` = `2.5.1`) **[observed]** |
| app manifest | `@opencode/desktop` 2.5.1 · `main: ./out/main/index.js` · `type: module` · MIT **[observed]** |
| asar inventory | 12,354 nodes / 11,890 files / 12,918 occurrences, coverage complete **[observed]** |
| update channel | `generic` → `https://opencode.ai/update/api/latest/desktop/opencode/`, channel `latest`, cache dir `@opencodedesktop-updater` **[observed]** |

Four ASAR integrity contradictions were recorded: the declared digests for the
`@lydell/node-pty-win32-x64` native prebuilds (`conpty.node`, etc.) do not match
their companion files because Authenticode was applied **after** packing;
stripping `IMAGE_DIRECTORY_ENTRY_SECURITY` restores the declared SHA-256
**[observed, REA `inspect_artifact`]**. Practical meaning: as shipped, those
entries are "observed-untrusted" — the manifest is not the authority any tool
can verify against.

## 2. Container layout **[observed]**

```
app.asar
├── package.json                        858 B
├── out/main/      ~700 chunks          (entry index.js 63,938 B)
│                   desktop-DxLiX7Xy.js 255,741 B   window/host orchestration
│                   host-6EmTqqzO.js    113,521 B
│                   pane-B7Qnv6iv.js    298,811 B
│                   index.js             63,938 B   Electron main
│                   Latch/effect/es6/dist (vendored), 10 × i18n chunk per language
├── out/preload/index.cjs                832 B
└── out/renderer/  6,074 files           (main-BRR-kxQm.js 3.5 MB + 2,600 maps)
```

Maps: **2,596 `.map` files, 76.5 MB total**, including
`out/renderer/assets/main-BRR-kxQm.js.map` at 16.6 MB with 1,007 `sources`
and 1,007 populated `sourcesContent` entries **[observed]**. The original
TypeScript of the renderer ships in the release: `src/shared/ipc-transport.ts`,
`src/renderer/ipc-client.ts`, `src/renderer/desktop-app.tsx`,
`src/renderer/startup/{root,sentry}.ts`, `packages/ui/src/context/*`,
Solid 1.9.17, `@solid-primitives/*` **[observed]**.

## 3. Electron fuses **[observed]** (`inspect_electron_fuses`, sentinel @ 199,556,088, wire v1, 9 fuses, complete)

| fuse | state | reading |
|---|---|---|
| RunAsNode | **disabled** | `ELECTRON_RUN_AS_NODE` cannot turn the app into a bare Node host |
| EnableNodeOptionsEnvironmentVariable | **enabled** | `NODE_OPTIONS` is honoured by the main process |
| EnableNodeCliInspectArguments | **disabled** | `--inspect` on the binary is not honoured |
| EnableEmbeddedAsarIntegrityValidation | **disabled** | no asar digest enforcement at load |
| OnlyLoadAppFromAsar | **disabled** | the app may load from a directory; asar substitution is not blocked |
| LoadBrowserProcessSpecificV8Snapshot | disabled | — |
| GrantFileProtocolExtraPrivileges | enabled | `file://` keeps extended privileges |
| WasmTrapHandlers | enabled | — |
| EnableCookieEncryption | enabled | Chromium cookie jar encrypted at rest |

## 4. Release-exposure audit **[observed, REA `audit_release_exposure`]**

| check | status | severity | counts |
|---|---|---|---|
| `electron.asar_integrity` | **exposed** | medium | 4 images, 1 implication |
| `electron.only_load_from_asar` | **exposed** | medium | 4 images, 1 implication |
| `packaging.extractable_payload` | exposed | low | 11,495 readable members / 402 unreadable |
| `native.pdb_path` | exposed | low | 6 examined, 5 paths, 14 failed |
| `javascript.source_maps` | unknown | — | 11,347 skipped — the auditor scans beside the exe; the maps live **inside** the asar (see §2) |
| `electron.run_as_node` / `node_cli_inspect` | unknown | — | fuse-dependent; resolved in §3 |
| `text.credential_markers` | unknown | — | 880 members scanned, 11,027 skipped |
| `native.hardening`, `macho.*`, `android.manifest` | not assessed | — | not applicable to this target |

## 5. Window and navigation surface **[observed + derived]**

From `out/main/index.js`, `BrowserWindow` construction:

```js
webPreferences: {
  preload: path.join(dir, "../preload/index.cjs"),
  contextIsolation: true,
  nodeIntegration: false,
  sandbox: true,
  zoomFactor,
  additionalArguments: ["--opencode-window=" + encodeURIComponent(JSON.stringify(cfg))]
}
```

- `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true` — the
  renderer has no Node surface; all privilege crosses through the preload **[observed]**.
- `setWindowOpenHandler` → `{action: "deny"}`, external URLs forwarded to the
  opener callback; `will-navigate` → `preventDefault()` for non-internal targets
  **[observed]**.
- Privileged schemes: `oc:` via `protocol.registerSchemesAsPrivileged` with
  `secure, standard, supportFetchAPI, corsEnabled, stream, codeCache`;
  `opencode:` registered with `setAsDefaultProtocolClient` (OS deep-link
  handler); one further scheme is registered from a dynamic expression REA
  reports as unresolved (`...et`) **[observed, REA graph: 3 × url-scheme]**.
- `webRequest` is scoped to `http://127.0.0.1/*` and `http://localhost/*`
  only. `onBeforeSendHeaders` injects
  `Authorization: Basic base64("opencode:" + serverPassword)` for a top-level
  frame whose origin equals the local server, when the header is absent.
  `onHeadersReceived` then forces `Access-Control-Allow-Origin: *`,
  `Access-Control-Allow-Headers: *, authorization`,
  `Access-Control-Max-Age: 7200` and
  `Document-Policy: include-js-call-stacks-in-crash-reports` **[observed]**.
- Renderer bootstrap is taken from the `--opencode-window=` argv element,
  JSON-parsed in the preload. `initialUrl` is normalised: anything whose origin
  is not `http://localhost` collapses to `/settings` **[observed]**.

## 6. IPC and bridge **[observed, REA `analyze_javascript_application`]**

REA graph summary: `browser_windows: 3`, `explicit_web_preferences: 10`,
`context_bridge_apis: 1`, `exposed_api_members: 5`, `ipc.operations: 4`,
`literal_channels: 3`, `main_handlers: 1`, `renderer_listeners: 2`,
`sender_validation_observations: 0`, `electron_semantics: partial`.

| channel | side | mode | note |
|---|---|---|---|
| `desktop-rpc-port` | renderer | `ipcRenderer.on` | receives a `MessagePort` and re-posts it: `window.postMessage("desktop-rpc-port", "*", [port])` — all further app RPC rides that port, out of the IPC channel |
| `desktop-window-snapshot` | main `handle` / renderer `invoke` | request/response | returns `{storage, plugins}`; the handler rejects when `event.senderFrame?.url` is not the app's own frame |
| `opencode:drag-cancel` | renderer | `on` | dispatches a DOM event; no payload |

`contextBridge.exposeInMainWorld("electron", …)` exposes exactly:
`bootstrap`, `getPathForFile`, `plugins`, `storageSnapshot`, `windowID`
**[observed — REA member list, zero unknown members]**.

## 7. Local state **[observed]**

Main process opens `node:sqlite` (`DatabaseSync`) with three migrations:

```
20260906234153_drafts   CREATE TABLE blob(id, data BLOB) ; document(key, value)
20260906234220_state    CREATE TABLE state …
20260930041551_extension
```

Per-window files: `opencode.global.dat`, `default.dat`,
`opencode.window.<sanitised-id>.dat`; window ids are regex-scrubbed to
`[a-zA-Z0-9._-]` before use as a filename **[observed]**.

## 8. What the update actually contains **[observed]**

Dependency surface declared in the shipped manifest:

| package | version | meaning |
|---|---|---|
| `electron-updater` | 6.8.9 | generic-provider auto-update, same URL as `app-update.yml` |
| `ffi-rs` | 1.3.7 | raw FFI from the main process |
| `@lydell/node-pty*` | 1.2.0-beta.12 | real pty allocation per platform (terminal panes) |
| `lighthouse` | 13.4.1 | page audit built into the app |
| `@zip.js/zip.js` | 2.7.62 | archive import/export |
| `electron-context-menu` | 5.0.0 | native context menus |

Renderer capabilities evidenced by shipped assets: `ghostty-web` terminal
(1.4 MB), document workers for **docx (20.3 MB wasm), xlsx (5.2 MB), pptx
(5.4 MB)** and markdown, `document.worker` / `presentation.worker` chunks, and
a 1,007-module SolidJS renderer whose sources are recoverable from the maps.
The newest local-DB migration is `20260930041551_extension` — the extension
surface is the most recent feature landing before this build.

## 9. Findings, ranked

1. **Tamper surface is open by construction (medium).** `EnableEmbeddedAsarIntegrityValidation`
   and `OnlyLoadAppFromAsar` are both disabled, and the shipped manifest already
   fails its own declared digests on four native entries. Anything that can write
   into `%LOCALAPPDATA%\Programs\ai.opencode.desktop\resources\` can replace
   `app.asar` and the app will load it. No signature check stands in the way.
   *Reproduce:* `inspect_electron_fuses` on `OpenCode.exe`; `inspect_artifact` on
   `app.asar` (expect `artifact_integrity_mismatch` without
   `integrity_policy=record-and-continue`).
2. **`NODE_OPTIONS` is honoured (medium).** RunAsNode is closed, but the env
   variable fuse is open: whoever controls the launch environment can inject
   `--require` into the main process. Launch the app from a shell that has a
   clean `NODE_OPTIONS`.
3. **Full source ships in the release (low, but total).** 2,596 source maps,
   76.5 MB, `sourcesContent` populated — the renderer's original TypeScript,
   including `ipc-client.ts` and the Sentry wiring, is readable from
   `app.asar` without a disassembler.
4. **Loopback CORS is wide open inside the app's session (low).** All responses
   from `127.0.0.1`/`localhost` get `Access-Control-Allow-Origin: *` and
   `Allow-Headers: *, authorization`. The Basic credential is injected by the
   main process and only for the app's own top-level frame, so a page in a
   normal browser cannot obtain it — but any code that *does* run inside that
   window inherits an authenticated, wide-open client.
5. **`--opencode-window=` is unsigned launch input (informational).** The
   preload trusts `process.argv` for the window record. `initialUrl` is
   origin-checked to `http://localhost`, so the reachable impact is bounded to
   the bootstrap object's other fields (`id`, storage keys) — worth knowing,
   not exploitable as shipped.

## 10. Evidence index

| operation | evidence id |
|---|---|
| `inspect_electron_fuses` (OpenCode.exe) | `ev_5ce2a9533fd5f050de775ffeb9e5d86d788b53b3fadce32a8e477d9b7c35ff82` |
| `inspect_artifact` (app.asar, record-and-continue) | `ev_dccb01a8f824534ecbea666b2ea750361d7b8155252df087cd68b004be837a08` |
| `audit_release_exposure` (install dir) | `ev_282d062afcf10ae9434f42b508c631e66db74866b03a6434ee20ef52dbe8c1df` |
| `analyze_javascript_application` (main + preload + desktop chunk) | `ev_42a4db889ccbc707b8f8fc1858035cba5eb8e46f28bed793fe951cd9e6ac0107` |

Analysis of the **whole** asar in one call was refused by REA's parent-side
retention allowance (`resource_constraint`, retryable) after the 12k-node
inventory and the release audit had been retained; the bounded trio above
produced the same Electron/IPC facts with `electron_semantics: partial`, and 8
inventoried files stayed outside scope. `electron.call_paths_limited` and the
12 declared limitations apply: absence in these results is not proof of
absence in the build.
