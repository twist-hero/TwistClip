// TWISTCLIP app — vanilla DOM, no build step, no inline handlers.

// Screen-for-screen layout modelled on the reference app (home composer,

// options step, processing, results grid, editor) on top of the local API.



const API = "/api/v1";



const state = {

  caps: null,

  me: null,

  projects: [],

  project: null,

  draft: null,

  job: null,

  es: null,

  stages: [],

  picked: new Set(),

  editor: null,

  exporting: null,

  busy: false,

  autoEdit: false,

  agentExample: "",

  apiBase: "",

  mcpInfo: null,

  mcpSnippets: [],

  mcpClientIdx: 0,

  tourOpen: false,

  tourIndex: 0,

  keysModalOpen: false,

  playerKeyHandler: null,

  postizKeySet: false,

  postizTokenType: "none",

  groqTestError: "",

  keyChecks: {},

  faceless: null,

};



const view = () => document.getElementById("view");

const esc = (v) =>

  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));



function mmss(ms) {

  const total = Math.max(0, Math.round(ms / 1000));

  const h = Math.floor(total / 3600);

  const m = Math.floor((total % 3600) / 60);

  const s = total % 60;

  return h

    ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`

    : `${m}:${String(s).padStart(2, "0")}`;

}

const mb = (n) => (!n ? "—" : n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : `${(n / 1e6).toFixed(1)} MB`);



function ago(ms) {

  if (!ms) return "";

  const s = Math.max(0, Math.round((Date.now() - ms) / 1000));

  if (s < 60) return "just now";

  if (s < 3600) return `${Math.floor(s / 60)} min ago`;

  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;

  return `${Math.floor(s / 86400)} d ago`;

}



async function api(path, { method = "GET", body, form } = {}) {

  const headers = { "x-twistclip": "1" };

  let payload;

  if (form) payload = form;

  else if (body !== undefined) {

    headers["content-type"] = "application/json";

    payload = JSON.stringify(body);

  }

  const res = await fetch(API + path, { method, headers, body: payload });

  const text = await res.text();

  let data = null;

  try { data = text ? JSON.parse(text) : null; } catch { data = { message: text }; }

  if (!res.ok) {

    const err = new Error(data?.message || `${res.status} ${res.statusText}`);

    err.code = data?.code;

    err.detail = data?.detail;

    throw err;

  }

  return data;

}



function toast(message, bad = false) {

  const node = document.createElement("div");

  node.className = `toast${bad ? " bad" : ""}`;

  node.textContent = message;

  document.getElementById("toasts").appendChild(node);

  setTimeout(() => node.remove(), bad ? 8000 : 4000);

}

// --------------------------------------------------------------------------

// loading UI helpers (spinners, elapsed timers, skeletons)

// --------------------------------------------------------------------------

let elapsedTicker = null;



function paintElapsed() {

  const now = Date.now();

  document.querySelectorAll("[data-elapsed-start]").forEach((node) => {

    const start = Number(node.dataset.elapsedStart) || now;

    if (node.dataset.elapsedFmt === "tenths") {

      node.textContent = `${Math.max(0, (now - start) / 1000).toFixed(1)}s`;

      return;

    }

    const secs = Math.max(0, Math.floor((now - start) / 1000));

    const m = Math.floor(secs / 60);

    node.textContent = m ? `${m}m ${String(secs % 60).padStart(2, "0")}s` : `${secs}s`;

  });

}



function ensureElapsedTicker() {

  if (elapsedTicker) return;

  elapsedTicker = setInterval(() => {

    if (!document.querySelector("[data-elapsed-start]")) {

      clearInterval(elapsedTicker);

      elapsedTicker = null;

      return;

    }

    paintElapsed();

  }, 250);

  paintElapsed();

}



function settingsLoader(label = "Loading...") {

  return `<div class="card loadbox" role="status" aria-live="polite">

    <div class="loadrow"><span class="spinner"></span><span class="shimmer-text">${esc(label)}</span></div>

    <div class="skel" style="width:34%;height:16px"></div>

    <div class="skel" style="width:100%"></div>

    <div class="skel" style="width:68%"></div>

  </div>`;

}



function busyButton(btn, label) {

  if (!btn || btn.classList.contains("is-busy")) return null;

  const old = btn.innerHTML;

  btn.disabled = true;

  btn.classList.add("is-busy");

  btn.innerHTML = `<span class="spinner"></span> ${esc(label)}`;

  return old;

}



function restoreButton(btn, oldHtml) {

  if (!btn || !btn.isConnected || oldHtml === null || oldHtml === undefined) return;

  btn.disabled = false;

  btn.classList.remove("is-busy");

  btn.innerHTML = oldHtml;

}



// --------------------------------------------------------------------------

// icons

// --------------------------------------------------------------------------



const PATHS = {

  home: '<path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/>',

  link: '<path d="M10 13a5 5 0 0 0 7 0l2-2a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-2 2a5 5 0 0 0 7 7l1-1"/>',

  upload: '<path d="M12 16V4m0 0 4 4m-4-4-4 4"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>',

  drive: '<path d="m9 3 6 10H3z"/><path d="m15 13 3 6H6l3-6"/><path d="M21 19h-6l3-6"/>',

  play: '<path d="M8 5.5v13l11-6.5z"/>',

  scissors: '<circle cx="6" cy="18" r="2.4"/><circle cx="18" cy="18" r="2.4"/><path d="M8 16 18 4M16 16 6 4"/>',

  wand: '<path d="m5 19 9-9M13 4l1 2 2 1-2 1-1 2-1-2-2-1 2-1z"/><path d="M19 11l.7 1.4L21 13l-1.3.6L19 15l-.7-1.4L17 13l1.3-.6z"/>',

  download: '<path d="M12 4v12m0 0 4-4m-4 4-4-4"/><path d="M4 20h16"/>',

  right: '<path d="m9 5 7 7-7 7"/>',

  close: '<path d="m6 6 12 12M18 6 6 18"/>',

  check: '<path d="m5 12 5 5 9-10"/>',

  sparkles: '<path d="m12 3 2 5 5 2-5 2-2 5-2-5-5-2 5-2z"/>',

  cc: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M10 10.5a2.5 2.5 0 1 0 0 3M17 10.5a2.5 2.5 0 1 0 0 3"/>',

  crop: '<path d="M6 3v13a2 2 0 0 0 2 2h13"/><path d="M3 6h13a2 2 0 0 1 2 2v13"/>',

  audio: '<path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2"/>',

  sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',

  type: '<path d="M5 6h14M12 6v13M9 19h6"/>',

  trash: '<path d="M5 7h14M9 7V5h6v2M7 7l1 13h8l1-13"/>',

  refresh: '<path d="M20 12a8 8 0 1 1-3-6.2"/><path d="M20 4v5h-5"/>',

  gear: '<circle cx="12" cy="12" r="3.2"/><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M18.4 5.6l-1.8 1.8M7.4 16.6l-1.8 1.8"/>',

  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',

  search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4 4"/>',

  back: '<path d="m14 6-6 6 6 6"/>',

  zip: '<rect x="5" y="4" width="14" height="16" rx="2"/><path d="M12 4v4m0 2v2m0 2v2"/>',

  join: '<rect x="3" y="6" width="7" height="12" rx="1.5"/><rect x="14" y="6" width="7" height="12" rx="1.5"/><path d="M11 12h2"/>',

  bolt: '<path d="M13 3 5 14h6l-1 7 8-11h-6z"/>',

  plug: '<path d="M9 3v5M15 3v5"/><path d="M6 8h12v2a6 6 0 0 1-12 0z"/><path d="M12 16v5"/>',

  list: '<path d="M8 6h12M8 12h12M8 18h12"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',

  copy: '<rect x="8" y="8" width="11" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h2"/>',

  headset: '<path d="M4 13a8 8 0 0 1 16 0"/><path d="M4 13v4a2 2 0 0 0 2 2h1v-6H6z"/><path d="M20 13v4a2 2 0 0 1-2 2h-1v-6h2z"/>',

  pulse: '<path d="M3 12h4l2.5-6 4.5 12 2.5-6H21"/>',

};



function ic(name, size = 18) {

  const d = PATHS[name] || PATHS.sparkles;

  const fill = name === "play" ? "currentColor" : "none";

  return `<svg class="ic" viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true" fill="${fill}" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;

}



// --------------------------------------------------------------------------

// boot + router

// --------------------------------------------------------------------------



async function boot() {

  try {

    const [caps, me] = await Promise.all([api("/capabilities"), api("/me")]);

    state.caps = caps;

    state.me = me;

    const e = me.entitlements;

    const plan = e.plan.charAt(0).toUpperCase() + e.plan.slice(1);

    document.getElementById("pill-plan").textContent = `${plan} · ${Math.round(e.max_input_seconds / 60)} min · ${e.max_output_height}p out`;

    const engine = document.getElementById("pill-engine");

    engine.classList.toggle("off", !me.features?.url_import);

    engine.title = me.features?.url_import ? "ffmpeg and yt-dlp ready" : "yt-dlp missing — link import is off";

  } catch (err) {

    toast(`Cannot reach the engine: ${err.message}`, true);

  }

  api("/docs/url").then((r) => { state.docsUrl = r.url; }).catch(() => {});

  await refreshProjects();

  route();

  const keysModalShown = openKeysModal();

  if (!keysModalShown) startTour();

}



async function refreshProjects() {

  try {

    const data = await api("/projects");

    state.projects = data.items || [];

  } catch (err) {

    toast(err.message, true);

  }

}



function navTo(name) {

  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("on", a.dataset.nav === name));

}



function route() {

  if (state.es) { state.es.close(); state.es = null; }

  stopLog();

  closeModal();

  document.querySelectorAll(".pop").forEach((n) => n.remove());

  const hash = location.hash.replace(/^#\/?/, "");

  const [head, id] = hash.split("/");

  const CRUMBS = {

    home: "Home", new: "Home", options: "Make clips", projects: "My projects",

    brand: "Brand style", library: "Asset library", settings: "Settings", logs: "Logs",

    faceless: "Faceless videos",

    health: "Health",

    agents: "Connect AI agents", social: "Social profiles", project: "Project",

  };

  const crumb = document.getElementById("crumb");

  if (crumb) crumb.textContent = CRUMBS[head] || "Home";

  if (head === "project" && id) return loadProject(id);

  if (head === "options" && state.draft) return renderOptions(), navTo("");

  if (head === "settings") return renderSettings(id || "overview"), navTo("settings");
  if (head === "logs") return renderSettings("logs"), navTo("logs");

  if (head === "health") return renderHealth(), navTo("health");

  if (head === "agents") return renderAgents(), navTo("agents");
  if (head === "social") return renderSocial(), navTo("social");

  if (head === "projects") return renderProjects(), navTo("projects");

  if (head === "brand") return renderBrand(), navTo("brand");

  if (head === "library") return renderLibrary(), navTo("library");

  if (head === "faceless") return renderFaceless();

  if (head === "new") return renderHome(true), navTo("home");

  renderHome(false);

  navTo("home");

}



window.addEventListener("hashchange", route);



// --------------------------------------------------------------------------

// home

// --------------------------------------------------------------------------



const PRESETS = [

  { id: "talking", name: "Talking head", opts: { crop_mode: "subject", clip_count: 4, ratio: "9:16" } },

  { id: "podcast", name: "Podcast", opts: { crop_mode: "fit", clip_count: 6, ratio: "9:16" } },

  { id: "tutorial", name: "Tutorial", opts: { crop_mode: "fill", clip_count: 6, ratio: "9:16" } },

  { id: "clean", name: "Clean audio", opts: { normalize_audio: true, min_duration_ms: 20000 } },

  { id: "long", name: "Longer clips", opts: { min_duration_ms: 60000, max_duration_ms: 180000, clip_count: 3 } },

];



function renderHome(focus) {

  state.project = null;

  const urlOn = state.me?.features?.url_import;

  const keys = state.me?.features?.keys || {};

  const needsKeys = !keys.speech || !keys.model;

  const recent = state.projects.slice(0, 3);

  view().innerHTML = `

    <div class="homewrap">

      <div class="kicker">New clip job</div>

      <h1 class="home-h1">Drop in a long video. <span>Get the best moments.</span></h1>

      <div class="seg">

        <button class="segbtn ${state.autoEdit ? "" : "on"}" type="button" data-action="mode-clip">Clip long video</button>

        <button class="segbtn ${state.autoEdit ? "on" : ""}" type="button" data-action="mode-auto">Auto-edit footage</button>

      </div>



      ${needsKeys ? `<a class="setupbanner" href="#/settings/ai">${ic("bolt", 15)}<span><b>Add your two free keys.</b> Groq writes the speech. OpenRouter picks the best moments.</span>${ic("right", 14)}</a>` : ""}



      <form class="composer" id="srcform" autocomplete="off">

        <div class="linkrow">

          <div class="linkinput">

            ${ic("link", 15)}

            <input id="link" placeholder="Paste a YouTube link" spellcheck="false" ${focus ? "autofocus" : ""}>

          </div>

          <button class="getbtn" id="go" type="submit" ${urlOn ? "" : "disabled title='yt-dlp is missing, so link import is off'"}>

            <span>Get clips in 1 click</span>${ic("right", 15)}

          </button>

        </div>

        <div class="bring">

          <span class="or">or bring it from</span>

          <button type="button" class="pillbtn" data-action="upload">Upload</button>

          <button type="button" class="pillbtn" data-action="drive-import">Google Drive</button>

          <button type="button" class="pillbtn" data-action="live-import">Live stream</button>

          <button type="button" class="openlink" data-action="open-editor">Open editor ${ic("right", 12)}</button>

        </div>

        <div id="lerr"></div>

        <input id="file" type="file" accept="video/*,audio/*" hidden>

      </form>



      <div class="presets">

        <span class="kicker">Presets</span>

        <div class="pchips">

          ${PRESETS.map((p) => `<button type="button" class="tchip ${state.draft?.preset === p.name ? "on" : ""}" data-preset="${p.id}">${esc(p.name)}</button>`).join("")}

        </div>

        ${state.draft?.preset ? `<div class="hint" style="margin-top:8px">${esc(state.draft.preset)} preset is on. Add a video to use it.</div>` : ""}

      </div>



      <div class="sec-h"><span class="kicker">Recent projects</span><a href="#/projects">View all</a></div>

      ${recent.length

        ? `<div class="pgrid">${recent.map(projectCard).join("")}</div>`

        : `<div class="rempty">No projects yet. Upload a file or paste a link to start.</div>`}

    </div>`;



  const fileInput = document.getElementById("file");

  fileInput.addEventListener("change", () => uploadFile(fileInput.files?.[0]));



  document.getElementById("srcform").addEventListener("submit", (event) => {

    event.preventDefault();

    const url = document.getElementById("link").value.trim();

    if (!url) {

      document.getElementById("lerr").innerHTML = `<div class="hint" style="color:#FF9A8B;margin-top:8px">Paste a link first.</div>`;

      return;

    }

    if (state.autoEdit) {

      startAutoEditProject({ title: url.slice(0, 80), url, analyse: false, options: defaultOptions() });

      return;

    }

    state.draft = { url, title: url.slice(0, 80), options: state.draft?.options || defaultOptions(), preset: state.draft?.preset, mode: state.draft?.mode || "clips" };

    location.hash = "#/options";

  });



  const wrap = document.querySelector(".homewrap");

  ["dragenter", "dragover"].forEach((n) => wrap.addEventListener(n, (e) => { e.preventDefault(); wrap.classList.add("over"); }));

  ["dragleave", "drop"].forEach((n) => wrap.addEventListener(n, () => wrap.classList.remove("over")));

  wrap.addEventListener("drop", (e) => { e.preventDefault(); uploadFile(e.dataTransfer?.files?.[0]); });



  document.querySelectorAll("[data-preset]").forEach((chip) => {

    chip.addEventListener("click", () => {

      const preset = PRESETS.find((p) => p.id === chip.dataset.preset);

      state.autoEdit = false;

      state.draft = { options: { ...defaultOptions(), ...preset.opts }, title: preset.name, preset: preset.name, mode: "clips" };

      if (location.hash === "#/new") renderHome(false);

      else location.hash = "#/new";

      toast(`${preset.name} preset is on. Add a video to use it.`);

    });

  });

}



function projectCard(p) {

  const status = p.error ? "failed" : String(p.status);

  const label = { ready: "Ready", exported: "Exported", failed: "Failed" }[status] || status;

  return `<a class="pcard" href="#/project/${esc(p.id)}">

    <div class="thumb">

      ${p.poster ? `<img src="${esc(p.poster)}" alt="" loading="lazy" data-poster>` : `<span class="ph">${ic("scissors", 20)}</span>`}

      <span class="tag">${esc(label)} · ${p.counts?.clips || 0} clips</span>

      <span class="pbtn">${ic("play", 12)}</span>

    </div>

    <div class="pfoot">

      <span class="nm">${esc(p.title || p.id)}</span>

      <span class="dt">${esc(ago(p.updated_at || p.created_at))}</span>

    </div>

  </a>`;

}



function openTools(anchor) {

  document.querySelectorAll(".pop").forEach((n) => n.remove());

  const rect = anchor.getBoundingClientRect();

  const width = 236;

  const height = 240;

  const left = Math.max(12, Math.min(window.innerWidth - width - 12, rect.right + 10));

  const below = rect.bottom + 8;

  const top = below + height > window.innerHeight ? Math.max(12, rect.top - height - 8) : below;

  const node = document.createElement("div");

  node.className = "pop menu";

  node.style.top = `${top}px`;

  node.style.left = `${left}px`;

  node.innerHTML = `

    <a href="#/settings">${ic("list", 16)}Settings &amp; live log</a>

    <button type="button" data-action="tour-open">${ic("play", 16)}Quick tour</button>

    <button type="button" data-action="check">${ic("bolt", 16)}Test my AI setup</button>

    <a href="#/agents">${ic("plug", 16)}Connect AI agents</a>

    <button type="button" data-action="settings">${ic("headset", 16)}Help &amp; feedback</button>`;

  document.body.appendChild(node);

  node.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => node.remove()));

  setTimeout(() => document.addEventListener("click", function off() {

    node.remove();

    document.removeEventListener("click", off);

  }), 0);

}



function renderProjects() {

  state.project = null;

  view().innerHTML = `

    <div class="page">

      <div style="display:flex;align-items:baseline;gap:12px;margin:62px 0 20px">

        <h1 class="ph" style="margin:0">My projects</h1>

        <span class="hint">${state.projects.length} total</span>

      </div>

      <div class="card" style="padding:10px 14px;display:flex;align-items:center;gap:10px;margin-bottom:22px;flex-wrap:wrap">

        ${ic("search", 18)}

        <input id="pq" placeholder="Search projects" style="flex:1;min-width:160px;border:0;background:transparent;height:36px">

        <select id="pf" style="height:36px;border:1px solid var(--line);border-radius:999px;background:var(--panel);color:var(--fg);padding:0 12px;cursor:pointer">

          <option value="all">All statuses</option>

          <option value="ready">Ready</option>

          <option value="progress">In progress</option>

          <option value="failed">Failed</option>

          <option value="exported">Exported</option>

        </select>

        <select id="ps" style="height:36px;border:1px solid var(--line);border-radius:999px;background:var(--panel);color:var(--fg);padding:0 12px;cursor:pointer">

          <option value="newest">Newest</option>

          <option value="oldest">Oldest</option>

          <option value="title">Title A–Z</option>

        </select>

        <button class="srcbtn" id="prefresh" type="button">${ic("refresh", 14)} Refresh</button>

      </div>

      <div id="plist"></div>

      <div class="card" style="padding:16px;margin:22px 0">

        <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">

          ${ic("upload", 18)}

          <strong>Batch upload</strong>

        </div>

        <div class="srcrow">

          <label class="srcbtn" for="batchFiles">${ic("folder", 14)} Choose files</label>

          <input id="batchFiles" type="file" multiple accept="video/*,audio/*" style="display:none">

          <span id="batchFileCount" class="hint">No files chosen</span>

          <button class="btn-white" id="batchBtn">Upload & analyse</button>

        </div>

        <div id="batchStatus" class="hint" style="margin-top:8px">Select several files, then upload.</div>

        <div id="batchJobs" style="margin-top:8px"></div>

      </div>

    </div>`;

  const paint = () => {

    const q = (document.getElementById("pq")?.value || "").toLowerCase();

    const filter = document.getElementById("pf")?.value || "all";

    const sort = document.getElementById("ps")?.value || "newest";

    const progress = new Set(["created", "importing", "transcribing", "analyzing", "scoring", "rendering", "cancelled"]);

    let items = state.projects.filter((p) => {

      if (!(p.title || "").toLowerCase().includes(q)) return false;

      const st = p.error ? "failed" : String(p.status);

      if (filter === "ready" && st !== "ready") return false;

      if (filter === "failed" && st !== "failed") return false;

      if (filter === "exported" && st !== "exported") return false;

      if (filter === "progress" && !progress.has(st)) return false;

      return true;

    });

    if (sort === "oldest") items.sort((a, b) => (a.created_at || 0) - (b.created_at || 0));

    else if (sort === "title") items.sort((a, b) => String(a.title || "").localeCompare(String(b.title || "")));

    else items.sort((a, b) => (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0));

    document.getElementById("plist").innerHTML = items.length

      ? `<div class="pgrid">${items.map(projectCard).join("")}</div>`

      : state.projects.length

        ? `<div class="rempty">No projects match your filters.</div>`

        : `<div class="rempty">No projects yet. Create one or batch upload below.</div>`;

  };

  paint();

  ["pq", "pf", "ps"].forEach((id) => {

    const el = document.getElementById(id);

    if (el) el.addEventListener("input", paint);

    if (el) el.addEventListener("change", paint);

  });

  const refreshBtn = document.getElementById("prefresh");

  if (refreshBtn) refreshBtn.addEventListener("click", async () => {

    await refreshProjects();

    paint();

  });

  const batchBtn = document.getElementById("batchBtn");
  const batchInput = document.getElementById("batchFiles");
  const batchCount = document.getElementById("batchFileCount");
  if (batchInput && batchCount) {
    batchInput.addEventListener("change", () => {
      const n = batchInput.files?.length || 0;
      batchCount.textContent = n ? `${n} file${n === 1 ? "" : "s"} chosen` : "No files chosen";
    });
  }
  if (batchBtn) {
    batchBtn.addEventListener("click", () => {
      const input = document.getElementById("batchFiles");
      runBatchUpload(Array.from(input?.files || []));
    });
  }

}



// --------------------------------------------------------------------------

// options step

// --------------------------------------------------------------------------



const LENGTHS = [

  { id: "auto", label: "Auto (30s–90s)", min: 30000, max: 90000 },

  { id: "s", label: "Under 30s", min: 10000, max: 29000 },

  { id: "m", label: "30s ~ 59s", min: 30000, max: 59000 },

  { id: "l", label: "60s ~ 89s", min: 60000, max: 89000 },

  { id: "xl", label: "90s ~ 3m", min: 90000, max: 180000 },

  { id: "xxl", label: "3m ~ 5m", min: 180000, max: 300000 },

];

const GENRES = [

  { id: "auto", label: "Auto" },

  { id: "qa", label: "Q&A" },

  { id: "podcast", label: "Podcast" },

  { id: "motivational", label: "Motivational speech" },

  { id: "tutorial", label: "Tutorial" },

];

const LAYOUTS = [

  { id: "fill", label: "Fill" },

  { id: "fit", label: "Fit" },

  { id: "subject", label: "Subject track" },

];

const LANGS = [

  ["en", "English"], ["es", "Spanish"], ["fr", "French"], ["de", "German"],

  ["pt", "Portuguese"], ["it", "Italian"], ["ja", "Japanese"], ["ko", "Korean"],

  ["hi", "Hindi"], ["ar", "Arabic"], ["nl", "Dutch"], ["tr", "Turkish"],

];



function defaultOptions() {

  return {

    clip_count: 6, min_duration_ms: 30000, max_duration_ms: 90000,

    ratio: "9:16", crop_mode: "fill", caption_template: "word-cut",

    captions: true, language: "en", translate_to: [], safe_areas: ["tiktok", "reels"],

    normalize_audio: true, target_lufs: -14, source_range: null,

    scorer: "auto", genre: "auto",

  };

}



function lengthLabel(o) {

  const hit = LENGTHS.find((l) => l.min === o.min_duration_ms && l.max === o.max_duration_ms);

  return hit ? hit.label : `${Math.round(o.min_duration_ms / 1000)}s–${Math.round(o.max_duration_ms / 1000)}s`;

}

const tplLabel = (id) => (state.caps?.caption_templates || []).find((t) => t.id === id)?.id || id;



function renderOptions() {

  const d = state.draft;

  const o = d.options;

  const clipCountRow = d.mode === "shorten" ? "" : `<div class="row-set">

            <span class="ico">${ic("scissors", 16)}</span>${d.mode === "split" ? "Parts" : "Clips"}

            <span class="stepper">

              <button data-step="-1" aria-label="Fewer clips">−</button>

              <input id="clip-count" type="number" min="1" max="20" value="${o.clip_count}">

              <button data-step="1" aria-label="More clips">+</button>

            </span>

          </div>`;

  const src = d.source;

  const srcLine = src

    ? `${mmss(src.duration_ms)} · ${src.width}×${src.height} · ${mb(src.size_bytes)}`

    : d.url || "No source yet";



  view().innerHTML = `

    <div class="page">

      <div class="page-head">

        <div>

          <h1 style="font-size:26px">Make clips</h1>

          <div class="sub">${d.mode === "shorten" ? "Trim silence and filler, keep one tight video." : d.mode === "split" ? "Split the source into even chapters." : "One source, one analysis pass, a ranked list of clips."}</div>

        </div>

        <div class="page-actions">

          <button class="btn ghost" data-action="cancel-draft">Cancel</button>

        </div>

      </div>



      <div class="ostep">

        <div>

          <div class="card srcard">

            <div class="th">${ic("scissors", 30)}</div>

            <div class="tt">${esc(d.title || "Selected video")}</div>

            <div class="mt">${esc(srcLine)}</div>

            <div class="tags">

              <span class="badge">${src ? esc(src.kind) : d.live_seconds ? "live" : "link"}</span>

              <span class="badge">${src ? (src.has_audio ? "audio" : "no audio") : "audio checked after import"}</span>

              ${d.preset ? `<span class="badge ok">${esc(d.preset)} preset</span>` : ""}

            </div>

          </div>

          <div class="modes">

            <h4>What do you want to make?</h4>

            <button class="mode ${d.mode === "clips" ? "on" : ""}" data-mode="clips">${ic("scissors", 18)}<span>Clip into shorts<small>Find the best moments</small></span></button>

            <button class="mode ${d.mode === "shorten" ? "on" : ""}" data-mode="shorten">${ic("wand", 18)}<span>Shorten into one video<small>One cut, no split</small></span></button>

            <button class="mode ${d.mode === "split" ? "on" : ""}" data-mode="split">${ic("join", 18)}<span>Split into parts<small>Even chapters</small></span></button>

          </div>

        </div>



        <div class="rows">

          <button class="row-set first" data-row="genre">

            <span class="ico">${ic("sparkles", 16)}</span>Genre

            <span class="rt" id="v-genre">${esc(GENRES.find((g) => g.id === o.genre)?.label || "Auto")}${ic("right", 14)}</span>

          </button>

          <button class="row-set" data-row="length">

            <span class="ico">${ic("audio", 16)}</span>Length

            <span class="rt" id="v-length">${esc(lengthLabel(o))}${ic("right", 14)}</span>

          </button>

          <button class="row-set" data-row="ratio">

            <span class="ico">${ic("crop", 16)}</span>Ratio

            <span class="rt" id="v-ratio">${esc(o.ratio)}${ic("right", 14)}</span>

          </button>

          <button class="row-set" data-row="layout">

            <span class="ico">${ic("crop", 16)}</span>Layout

            <span class="rt" id="v-layout">${esc(LAYOUTS.find((l) => l.id === o.crop_mode)?.label || o.crop_mode)}${ic("right", 14)}</span>

          </button>

          <button class="row-set" data-row="template">

            <span class="ico">${ic("cc", 16)}</span>Captions

            <span class="rt" id="v-template">${esc(tplLabel(o.caption_template))}${ic("right", 14)}</span>

          </button>

          <button class="row-set" data-row="language">

            <span class="ico">${ic("type", 16)}</span>Spoken language

            <span class="rt" id="v-language">${esc((LANGS.find(([id]) => id === o.language) || [, "English"])[1])}${ic("right", 14)}</span>

          </button>

          ${clipCountRow}

          <label class="toggle">Burn captions<span class="switch ${o.captions ? "on" : ""}" data-toggle="captions"></span></label>

          <label class="toggle">Normalise loudness (−14 LUFS)<span class="switch ${o.normalize_audio ? "on" : ""}" data-toggle="normalize_audio"></span></label>

          <label class="toggle">Model scoring (needs a key)<span class="switch ${o.scorer === "model" ? "on" : ""}" data-toggle="model"></span></label>

        </div>



        <div class="card sum">

          <h4>Summary</h4>

          <div class="r"><span>Source</span><span>${src ? mmss(src.duration_ms) : "link"}</span></div>

          <div class="r"><span>Clips</span><span>${o.clip_count}</span></div>

          <div class="r"><span>Length</span><span>${esc(lengthLabel(o))}</span></div>

          <div class="r"><span>Ratio</span><span>${esc(o.ratio)}</span></div>

          <div class="r"><span>Captions</span><span>${o.captions ? esc(tplLabel(o.caption_template)) : "Off"}</span></div>

          <div class="r"><span>Audio</span><span>${o.normalize_audio ? "−14 LUFS" : "As recorded"}</span></div>

          <hr>

          <div class="r t"><span>Engine</span><span>local</span></div>

          <button class="btn-white" id="create">Create</button>

          <div class="legal">By continuing, you confirm you have rights to use this video.</div>

        </div>

      </div>

    </div>`;



  const opts = () => state.draft.options;



  document.querySelectorAll("[data-row]").forEach((row) => {

    row.addEventListener("click", (e) => {

      e.stopPropagation();

      const which = row.dataset.row;

      if (which === "genre") pick(row, GENRES.map((g) => ({ label: g.label, value: g.id, on: o.genre === g.id })), (it) => { opts().genre = it.value; paintRows(); });

      if (which === "length") pick(row, LENGTHS.map((l) => ({ label: l.label, value: l.id, on: lengthLabel(o) === l.label })), (it) => {

        const l = LENGTHS.find((x) => x.id === it.value);

        opts().min_duration_ms = l.min; opts().max_duration_ms = l.max; paintRows();

      });

      if (which === "ratio") pick(row, (state.caps?.ratios || ["9:16"]).map((r) => ({ label: r, value: r, on: o.ratio === r })), (it) => { opts().ratio = it.value; paintRows(); });

      if (which === "layout") pick(row, LAYOUTS.map((l) => ({ label: l.label, value: l.id, on: o.crop_mode === l.id })), (it) => { opts().crop_mode = it.value; paintRows(); });

      if (which === "template") pick(row, (state.caps?.caption_templates || []).map((t) => ({ label: t.id, value: t.id, on: o.caption_template === t.id })), (it) => { opts().caption_template = it.value; paintRows(); });

      if (which === "language") pick(row, LANGS.map(([id, name]) => ({ label: name, value: id, on: o.language === id })), (it) => { opts().language = it.value; paintRows(); });

    });

  });



  document.querySelectorAll("[data-step]").forEach((btn) => {

    btn.addEventListener("click", () => {

      const next = Math.max(1, Math.min(20, opts().clip_count + Number(btn.dataset.step)));

      opts().clip_count = next;

      const cc = document.getElementById("clip-count");

      if (cc) cc.value = String(next);

      paintRows();

    });

  });

  const clipCountEl = document.getElementById("clip-count");

  if (clipCountEl) clipCountEl.addEventListener("change", (e) => {

    opts().clip_count = Math.max(1, Math.min(20, Number(e.target.value) || 6));

    e.target.value = String(opts().clip_count);

    paintRows();

  });



  document.querySelectorAll("[data-toggle]").forEach((sw) => {

    sw.addEventListener("click", (e) => {

      e.preventDefault();

      const key = sw.dataset.toggle;

      if (key === "model") opts().scorer = opts().scorer === "model" ? "auto" : "model";

      else opts()[key] = !opts()[key];

      paintRows();

    });

  });



  document.querySelectorAll("[data-mode]").forEach((btn) => {

    btn.addEventListener("click", () => {

      state.draft.mode = btn.dataset.mode;

      renderOptions();

    });

  });

  document.getElementById("create").addEventListener("click", createProject);

}



function paintRows() {

  const o = state.draft.options;

  const set = (id, text) => { const n = document.getElementById(id); if (n) n.innerHTML = `${esc(text)}${ic("right", 14)}`; };

  set("v-genre", GENRES.find((g) => g.id === o.genre)?.label || "Auto");

  set("v-length", lengthLabel(o));

  set("v-ratio", o.ratio);

  set("v-layout", LAYOUTS.find((l) => l.id === o.crop_mode)?.label || o.crop_mode);

  set("v-template", tplLabel(o.caption_template));

  set("v-language", (LANGS.find(([id]) => id === o.language) || [, "English"])[1]);

  document.querySelectorAll("[data-toggle]").forEach((sw) => {

    const key = sw.dataset.toggle;

    const on = key === "model" ? o.scorer === "model" : Boolean(o[key]);

    sw.classList.toggle("on", on);

  });

  const sum = document.querySelector(".sum");

  if (sum) {

    const vals = sum.querySelectorAll(".r");

    vals[1].lastElementChild.textContent = String(o.clip_count);

    vals[2].lastElementChild.textContent = lengthLabel(o);

    vals[3].lastElementChild.textContent = o.ratio;

    vals[4].lastElementChild.textContent = o.captions ? tplLabel(o.caption_template) : "Off";

    vals[5].lastElementChild.textContent = o.normalize_audio ? "−14 LUFS" : "As recorded";

  }

}



async function startAutoEditProject(body) {

  if (state.busy) return;

  state.busy = true;

  toast("Starting auto-edit…");

  try {

    const project = await api("/projects", { method: "POST", body });

    await refreshProjects();

    state.project = await api(`/projects/${project.id}`);

    location.hash = `#/project/${project.id}`;

    await runJob(`/projects/${project.id}/auto-edit`, { silence: true, fillers: true, clean_audio: true, headline: true, caption_template: "word-cut", url: body.url, path: body.path, source_id: body.source_id, live_seconds: body.live_seconds });

  } catch (err) {

    toast(err.message, true);

  } finally {

    state.busy = false;

  }

}



async function uploadFile(file) {

  if (!file) return;

  if (state.busy) return;

  if (state.autoEdit) {

    state.busy = true;

    toast(`Uploading ${file.name} (${mb(file.size)})…`);

    try {

      const fd = new FormData();

      fd.append("file", file, file.name);

      const res = await api("/uploads", { method: "POST", form: fd });

      state.busy = false;

      await startAutoEditProject({ title: file.name.replace(/\.[^.]+$/, ""), source_id: res.source.id, analyse: false, options: defaultOptions() });

    } catch (err) {

      toast(err.message, true);

      state.busy = false;

    }

    return;

  }

  state.busy = true;

  toast(`Uploading ${file.name} (${mb(file.size)})…`);

  try {

    const fd = new FormData();

    fd.append("file", file, file.name);

    const res = await api("/uploads", { method: "POST", form: fd });

    state.draft = { source: res.source, title: file.name.replace(/\.[^.]+$/, ""), options: state.draft?.options || defaultOptions(), preset: state.draft?.preset, mode: state.draft?.mode || "clips" };

    location.hash = "#/options";

  } catch (err) {

    toast(err.message, true);

  } finally {

    state.busy = false;

  }

}



async function uploadSource(file) {

  const fd = new FormData();

  fd.append("file", file, file.name);

  const res = await api("/uploads", { method: "POST", form: fd });

  return { source_id: res.source.id, title: file.name.replace(/\.[^.]+$/, "") };

}


async function runBatchUpload(files) {

  if (!files.length || state.busy) return;

  state.busy = true;

  const btn = document.getElementById("batchBtn");

  if (btn) { btn.disabled = true; btn.textContent = "Uploading…"; }

  const status = document.getElementById("batchStatus");

  const jobsBox = document.getElementById("batchJobs");

  if (jobsBox) jobsBox.innerHTML = "";

  const items = [];

  const failed = [];

  try {

    for (const file of files) {

      if (status) status.textContent = `Uploading ${file.name}…`;

      try {

        items.push(await uploadSource(file));

      } catch (err) {

        failed.push(`${file.name}: ${err.message}`);

      }

    }

    const parts = [];

    if (items.length) {

      if (status) status.textContent = "Creating batch…";

      const batch = await api("/projects/batch", { method: "POST", body: { items, analyse: true } });

      if (status) status.textContent = `${batch.count} project(s) queued${failed.length ? `, ${failed.length} failed` : ""}.`;

      parts.push(`<div class="hint">${batch.jobs.map((j) => `${esc(j.id)} — ${esc(j.status)}`).join("<br>")}</div>`);

      await refreshProjects();

    } else if (status) {

      status.textContent = "No files uploaded.";

    }

    if (failed.length) parts.push(`<div class="hint bad" style="margin-top:6px">${failed.map(esc).join("<br>")}</div>`);

    if (jobsBox) jobsBox.innerHTML = parts.join("");

  } catch (err) {

    toast(err.message, true);

    if (status) status.textContent = err.message;

  } finally {

    state.busy = false;

    if (btn) { btn.disabled = false; btn.textContent = "Upload & analyse"; }

    const input = document.getElementById("batchFiles");

    if (input) input.value = "";

    const count = document.getElementById("batchFileCount");

    if (count) count.textContent = "No files chosen";

  }

}



async function createProject() {

  const d = state.draft;

  if (!d || state.busy) return;

  const btn = document.getElementById("create");

  btn.disabled = true;

  btn.textContent = "Starting…";

  state.busy = true;

  try {

    const mode = d.mode || "clips";

    const body = { title: d.title, options: d.options, analyse: mode === "clips" };

    if (d.source) body.source_id = d.source.id;

    else body.url = d.url;

    if (d.live_seconds) body.live_seconds = d.live_seconds;

    const project = await api("/projects", { method: "POST", body });

    if (mode === "shorten") {

      await api(`/projects/${project.id}/auto-edit`, { method: "POST", body: { silence: true, fillers: true, clean_audio: true, headline: true, caption_template: d.options?.caption_template || "word-cut", url: body.url, path: body.path, source_id: body.source_id, live_seconds: d.live_seconds } });

    } else if (mode === "split") {

      await api(`/projects/${project.id}/split`, { method: "POST", body: { count: d.options?.clip_count || 6, url: body.url, path: body.path, source_id: body.source_id, live_seconds: d.live_seconds } });

    }

    state.draft = null;

    await refreshProjects();

    location.hash = `#/project/${project.id}`;

  } catch (err) {

    toast(err.message, true);

    btn.disabled = false;

    btn.textContent = "Create";

  } finally {

    state.busy = false;

  }

}



// --------------------------------------------------------------------------

// project: processing + results

// --------------------------------------------------------------------------



async function loadProject(id) {

  if (state.es) { state.es.close(); state.es = null; }

  try {

    const project = await api(`/projects/${id}`);

    state.project = project;

    const active = (project.jobs || []).find((j) => j.status === "queued" || j.status === "running");

    if (active) renderProcessing(project, active);

    else renderResults(project);

    refreshProjects();

    if (active) watch(active);

    else if (project.error) toast(`${project.error.code}: ${project.error.message}`, true);

  } catch (err) {

    toast(err.message, true);

    location.hash = "#/home";

  }

}



function stageName(key) {

  return {

    queued: "Queued", import: "Import", transcribe: "Transcript", listen: "Loudness",

    faces: "Framing", score: "Scoring", persist: "Clips", render: "Render",

    package: "Package", done: "Done", resumed: "Resumed",

  }[key] || key;

}



function renderProcessing(project, job) {

  state.job = job;

  state.stages = [];

  state.lastProgress = 0;

  state.lastProgressAt = Date.now();

  const kind = { analyze: "Analysing", render: "Exporting", package: "Packaging" }[job.kind] || "Working";

  view().innerHTML = `

    <div class="page">

      <div class="page-head">

        <div>

          <h1 style="font-size:26px">${esc(project.title || "Untitled")}</h1>

          <div class="sub">${esc(kind)} · job ${esc(job.id)} · ${esc(project.source ? `${mmss(project.source.duration_ms)} ${project.source.width}×${project.source.height}` : "")}</div>

        </div>

        <div class="page-actions">

          <button class="btn ghost" data-action="cancel-job">Cancel job</button>

        </div>

      </div>

      <div class="proc">

        <div class="card stcard" id="stcard">

          <div class="top">

            <span class="badge proc" id="job-kind">${esc(kind)}</span>

            <span class="spinner" id="job-spinner"></span>

            <span class="pct" id="job-pct">0%</span>

          </div>

          <div class="msg" id="job-msg">Waiting for a worker…</div>

          <div class="bar"><i id="job-bar" style="width:0%"></i></div>

          <div class="stages" id="stages"></div>

        </div>

        <div class="card side-note">

          <h4>What is happening</h4>

          <div class="kv">

            <dt>Import</dt><dd>probe the file, hash it</dd>

            <dt>Transcript</dt><dd>sidecar SRT, local ASR, or none</dd>

            <dt>Loudness</dt><dd>audio envelope, stored for reuse</dd>

            <dt>Framing</dt><dd>face track, stored for reuse</dd>

            <dt>Scoring</dt><dd>rank windows on four axes</dd>

            <dt>Clips</dt><dd>write clip rows</dd>

          </div>

          <div class="hint">A killed job resumes: the transcript, the envelope and the face track are kept per source.</div>

        </div>

      </div>

    </div>`;

}



function paintStages(progress, message, stage, status) {

  const card = document.getElementById("stages");

  if (!card) return;

  const pctEl = document.getElementById("job-pct");

  const bar = document.getElementById("job-bar");

  const msg = document.getElementById("job-msg");

  if (pctEl) pctEl.textContent = `${Math.round((progress || 0) * 100)}%`;

  if (bar) bar.style.width = `${Math.round((progress || 0) * 100)}%`;

  const barWrap = document.querySelector(".bar");
  if (barWrap) {
    if ((progress || 0) > (state.lastProgress || 0) + 0.001) {
      state.lastProgress = progress || 0;
      state.lastProgressAt = Date.now();
      barWrap.classList.remove("indet");
    } else if (Date.now() - (state.lastProgressAt || Date.now()) > 1500) {
      barWrap.classList.add("indet");
    }
  }

  if (msg && message) msg.textContent = message;



  if (stage && stage !== "keep-alive") {

    const last = state.stages[state.stages.length - 1];

    if (!last || last.stage !== stage) state.stages.push({ stage, at: Date.now(), message });

    else { last.message = message; last.at = Date.now(); }

  }

  const list = state.stages.filter((s) => s.stage !== "queued");

  card.innerHTML = list

    .map((s, i) => {

      const done = i < list.length - 1 || status === "done";

      const now = i === list.length - 1 && status !== "done";

      const elapsed = Math.max(0, ((list[i + 1]?.at || Date.now()) - s.at) / 1000);

      return `<div class="st ${done ? "done" : now ? "now" : ""}">

        <span class="dotp"></span>

        <span class="nm">${esc(stageName(s.stage))}</span>

        <span class="ms">${esc(s.message || "")}</span>

        <span class="tm">${elapsed ? `${elapsed.toFixed(1)}s` : ""}</span>

      </div>`;

    })

    .join("");

}



function watch(job) {

  if (state.es) state.es.close();

  const es = new EventSource(`${API}/jobs/${job.id}/events`);

  state.es = es;

  es.addEventListener("progress", (event) => {

    const d = JSON.parse(event.data);

    paintStages(d.progress, d.message, d.stage, "running");

  });

  es.addEventListener("done", (event) => {

    const d = JSON.parse(event.data);

    es.close();

    state.es = null;

    const bw = document.querySelector(".bar"); if (bw) bw.classList.remove("indet");
    const sp = document.getElementById("job-spinner"); if (sp) sp.remove();

    paintStages(d.progress, d.message, d.stage, d.status || "done");

    if (d.status === "failed") toast(d.message || "The job failed.", true);

    else toast(d.status === "cancelled" ? "Cancelled." : "Done.");

    if (state.project) loadProject(state.project.id);

  });

  es.addEventListener("error", () => { es.close(); state.es = null; });

}



function clipCard(clip, index) {

  const rendered = (clip.renders || []).find((r) => r.present);

  const st = clip.state || {};

  const picked = state.picked.has(clip.id);

  const poster = `${API}/clips/${clip.id}/poster`;

  return `<article class="cc ${picked ? "picked" : ""}" data-clip="${esc(clip.id)}">

    <div class="th">

      ${rendered

        ? `<video src="${esc(rendered.url)}" poster="${poster}" muted loop playsinline preload="auto" data-action="play" data-url="${esc(rendered.url)}" style="cursor:pointer"></video>`

        : `<img src="${poster}" alt="" loading="lazy" data-poster>`}

      <span class="rank">#${index + 1}</span>

      <button class="pick" data-action="pick" data-clip="${esc(clip.id)}" aria-label="Select clip">${ic("check", 13)}</button>

      <div class="ring" style="--v:${Math.max(0, Math.min(99, clip.score))}"><b>${Math.round(clip.score)}</b></div>

      <span class="dur">${Math.round(clip.duration_ms / 1000)}s</span>

    </div>

    <div class="cbody">

      <span class="sp">${mmss(clip.start_ms)}–${mmss(clip.end_ms)} · ${esc((st.ratio || "9:16"))}</span>

      <h3>${esc(clip.title || "Untitled clip")}</h3>

      ${clip.rationale ? `<p class="sub" style="margin:2px 0 6px;font-size:12px;line-height:1.4">${esc(clip.rationale)}</p>` : ""}

      <div class="axes">

        <span>hook <b>${clip.hook.toFixed(0)}</b></span>

        <span>flow <b>${clip.flow.toFixed(0)}</b></span>

        <span>value <b>${clip.value.toFixed(0)}</b></span>

        <span>trend <b>${clip.trend.toFixed(0)}</b></span>

      </div>

      <div class="row">

        ${rendered

          ? `<button class="btn small" data-action="play" data-url="${esc(rendered.url)}">${ic("play", 13)}Open</button>`

          : `<button class="btn small primary" data-action="render-clip">${ic("download", 13)}Export</button>`}

        <button class="btn small" data-action="edit">${ic("scissors", 13)}Edit</button>

        <button class="btn small ghost" data-action="explain-clip" data-clip="${esc(clip.id)}">${ic("sparkles", 13)}Why?</button>

      </div>

    </div>

  </article>`;

}



function renderResults(project) {

  const clips = project.clips || [];

  const source = project.source;

  const active = (project.jobs || []).find((j) => j.status === "queued" || j.status === "running");

  if (state.pickedFor !== project.id) { state.picked = new Set(); state.pickedFor = project.id; }

  state.picked = new Set([...state.picked].filter((id) => clips.some((c) => c.id === id)));

  view().innerHTML = `

    <div class="page">

      <div class="page-head">

        <div>

          <h1 style="font-size:26px">${esc(project.title || "Untitled")}</h1>

          <div class="sub">${source ? `${mmss(source.duration_ms)} · ${source.width}×${source.height} · ${esc(source.kind)} · ${source.has_audio ? "audio" : "no audio"} · ${clips.length} clips · ${project.counts?.rendered || 0} rendered` : "no media"}</div>

        </div>

        <div class="page-actions">

          <button class="btn" data-action="export-all" ${clips.length ? "" : "disabled"}>${ic("download", 15)}Export all</button>

          <button class="btn" data-action="zip" ${clips.length ? "" : "disabled"}>${ic("zip", 15)}Zip</button>

          <button class="btn" data-action="join" ${clips.length ? "" : "disabled"}>${ic("join", 15)}Join</button>

          <button class="btn" data-action="timeline" ${clips.length ? "" : "disabled"}>${ic("sliders", 15)}Timeline</button>

          <button class="btn" data-action="reanalyse" ${source ? "" : "disabled"}>${ic("refresh", 15)}Re-analyse</button>

          <button class="btn" data-action="auto-edit" ${source ? "" : "disabled"}>${ic("sparkles", 15)}Auto-edit</button>

          <button class="btn ghost" data-action="delete-project">${ic("trash", 15)}</button>

        </div>

      </div>



      ${project.error ? `<div class="alert" style="margin-bottom:16px">${esc(project.error.code)}: ${esc(project.error.message)} <button class="btn small" data-action="${(project.jobs || []).some((j) => j.status === "failed" || j.status === "cancelled") ? "retry-job" : "reanalyse"}" data-job="${esc(((project.jobs || []).find((j) => j.status === "failed" || j.status === "cancelled") || {}).id || "")}">Retry</button></div>` : ""}



      ${clips.length ? `

        <div class="bulkbar">

          <span class="sel" id="bulk-count">${state.picked.size ? `${state.picked.size} selected` : `${clips.length} clips`}</span>

          <button class="btn small" data-action="pick-all">Select all</button>

          <button class="btn small" data-action="bulk-export" ${state.picked.size ? "" : "disabled"}>Export selected</button>

          <button class="btn small" data-action="bulk-join" ${state.picked.size ? "" : "disabled"}>Join selected</button>

        </div>

        <div class="cgrid">${clips.map(clipCard).join("")}</div>

      ` : `<div class="card hint">${active ? "Analysis is running." : "No clips yet. Run the analysis."}</div>`}



      <div class="sec-h"><span>Auto-edit result</span></div>

      <div id="autoresult">

        ${project.auto_edit ? `<video src="${API}/projects/${encodeURIComponent(project.id)}/auto-edit/file" controls playsinline preload="metadata" style="width:100%;max-height:360px;border-radius:10px;background:#000"></video>
        <div style="margin-top:8px"><a href="${API}/projects/${encodeURIComponent(project.id)}/auto-edit/file" download="auto.mp4">Download auto-edit</a></div>` : `<div class="hint">No auto-edit result yet. Click Auto-edit to create one.</div>`}

      </div>

      <div class="sec-h"><span>Exports</span></div>

      <div id="exports"><div class="hint">Loading…</div></div>

    </div>`;

    loadExports(project.id);

    const autoBox = document.getElementById("autoresult");
    const autoVideo = autoBox?.querySelector("video");
    if (autoBox && autoVideo) {
      autoVideo.addEventListener("error", () => {
        autoBox.innerHTML = "<div class=\"hint\">No auto-edit result yet.</div>";
      });
    }
}


function updateBulk() {

  const count = document.getElementById("bulk-count");

  if (!count) return;

  const total = state.project?.clips?.length || 0;

  count.textContent = state.picked.size ? `${state.picked.size} selected` : `${total} clips`;

  document.querySelectorAll("[data-action='bulk-export'],[data-action='bulk-join']").forEach((b) => {

    b.disabled = state.picked.size === 0;

  });

}



async function loadExports(projectId) {

  const box = document.getElementById("exports");

  if (!box) return;

  const clips = state.project?.clips || [];

  const renders = clips.flatMap((clip) => {

    const render = (clip.renders || []).find((r) => r.present);

    return render ? [{ ...render, clip_id: clip.id, title: clip.title || "Clip" }] : [];

  });

  let packages = [];

  try {

    const data = await api(`/projects/${projectId}/exports`);

    packages = data.items || [];

  } catch { packages = []; }

  const rows = [

    ...renders.map((item) => `<div style="display:flex;justify-content:space-between;gap:12px;padding:8px 0;border-bottom:1px solid var(--line);font-size:13px;align-items:center">

      <a href="${esc(item.url)}" style="color:var(--fg);font-weight:600">${esc(item.title)}</a>

      <span class="hint">${item.short_side ? `${item.short_side}p · ` : ""}${mb(item.bytes)}</span>

      <div style="display:flex;gap:6px;align-items:center">

        <button class="btn small" data-action="play" data-url="${esc(item.url)}">${ic("play", 12)}Play</button>

        <button class="btn small ghost" data-action="publish-export" data-clip="${esc(item.clip_id)}" data-render="${esc(item.id)}">Publish</button>

      </div></div>`),

    ...packages.map((item) => `<div style="display:flex;justify-content:space-between;gap:12px;padding:8px 0;border-bottom:1px solid var(--line);font-size:13px;align-items:center">

      <a href="${esc(item.url)}" style="color:var(--fg);font-weight:600">${esc(item.name)}</a>

      <span class="hint">${mb(item.bytes)}</span>

      <span class="badge">Package</span></div>`),

  ];

  box.innerHTML = rows.length

    ? rows.join("")

    : `<div class="hint">Nothing exported yet. Export writes MP4s; Zip and Join build them into one download.</div>`;

}



// --------------------------------------------------------------------------

// editor overlay

// --------------------------------------------------------------------------



const ICON_PLAY = `<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><path d="M8 5.4v13.2L19 12z"/></svg>`;

const ICON_PAUSE = `<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><rect x="6.6" y="5" width="4" height="14" rx="1.2"/><rect x="13.4" y="5" width="4" height="14" rx="1.2"/></svg>`;



function openEditor(clip) {

  const st = clip.state || {};

  const cr = st.crop || {};

  const cs = st.captions || {};

  const au = st.audio || {};

  state.editor = {

    clip,

    tab: "captions",

    ratio: st.ratio || "9:16",

    template: cs.template || "word-cut",

    captions: cs.enabled !== false,

    headline: clip.headline || clip.title || "",

    crop: cr.mode || "fill",

    trim: Array.isArray(st.trim) ? st.trim : [0, clip.duration_ms],

    normalize: au.normalize !== false,

    lufs: au.target_lufs ?? -14,

    zoom: cr.zoom ?? 1.0,

    focusX: cr.focus_x ?? 0.5,

    focusY: cr.focus_y ?? 0.5,

    uppercase: !!cs.uppercase,

    offset_y: cs.offset_y ?? 0.0,

    font: cs.font || "",

    highlight: cs.highlight || "&H0000D7FF",

    gain: au.original_gain_db ?? 0.0,

    highpass: au.highpass_hz ?? 80,

    deess: au.deess !== false,

    music_gain: au.music_gain_db ?? -18.0,

    music_asset: au.music_asset || "",

    music_name: au.music_asset ? au.music_asset.split(/[\\/]/).pop() : "",

    duck: au.duck !== false,

    show_headline: st.show_headline !== false,

    look: (st.effects || {}).look || "none",

    vignette: !!(st.effects || {}).vignette,

    sharpen: (st.effects || {}).sharpen ?? 0,

    fadeIn: (st.effects || {}).fade_in ?? 0,

    fadeOut: (st.effects || {}).fade_out ?? 0,

    speed: (st.effects || {}).speed ?? 1,

    brightness: (st.effects || {}).brightness ?? 0,

    contrast: (st.effects || {}).contrast ?? 1,

    saturation: (st.effects || {}).saturation ?? 1,

    mirror: !!(st.effects || {}).mirror,

    upscale: !!(st.effects || {}).upscale,

    upscale_strength: (st.effects || {}).upscale_strength ?? 0.5,

    broll: !!(st.effects || {}).broll,

    broll_every: (st.effects || {}).broll_every_s ?? 7,

    broll_len: (st.effects || {}).broll_len_s ?? 2,

    translate_to: cs.translate_to || "",

    dub: au.dub === true,

    headline_position: cs.headline_position || "top",

    headline_size: cs.headline_size ?? 1,

    waveform: null,

    keywords: Array.isArray(cs.keywords) ? cs.keywords.join(", ") : "",

    cues: [],

    cueData: null,

    cuesEdited: false,

    cuesDirty: false,

    cuesLoading: true,

    cuesError: "",

    selectedCue: -1,

    findText: "",

    replaceText: "",

  };

  renderEditor();

  loadEditorCaptions(clip.id);

  // Load the audio envelope for the waveform (best effort).
  (async () => {
    try {
      const env = await api(`/clips/${clip.id}/envelope`);
      if (state.editor && state.editor.clip.id === clip.id) {
        state.editor.waveform = env;
        renderEditor();
      }
    } catch (e) { /* ignore */ }
  })();

}



async function loadEditorCaptions(clipId) {

  try {

    const data = await api(`/clips/${clipId}/captions`);

    const ed = state.editor;

    if (!ed || ed.clip.id !== clipId) return;

    ed.cueData = data;

    ed.cuesError = "";

    ed.cuesEdited = !!data.edited;

    ed.cuesDirty = false;

    ed.cues = (data.editable_cues || []).map((c) => ({

      start_ms: Math.max(0, Math.round(Number(c.start_ms) || 0)),

      end_ms: Math.max(0, Math.round(Number(c.end_ms) || 0)),

      text: String(c.text || ""),

    }));

    ed.cuesLoading = false;

    if (ed.selectedCue < 0 || ed.selectedCue >= ed.cues.length) ed.selectedCue = ed.cues.length ? 0 : -1;

    renderEditor();

  } catch (err) {

    const ed = state.editor;

    if (!ed || ed.clip.id !== clipId) return;

    ed.cuesLoading = false;

    ed.cuesError = err.message || "Captions could not be loaded. Check that the clip has a transcript.";

    renderEditor();

  }

}



function parseKeywordList(raw) {

  const out = [];

  String(raw || "").split(",").forEach((part) => {

    const phrase = part.trim();

    if (!phrase) return;

    phrase.split(/\s+/).forEach((word) => {

      const clean = word.replace(/[^\p{L}\p{N}']+/gu, "").replace(/^'+|'+$/g, "").toLowerCase();

      if (clean && !out.includes(clean)) out.push(clean);

    });

  });

  return out;

}



function cuePreviewHtml(text, keywords, uppercase) {

  const raw = String(text || "");

  const shown = uppercase ? raw.toUpperCase() : raw;

  const kw = new Set(parseKeywordList(keywords));

  return shown.split(/\s+/).filter(Boolean).map((token) => {

    const safe = esc(token);

    const key = token.replace(/[^\p{L}\p{N}']+/gu, "").replace(/^'+|'+$/g, "").toLowerCase();

    return kw.has(key) ? `<span class="kw">${safe}</span>` : safe;

  }).join(" ");

}



function editorOverlayText(ed, atMs) {

  if (!ed.cues.length) return "";

  let cue = null;

  if (Number.isFinite(atMs)) {

    cue = ed.cues.find((c) => atMs >= c.start_ms && atMs < c.end_ms) || null;

  } else if (ed.selectedCue >= 0 && ed.cues[ed.selectedCue]) {

    cue = ed.cues[ed.selectedCue];

  } else if (ed.cues.length) {

    cue = ed.cues[0];

  }

  if (!cue) return "";

  const upper = ["word-cut", "bold", "impact", "boxed"].includes(ed.template) || !!ed.uppercase;

  return cuePreviewHtml(cue.text, ed.keywords, upper);

}



function renderCaptionsTab(ed, clip) {

  const durSec = (clip.duration_ms / 1000).toFixed(2);

  const row = (cue, i) => `<div class="cue-row ${ed.selectedCue === i ? "sel" : ""}" data-cue-row="${i}">

    <button class="cue-play" type="button" data-cue-play="${i}" title="Preview cue ${i + 1}" aria-label="Preview cue ${i + 1}">${ic("play", 11)}</button>

    <div class="cue-body">

      <div class="cue-time">

        <input type="number" step="0.05" min="0" max="${durSec}" value="${(cue.start_ms / 1000).toFixed(2)}" data-cue-start="${i}" aria-label="Cue ${i + 1} start seconds">

        <span>→</span>

        <input type="number" step="0.05" min="0" max="${durSec}" value="${(cue.end_ms / 1000).toFixed(2)}" data-cue-end="${i}" aria-label="Cue ${i + 1} end seconds">

        <span class="cue-actions">

          <button class="btn small ghost" type="button" data-cue-split="${i}" title="Split at the playhead">Split</button>

          <button class="btn small ghost" type="button" data-cue-merge="${i}" ${i >= ed.cues.length - 1 ? "disabled" : ""} title="Merge with next">Merge</button>

          <button class="btn small ghost" type="button" data-cue-del="${i}" title="Delete cue" aria-label="Delete cue ${i + 1}">${ic("trash", 12)}</button>

        </span>

      </div>

      <textarea rows="1" data-cue-text="${i}" maxlength="300" aria-label="Cue ${i + 1} text">${esc(cue.text)}</textarea>

    </div>

  </div>`;

  const cueStatus = ed.cuesLoading

    ? "Loading cues…"

    : ed.cuesError

      ? esc(ed.cuesError)

      : ed.cuesDirty

        ? "Unsaved caption edits — press Save to keep them."

        : ed.cuesEdited

          ? "Edited — saved cues replace the transcript until you reset."

          : "From the transcript. Edit words or timing, then Save.";

  const cueEditor = ed.cuesLoading || ed.cuesError ? "" : `

    <div class="cue-tools">

      <button class="btn small" type="button" data-cue-add>Add cue</button>

      <button class="btn small ghost" type="button" data-cue-reset ${ed.cuesEdited ? "" : "disabled"}>Reset to transcript</button>

      <span class="hint" data-cue-count>${ed.cues.length} cue${ed.cues.length === 1 ? "" : "s"}</span>

    </div>

    <div class="cue-replace">

      <input id="ed-find" placeholder="Find" value="${esc(ed.findText || "")}" maxlength="120" aria-label="Find in captions">

      <input id="ed-replace" placeholder="Replace with" value="${esc(ed.replaceText || "")}" maxlength="120" aria-label="Replace in captions">

      <button class="btn small" type="button" data-cue-replace>Replace all</button>

    </div>

    <div class="cue-list" data-cue-list>

      ${ed.cues.map(row).join("") || `<div class="hint">No cues yet. Add one or reset to the transcript.</div>`}

    </div>

    <div class="hint">Click a cue to preview it. Split cuts the selected cue at the playhead; Merge joins it with the next cue.</div>`;

  return `

    <h4>Caption template</h4>

    <div class="rowtog">${(state.caps?.caption_templates || []).map((t) => `<button class="opt ${ed.template === t.id ? "on" : ""}" data-ed-tpl="${esc(t.id)}">${esc(t.id)}</button>`).join("")}</div>

    <div class="toggle" style="border-top:0;padding:8px 0">Captions on<span class="switch ${ed.captions ? "on" : ""}" data-ed-toggle="captions"></span></div>

    <h4>Keyword highlights</h4>

    <div class="field"><label for="ed-keywords">Words to colour (comma-separated)</label><input id="ed-keywords" maxlength="400" value="${esc(ed.keywords)}" placeholder="e.g. free, today, secret"></div>

    <div class="hint">Matching words get the highlight colour in every cue.</div>

    <h4>Transcript cues</h4>

    <div class="cue-downloads"><a class="btn small ghost" href="${API}/clips/${clip.id}/captions?fmt=srt" download>Download SRT</a><a class="btn small ghost" href="${API}/clips/${clip.id}/captions?fmt=vtt" download>Download VTT</a></div>

    <div class="hint" data-cue-status>${cueStatus}</div>

    ${cueEditor}

    <h4>Headline</h4>

    <div class="field"><input id="ed-headline" maxlength="80" value="${esc(ed.headline)}" placeholder="On-screen line"></div>

    <div class="toggle" style="border-top:0;padding:8px 0">Show headline<span class="switch ${ed.show_headline ? "on" : ""}" data-ed-toggle="show_headline"></span></div>

    <h4>Headline position</h4>

    <div class="rowtog">${[["top", "Top"], ["center", "Center"], ["bottom", "Bottom"]].map(([id, label]) => `<button class="opt ${ed.headline_position === id ? "on" : ""}" data-ed-hpos="${id}">${label}</button>`).join("")}</div>

    <div class="field"><label for="ed-hsize">Headline size (0.6–1.6)</label><input id="ed-hsize" type="number" step="0.1" min="0.6" max="1.6" value="${ed.headline_size}"></div>

    <h4>Translate captions</h4>

    <div class="field"><label for="ed-lang">Language</label><select id="ed-lang"><option value="">Keep the spoken language</option>${[["es", "Spanish"], ["fr", "French"], ["de", "German"], ["pt", "Portuguese"], ["it", "Italian"], ["hi", "Hindi"], ["ar", "Arabic"], ["id", "Indonesian"], ["tr", "Turkish"], ["ru", "Russian"], ["ja", "Japanese"], ["ko", "Korean"], ["zh", "Chinese"], ["en", "English"]].map(([id, label]) => `<option value="${id}" ${ed.translate_to === id ? "selected" : ""}>${label}</option>`).join("")}</select></div>

    <div class="hint">Needs a model key. The text changes and the timing stays.</div>

    <h4>Style</h4>

    <div class="toggle" style="border-top:0;padding:8px 0">Uppercase<span class="switch ${ed.uppercase ? "on" : ""}" data-ed-toggle="uppercase"></span></div>

    <div class="field"><label for="ed-offsety">Vertical offset (fraction)</label><input id="ed-offsety" type="number" step="0.05" min="-0.5" max="0.5" value="${ed.offset_y}"></div>

    <div class="field"><label for="ed-font">Font (optional)</label><input id="ed-font" maxlength="60" value="${esc(ed.font)}" placeholder="e.g. Arial"></div>

    <div class="hint">The headline burns into the clip; the word captions come from the transcript.</div>`;

}



function paintCueStatus(ed) {

  const node = document.querySelector("[data-cue-status]");

  if (!node) return;

  node.textContent = ed.cuesDirty

    ? "Unsaved caption edits — press Save to keep them."

    : ed.cuesEdited

      ? "Edited — saved cues replace the transcript until you reset."

      : "From the transcript. Edit words or timing, then Save.";

}



function markCuesDirty(ed) {

  ed.cuesEdited = true;

  ed.cuesDirty = true;

  paintCueStatus(ed);

}



function editorPlayheadMs() {

  const video = document.querySelector(".edframe video");

  const ed = state.editor;

  if (!ed || !video || !Number.isFinite(video.currentTime)) return null;

  const speed = Number(ed.speed) || 1;

  const trimIn = Array.isArray(ed.trim) ? Number(ed.trim[0]) || 0 : 0;

  return Math.max(0, Math.round(trimIn + video.currentTime * 1000 * speed));

}



function syncCueOverlay(atMs) {

  const ed = state.editor;

  if (!ed) return;

  const ov = document.querySelector("[data-cue-ov]");

  if (!ov) return;

  ov.innerHTML = editorOverlayText(ed, atMs);

}



function selectCue(index, seek = true) {

  const ed = state.editor;

  if (!ed || !ed.cues[index]) return;

  ed.selectedCue = index;

  document.querySelectorAll("[data-cue-row]").forEach((row) => {

    row.classList.toggle("sel", Number(row.dataset.cueRow) === index);

  });

  if (seek) {

    const video = document.querySelector(".edframe video");

    if (video) {

      const speed = Number(ed.speed) || 1;

      const trimIn = Array.isArray(ed.trim) ? Number(ed.trim[0]) || 0 : 0;

      const outMs = Math.max(0, ed.cues[index].start_ms - trimIn) / speed;

      try { video.currentTime = outMs / 1000; } catch (_) { /* ignore */ }

    }

  }

  syncCueOverlay(editorPlayheadMs() ?? undefined);

}



function splitCueAt(index) {

  const ed = state.editor;

  if (!ed || !ed.cues[index]) return;

  const cue = ed.cues[index];

  const playhead = editorPlayheadMs();

  let at = playhead !== null && playhead > cue.start_ms + 100 && playhead < cue.end_ms - 100

    ? playhead

    : Math.round((cue.start_ms + cue.end_ms) / 2);

  if (at <= cue.start_ms || at >= cue.end_ms) return;

  const words = cue.text.trim().split(/\s+/).filter(Boolean);

  let left = cue.text.trim();

  let right = "New caption";

  if (words.length >= 2) {

    const frac = (at - cue.start_ms) / Math.max(1, cue.end_ms - cue.start_ms);

    const cut = Math.max(1, Math.min(words.length - 1, Math.round(words.length * frac)));

    left = words.slice(0, cut).join(" ");

    right = words.slice(cut).join(" ");

  } else if (!left) {

    left = "New caption";

  }

  ed.cues.splice(index, 1, { start_ms: cue.start_ms, end_ms: at, text: left }, { start_ms: at, end_ms: cue.end_ms, text: right });

  ed.selectedCue = index + 1;

  markCuesDirty(ed);

  renderEditor();

}



function mergeCueWithNext(index) {

  const ed = state.editor;

  if (!ed || !ed.cues[index] || !ed.cues[index + 1]) return;

  const cue = ed.cues[index];

  const next = ed.cues[index + 1];

  ed.cues[index] = {

    start_ms: Math.min(cue.start_ms, next.start_ms),

    end_ms: Math.max(cue.end_ms, next.end_ms),

    text: `${cue.text.trim()} ${next.text.trim()}`.trim() || "New caption",

  };

  ed.cues.splice(index + 1, 1);

  ed.selectedCue = index;

  markCuesDirty(ed);

  renderEditor();

}



function addEditorCue() {

  const ed = state.editor;

  if (!ed) return;

  const clip = ed.clip;

  const duration = Math.max(500, clip.duration_ms || 0);

  const playhead = editorPlayheadMs();

  const last = ed.cues[ed.cues.length - 1];

  let start = playhead !== null && playhead < duration - 200

    ? playhead

    : last

      ? Math.min(last.end_ms, Math.max(0, duration - 500))

      : 0;

  start = Math.max(0, Math.min(Math.max(0, duration - 200), Math.round(start)));

  let end = Math.min(duration, start + 1500);

  if (end <= start) { start = Math.max(0, duration - 1000); end = duration; }

  const cue = { start_ms: start, end_ms: end, text: "New caption" };

  ed.cues.push(cue);

  ed.cues.sort((a, b) => a.start_ms - b.start_ms);

  ed.selectedCue = ed.cues.indexOf(cue);

  markCuesDirty(ed);

  renderEditor();

}



function replaceInCues() {

  const ed = state.editor;

  if (!ed) return;

  const needle = String(ed.findText || "").trim();

  if (!needle) { toast("Type the words to find first.", true); return; }

  const replacement = String(ed.replaceText || "");

  const pattern = new RegExp(needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");

  let count = 0;

  ed.cues.forEach((cue) => {

    cue.text = String(cue.text || "").replace(pattern, () => { count += 1; return replacement; });

  });

  if (!count) { toast("No cues matched."); return; }

  markCuesDirty(ed);

  renderEditor();

  toast(`Replaced ${count} match${count === 1 ? "" : "es"}.`);

}



async function resetEditorCues() {

  const ed = state.editor;

  if (!ed) return;

  if (!confirm("Reset captions to the transcript? Hand edits will be lost.")) return;

  const clipId = ed.clip.id;

  try {

    const data = await api(`/clips/${clipId}/captions`, { method: "PUT", body: { cues: null } });

    const cur = state.editor;

    if (!cur || cur.clip.id !== clipId) return;

    cur.cueData = data;

    cur.cuesEdited = false;

    cur.cuesDirty = false;

    cur.cuesError = "";

    cur.cues = (data.editable_cues || []).map((c) => ({

      start_ms: Math.max(0, Math.round(Number(c.start_ms) || 0)),

      end_ms: Math.max(0, Math.round(Number(c.end_ms) || 0)),

      text: String(c.text || ""),

    }));

    cur.selectedCue = cur.cues.length ? 0 : -1;

    if (cur.clip.state) cur.clip.state.caption_cues = null;

    toast("Captions reset to the transcript.");

    renderEditor();

  } catch (err) {

    toast(err.message, true);

  }

}



function renderEditor() {

  const ed = state.editor;

  if (!ed) return;

  const clip = ed.clip;

  const rendered = (clip.renders || []).find((r) => r.present);

  const pc = (state.project?.clips || []).indexOf(clip);

  const frame = `<div class="edframe r${ed.ratio.replace(":", "")}">

      ${rendered

        ? `<video src="${esc(rendered.url)}" poster="${API}/clips/${clip.id}/poster" playsinline preload="metadata"></video>`

        : `<img src="${API}/clips/${clip.id}/poster" alt="" data-poster>`}

      ${rendered ? `<button class="edfab" type="button" data-ed-play aria-label="Play">${ICON_PLAY}</button>` : ""}

      ${ed.captions && ed.show_headline ? `<div class="caps-ov ${ed.template === "boxed" ? "boxed" : ""} ${["simple", "karaoke", "marker", "podcast"].includes(ed.template) ? "plain" : ""}" style="${ed.headline_position === "top" ? "top:8%;bottom:auto" : ed.headline_position === "center" ? "top:50%;bottom:auto;transform:translateY(-50%)" : "bottom:18%"};font-size:calc(clamp(12px,2.2vw,22px) * ${ed.headline_size})">${esc(ed.headline || "Your headline")}</div>` : ""}

      ${ed.captions ? `<div class="cue-ov ${ed.template === "boxed" ? "boxed" : (["simple", "karaoke", "marker", "podcast"].includes(ed.template) ? "plain" : "")} ${ed.template === "impact" ? "impact" : ""}" data-cue-ov style="bottom:${Math.max(4, Math.min(70, 14 + Number(ed.offset_y) * 46))}%">${editorOverlayText(ed)}</div>` : ""}

    </div>`;

  const stage = `<div class="edstage-media">${frame}</div>

    ${rendered

      ? `<div class="edctl">

          <button type="button" data-ed-play aria-label="Play or pause" class="edctl-play">${ICON_PLAY}</button>

          <input type="range" min="0" max="1000" value="0" step="1" data-ed-seek aria-label="Seek">

          <span class="t" data-ed-time>0:00 / 0:00</span>

        </div>`

      : `<div class="hint">Export this clip to play it here.</div>`}`;



  const tabs = {

    effects: `

      <h4>Colour look</h4>

      <div class="rowtog">${[["none", "None"], ["warm", "Warm"], ["cool", "Cool"], ["mono", "Mono"], ["vivid", "Vivid"]].map(([id, label]) => `<button class="opt ${ed.look === id ? "on" : ""}" data-ed-look="${id}">${label}</button>`).join("")}</div>

      <h4>Polish</h4>

      <div class="toggle" style="border-top:0;padding:8px 0">Vignette<span class="switch ${ed.vignette ? "on" : ""}" data-ed-toggle="vignette"></span></div>

      <div class="field"><label for="ed-sharpen">Sharpen (0–1)</label><input id="ed-sharpen" type="number" step="0.05" min="0" max="1" value="${ed.sharpen}"></div>

      <h4>Fades</h4>

      <div class="grid-2">

        <div class="field"><label for="ed-fadein">Fade in (s)</label><input id="ed-fadein" type="number" step="0.1" min="0" max="2" value="${ed.fadeIn}"></div>

        <div class="field"><label for="ed-fadeout">Fade out (s)</label><input id="ed-fadeout" type="number" step="0.1" min="0" max="2" value="${ed.fadeOut}"></div>

      </div>

      <div class="hint">Export bakes these in. The look and polish cover the whole clip.</div>`,

    captions: renderCaptionsTab(ed, clip),

    framing: `

      <h4>Ratio</h4>

      <div class="rowtog">${(state.caps?.ratios || []).map((r) => `<button class="opt ${ed.ratio === r ? "on" : ""}" data-ed-ratio="${esc(r)}">${esc(r)}</button>`).join("")}</div>

      <h4>Layout</h4>

      <div class="rowtog">${LAYOUTS.map((l) => `<button class="opt ${ed.crop === l.id ? "on" : ""}" data-ed-crop="${esc(l.id)}">${esc(l.label)}</button>`).join("")}</div>

      <h4>Zoom</h4>

      <div class="field"><label for="ed-zoom">Zoom (1.0–3.0)</label><input id="ed-zoom" type="number" step="0.1" min="1" max="3" value="${ed.zoom}"></div>

      <h4>Focus point (normalised 0–1)</h4>

      <div class="grid-2">

        <div class="field"><label for="ed-fx">X</label><input id="ed-fx" type="number" step="0.05" min="0" max="1" value="${ed.focusX}"></div>

        <div class="field"><label for="ed-fy">Y</label><input id="ed-fy" type="number" step="0.05" min="0" max="1" value="${ed.focusY}"></div>

      </div>

      <div class="hint trim-readout">Drag the handles on the timeline to trim. In ${(ed.trim[0] / 1000).toFixed(1)}s · Out ${(ed.trim[1] / 1000).toFixed(1)}s · Length ${((ed.trim[1] - ed.trim[0]) / 1000).toFixed(1)}s</div>

      <div class="hint">Trim keeps the clip's own content; the source itself is never cut.</div>`,

    audio: `

      <h4>Loudness</h4>

      <div class="toggle" style="border-top:0;padding:8px 0">Normalise audio<span class="switch ${ed.normalize ? "on" : ""}" data-ed-toggle="normalize"></span></div>

      <div class="field"><label for="ed-lufs">Target LUFS</label><input id="ed-lufs" type="number" step="1" min="-30" max="-6" value="${ed.lufs}"></div>

      <h4>Mix</h4>

      <div class="field"><label for="ed-gain">Original gain (dB)</label><input id="ed-gain" type="number" step="0.5" min="-24" max="24" value="${ed.gain}"></div>

      <div class="field"><label for="ed-hp">High-pass (Hz, 0 off)</label><input id="ed-hp" type="number" step="10" min="0" max="400" value="${ed.highpass}"></div>

      <div class="toggle" style="border-top:0;padding:8px 0">De-ess (6.5 kHz shelf)<span class="switch ${ed.deess ? "on" : ""}" data-ed-toggle="deess"></span></div>

      <div class="toggle" style="border-top:0;padding:8px 0">Duck music under speech<span class="switch ${ed.duck ? "on" : ""}" data-ed-toggle="duck"></span></div>

      <div class="toggle" style="border-top:0;padding:8px 0">Dub with a Windows voice<span class="switch ${ed.dub ? "on" : ""}" data-ed-toggle="dub"></span></div>

      <div class="hint">One robot voice reads each caption at its time. Works offline. Pair it with Translate.</div>

      <div class="field"><label for="ed-mg">Music bed gain (dB)</label><input id="ed-mg" type="number" step="1" min="-40" max="0" value="${ed.music_gain}"></div>

      <h4>Background music</h4>

      <div class="row" style="gap:8px;align-items:center">

        <button class="btn small" type="button" data-action="upload-music">${ic("upload", 13)}Choose file</button>

        <span class="hint" id="ed-music-name">${ed.music_name ? esc(ed.music_name) : "No music selected"}</span>

        ${ed.music_asset ? `<button class="btn small ghost" type="button" data-action="clear-music">Remove</button>` : ""}

      </div>

      <input id="ed-music-file" type="file" accept="audio/*" hidden>

      <div class="hint">The file is stored locally and looped under the clip. Ducking lowers it while speech plays.</div>

      <div class="hint">Renders apply loudnorm, a high-pass filter and de-essing. −14 LUFS suits TikTok, Reels and Shorts.</div>`,

    adjust: `

      <h4>Speed</h4>

      <div class="rowtog">${[0.5, 0.75, 1, 1.25, 1.5, 2].map((s) => `<button class="opt ${ed.speed === s ? "on" : ""}" data-ed-speed="${s}">${s}×</button>`).join("")}</div>

      <div class="hint">Speed changes the clip length. Captions, fades and music follow it.</div>

      <h4>Colour</h4>

      <div class="field"><label for="ed-bright">Brightness (−0.3 to 0.3)</label><input id="ed-bright" type="number" step="0.05" min="-0.3" max="0.3" value="${ed.brightness}"></div>

      <div class="field"><label for="ed-contrast">Contrast (0.6–1.6)</label><input id="ed-contrast" type="number" step="0.05" min="0.6" max="1.6" value="${ed.contrast}"></div>

      <div class="field"><label for="ed-sat">Saturation (0–2)</label><input id="ed-sat" type="number" step="0.05" min="0" max="2" value="${ed.saturation}"></div>

      <h4>Flip</h4>

      <div class="toggle" style="border-top:0;padding:8px 0">Mirror the picture<span class="switch ${ed.mirror ? "on" : ""}" data-ed-toggle="mirror"></span></div>

      <div class="hint">Export bakes these in. The preview shows the headline, not the colour change.</div>

      <h4>Upscale</h4>

      <div class="toggle" style="border-top:0;padding:8px 0">Upscale and sharpen<span class="switch ${ed.upscale ? "on" : ""}" data-ed-toggle="upscale"></span></div>

      <div class="field"><label for="ed-upstrength">Sharpen strength (0–1)</label><input id="ed-upstrength" type="number" step="0.1" min="0" max="1" value="${ed.upscale_strength}"></div>

      <div class="hint">Sharpens a small source when it is scaled up. It does not invent detail.</div>

      <h4>B-roll</h4>

      <div class="toggle" style="border-top:0;padding:8px 0">Cutaways from the source<span class="switch ${ed.broll ? "on" : ""}" data-ed-toggle="broll"></span></div>

      <div class="grid-2">

        <div class="field"><label for="ed-brollevery">Every (s)</label><input id="ed-brollevery" type="number" step="1" min="3" max="30" value="${ed.broll_every}"></div>

        <div class="field"><label for="ed-brolllen">Length (s)</label><input id="ed-brolllen" type="number" step="0.2" min="0.8" max="5" value="${ed.broll_len}"></div>

      </div>

      <div class="hint">Shows other parts of the same video for a moment. Sound stays on the clip.</div>`,

  };



  document.getElementById("drawer-root").innerHTML = `

    <div class="editor" role="dialog" aria-label="Clip editor">

      <div class="edtop">

        <button class="btn small ghost" data-action="close-editor">${ic("back", 15)}Back</button>

        <span class="tt">Clip ${pc + 1} · ${esc(clip.title || "Untitled")}</span>

        <span class="sp"></span>

        <span class="badge">${esc(ed.ratio)}</span>

        <span class="badge ${rendered ? "ok" : ""}">${rendered ? `${rendered.short_side}p rendered` : "not rendered"}</span>

        <button class="btn small" data-action="editor-export">${ic("download", 14)}Export</button>

        <button class="btn small primary" data-action="save-clip">Save</button>

      </div>

      <div class="edbody">

        <div class="edstage">${stage}</div>

        <div class="edpanel">

          <div class="edrail">

            <button class="${ed.tab === "captions" ? "on" : ""}" data-ed-tab="captions">${ic("cc", 16)}Captions</button>

            <button class="${ed.tab === "framing" ? "on" : ""}" data-ed-tab="framing">${ic("crop", 16)}Framing</button>

            <button class="${ed.tab === "audio" ? "on" : ""}" data-ed-tab="audio">${ic("audio", 16)}Audio</button>

            <button class="${ed.tab === "effects" ? "on" : ""}" data-ed-tab="effects">${ic("sparkles", 16)}Effects</button>

            <button class="${ed.tab === "adjust" ? "on" : ""}" data-ed-tab="adjust">${ic("sliders", 16)}Adjust</button>

          </div>

          <div class="edpane">${tabs[ed.tab]}</div>

        </div>

      </div>

      <div class="timeline">

        <div class="tl" id="ed-tl" style="position:relative;overflow:hidden;cursor:default">

          <canvas id="ed-wave" width="900" height="60" style="position:absolute;inset:0;width:100%;height:100%;opacity:.55"></canvas>

          <div class="in" id="ed-handle-in" style="left:${(ed.trim[0] / Math.max(1, clip.duration_ms)) * 100}%;width:${((ed.trim[1] - ed.trim[0]) / Math.max(1, clip.duration_ms)) * 100}%"></div>

          <div class="handle" id="ed-h-in" data-handle="in" style="left:${(ed.trim[0] / Math.max(1, clip.duration_ms)) * 100}%;position:absolute;top:0;bottom:0;width:6px;margin-left:-3px;background:#fff;cursor:ew-resize;z-index:3;border-radius:2px"></div>

          <div class="handle" id="ed-h-out" data-handle="out" style="left:${(ed.trim[1] / Math.max(1, clip.duration_ms)) * 100}%;position:absolute;top:0;bottom:0;width:6px;margin-left:-3px;background:#fff;cursor:ew-resize;z-index:3;border-radius:2px"></div>

        </div>

        <div class="bar-row">

          <span>${mmss(clip.start_ms)}</span>

          <input id="ed-scrub" type="range" min="${clip.start_ms}" max="${clip.end_ms}" value="${clip.start_ms}" step="100">

          <span>${mmss(clip.end_ms)}</span>

          <span class="hint trim-readout">Drag handles to trim · in ${(ed.trim[0] / 1000).toFixed(1)}s · out ${(ed.trim[1] / 1000).toFixed(1)}s</span>

        </div>

      </div>

    </div>`;



  document.querySelectorAll("[data-ed-tab]").forEach((b) => b.addEventListener("click", () => { state.editor.tab = b.dataset.edTab; renderEditor(); }));

  document.querySelectorAll("[data-ed-tpl]").forEach((b) => b.addEventListener("click", () => { state.editor.template = b.dataset.edTpl; renderEditor(); }));

  document.querySelectorAll("[data-ed-ratio]").forEach((b) => b.addEventListener("click", () => { state.editor.ratio = b.dataset.edRatio; renderEditor(); }));

  document.querySelectorAll("[data-ed-crop]").forEach((b) => b.addEventListener("click", () => { state.editor.crop = b.dataset.edCrop; renderEditor(); }));

  document.querySelectorAll("[data-ed-look]").forEach((b) => b.addEventListener("click", () => { state.editor.look = b.dataset.edLook; renderEditor(); }));

  document.querySelectorAll("[data-ed-toggle]").forEach((b) => b.addEventListener("click", () => {

    const key = b.dataset.edToggle;

    state.editor[key] = !state.editor[key];

    renderEditor();

  }));

  const headline = document.getElementById("ed-headline");

  if (headline) headline.addEventListener("input", () => { state.editor.headline = headline.value; });

  const font = document.getElementById("ed-font");

  if (font) font.addEventListener("change", () => { state.editor.font = font.value; });

  const simpleField = (id, key, parse = (v) => v) => {

    const node = document.getElementById(id);

    if (node) node.addEventListener("change", () => { state.editor[key] = parse(node.value); });

  };

  simpleField("ed-offsety", "offset_y", (v) => Number(v) || 0);

  simpleField("ed-zoom", "zoom", (v) => Math.max(1, Math.min(3, Number(v) || 1)));

  simpleField("ed-fx", "focusX", (v) => Math.max(0, Math.min(1, Number(v) || 0.5)));

  simpleField("ed-fy", "focusY", (v) => Math.max(0, Math.min(1, Number(v) || 0.5)));

  simpleField("ed-lufs", "lufs", (v) => Number(v) || -14);

  simpleField("ed-gain", "gain", (v) => Math.max(-24, Math.min(24, Number(v) || 0)));

  simpleField("ed-hp", "highpass", (v) => Math.max(0, Math.min(400, Number(v) || 0)));

  simpleField("ed-mg", "music_gain", (v) => Math.max(-40, Math.min(0, Number(v) || -18)));

  simpleField("ed-sharpen", "sharpen", (v) => Math.max(0, Math.min(1, Number(v) || 0)));

  simpleField("ed-bright", "brightness", (v) => Math.max(-0.3, Math.min(0.3, Number(v) || 0)));

  simpleField("ed-contrast", "contrast", (v) => Math.max(0.6, Math.min(1.6, Number(v) || 1)));

  simpleField("ed-sat", "saturation", (v) => Math.max(0, Math.min(2, Number(v) || 1)));

  simpleField("ed-hsize", "headline_size", (v) => Math.max(0.6, Math.min(1.6, Number(v) || 1)));

  simpleField("ed-upstrength", "upscale_strength", (v) => Math.max(0, Math.min(1, Number(v) || 0)));

  simpleField("ed-brollevery", "broll_every", (v) => Math.max(3, Math.min(30, Number(v) || 7)));

  simpleField("ed-brolllen", "broll_len", (v) => Math.max(0.8, Math.min(5, Number(v) || 2)));

  const lang = document.getElementById("ed-lang");

  if (lang) lang.addEventListener("change", () => { state.editor.translate_to = lang.value; });

  document.querySelectorAll("[data-ed-speed]").forEach((b) => b.addEventListener("click", () => { state.editor.speed = Number(b.dataset.edSpeed); renderEditor(); }));

  document.querySelectorAll("[data-ed-hpos]").forEach((b) => b.addEventListener("click", () => { state.editor.headline_position = b.dataset.edHpos; renderEditor(); }));

  simpleField("ed-fadein", "fadeIn", (v) => Math.max(0, Math.min(2, Number(v) || 0)));

  simpleField("ed-fadeout", "fadeOut", (v) => Math.max(0, Math.min(2, Number(v) || 0)));

  ["ed-in", "ed-out"].forEach((id) => {

    const node = document.getElementById(id);

    if (!node) return;

    node.addEventListener("change", () => {

      const inS = Number(document.getElementById("ed-in").value) * 1000;

      const outS = Number(document.getElementById("ed-out").value) * 1000;

      state.editor.trim = [Math.max(0, Math.round(inS)), Math.max(500, Math.round(outS))];

      renderEditor();

    });

  });

  const scrub = document.getElementById("ed-scrub");

  if (scrub) scrub.addEventListener("input", () => {

    const video = document.querySelector(".edframe video");

    if (video) {

      video.currentTime = (Number(scrub.value) - clip.start_ms) / 1000;

      video.play().catch(() => {});

    }

  });


  // Draw waveform from the audio envelope, sized to the container.
  const canvas = document.getElementById("ed-wave");
  const env = state.editor.waveform;
  const tlBox = document.getElementById("ed-tl");
  const drawWave = () => {
    if (!canvas || !env || !env.values || !env.values.length || !tlBox) return;
    const dpr = window.devicePixelRatio || 1;
    const cssW = Math.max(1, Math.floor(tlBox.clientWidth));
    const cssH = Math.max(1, Math.floor(tlBox.clientHeight));
    canvas.style.width = cssW + "px";
    canvas.style.height = cssH + "px";
    canvas.width = Math.floor(cssW * dpr);
    canvas.height = Math.floor(cssH * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = cssW; const h = cssH;
    ctx.clearRect(0, 0, w, h);
    const hop = env.hop_ms; const start = env.start_ms;
    const totalMs = clip.duration_ms;
    const bars = w;
    const vals = env.values;
    let mn = Infinity, mx = -Infinity;
    for (const v of vals) { if (v < mn) mn = v; if (v > mx) mx = v; }
    const range = Math.max(1, mx - mn);
    ctx.fillStyle = "rgba(255,255,255,.35)";
    for (let i = 0; i < bars; i++) {
      const t0 = (i / bars) * totalMs;
      const t1 = ((i + 1) / bars) * totalMs;
      let sum = 0, n = 0;
      const i0 = Math.floor((start + t0) / hop);
      const i1 = Math.ceil((start + t1) / hop);
      for (let k = i0; k < i1 && k < vals.length; k++) { if (k >= 0) { sum += vals[k]; n++; } }
      const avg = n ? sum / n : mn;
      const norm = (avg - mn) / range;
      const bh = Math.max(1, norm * h * 0.9);
      ctx.fillRect(i, (h - bh) / 2, 1, bh);
    }
  };
  drawWave();
  if (tlBox) {
    const ro = new ResizeObserver(() => drawWave());
    ro.observe(tlBox);
  }


  // Draggable trim handles.
  const tl = document.getElementById("ed-tl");
  const hIn = document.getElementById("ed-h-in");
  const hOut = document.getElementById("ed-h-out");
  if (tl && hIn && hOut) {
    const pxToMs = (px) => {
      const rect = tl.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (px - rect.left) / rect.width));
      return Math.round(frac * clip.duration_ms);
    };
    let dragging = null;
    const paintTrim = () => {
      const t0 = state.editor.trim[0]; const t1 = state.editor.trim[1];
      const p0 = (t0 / Math.max(1, clip.duration_ms)) * 100;
      const p1 = (t1 / Math.max(1, clip.duration_ms)) * 100;
      if (hIn) hIn.style.left = p0 + "%";
      if (hOut) hOut.style.left = p1 + "%";
      const region = document.getElementById("ed-handle-in");
      if (region) { region.style.left = p0 + "%"; region.style.width = (p1 - p0) + "%"; }
      document.querySelectorAll(".trim-readout").forEach((el) => {
        el.textContent = `Drag the handles on the timeline to trim. In ${(t0 / 1000).toFixed(1)}s · Out ${(t1 / 1000).toFixed(1)}s · Length ${((t1 - t0) / 1000).toFixed(1)}s`;
      });
    };
    const onMove = (ev) => {
      if (!dragging) return;
      const ms = pxToMs(ev.clientX);
      if (dragging === "in") {
        state.editor.trim[0] = Math.max(0, Math.min(state.editor.trim[1] - 500, ms));
      } else {
        state.editor.trim[1] = Math.max(state.editor.trim[0] + 500, Math.min(clip.duration_ms, ms));
      }
      paintTrim();
    };
    const onUp = () => { dragging = null; window.removeEventListener("mousemove", onMove); window.removeEventListener("mouseup", onUp); renderEditor(); };
    const startDrag = (which) => (ev) => {
      dragging = which;
      ev.preventDefault();
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    };
    hIn.addEventListener("mousedown", startDrag("in"));
    hOut.addEventListener("mousedown", startDrag("out"));
  }


  const keywordsInput = document.getElementById("ed-keywords");



  if (keywordsInput) keywordsInput.addEventListener("input", () => {



    state.editor.keywords = keywordsInput.value;



    const v = document.querySelector(".edframe video");



    syncCueOverlay(v && !v.paused ? (editorPlayheadMs() ?? undefined) : undefined);



  });







  const findInput = document.getElementById("ed-find");



  if (findInput) findInput.addEventListener("input", () => { state.editor.findText = findInput.value; });



  const replaceInput = document.getElementById("ed-replace");



  if (replaceInput) replaceInput.addEventListener("input", () => { state.editor.replaceText = replaceInput.value; });







  document.querySelectorAll("[data-cue-row]").forEach((row) => {



    row.addEventListener("click", (ev) => {



      if (ev.target.closest("button, input, textarea")) return;



      selectCue(Number(row.dataset.cueRow), true);



    });



  });



  document.querySelectorAll("[data-cue-play]").forEach((b) => b.addEventListener("click", (ev) => {



    ev.stopPropagation();



    selectCue(Number(b.dataset.cuePlay), true);



    const video = document.querySelector(".edframe video");



    if (video) video.play().catch(() => {});



  }));



  document.querySelectorAll("[data-cue-text]").forEach((ta) => {



    const i = Number(ta.dataset.cueText);



    ta.addEventListener("focus", () => { selectCue(i, false); });



    ta.addEventListener("input", () => {



      const ed = state.editor;



      if (!ed || !ed.cues[i]) return;



      ed.cues[i].text = ta.value;



      ed.selectedCue = i;



      markCuesDirty(ed);



      const v = document.querySelector(".edframe video");



      syncCueOverlay(v && !v.paused ? (editorPlayheadMs() ?? undefined) : undefined);



    });



  });



  document.querySelectorAll("[data-cue-start]").forEach((inp) => {



    const i = Number(inp.dataset.cueStart);



    inp.addEventListener("change", () => {



      const ed = state.editor;



      if (!ed || !ed.cues[i]) return;



      const cue = ed.cues[i];



      const dur = Math.max(200, ed.clip.duration_ms || 0);



      let v = Math.round((Number(inp.value) || 0) * 1000);



      v = Math.max(0, Math.min(dur - 100, v));



      if (v >= cue.end_ms) v = Math.max(0, cue.end_ms - 100);



      cue.start_ms = v;



      inp.value = (v / 1000).toFixed(2);



      ed.selectedCue = i;



      markCuesDirty(ed);



      syncCueOverlay(undefined);



    });



  });



  document.querySelectorAll("[data-cue-end]").forEach((inp) => {



    const i = Number(inp.dataset.cueEnd);



    inp.addEventListener("change", () => {



      const ed = state.editor;



      if (!ed || !ed.cues[i]) return;



      const cue = ed.cues[i];



      const dur = Math.max(200, ed.clip.duration_ms || 0);



      let v = Math.round((Number(inp.value) || 0) * 1000);



      v = Math.max(0, Math.min(dur, v));



      if (v <= cue.start_ms) v = Math.min(dur, cue.start_ms + 100);



      cue.end_ms = v;



      inp.value = (v / 1000).toFixed(2);



      ed.selectedCue = i;



      markCuesDirty(ed);



      syncCueOverlay(undefined);



    });



  });



  document.querySelectorAll("[data-cue-split]").forEach((b) => b.addEventListener("click", (ev) => {



    ev.stopPropagation();



    splitCueAt(Number(b.dataset.cueSplit));



  }));



  document.querySelectorAll("[data-cue-merge]").forEach((b) => b.addEventListener("click", (ev) => {



    ev.stopPropagation();



    mergeCueWithNext(Number(b.dataset.cueMerge));



  }));



  document.querySelectorAll("[data-cue-del]").forEach((b) => b.addEventListener("click", (ev) => {



    ev.stopPropagation();



    const ed = state.editor;



    const i = Number(b.dataset.cueDel);



    if (!ed || !ed.cues[i]) return;



    ed.cues.splice(i, 1);



    ed.selectedCue = Math.max(0, Math.min(i, ed.cues.length - 1));



    markCuesDirty(ed);



    renderEditor();



  }));



  const addCueBtn = document.querySelector("[data-cue-add]");



  if (addCueBtn) addCueBtn.addEventListener("click", addEditorCue);



  const resetCueBtn = document.querySelector("[data-cue-reset]");



  if (resetCueBtn) resetCueBtn.addEventListener("click", resetEditorCues);



  const replaceCueBtn = document.querySelector("[data-cue-replace]");



  if (replaceCueBtn) replaceCueBtn.addEventListener("click", replaceInCues);







  wireEditorVideo();



  const musicFile = document.getElementById("ed-music-file");

  const uploadMusicBtn = document.querySelector('[data-action="upload-music"]');

  if (uploadMusicBtn && musicFile) uploadMusicBtn.addEventListener("click", () => musicFile.click());

  if (musicFile) musicFile.addEventListener("change", async () => {

    const f = musicFile.files?.[0];

    if (!f) return;

    toast(`Uploading ${f.name} (${mb(f.size)})…`);

    try {

      const fd = new FormData();

      fd.append("file", f, f.name);

      const res = await api("/assets", { method: "POST", form: fd });

      state.editor.music_asset = res.path;

      state.editor.music_name = res.name || f.name;

      toast("Music added.");

      renderEditor();

    } catch (err) { toast(err.message, true); }

    musicFile.value = "";

  });

  const clearMusicBtn = document.querySelector('[data-action="clear-music"]');

  if (clearMusicBtn) clearMusicBtn.addEventListener("click", () => {

    state.editor.music_asset = "";

    state.editor.music_name = "";

    renderEditor();

  });

}



function wireEditorVideo() {

  const video = document.querySelector(".edframe video");

  if (!video) return;

  const buttons = Array.from(document.querySelectorAll("[data-ed-play]"));

  const seek = document.querySelector("[data-ed-seek]");

  const time = document.querySelector("[data-ed-time]");

  const clock = (s) => {

    if (!Number.isFinite(s) || s < 0) s = 0;

    const m = Math.floor(s / 60);

    const r = Math.floor(s % 60).toString().padStart(2, "0");

    return `${m}:${r}`;

  };

  const paint = () => {

    buttons.forEach((b) => { b.innerHTML = video.paused ? ICON_PLAY : ICON_PAUSE; });

    syncCueOverlay(video.paused ? undefined : (editorPlayheadMs() ?? undefined));

    if (seek && Number.isFinite(video.duration) && video.duration > 0) {

      seek.value = String(Math.round((video.currentTime / video.duration) * 1000));

    }

    if (time) time.textContent = `${clock(video.currentTime)} / ${clock(video.duration)}`;

  };

  const toggle = (e) => {

    if (e) { e.preventDefault(); e.stopPropagation(); }

    if (video.paused) video.play().catch(() => {});

    else video.pause();

  };

  buttons.forEach((b) => b.addEventListener("click", toggle));

  video.addEventListener("click", toggle);

  ["play", "pause", "timeupdate", "loadedmetadata", "seeked"].forEach((ev) => video.addEventListener(ev, paint));

  if (seek) seek.addEventListener("input", () => {

    if (Number.isFinite(video.duration) && video.duration > 0) {

      video.currentTime = (Number(seek.value) / 1000) * video.duration;

    }

  });

  paint();

}



function openTimeline() {

  const project = state.project;

  if (!project) return;

  const clips = project.clips || [];

  const rows = clips.map((c, i) => {

    const dur = (c.duration_ms || 0) / 1000;

    return `<div class="tlrow" data-tl-row data-id="${esc(c.id)}" draggable="false">

      <span class="tlgrip" title="Drag to move" draggable="true" data-tl-grip>⠿</span>

      <span class="pill">${i + 1}</span>

      <div style="flex:1;min-width:0"><div style="font-size:12.5px;font-weight:600">${esc(c.title || "Clip")}</div>

      <div class="hint">${mmss(c.start_ms)}–${mmss(c.end_ms)} · ${dur.toFixed(1)}s</div></div>

      <span class="hint" style="display:flex;align-items:center;gap:3px;white-space:nowrap">at

        <input type="number" data-tl-at value="${(dur / 2).toFixed(1)}" min="0.5" max="${Math.max(0.6, dur - 0.5).toFixed(1)}" step="0.1" inputmode="decimal"

          aria-label="Split time inside this clip, in seconds"

          style="width:56px;padding:4px 6px;font-size:12px;border-radius:8px">s</span>

      <button class="btn small ghost" data-action="tl-split" data-id="${esc(c.id)}">Split</button>

    </div>`;

  }).join("");

  drawer(`<h2>Timeline</h2>

    <div class="sub">Order the clips, split one at the time you type, then join them as one file.</div>

    <div style="margin-bottom:12px" data-tl-list>${rows || '<div class="hint">No clips yet.</div>'}</div>

    <div class="rowtog"><button class="btn primary" data-action="tl-join">Join in this order</button>

    <button class="btn ghost" data-action="close-drawer">Close</button></div>

    <div class="hint" style="margin-top:10px">Drag a clip by the dots to move it. The time is seconds from the start of that clip.</div>`);

  const list = document.querySelector("[data-tl-list]");

  if (!list) return;

  let dragId = null;

  list.querySelectorAll("[data-tl-row]").forEach((row) => {

    const grip = row.querySelector("[data-tl-grip]");

    if (grip) {

      grip.addEventListener("dragstart", (e) => {

        dragId = row.dataset.id;

        row.classList.add("dragging");

        e.dataTransfer.effectAllowed = "move";

        try { e.dataTransfer.setData("text/plain", dragId); } catch (_) {}

      });

      grip.addEventListener("dragend", () => {

        row.classList.remove("dragging");

        list.querySelectorAll(".over").forEach((r) => r.classList.remove("over"));

        dragId = null;

      });

    }

    row.addEventListener("dragover", (e) => {

      e.preventDefault();

      e.dataTransfer.dropEffect = "move";

      if (row.dataset.id !== dragId) row.classList.add("over");

    });

    row.addEventListener("dragleave", () => row.classList.remove("over"));

    row.addEventListener("drop", async (e) => {

      e.preventDefault();

      row.classList.remove("over");

      const from = dragId || e.dataTransfer.getData("text/plain");

      const to = row.dataset.id;

      if (!from || from === to) return;

      const ids = (state.project.clips || []).map((c) => c.id);

      const at = ids.indexOf(from);

      if (at < 0) return;

      ids.splice(at, 1);

      ids.splice(ids.indexOf(to), 0, from);

      try {

        await api(`/projects/${state.project.id}/clips/order`, { method: "PATCH", body: { ids } });

        await loadProject(state.project.id);

        openTimeline();

        toast("Clip moved.");

      } catch (err) { toast(err.message, true); }

    });

  });

}


async function saveClip() {

  const ed = state.editor;

  if (!ed) return;

  const clip = ed.clip;

  const prev = clip.state || {};

  const next = {

    ...prev,

    ratio: ed.ratio,

    trim: [Math.max(0, ed.trim[0]), Math.max(500, ed.trim[1])],

    show_headline: ed.show_headline,

    crop: { ...(prev.crop || {}), mode: ed.crop, zoom: ed.zoom, focus_x: ed.focusX, focus_y: ed.focusY },

    captions: { ...(prev.captions || {}), enabled: ed.captions, template: ed.template, uppercase: ed.uppercase, offset_y: ed.offset_y, font: ed.font || null, highlight: ed.highlight, headline_position: ed.headline_position, headline_size: ed.headline_size, translate_to: ed.translate_to || "", keywords: parseKeywordList(ed.keywords) },

    audio: { ...(prev.audio || {}), normalize: ed.normalize, target_lufs: ed.lufs, original_gain_db: ed.gain, highpass_hz: ed.highpass, deess: ed.deess, music_asset: ed.music_asset || null, music_gain_db: ed.music_gain, duck: ed.duck, dub: ed.dub },

    effects: { look: ed.look, vignette: ed.vignette, sharpen: ed.sharpen, fade_in: ed.fadeIn, fade_out: ed.fadeOut, brightness: ed.brightness, contrast: ed.contrast, saturation: ed.saturation, mirror: ed.mirror, speed: ed.speed, upscale: ed.upscale, upscale_strength: ed.upscale_strength, broll: ed.broll, broll_every_s: ed.broll_every, broll_len_s: ed.broll_len },

  };

  try {

    const updated = await api(`/clips/${clip.id}`, {

      method: "PATCH",

      body: { title: clip.title, headline: ed.headline, state: next },

    });

    const idx = (state.project.clips || []).findIndex((c) => c.id === clip.id);

    if (idx >= 0) state.project.clips[idx] = updated;

    state.editor.clip = updated;



    if (ed.cuesDirty) {

      if (!ed.cues.length) throw new Error("Add at least one caption cue, or reset to the transcript.");

      const duration = Math.max(200, clip.duration_ms || 0);

      const cues = ed.cues.map((c) => {

        const start = Math.max(0, Math.min(duration - 100, Math.round(Number(c.start_ms) || 0)));

        let end = Math.max(0, Math.min(duration, Math.round(Number(c.end_ms) || 0)));

        if (end <= start) end = Math.min(duration, start + 100);

        return { start_ms: start, end_ms: end, text: String(c.text || "").trim() };

      }).sort((a, b) => a.start_ms - b.start_ms || a.end_ms - b.end_ms);

      const blank = cues.find((c) => !c.text);

      if (blank) throw new Error("Every caption cue needs some text. Delete the empty one first.");

      const capData = await api(`/clips/${clip.id}/captions`, { method: "PUT", body: { cues } });

      const cur = state.editor;

      if (cur && cur.clip.id === clip.id) {

        cur.cueData = capData;

        cur.cuesEdited = true;

        cur.cuesDirty = false;

        cur.cuesError = "";

        cur.cues = cues;

        if (cur.clip.state) cur.clip.state.caption_cues = cues;

      }

      const projectClip = (state.project.clips || []).find((c) => c.id === clip.id);

      if (projectClip && projectClip.state) projectClip.state.caption_cues = cues;

    }



    toast("Saved. Export to see it.");

    renderEditor();

  } catch (err) {

    toast(err.message, true);

  }

}



// --------------------------------------------------------------------------

// export modal

// --------------------------------------------------------------------------



function openExport(clipIds = []) {

  const max = state.me?.entitlements?.max_output_height || 1080;

  const allowed = [540, 720, 1080, 1440, 2160].filter((n) => n <= max);

  const options = allowed.length ? allowed : [max];

  state.exporting = { clipIds, short_side: Math.min(1080, options[options.length - 1]) };

  const root = document.getElementById("modal-root");

  root.innerHTML = `<div class="modal-back">

    <div class="modal">

      <h2>Export ${clipIds.length ? `${clipIds.length} clip${clipIds.length === 1 ? "" : "s"}` : "clips"}</h2>

      <div class="sub">A render is a pure function of its plan. The same settings return the cached file.</div>

      <div class="res-grid">

        ${options.map((n) => `<button class="res ${n === state.exporting.short_side ? "on" : ""}" data-res="${n}"><b>${n}p</b><span>${n === 1080 ? "default" : n > 1080 ? "large" : "small"}</span></button>`).join("")}

      </div>

      <div class="matrix" id="export-matrix"></div>

      <div class="foot">

        <button class="btn ghost" data-action="close-modal">Cancel</button>

        <button class="btn primary" data-action="do-export">Render</button>

      </div>

    </div>

  </div>`;

  paintMatrix();

}



function paintMatrix() {

  const m = document.getElementById("export-matrix");

  if (!m || !state.exporting) return;

  const h = state.exporting.short_side;

  const ratio = state.project?.options?.ratio || "9:16";

  const w = ratio === "9:16" ? Math.round((h * 9) / 16) : ratio === "16:9" ? Math.round((h * 16) / 9) : h;

  m.textContent = `${w}×${h} · H.264 high · CRF 20 · AAC 192k · ${state.project?.options?.captions ? "burned word captions" : "no captions"} · loudness −14 LUFS`;

}



function publishSettingsFields(integration) {

  const t = (integration.type || "").toLowerCase();

  const id = integration.id;

  if (t === "youtube") {

    return `

      <div class="card" style="margin:8px 0">

        <div class="hint" style="margin-bottom:6px"><b>${esc(integration.name || id)}</b> · YouTube</div>

        <label class="field"><span>Title</span><input id="pub-yt-title-${esc(id)}" value="" placeholder="Video title"></label>

        <label class="field"><span>Privacy</span><select id="pub-yt-type-${esc(id)}"><option value="public">Public</option><option value="unlisted">Unlisted</option><option value="private">Private</option></select></label>

        <label class="field"><span>Tags (comma separated)</span><input id="pub-yt-tags-${esc(id)}" placeholder="tech, clips"></label>

      </div>`;

  }

  if (t === "tiktok") {

    return `

      <div class="card" style="margin:8px 0">

        <div class="hint" style="margin-bottom:6px"><b>${esc(integration.name || id)}</b> · TikTok</div>

        <label class="field"><span>Privacy</span><select id="pub-tt-privacy-${esc(id)}"><option value="PUBLIC_TO_EVERYONE">Everyone</option><option value="MUTUAL_FOLLOW_FRIENDS">Friends</option><option value="FOLLOWER_OF_CREATOR">Followers</option><option value="SELF_ONLY">Only me</option></select></label>

        <label style="display:inline-flex;align-items:center;gap:6px;margin:4px"><input type="checkbox" id="pub-tt-duet-${esc(id)}" checked> Duet</label>

        <label style="display:inline-flex;align-items:center;gap:6px;margin:4px"><input type="checkbox" id="pub-tt-stitch-${esc(id)}" checked> Stitch</label>

      </div>`;

    }
  return `
      <div class="card" style="margin:8px 0">
        <div class="hint" style="margin-bottom:6px"><b>${esc(integration.name || id)}</b> · ${esc(integration.type || "platform")}</div>
        <div class="hint">Content only — no platform-specific fields.</div>
      </div>`;
}

function renderPublishSettings() {

  const box = document.getElementById("pub-settings");

  if (!box) return;

  const checked = [...document.querySelectorAll("#pub-accounts input:checked")].map((x) => x.value);

  const ints = state.publishIntegrations || [];

  box.innerHTML = checked.map((id) => {

    const integration = ints.find((i) => i.id === id);

    return integration ? publishSettingsFields(integration) : "";

  }).join("");

}



async function openPublish(clipId) {

  const root = document.getElementById("modal-root");

  root.innerHTML = `<div class="modal-back"><div class="modal"><h2>Publish to social</h2><div class="sub">Loading accounts…</div></div></div>`;

  let integrations = [];

  try {

    const data = await api("/postiz/integrations");

    if (data.error) {

      root.innerHTML = `<div class="modal-back"><div class="modal"><h2>Publish to social</h2><div class="sub">${esc(data.error)}.</div><div class="foot"><button class="btn ghost" data-action="close-modal">Close</button></div></div></div>`;

      return;

    }

    integrations = data.items || [];

  } catch (err) {

    root.innerHTML = `<div class="modal-back"><div class="modal"><h2>Publish to social</h2><div class="sub">${esc(err.message)}</div><div class="foot"><button class="btn ghost" data-action="close-modal">Close</button></div></div></div>`;

    return;

  }

    if (!integrations.length) {
    root.innerHTML = `<div class="modal-back"><div class="modal"><h2>Publish to social</h2><div class="sub">No accounts connected in Postiz yet. Connect TikTok, YouTube, Instagram or Twitch in Postiz first, then come back.</div><div class="foot"><a class="btn ghost" href="https://app.postiz.com" target="_blank" rel="noopener">Open Postiz</a><button class="btn ghost" data-action="close-modal">Close</button></div></div></div>`;
    return;
  }

  state.publishIntegrations = integrations;

  const now = new Date();

  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

  root.innerHTML = `<div class="modal-back"><div class="modal">

    <h2>Publish to social</h2>

    <div class="sub">Uploads the rendered clip and creates the post in Postiz.</div>

    <label class="field"><span>Accounts</span><div id="pub-accounts" class="rowtog" style="flex-wrap:wrap">${integrations.map((i) => `<label style="display:inline-flex;align-items:center;gap:6px;margin:4px"><input type="checkbox" value="${esc(i.id)}" data-type="${esc(i.type || "")}" onchange="renderPublishSettings()"> ${esc(i.name || i.id)} (${esc(i.type || "")})</label>`).join("")}</div></label>

    <div id="pub-settings"></div>

    <label class="field"><span>Text</span><textarea id="pub-text" rows="3" style="width:100%"></textarea></label>

    <label class="field"><span>When</span><select id="pub-type"><option value="schedule">Schedule</option><option value="now">Now</option><option value="draft">Draft</option></select></label>

    <label class="field"><span>Date &amp; time (UTC)</span><input id="pub-date" type="datetime-local" value="${esc(local)}"></label>

    <div class="foot">

      <button class="btn ghost" data-action="close-modal">Cancel</button>

      <button class="btn primary" data-action="do-publish" data-clip="${esc(clipId)}">Publish</button>

    </div>

  </div></div>`;

}



function collectPublishSettings() {
  const out = {};
  const ints = state.publishIntegrations || [];
  for (const integration of ints) {
    const checked = document.querySelector(`#pub-accounts input[value="${integration.id}"]`);
    if (!checked || !checked.checked) continue;
    const t = (integration.type || "").toLowerCase();
    const id = integration.id;
    const settings = { __type: t || integration.type };
    if (t === "youtube") {
      settings.title = document.getElementById(`pub-yt-title-${id}`)?.value || "";
      settings.type = document.getElementById(`pub-yt-type-${id}`)?.value || "public";
      const tagsRaw = document.getElementById(`pub-yt-tags-${id}`)?.value || "";
      settings.tags = tagsRaw.split(",").map((s) => s.trim()).filter(Boolean).map((v) => ({ value: v, label: v }));
    } else if (t === "tiktok") {
      settings.privacy_level = document.getElementById(`pub-tt-privacy-${id}`)?.value || "PUBLIC_TO_EVERYONE";
      settings.duet = !!document.getElementById(`pub-tt-duet-${id}`)?.checked;
      settings.stitch = !!document.getElementById(`pub-tt-stitch-${id}`)?.checked;
    }
    out[id] = settings;
  }
  return out;
}



async function doPublish(clipId) {

  const ids = [...document.querySelectorAll("#pub-accounts input:checked")].map((x) => x.value);

  if (!ids.length) { toast("Pick at least one account.", true); return; }

  const content = document.getElementById("pub-text").value;

  const type = document.getElementById("pub-type").value;

  const dateVal = document.getElementById("pub-date").value;

  const date = dateVal ? new Date(dateVal).toISOString() : null;

  const integration_settings = collectPublishSettings();

  closeModal();

  try {

    const job = await api("/postiz/publish", { method: "POST", body: { clip_id: clipId, integration_ids: ids, content, type, date, integration_settings } });

    toast("Publishing in the background.");

    if (state.project) { state.project.jobs = [job, ...(state.project.jobs || [])]; watch(job); }

  } catch (err) {

    toast(err.message, true);

  }

}



function openDriveImport() {

  const root = document.getElementById("modal-root");

  root.innerHTML = `<div class="modal-back"><div class="modal">

    <h2>Import from Google Drive</h2>

    <div class="sub">Paste a public file link. In Drive, set sharing to “Anyone with the link”.</div>

    <label class="field"><span>Drive link</span><input id="drive-link" placeholder="https://drive.google.com/file/d/..." autocomplete="off"></label>

    <div class="hint" id="drive-err"></div>

    <div class="foot">

      <button class="btn ghost" data-action="close-modal">Cancel</button>

      <button class="btn primary" data-action="do-drive-import">Import</button>

    </div>

  </div></div>`;

  setTimeout(() => document.getElementById("drive-link")?.focus(), 30);

}



async function doDriveImport() {

  const url = (document.getElementById("drive-link")?.value || "").trim();

  const err = document.getElementById("drive-err");

  let host = "";

  try { host = new URL(url).hostname.toLowerCase(); } catch (e) { host = ""; }

  if (!host) { if (err) err.textContent = "Paste a full Google Drive link."; return; }

  if (!(host === "drive.google.com" || host === "docs.google.com" || host.endsWith(".drive.google.com"))) {

    if (err) err.textContent = "That is not a Google Drive link.";

    return;

  }

  beginSourceImport({ url, title: "Google Drive video", live_seconds: null });

}



function openLiveImport() {

  const root = document.getElementById("modal-root");

  root.innerHTML = `<div class="modal-back"><div class="modal">

    <h2>Record a live stream</h2>

    <div class="sub">Paste a live stream page or stream link. TWISTCLIP records the next part, then makes clips.</div>

    <label class="field"><span>Live stream link</span><input id="live-link" placeholder="https://www.youtube.com/watch?v=..." autocomplete="off"></label>

    <label class="field"><span>Record for</span><select id="live-minutes"><option value="2">2 minutes</option><option value="5" selected>5 minutes</option><option value="10">10 minutes</option></select></label>

    <div class="hint" id="live-err"></div>

    <div class="foot">

      <button class="btn ghost" data-action="close-modal">Cancel</button>

      <button class="btn primary" data-action="do-live-import">Start recording</button>

    </div>

  </div></div>`;

  setTimeout(() => document.getElementById("live-link")?.focus(), 30);

}



async function doLiveImport() {

  const url = (document.getElementById("live-link")?.value || "").trim();

  const minutes = Number(document.getElementById("live-minutes")?.value || 5);

  const err = document.getElementById("live-err");

  if (!/^https?:\/\//i.test(url)) { if (err) err.textContent = "Paste a full http or https link."; return; }

  beginSourceImport({ url, title: `Live stream · ${minutes} min`, live_seconds: minutes * 60 });

}



function beginSourceImport({ url, title, live_seconds }) {

  closeModal();

  if (state.autoEdit) {

    startAutoEditProject({ title, url, analyse: false, options: defaultOptions(), live_seconds });

    return;

  }

  state.draft = { url, title, options: state.draft?.options || defaultOptions(), preset: state.draft?.preset, live_seconds, mode: state.draft?.mode || "clips" };

  location.hash = "#/options";

}



function closeModal() {
  if (state.playerKeyHandler) {
    document.removeEventListener("keydown", state.playerKeyHandler);
    state.playerKeyHandler = null;
  }
  const root = document.getElementById("modal-root");
  const playerVideo = root?.querySelector(".player video");
  if (playerVideo) {
    try {
      playerVideo.pause();
      playerVideo.removeAttribute("src");
      playerVideo.load();
    } catch (_) { /* ignore */ }
  }
  if (root) root.innerHTML = "";
  state.exporting = null;
  state.keysModalOpen = false;
  state.tourOpen = false;
  state.tourIndex = 0;
}


async function showExplain(clipId) {

  const root = document.getElementById("modal-root");

  if (!root) return;

  root.innerHTML = `<div class="modal-back"><div class="modal" style="max-width:560px" role="dialog" aria-modal="true"><div class="sub">Loading…</div></div></div>`;

  let data;

  try {

    data = await api(`/clips/${clipId}/explain`);

  } catch (err) {

    root.innerHTML = "";

    toast(err.message || "Could not load explanation.", true);

    return;

  }

  const axes = (data.axes || []).map((a) => `

    <div style="margin:8px 0">

      <div style="display:flex;justify-content:space-between;font-size:13px;margin-bottom:3px">

        <span><b>${esc(a.label)}</b> <span class="sub">× ${a.weight}</span></span>

        <span>${a.value.toFixed(0)} <span class="sub">→ ${a.contribution.toFixed(1)}</span></span>

      </div>

      <div style="height:6px;background:var(--line);border-radius:3px;overflow:hidden">

        <div style="height:100%;width:${Math.max(0, Math.min(100, a.value))}%;background:var(--accent, #FFD400)"></div>

      </div>

    </div>`).join("");

  const rankLine = data.rank ? `Rank #${data.rank} of ${data.total_clips}` : "";

  root.innerHTML = `<div class="modal-back" data-explain="backdrop"><div class="modal" style="max-width:560px" role="dialog" aria-modal="true">

    <h2>Why this clip</h2>

    <div class="sub" style="margin:4px 0 12px">${esc(data.title || "Untitled clip")} · ${Math.round((data.duration_ms || 0) / 1000)}s · ${esc(rankLine)}</div>

    <div style="display:flex;align-items:baseline;gap:8px;margin-bottom:12px">

      <span style="font-size:34px;font-weight:700">${Math.round(data.score)}</span>

      <span class="sub">out of 99 · scorer: ${esc(data.scorer || "auto")}</span>

    </div>

    ${axes}

    <div class="sub" style="margin:12px 0 6px"><b>Why it was picked</b></div>

    <p style="margin:0 0 12px;font-size:14px;line-height:1.5">${esc(data.rationale || "Best available window in this stretch.")}</p>

    ${data.transcript ? `<div class="sub" style="margin:0 0 4px"><b>Transcript in this clip</b> (${data.word_count} words)</div>

    <p style="margin:0 0 12px;font-size:13px;line-height:1.5;opacity:.85">${esc(data.transcript)}</p>` : ""}

    <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:8px">

      <button class="btn ghost" data-action="close-modal">Close</button>

    </div>

  </div></div>`;

  const backdrop = root.querySelector("[data-explain='backdrop']");

  backdrop?.addEventListener("click", (event) => { if (event.target === backdrop) closeModal(); });

  const onKey = (event) => { if (event.key === "Escape") { document.removeEventListener("keydown", onKey); closeModal(); } };

  document.addEventListener("keydown", onKey);

}


function confirmAction(message) {

  return new Promise((resolve) => {

    const root = document.getElementById("modal-root");

    if (!root) { resolve(window.confirm(message)); return; }

    root.innerHTML = `<div class="modal-back" data-confirm="backdrop"><div class="modal" style="max-width:420px" role="dialog" aria-modal="true">

      <h2>Confirm</h2>

      <p class="sub" style="margin:8px 0 18px">${esc(message)}</p>

      <div style="display:flex;gap:10px;justify-content:flex-end">

        <button class="btn ghost" data-confirm="cancel">Cancel</button>

        <button class="btn primary" data-confirm="ok">Delete</button>

      </div>

    </div></div>`;

    const cancelBtn = root.querySelector("[data-confirm='cancel']");

    const okBtn = root.querySelector("[data-confirm='ok']");

    const backdrop = root.querySelector("[data-confirm='backdrop']");

    let settled = false;

    const done = (value) => {

      if (settled) return;

      settled = true;

      document.removeEventListener("keydown", onKey);

      root.innerHTML = "";

      resolve(value);

    };

    const onKey = (event) => {

      if (event.key === "Escape") {

        event.preventDefault();

        done(false);

      }

    };

    document.addEventListener("keydown", onKey);

    cancelBtn?.addEventListener("click", () => done(false));

    okBtn?.addEventListener("click", () => done(true));

    backdrop?.addEventListener("click", (event) => {

      if (event.target === backdrop) done(false);

    });

    cancelBtn?.focus();

  });

}



function openKeysModal() {

  const keys = state.me?.features?.keys || {};

  if (keys.speech && keys.model) return false;

  if (localStorage.getItem("twistclip.keysModalDismissed") === "1") return false;

  if (state.tourOpen) return false;

  const root = document.getElementById("modal-root");

  if (!root || root.innerHTML.trim()) return false;

  state.keysModalOpen = true;

  root.innerHTML = `<div class="modal-back">

    <div class="modal">

      <h2>Add your API keys to start</h2>

      <div class="sub">TWISTCLIP clips your videos with your own accounts, so it needs these first:</div>

      <div class="sub" style="margin-top:8px">

        <p><b>A speech-to-text key.</b> Groq has a free one: <a href="https://console.groq.com/keys" target="_blank" rel="noopener">console.groq.com/keys</a></p>

        <p><b>An OpenRouter key, which also has free models:</b> <a href="https://openrouter.ai/keys" target="_blank" rel="noopener">openrouter.ai/keys</a></p>

        <p>Open Settings, paste the keys and press Save. It works straight away.</p>

        <p>Do not want to get keys? Use your coding180 credits instead: no keys, just link your account.</p>

      </div>

      <div class="foot">

        <button class="btn ghost" data-action="keys-tour">Take a quick tour</button>

        <button class="btn ghost" data-action="keys-not-now">Not now</button>

        <button class="btn primary" data-action="keys-open-settings">Open Settings</button>

      </div>

    </div>

  </div>`;

  return true;

}



const TOUR_STEPS = [

  { icon: "sparkles", title: "Welcome to TWISTCLIP", body: "Make short clips from long videos, or make faceless videos from a topic. Everything runs on this computer with ffmpeg.", "tip": "You can close this tour at any time. The keys screen will also show the tour again." },

  { icon: "wand", title: "Make clips from a video", body: "On Home, drop a video file or paste a link. Pick a preset, then press Get clips in 1 click. TWISTCLIP finds the best moments and adds captions.", tip: "Talking head, podcast and tutorial presets change the crop and clip length for you." },

  { icon: "sparkles", title: "Make a faceless video", body: "Open Faceless videos in the left bar. Answer 7 quick steps: topic and length (30s, 60s or 2min), voice and language, soundtrack, visual look, caption style, extras, then generate.", tip: "Pick 3 to 6 scenes. Longer videos get more narration and more scenes to reach the full length." },

  { icon: "audio", title: "Pick your music", body: "In Step 3 you can preview a generated track, or upload your own song. The song loops or trims to fit the video and plays under the voiceover.", tip: "Upload MP3, WAV, M4A, AAC, OGG or FLAC (max 60 MB). Use Preview soundtrack to hear it before you generate." },

  { icon: "folder", title: "Brand style and assets", body: "Set your colours, logo and watermark in Brand style. Your uploaded music, logos and generated images stay in the Asset library on this computer.", tip: "Faceless videos use the look and caption style you pick in the wizard. Check the Live preview before you press Generate." },

  { icon: "bolt", title: "AI keys and ready", body: "Add free Groq and OpenRouter keys in AI setup for better scripts and voices. Without keys, the app falls back to its basic options and still works.", tip: "Ready: open Home to cut clips, or open Faceless videos to make your first faceless video." },

];



function paintTour() {

  const root = document.getElementById("modal-root");

  if (!root) return;

  if (!state.tourOpen) return;

  if (state.tourIndex < 0 || state.tourIndex >= TOUR_STEPS.length) state.tourIndex = 0;

  const s = TOUR_STEPS[state.tourIndex];

  const idx = state.tourIndex;

  const total = TOUR_STEPS.length;

  const last = idx === total - 1;

  root.innerHTML = `<div class="modal-back">

    <div class="modal tour-modal" role="dialog" aria-modal="true" aria-label="Quick tour">

      <div class="tour-head">

        <span class="tour-icon">${ic(s.icon || "sparkles", 19)}</span>

        <span class="tour-count">Step ${idx + 1} of ${total}</span>

      </div>

      <h2>${esc(s.title)}</h2>

      <div class="sub tour-body">${esc(s.body)}</div>

      ${s.tip ? `<div class="tour-tip">${ic("bolt", 14)}<span>${esc(s.tip)}</span></div>` : ""}

      <div class="tour-dots" aria-hidden="true">${TOUR_STEPS.map((_, i) => `<i class="${i === idx ? "on" : i < idx ? "done" : ""}"></i>`).join("")}</div>

      <div class="foot">

        ${idx > 0 ? `<button class="btn ghost" data-action="tour-back">Back</button>` : ""}

        <button class="btn ghost" data-action="tour-skip">Skip</button>

        <button class="btn primary" data-action="tour-next">${last ? "Finish" : "Next"}</button>

      </div>

    </div>

  </div>`;

}



function startTour(force = false) {

  if (!force && localStorage.getItem("twistclip.tourDone") === "1") return;

  if (state.tourOpen && !force) return;

  if (state.keysModalOpen) closeModal();

  state.tourOpen = true;

  state.tourIndex = 0;

  paintTour();

}



// --------------------------------------------------------------------------

// brand + library

// --------------------------------------------------------------------------



async function renderHealth() {

  navTo("health");

  let h = null;

  try { h = await api("/health"); } catch (err) {

    view().innerHTML = `<div class="page"><h1 style="font-size:26px">Health</h1><div class="hint" style="color:var(--danger)">${esc(err.message)}</div></div>`;

    return;

  }

  const e = h.engine || {};

  const d = h.disk || {};

  const db = h.database || {};

  const jobs = h.jobs || {};

  const speech = e.speech || {};

  const up = Number(e.uptime_seconds || 0);

  const uptime = up >= 3600 ? `${Math.floor(up / 3600)} h ${Math.floor((up % 3600) / 60)} min` : `${Math.max(1, Math.floor(up / 60))} min`;

  const speechText = speech.groq ? "Groq key" : speech.faster_whisper ? "On this computer" : "Not set";

  const row = (label, value, bad) => `<div style="display:flex;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px solid var(--line);font-size:13px"><span class="hint">${esc(label)}</span><span style="text-align:right;color:${bad ? "var(--danger)" : "var(--fg)"}">${esc(value)}</span></div>`;

  const look = e.ok ? "Ready" : "Missing";

  const used = Number(d.used_pct || 0);

  const failed = h.failed_jobs || [];

  const errors = h.errors || [];

  view().innerHTML = `

    <div class="page">

      <div class="page-head">

        <div>

          <h1 style="font-size:26px">Health</h1>

          <div class="sub">Plain facts about this computer, the engine and recent errors.</div>

        </div>

        <div class="page-actions"><button class="btn ghost" data-action="health-refresh">${ic("refresh", 15)}Refresh</button></div>

      </div>

      <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px">

        <div class="card" style="padding:16px">

          <div class="rowline"><h3 style="margin:0">Engine</h3><span class="pill ${e.ok ? "ok" : "warn"}">${e.ok ? "Running" : "Check it"}</span></div>

          ${row("Version", String(e.version || "unknown"))}

          ${row("Video tools", e.ffmpeg && e.ffprobe ? "Ready" : look, !(e.ffmpeg && e.ffprobe))}

          ${row("Live stream download", e.live_stream ? "Ready" : "Not found", !e.live_stream)}

          ${row("Speech to text", speechText, speechText === "Not set")}

          ${row("Running for", uptime)}

        </div>

        <div class="card" style="padding:16px">

          <div class="rowline"><h3 style="margin:0">Disk</h3><span class="pill ${used >= 90 ? "warn" : "ok"}">${used}% used</span></div>

          <div style="height:6px;border-radius:3px;background:var(--chip);margin:10px 0 8px;overflow:hidden"><div style="height:100%;width:${Math.min(100, used)}%;background:${used >= 90 ? "var(--danger)" : "var(--accent)"}"></div></div>

          ${row("Free space", `${Number(d.free_gb || 0).toFixed(1)} GB`)}

          ${row("Total space", `${Number(d.total_gb || 0).toFixed(1)} GB`)}

          <div class="hint" style="margin-top:8px;word-break:break-all">${esc(d.path || "")}</div>

        </div>

        <div class="card" style="padding:16px">

          <div class="rowline"><h3 style="margin:0">Database</h3><span class="pill ok">${Number(db.megabytes || 0).toFixed(1)} MB</span></div>

          ${row("Projects", String(db.projects ?? 0))}

          ${row("Clips", String(db.clips ?? 0))}

          ${row("Rendered files", String(db.renders ?? 0))}

          ${row("Failed jobs", String(jobs.failed ?? 0), Number(jobs.failed || 0) > 0)}

          ${row("Jobs running", String(jobs.running ?? 0))}

          <div class="hint" style="margin-top:8px;word-break:break-all">${esc(db.path || "")}</div>

        </div>

      </div>

      <div class="card" style="padding:16px;margin-top:16px">

        <h3 style="margin:0 0 8px">Failed jobs</h3>

        ${failed.length ? failed.map((j) => `<div style="padding:8px 0;border-bottom:1px solid var(--line);font-size:13px"><b>${esc(j.kind)}</b> <span class="hint">${esc(j.project_id || "no project")} · ${ago(j.finished_at)}</span><div class="hint" style="margin-top:3px">${esc(j.error || j.message || "No detail was saved.")}</div></div>`).join("") : `<div class="hint">No failed jobs. Good.</div>`}

      </div>

      <div class="card" style="padding:16px;margin-top:16px">

        <h3 style="margin:0 0 8px">Last errors</h3>

        ${errors.length ? errors.map((r) => `<div style="padding:7px 0;border-bottom:1px solid var(--line);font-size:13px"><span class="hint">${ago(r.t)}</span> ${esc(r.text)}</div>`).join("") : `<div class="hint">No errors since the engine started.</div>`}

      </div>

    </div>`;

}



async function renderBrand() {

  navTo("brand");

  let kit = null;

  try { kit = await api("/brand"); } catch (err) { toast(err.message, true); }

  if (!kit) return;

  const ex = kit.extras || {};

  view().innerHTML = `

    <div class="page">

      <div class="page-head">

        <div><h1 style="font-size:26px">Brand style</h1><div class="sub">One kit per workspace. Renders read it: colours, font, logo, watermark, captions.</div></div>

      </div>

      <div class="ostep" style="grid-template-columns:minmax(320px,560px) 1fr">

        <div class="card">

          <h4 style="margin:0 0 8px">Identity</h4>

          <div class="field"><label for="b-name">Kit name</label><input id="b-name" value="${esc(kit.name)}"></div>

          <div class="grid-2">

            <div class="field"><label for="b-primary">Primary (caption colour)</label><div style="display:flex;gap:6px;align-items:center"><input id="b-primary-c" type="color" value="${esc(kit.primary)}" style="width:44px;height:34px;padding:2px;border-radius:8px"><input id="b-primary" value="${esc(kit.primary)}" style="flex:1"></div></div>

            <div class="field"><label for="b-accent">Accent (highlight)</label><div style="display:flex;gap:6px;align-items:center"><input id="b-accent-c" type="color" value="${esc(kit.accent)}" style="width:44px;height:34px;padding:2px;border-radius:8px"><input id="b-accent" value="${esc(kit.accent)}" style="flex:1"></div></div>

          </div>

          <div class="grid-2">

            <div class="field"><label for="b-bg">Background</label><div style="display:flex;gap:6px;align-items:center"><input id="b-bg-c" type="color" value="${esc(kit.background)}" style="width:44px;height:34px;padding:2px;border-radius:8px"><input id="b-bg" value="${esc(kit.background)}" style="flex:1"></div></div>

            <div class="field"><label for="b-font">Caption font</label><input id="b-font" value="${esc(kit.caption_font)}"></div>

          </div>



          <h4 style="margin:14px 0 8px">Colour panel</h4>

          <div id="b-swatch-row" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px">
            ${["#FFFFFF","#000000","#FFD400","#FF3B30","#34C759","#007AFF","#AF52DE","#FF9500"].map((c) => `<button type="button" class="b-swatch" data-color="${c}" onclick="var p=document.getElementById('b-primary'),k=document.getElementById('b-primary-c');if(p)p.value='${c}';if(k)k.value='${c}'" style="width:28px;height:28px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:${c};cursor:pointer" title="${c}"></button>`).join("")}
          </div>

          <div class="hint" style="margin-bottom:10px">Click a swatch to apply it to the primary colour. Use the pickers above for exact values.</div>

          <h4 style="margin:14px 0 8px">Logo</h4>

          <div class="field"><label>Logo file</label>

            <div style="display:flex;gap:8px;align-items:center">

              <button class="btn small" type="button" data-action="brand-upload-logo">${ic("upload",13)} Choose</button>

              <span class="hint" id="b-logo-name">${kit.logo_path ? esc(kit.logo_path.split(/[\\/]/).pop()) : "Default TWISTCLIP logo"}</span>

              ${kit.logo_path ? `<button class="btn small ghost" type="button" data-action="brand-clear-logo">Remove</button>` : ""}

            </div>

            <input id="b-logo-file" type="file" accept="image/*" hidden>

            ${kit.logo_path ? "" : `<img src="/static/logo.png" alt="Default TWISTCLIP logo" width="64" height="64" style="margin-top:8px;border-radius:10px;background:#fff;padding:4px">`}

            <div class="hint" style="margin-top:6px">${kit.logo_path ? "Renders put this logo on every clip." : "Clips use this default logo until you choose a file."}</div>

          </div>

          <div class="grid-2">

            <div class="field"><label for="b-pos">Logo position</label>

              <select id="b-pos">${["top-left", "top-right", "bottom-left", "bottom-right", "center"].map((p) => `<option ${p === kit.logo_position ? "selected" : ""}>${p}</option>`).join("")}</select>

            </div>

            <div class="field"><label for="b-scale">Logo scale</label><input id="b-scale" type="number" step="0.01" min="0.02" max="1" value="${kit.logo_scale}"></div>

          </div>

          <div class="field"><label for="b-logo-opacity">Logo opacity (0–1)</label><input id="b-logo-opacity" type="number" step="0.05" min="0" max="1" value="${ex.logo_opacity ?? 1}"></div>



          <h4 style="margin:14px 0 8px">Watermark</h4>

          <div class="field"><label for="b-watermark">Watermark text</label><input id="b-watermark" value="${esc(kit.watermark_text || "")}" placeholder="Shown on free-plan renders"></div>

          <div class="field"><label><input id="b-wm-use-logo" type="checkbox" ${ex.wm_use_logo ? "checked" : ""}> Use logo as watermark image</label></div>

          <div class="grid-2">

            <div class="field"><label for="b-wm-opacity">Opacity (0–1)</label><input id="b-wm-opacity" type="number" step="0.05" min="0" max="1" value="${ex.wm_opacity ?? 0.35}"></div>

            <div class="field"><label for="b-wm-pos">Position</label>

              <select id="b-wm-pos">${["bottom-right", "bottom-left", "top-right", "top-left", "center"].map((p) => `<option ${p === (ex.wm_position || "bottom-right") ? "selected" : ""}>${p}</option>`).join("")}</select>

            </div>

          </div>



          <h4 style="margin:14px 0 8px">Caption styling</h4>

          <div class="grid-2">

            <div class="field"><label for="b-cap-size">Size multiplier</label><input id="b-cap-size" type="number" step="0.1" min="0.5" max="2" value="${ex.cap_size ?? 1}"></div>

            <div class="field"><label for="b-cap-outline">Outline width</label><input id="b-cap-outline" type="number" step="0.5" min="0" max="6" value="${ex.cap_outline ?? 2.5}"></div>

          </div>

          <div class="grid-2">

            <div class="field"><label for="b-cap-shadow">Shadow</label><input id="b-cap-shadow" type="number" step="0.5" min="0" max="6" value="${ex.cap_shadow ?? 0}"></div>

            <div class="field"><label for="b-cap-box">Box opacity (0–1, 0 none)</label><input id="b-cap-box" type="number" step="0.05" min="0" max="1" value="${ex.cap_box ?? 0}"></div>

          </div>

          <div class="field"><label for="b-cap-align">Alignment</label>

            <select id="b-cap-align">${["bottom", "center", "top"].map((p) => `<option ${p === (ex.cap_align || "bottom") ? "selected" : ""}>${p}</option>`).join("")}</select>

          </div>



          <h4 style="margin:14px 0 8px">Social &amp; CTA</h4>

          <div class="field"><label for="b-handle">Social handle</label><input id="b-handle" value="${esc(ex.handle || "")}" placeholder="@yourbrand"></div>

          <div class="field"><label for="b-cta">Call to action</label><input id="b-cta" value="${esc(ex.cta || "")}" placeholder="Subscribe for more"></div>

          <div class="field"><label for="b-website">Website</label><input id="b-website" value="${esc(ex.website || "")}" placeholder="https://..."></div>



          <h4 style="margin:14px 0 8px">Notes</h4>

          <div class="field"><textarea id="b-notes" rows="3" placeholder="Brand voice, do/don'ts…">${esc(ex.notes || "")}</textarea></div>



          <button class="btn primary" data-action="brand-save" style="margin-top:8px">Save kit</button>

        </div>

        <div>

          <div class="card">

            <h4 style="margin:0 0 12px;font-family:var(--display);color:var(--fg)">Preview</h4>

            <div style="aspect-ratio:9/16;max-height:420px;margin:0 auto;border-radius:14px;overflow:hidden;background:${esc(kit.background)};display:grid;place-items:center;position:relative">

              <div style="position:absolute;left:12px;right:12px;bottom:14%;text-align:center;color:${esc(kit.primary)};font-family:'Sora',sans-serif;font-weight:800;font-size:18px;text-transform:uppercase;line-height:1.2">Your caption<br>looks like this</div>

              <span style="position:absolute;bottom:8px;left:50%;transform:translateX(-50%);color:${esc(kit.accent)};font-size:11px;font-weight:700">${esc(kit.watermark_text || "")}</span>

            </div>

          </div>

        </div>

      </div>

    </div>`;

  // logo upload wiring
  const logoFile = document.getElementById("b-logo-file");
  const upBtn = document.querySelector('[data-action="brand-upload-logo"]');
  if (upBtn && logoFile) upBtn.addEventListener("click", () => logoFile.click());
  if (logoFile) logoFile.addEventListener("change", async () => {
    const f = logoFile.files?.[0]; if (!f) return;
    toast(`Uploading ${f.name}…`);
    try {
      const fd = new FormData(); fd.append("file", f, f.name);
      const res = await api("/assets", { method: "POST", form: fd });
      // save logo_path immediately
      await api("/brand", { method: "PUT", body: { logo_path: res.path } });
      toast("Logo uploaded.");
      renderBrand();
    } catch (err) { toast(err.message, true); }
    logoFile.value = "";
  });
  const clearLogo = document.querySelector('[data-action="brand-clear-logo"]');
  if (clearLogo) clearLogo.addEventListener("click", async () => {
    try { await api("/brand", { method: "PUT", body: { logo_path: null } }); renderBrand(); } catch (err) { toast(err.message, true); }
  });

  // colour picker <-> text sync
  for (const key of ["primary", "accent", "bg"]) {
    const txt = document.getElementById(`b-${key}`);
    const col = document.getElementById(`b-${key}-c`);
    if (!txt || !col) continue;
    col.addEventListener("input", () => { txt.value = col.value; });
    txt.addEventListener("input", () => { if (/^#[0-9a-fA-F]{6}$/.test(txt.value)) col.value = txt.value; });
  }
  // swatch applies to primary
  document.querySelectorAll(".b-swatch").forEach((btn) => {
    btn.addEventListener("click", () => {
      const c = btn.getAttribute("data-color");
      const txt = document.getElementById("b-primary");
      const col = document.getElementById("b-primary-c");
      if (txt) txt.value = c;
      if (col) col.value = c;
    });
  });

}



async function renderLibrary() {
  view().innerHTML = `
    <div class="page">
      <h1 style="margin:62px 0 12px">Asset library</h1>
      <div class="card" id="lib-card">
        <div class="hint" style="font-size:14px;line-height:22px">Loading your rendered clips…</div>
      </div>
    </div>`;
  try {
    const data = await api("/exports");
    const items = data.items || [];
    const card = document.getElementById("lib-card");
    if (!items.length) {
      card.innerHTML = `<div class="hint" style="font-size:14px;line-height:22px">No rendered clips yet. Export a clip and it will show up here.</div>`;
      return;
    }
    card.innerHTML = `<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px">
      ${items.map((it) => `
        <div class="card" style="padding:10px">
          <div style="font-size:12px;color:var(--muted);margin-bottom:6px">${esc(it.id)}</div>
          <div style="font-size:11px;color:var(--muted)">${it.bytes ? (it.bytes/1024/1024).toFixed(1) + " MB" : "—"}</div>
          ${it.url ? `<a class="btn ghost" style="margin-top:8px;display:inline-block" href="${esc(it.url)}" download>Download</a>` : `<span class="hint">File missing</span>`}
        </div>`).join("")}
    </div>`;
  } catch (err) {
    const card = document.getElementById("lib-card");
    if (card) card.innerHTML = `<div class="hint" style="font-size:14px;line-height:22px;color:var(--danger)">${esc(err.message)}</div>`;
  }
}

// diagnostics + help

// --------------------------------------------------------------------------



function drawer(html) {

  document.getElementById("drawer-root").innerHTML = `<div class="drawer-back open" data-action="close-drawer"></div><aside class="drawer open">${html}</aside>`;

}



async function showDiagnostics() {

  try {

    const data = await api("/diagnostics");

    drawer(`<h2>Diagnostics</h2>

      <div class="sub">What the engine can see on this computer.</div>

      <dl class="kv">${Object.entries(data).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(Array.isArray(v) ? (v.length ? v.join(", ") : "none") : typeof v === "object" && v ? JSON.stringify(v) : String(v ?? "—"))}</dd>`).join("")}</dl>

      <div class="rowtog"><button class="btn ghost" data-action="close-drawer">Close</button></div>`);

  } catch (err) {

    toast(err.message, true);

  }

}



function showHelp() {

  const e = state.me?.entitlements;

  api("/docs/url").then((r) => { state.docsUrl = r.url; }).catch(() => {});

  const steps = [

    ["Make clips", "On Home, upload a video or paste a link. Pick a preset and press Get clips in 1 click."],

    ["Edit clips", "Open a project to change ratio, trim, captions, headline, loudness and effects. Then export."],

    ["Faceless videos", "Open Faceless videos in the left bar. Answer 7 steps: topic, voice, soundtrack, look, captions, extras, name. Then generate."],

    ["Your own music", "In Step 3, upload your own song (MP3, WAV, M4A, AAC, OGG or FLAC) and preview it before you generate."],

    ["Brand and AI keys", "Set colours and logo in Brand style. Add free Groq and OpenRouter keys in AI setup for better scripts and voices."],

    ["Quick image", "Use the Quick image tab in Faceless videos to make one faceless picture from a prompt."],

  ];

  const plan = e ? `${esc(e.plan)} · ${Math.round(e.max_input_seconds / 60)} min in · ${e.max_output_height}p out` : "Plan unknown";

  drawer(`

    <div class="help-head">

      <div class="help-eyebrow">TWISTCLIP</div>

      <h2>How this works</h2>

      <div class="sub" style="margin:0">Local engine. No API keys required.</div>

    </div>

    <div class="help-steps">

      ${steps.map(([title, body], i) => `<div class="help-step"><div class="help-num">${String(i + 1).padStart(2, "0")}</div><div><h4>${esc(title)}</h4><p>${esc(body)}</p></div></div>`).join("")}

    </div>

    <div class="help-plan"><div><div class="k">Your plan</div><div class="v">${plan}</div></div><span class="pill ok">Local</span></div>

    <div class="help-links">

      <a class="help-link" href="#/settings" data-action="close-drawer">Settings<span>Health, live log, usage and this computer</span></a>

      <a class="help-link" href="#/agents" data-action="close-drawer">Agents<span>Let an assistant drive the local API</span></a>

      <button class="help-link help-docs" data-action="open-docs">API docs<span>Private link. Opens in a new tab.</span></button>

    </div>

    <div class="rowtog" style="margin-top:16px;gap:8px"><button class="btn primary" data-action="tour-open">Take the quick tour</button><button class="btn ghost" data-action="close-drawer">Close</button></div>`);

}



// --------------------------------------------------------------------------

// settings & live log

// --------------------------------------------------------------------------



const SETTINGS_TABS = [

  ["overview", "Overview"], ["logs", "Live log"], ["ai", "AI setup"], ["usage", "Usage"],

  ["render", "Rendering"], ["system", "Your PC"], ["projects", "Projects"],

];

let settingsTab = "overview";

const LOG = { es: null, items: [], paused: false, level: "", q: "", after: 0 };

const LOG_RANK = { info: 0, warn: 1, error: 2 };

const hhmmss = (t) => new Date(t).toTimeString().slice(0, 8);

const lineOk = (e) => LOG_RANK[e.level] >= (LOG_RANK[LOG.level] || 0) && (!LOG.q || e.text.toLowerCase().includes(LOG.q.toLowerCase()));



const statCard = (value, label) => `<div class="stat"><b>${esc(value)}</b><span>${esc(label)}</span></div>`;



async function copyText(text) {

  try {

    await navigator.clipboard.writeText(text);

    toast("Copied.");

  } catch {

    const ta = document.createElement("textarea");

    ta.value = text;

    document.body.appendChild(ta);

    ta.select();

    document.execCommand("copy");

    ta.remove();

    toast("Copied.");

  }

}



// --------------------------------------------------------------------------
// faceless studio: guided video wizard + quick Pollinations image studio
// --------------------------------------------------------------------------

const FACELESS_DEFAULT_PROMPT = "faceless person silhouette, no face, cinematic lighting, high quality";
const FACELESS_DRAFT_KEY = "twistclip.facelessDraft";

const FACELESS_RATIOS = [
  { id: "9:16", label: "9:16 Vertical", w: 1080, h: 1920 },
  { id: "1:1", label: "1:1 Square", w: 1024, h: 1024 },
  { id: "16:9", label: "16:9 Wide", w: 1920, h: 1080 },
];

const FACELESS_IDEAS = [
  { label: "Neon silhouette", prompt: "faceless person silhouette walking through a neon-lit rainy city street at night, cinematic, no face, high quality" },
  { label: "Dark workspace", prompt: "faceless creator seen from behind at a desk with glowing screens in a dark room, moody cinematic lighting, no face" },
  { label: "Hands & laptop", prompt: "close-up of hands typing on a laptop in a dark cafe, warm bokeh lights, faceless, cinematic" },
  { label: "Abstract backdrop", prompt: "abstract dark gradient background with floating golden particles, minimal, premium, vertical video backdrop" },
  { label: "Sunset rooftop", prompt: "person standing on a rooftop at sunset seen from behind, city skyline, cinematic, faceless, no face" },
];

const FACELESS_STEPS_FALLBACK = [
  { id: "topic", label: "Pick a topic" },
  { id: "voice", label: "Voice & language" },
  { id: "soundtrack", label: "Soundtrack" },
  { id: "look", label: "Visual look" },
  { id: "captions", label: "Caption style" },
  { id: "extras", label: "Extras" },
  { id: "schedule", label: "Name & schedule" },
];

const FACELESS_STAGE_LABELS = {
  queued: "Queued",
  script: "Writing the script",
  visuals: "Generating visuals",
  voice: "Making the voiceover",
  scenes: "Animating scenes",
  captions: "Styling captions",
  soundtrack: "Building the soundtrack",
  assemble: "Rendering the final video",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

const FACELESS_CAPTION_PREVIEW = {
  "lime-pop": { fg: "#FFFFFF", hi: "#B6FF3B", bg: "#101214", sample: "LIME POP", upper: true, emph: "last" },
  punch: { fg: "#FFE45C", hi: "#FF3B30", bg: "#171012", sample: "PUNCH IT", upper: true, emph: "last" },
  impact: { fg: "#FFFFFF", hi: "#FFD400", bg: "#101214", sample: "IMPACT NOW", upper: true, emph: "first" },
  neon: { fg: "#00FFCC", hi: "#FF00FF", bg: "#070D11", sample: "NEON GLOW", upper: true, emph: "last" },
  karaoke: { fg: "#FFFFFF", hi: "#FFB300", bg: "#101214", sample: "Karaoke captions fill in", upper: false, emph: "karaoke" },
  clean: { fg: "#FFFFFF", hi: "#FFFFFF", bg: "#101214", sample: "Clean subtitles", upper: false, emph: "none" },
};

function facelessCaptionPreviewHtml(styleId) {
  const cap = FACELESS_CAPTION_PREVIEW[styleId] || FACELESS_CAPTION_PREVIEW["lime-pop"];
  const words = cap.sample.split(" ");
  if (cap.emph === "karaoke") {
    const active = Math.min(1, words.length - 1);
    return words.map((w, i) => `<span class="fl-cap-word${i === active ? " active" : ""}" style="color:${i === active ? cap.hi : cap.fg}">${esc(w)}</span>`).join(" ");
  }
  const hiIdx = cap.emph === "first" ? 0 : cap.emph === "last" ? words.length - 1 : -1;
  return words.map((w, i) => `<span class="fl-cap-word" style="color:${i === hiIdx ? cap.hi : cap.fg}">${esc(w)}</span>`).join(" ");
}

function facelessDefaultSpec() {
  return {
    topic: "",
    scenes: 4,
    target_duration: 30,
    voice: "nova",
    language: "en",
    soundtrack: "oppenheimer",
    soundtrack_file: "",
    soundtrack_name: "",
    look: "comic-stickman",
    caption_style: "lime-pop",
    extras: ["zoom-pan"],
    ratio: "9:16",
    name: "",
    schedule_mode: "draft",
    schedule_at: "",
    integration_ids: [],
  };
}

function facelessLoadDraft() {
  const def = facelessDefaultSpec();
  try {
    const raw = JSON.parse(localStorage.getItem(FACELESS_DRAFT_KEY) || "null");
    if (!raw || typeof raw !== "object") return def;
    const merged = { ...def, ...raw };
    if (!Array.isArray(merged.extras)) merged.extras = def.extras;
    if (!Array.isArray(merged.integration_ids)) merged.integration_ids = [];
    merged.scenes = Math.max(3, Math.min(6, Number(merged.scenes) || 4));
    merged.target_duration = [30, 60, 120].includes(Number(merged.target_duration)) ? Number(merged.target_duration) : 30;
    return merged;
  } catch {
    return def;
  }
}

function facelessSaveDraft(st) {
  try {
    localStorage.setItem(FACELESS_DRAFT_KEY, JSON.stringify(st.spec || {}));
  } catch {}
}

function facelessState() {
  if (!state.faceless) {
    state.faceless = {
      catalog: null,
      ready: { pollinations_key: false, ffmpeg: true },
      postiz: { available: false, oauth_configured: false },
      tab: "wizard",
      step: 0,
      spec: facelessLoadDraft(),
      integrations: [],
      integrationsLoaded: false,
      integrationsLoading: false,
      integrationsError: "",
      videos: [],
      activeVideoId: null,
      activeJob: null,
      es: null,
      busy: false,
      error: "",
      image: {
        ratio: "9:16",
        prompt: FACELESS_DEFAULT_PROMPT,
        model: "",
        current: null,
        images: [],
        busy: false,
        error: "",
      },
    };
  }
  return state.faceless;
}

function facelessFind(list, id) {
  return (list || []).find((item) => item.id === id) || {};
}

function facelessSoundKey(spec) {
  return spec?.soundtrack === "custom" ? `custom:${spec.soundtrack_file || ""}` : (spec?.soundtrack || "");
}

function facelessRatio(id) {
  return FACELESS_RATIOS.find((r) => r.id === id) || FACELESS_RATIOS[0];
}

function facelessImagePreviewHtml(item) {
  if (!item) {
    return `<div class="faceless-empty">${ic("sparkles", 24)}<div><b>No image yet</b><span>Pick a look or write a prompt, then generate your first faceless visual.</span></div></div>`;
  }
  return `
    <div class="faceless-shot"><img src="${esc(item.url)}" alt="${esc(item.prompt || "Generated faceless image")}"></div>
    <div class="faceless-meta">
      <div class="hint" style="min-width:0"><b style="color:var(--fg)">${esc(item.filename)}</b><br>${item.width ? `${esc(item.width)}×${esc(item.height)} · ` : ""}${esc(item.prompt || "Generated visual")}</div>
      <div class="faceless-actions">
        <a class="btn ghost small" href="${esc(item.url)}" target="_blank" rel="noopener">Open</a>
        <a class="btn small" href="${esc(item.url)}" download="${esc(item.filename)}">${ic("download", 13)} Download</a>
      </div>
    </div>`;
}

function facelessGalleryHtml(images, current) {
  if (!images.length) return `<div class="hint" style="padding:6px 0">Generated images will appear here.</div>`;
  return `<div class="faceless-thumbs">${images.map((it) => `
    <button type="button" class="faceless-thumb ${current?.filename === it.filename ? "on" : ""}" data-action="faceless-pick" data-filename="${esc(it.filename)}" title="${esc(it.filename)}">
      <img src="${esc(it.url)}" alt="${esc(it.filename)}" loading="lazy">
    </button>`).join("")}</div>`;
}

function facelessPageActive() {
  return location.hash.replace(/^#\/?/, "").split("/")[0] === "faceless";
}

function facelessJobActive(job) {
  return Boolean(job && ["queued", "running"].includes(job.status || "queued"));
}

function facelessStageLabel(stage, status) {
  if (status && ["done", "failed", "cancelled"].includes(status)) return FACELESS_STAGE_LABELS[status] || status;
  if (stage && FACELESS_STAGE_LABELS[stage]) return FACELESS_STAGE_LABELS[stage];
  if (status === "queued") return "Queued";
  return "Working…";
}

function facelessCanCreate(st) {
  return Boolean((st.spec?.topic || "").trim()) && Boolean(st.ready?.pollinations_key) && st.ready?.ffmpeg !== false && !st.busy && !facelessJobActive(st.activeJob);
}

function facelessScheduleLabel(spec, compact = false) {
  const mode = spec.schedule_mode || "draft";
  if (mode === "now") return "Publish now";
  if (mode === "schedule") {
    const d = new Date(spec.schedule_at || "");
    if (!spec.schedule_at || !Number.isFinite(d.getTime())) return "Scheduled · pick a time";
    return `${compact ? "Scheduled" : "Scheduled for"} ${d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}`;
  }
  return compact ? "Draft" : "Save as draft";
}

function facelessSummaryRow(label, value, step, extra = "") {
  return `<div class="fl-sumrow">
    <span class="fl-sumlabel">${esc(label)}</span>
    <span class="fl-sumval">${esc(value)}${extra ? ` <span class="fl-sumextra">· ${esc(extra)}</span>` : ""}</span>
    <button type="button" class="fl-edit" data-action="faceless-step" data-step="${step}">Edit</button>
  </div>`;
}

function facelessOptionCard(o) {
  const preview = o.image ? `<img class="fl-option-preview" src="${esc(o.image)}" alt="" loading="lazy">` : (o.swatch ? `<span class="fl-swatch" style="background:${esc(o.swatch)}"></span>` : "");
  return `<button type="button" class="fl-option ${o.on ? "on" : ""}" data-action="${esc(o.action)}" ${o.field ? `data-field="${esc(o.field)}"` : ""} data-value="${esc(o.value)}" aria-pressed="${o.on ? "true" : "false"}">
    ${preview}
    <span class="fl-option-body"><b>${esc(o.title)}</b>${o.desc ? `<span>${esc(o.desc)}</span>` : ""}${o.sample || ""}</span>
    <span class="fl-check">${ic("check", 12)}</span>
  </button>`;
}

function facelessCaptionSample(id) {
  const cap = FACELESS_CAPTION_PREVIEW[id] || FACELESS_CAPTION_PREVIEW.clean;
  const parts = cap.sample.split(" ");
  const last = parts.pop();
  const html = id === "clean"
    ? `<span style="color:${cap.fg}">${esc(cap.sample)}</span>`
    : `${parts.map((p) => `<span style="color:${cap.fg}">${esc(p)}</span>`).join(" ")} <span style="color:${cap.hi}">${esc(last)}</span>`;
  return `<span class="fl-cap-sample" style="--fl-cap-bg:${cap.bg}">${html}</span>`;
}

function facelessIntegrationsHtml(st) {
  if (!st.postiz?.available) {
    return `<div class="fl-note">${ic("plug", 15)}<div><b>Postiz is not connected yet</b><div class="hint">Your video is still saved locally. To auto-post, add a Postiz key under <a href="#/social">Social profiles</a>.</div></div></div>`;
  }
  if (st.integrationsLoading || (!st.integrationsLoaded && !st.integrationsError)) {
    return `<div class="fl-note"><span class="spinner"></span><div><b>Loading connected accounts…</b><div class="hint">Checking Postiz for social profiles.</div></div></div>`;
  }
  if (st.integrationsError) return `<div class="alert" style="margin-top:12px">${esc(st.integrationsError)}</div>`;
  const items = st.integrations || [];
  if (!items.length) {
    return `<div class="fl-note">${ic("plug", 15)}<div><b>No social accounts connected in Postiz</b><div class="hint">Connect a channel in Postiz to auto-post. The video is still saved locally.</div></div></div>`;
  }
  const selected = st.spec.integration_ids || [];
  return `<div class="field" style="margin-top:12px"><label>Post to (optional)</label>
    <div class="fl-options tight">${items.slice(0, 10).map((it) => facelessOptionCard({ action: "faceless-toggle-integration", value: it.id, on: selected.includes(it.id), title: it.name || it.id, desc: it.type || "social account" })).join("")}</div>
    <div class="hint" style="margin-top:2px">Leave empty to save locally and post later.</div>
  </div>`;
}

function facelessStepHtml(st, step) {
  const spec = st.spec;
  const cat = st.catalog || {};
  const head = (kicker, title, hint) => `<div class="fl-step-head"><span class="kicker">${esc(kicker)}</span><h2>${esc(title)}</h2><p class="hint" style="margin:0">${esc(hint)}</p></div>`;
  if (step === 0) {
    const ideas = cat.topic_ideas || [];
    const counts = cat.scene_counts || [3, 4, 5, 6];
    const topic = spec.topic || "";
    return `${head("Step 1 of 7", "Pick a topic", "One clear idea is enough. TwistClip writes the hook, story beats and visuals for you.")}
      <div class="field"><label for="fl-topic">Video topic</label>
        <textarea id="fl-topic" rows="3" maxlength="400" placeholder="e.g. Why the ocean is still a mystery" spellcheck="false">${esc(topic)}</textarea>
        <div class="hint" style="display:flex;justify-content:space-between;gap:10px"><span>Be specific — it becomes the script and image prompts.</span><span id="fl-topic-count">${topic.length}/400</span></div>
      </div>
      <div class="field"><label>Quick ideas</label>
        <div class="pchips">${ideas.map((idea, i) => `<button type="button" class="tchip" data-action="faceless-idea-pick" data-index="${i}">${esc(idea)}</button>`).join("")}</div>
      </div>
      <div class="field"><label>How many scenes?</label>
        <div class="seg" style="margin-top:0">${counts.map((n) => `<button type="button" class="segbtn ${Number(spec.scenes) === Number(n) ? "on" : ""}" data-action="faceless-set" data-field="scenes" data-value="${esc(n)}">${esc(n)} scenes</button>`).join("")}</div>
      </div>
      <div class="field"><label>Video length</label>
        <div class="seg" style="margin-top:0">${[30, 60, 120].map((n) => `<button type="button" class="segbtn ${Number(spec.target_duration) === n ? "on" : ""}" data-action="faceless-set" data-field="target_duration" data-value="${esc(n)}">${esc(n >= 120 ? `${n / 60}min` : `${n}s`)}</button>`).join("")}</div>
      </div>`;
  }
  if (step === 1) {
    const voices = cat.voices || [];
    const languages = cat.languages || [];
    return `${head("Step 2 of 7", "Choose voice & language", "The voiceover is generated scene by scene and captions follow its timing.")}
      <div class="fl-options">${voices.map((v) => facelessOptionCard({ action: "faceless-set", field: "voice", value: v.id, on: spec.voice === v.id, title: v.label, desc: v.desc })).join("")}</div>
      <div class="field" style="margin-top:14px"><label for="fl-language">Language</label>
        <select id="fl-language">${languages.map((l) => `<option value="${esc(l.id)}" ${spec.language === l.id ? "selected" : ""}>${esc(l.label)}</option>`).join("")}</select>
      </div>`;
  }
  if (step === 2) {
    const soundtracks = cat.soundtracks || [];
    const soundKey = facelessSoundKey(spec);
    const playing = st.soundPreview?.audio && !st.soundPreview.audio.paused && st.soundPreview.mood === soundKey;
    const hasCustom = Boolean(spec.soundtrack_file);
    return `${head("Step 3 of 7", "Pick a soundtrack", "Use a generated track, or upload your own song. The music is mixed under the voiceover.")}
      <div class="fl-options">${soundtracks.map((s) => facelessOptionCard({ action: "faceless-set", field: "soundtrack", value: s.id, on: spec.soundtrack === s.id, title: s.label, desc: s.desc })).join("")}</div>
      <div class="fl-music-upload">
        <input id="fl-music-file" type="file" accept=".mp3,.wav,.m4a,.aac,.ogg,.flac,audio/mpeg,audio/wav,audio/mp4,audio/aac,audio/ogg,audio/flac" hidden>
        <button type="button" class="btn ghost small" data-action="faceless-music-pick">${ic("audio", 13)} ${hasCustom ? "Replace my music" : "Upload your own music"}</button>
        <span class="hint">MP3, WAV, M4A, AAC, OGG or FLAC. Loops or trims to fit the video.</span>
      </div>
      ${hasCustom ? `<div class="fl-options tight" style="margin-top:10px">${facelessOptionCard({ action: "faceless-set", field: "soundtrack", value: "custom", on: spec.soundtrack === "custom", title: `My music: ${spec.soundtrack_name || "Uploaded track"}`, desc: "Your uploaded song plays under the voiceover" })}</div>` : ""}
      ${spec.soundtrack && spec.soundtrack !== "none" && (spec.soundtrack !== "custom" || hasCustom) ? `<div class="fl-sound-preview">
        <button type="button" class="btn ghost small" data-action="faceless-sound-preview" data-value="${esc(spec.soundtrack)}">${ic("play", 13)} ${playing ? "Stop preview" : "Preview soundtrack"}</button>
        <span class="hint">Hear the music before you generate.</span>
      </div>` : ""}`;
  }
  if (step === 3) {
    const looks = cat.looks || [];
    return `${head("Step 4 of 7", "Visual look", "Every scene image is generated in this style, then animated for the video.")}
      <div class="fl-options">${looks.map((l) => facelessOptionCard({ action: "faceless-set", field: "look", value: l.id, on: spec.look === l.id, title: l.label, desc: l.desc, image: l.preview, swatch: l.tint })).join("")}</div>`;
  }
  if (step === 4) {
    const styles = cat.caption_styles || [];
    return `${head("Step 5 of 7", "Caption style", "Captions are burned in from the voiceover timeline, word-group by word-group.")}
      <div class="fl-options">${styles.map((c) => facelessOptionCard({ action: "faceless-set", field: "caption_style", value: c.id, on: spec.caption_style === c.id, title: c.label, desc: c.desc, sample: facelessCaptionSample(c.id) })).join("")}</div>`;
  }
  if (step === 5) {
    const extrasList = cat.extras || [];
    const ratios = cat.ratios || [];
    return `${head("Step 6 of 7", "Extras & aspect ratio", "Add motion and energy. Combine any extras, or leave them off for a calmer video.")}
      <div class="fl-options">${extrasList.map((x) => facelessOptionCard({ action: "faceless-toggle-extra", value: x.id, on: (spec.extras || []).includes(x.id), title: x.label, desc: x.desc })).join("")}</div>
      <div class="field" style="margin-top:16px"><label>Aspect ratio</label>
        <div class="seg" style="margin-top:0">${ratios.map((r) => `<button type="button" class="segbtn ${spec.ratio === r.id ? "on" : ""}" data-action="faceless-set" data-field="ratio" data-value="${esc(r.id)}">${esc(r.label)}</button>`).join("")}</div>
        <div class="hint" style="margin-top:4px">Rendered at full HD short side (1080).</div>
      </div>`;
  }
  const modes = [
    ["draft", "Save as draft", "Keep the finished MP4 here to download or post later"],
    ["now", "Publish now", "Post through a connected Postiz account when the render ends"],
    ["schedule", "Schedule", "Render now and post automatically at a chosen date and time"],
  ];
  const name = spec.name || "";
  const mode = spec.schedule_mode || "draft";
  return `${head("Step 7 of 7", "Name & schedule", "Name the video, then choose what happens when the render finishes.")}
    <div class="field"><label for="fl-name">Video name</label>
      <input id="fl-name" type="text" maxlength="80" value="${esc(name)}" placeholder="${esc((spec.topic || "").slice(0, 60) || "Auto from topic")}" spellcheck="false">
    </div>
    <div class="field"><label>After rendering</label>
      <div class="fl-modes">${modes.map(([id, title, desc]) => facelessOptionCard({ action: "faceless-set", field: "schedule_mode", value: id, on: mode === id, title, desc })).join("")}</div>
    </div>
    ${mode === "schedule" ? `<div class="field"><label for="fl-schedule-at">Schedule date & time</label>
      <input id="fl-schedule-at" type="datetime-local" value="${esc(spec.schedule_at || "")}">
      <div class="hint" style="margin-top:3px">Local time. The video renders now and posts at this time if a Postiz account is selected.</div></div>` : ""}
    ${mode !== "draft" ? facelessIntegrationsHtml(st) : `<div class="fl-note">${ic("folder", 15)}<div><b>Draft mode</b><div class="hint">The finished MP4 is saved on this computer under renders/faceless so you can download it or post it yourself.</div></div></div>`}
    ${st.error ? `<div class="alert" style="margin-top:12px">${esc(st.error)}</div>` : ""}`;
}

function facelessPreviewHtml(st) {
  const spec = st.spec || facelessDefaultSpec();
  const cat = st.catalog || {};
  const look = facelessFind(cat.looks, spec.look);
  const capStyle = facelessFind(cat.caption_styles, spec.caption_style);
  const voice = facelessFind(cat.voices, spec.voice);
  const lang = facelessFind(cat.languages, spec.language);
  const soundtrack = facelessFind(cat.soundtracks, spec.soundtrack);
  const musicLabel = spec.soundtrack === "custom"
    ? `My music${spec.soundtrack_name ? `: ${spec.soundtrack_name}` : ""}`
    : (soundtrack.label || (spec.soundtrack === "none" ? "No music" : spec.soundtrack));
  const tint = look.tint || "#8E7CFF";
  const cap = FACELESS_CAPTION_PREVIEW[spec.caption_style] || FACELESS_CAPTION_PREVIEW["lime-pop"];
  const lookImg = look.preview || `/static/faceless-looks/${spec.look}.jpg`;
  const topic = (spec.topic || "").trim();
  const ratioClass = spec.ratio === "1:1" ? "r11" : spec.ratio === "16:9" ? "r169" : "r916";
  const extras = (spec.extras || []).map((id) => facelessFind(cat.extras, id).label || id);
  const capHtml = facelessCaptionPreviewHtml(spec.caption_style);
  const capClass = [
    cap.upper ? "upper" : "sentence",
    cap.emph === "karaoke" ? "karaoke" : "",
    spec.caption_style === "clean" ? "clean" : "",
    spec.caption_style === "punch" || spec.caption_style === "impact" ? "big" : "",
    spec.caption_style === "lime-pop" || spec.caption_style === "punch" ? "pop" : "",
    spec.caption_style === "neon" ? "neon" : "",
  ].filter(Boolean).join(" ");
  const summary = [
    facelessSummaryRow("Topic", topic || "Not picked yet", 0),
    facelessSummaryRow("Voice", `${voice.label || spec.voice} · ${lang.label || spec.language}`, 1),
    facelessSummaryRow("Music", musicLabel, 2),
    facelessSummaryRow("Look", look.label || spec.look, 3),
    facelessSummaryRow("Captions", capStyle.label || spec.caption_style, 4),
    facelessSummaryRow("Extras", `${extras.join(", ") || "None"} · ${spec.ratio}`, 5),
    facelessSummaryRow("Name", (spec.name || "").trim() || "Auto from topic", 6, facelessScheduleLabel(spec, true)),
  ].join("");
  const canCreate = facelessCanCreate(st);
  return `
    <div class="rowline"><h3>Live preview</h3><span class="pill">${esc(spec.ratio)}</span></div>
    <div class="fl-frame ${ratioClass}" style="--fl-tint:${esc(tint)}">
      <img class="fl-frame-bg" src="${esc(lookImg)}" alt="${esc(look.label || "Visual look")}" loading="lazy">
      <div class="fl-frame-glow" style="background:radial-gradient(circle at 28% 18%, ${esc(tint)}66, transparent 60%), radial-gradient(circle at 82% 86%, ${esc(tint)}40, transparent 55%)"></div>
      <div class="fl-frame-shade"></div>
      <div class="fl-frame-top"><span class="fl-tag">${esc(look.label || "Visual look")}</span><span class="fl-tag subtle">${esc(Number(spec.scenes) || 4)} scenes</span></div>
      <div class="fl-frame-mid">
        <div class="fl-topic">${esc(topic || "Your topic appears here")}</div>
      </div>
      <div class="fl-frame-caption">
        <div class="fl-cap-preview ${capClass}">${capHtml}</div>
      </div>
      <div class="fl-frame-bottom">
        <span class="fl-tag subtle">${ic("audio", 11)} ${esc(musicLabel)}</span>
        <span class="fl-tag subtle">${ic("bolt", 11)} ${esc(voice.label || "Voice")}</span>
      </div>
    </div>
    <div class="fl-summary">${summary}</div>
    <div class="fl-preview-foot">
      <button type="button" class="btn ${canCreate ? "" : "ghost"}" data-action="faceless-create" ${canCreate ? "" : "disabled"}>${ic("sparkles", 15)} Generate faceless video</button>
      <span class="hint" style="text-align:center">${st.ready?.pollinations_key ? "Script, visuals, voiceover, captions and music in one pass." : "Add a Pollinations key in AI setup to render."}</span>
    </div>`;
}

function facelessStepperHtml(st) {
  const steps = st.catalog?.steps || FACELESS_STEPS_FALLBACK;
  const step = Number(st.step) || 0;
  const topicReady = Boolean((st.spec.topic || "").trim());
  return `<ol class="fl-steps" aria-label="Faceless video steps">${steps.map((s, i) => {
    const done = i < step && (i > 0 || topicReady);
    return `<li><button type="button" class="fl-stepbtn ${i === step ? "on" : ""} ${done ? "done" : ""}" data-action="faceless-step" data-step="${i}" ${i === step ? `aria-current="step"` : ""}>
      <span class="fl-stepnum">${done ? ic("check", 11) : i + 1}</span><span>${esc(s.label)}</span>
    </button></li>`;
  }).join("")}</ol>`;
}

function facelessNavHtml(st) {
  const step = Number(st.step) || 0;
  const hasKey = Boolean(st.ready?.pollinations_key);
  const busy = Boolean(st.busy || facelessJobActive(st.activeJob));
  return `<div class="fl-nav">
    <button type="button" class="btn ghost" data-action="faceless-prev" ${step === 0 ? "disabled" : ""}>${ic("back", 14)} Back</button>
    <span class="hint">Step ${step + 1} of 7</span>
    ${step < 6
      ? `<button type="button" class="btn" data-action="faceless-next">Next ${ic("right", 14)}</button>`
      : `<button type="button" class="btn primary" data-action="faceless-create" ${busy || !hasKey ? "disabled" : ""}>${busy ? `<span class="spinner"></span> Rendering…` : `${ic("sparkles", 15)} Generate faceless video`}</button>`}
  </div>`;
}

function facelessProgressHtml(st) {
  const job = st.activeJob;
  if (!job) return "";
  const pct = Math.max(0, Math.min(100, Math.round((Number(job.progress) || 0) * 100)));
  const status = job.status || "queued";
  if (status === "done") {
    return `<div class="fl-progress-card done"><div class="rowline"><b>Render complete</b><span class="pill ok">100%</span></div><div class="hint">${esc(job.message || "Your faceless video is ready.")}</div></div>`;
  }
  if (status === "failed" || status === "cancelled") {
    return `<div class="fl-progress-card failed"><div class="rowline"><b>${status === "cancelled" ? "Render cancelled" : "Render failed"}</b><span class="pill bad">${status === "cancelled" ? "Cancelled" : "Stopped"}</span></div><div class="hint" style="color:var(--red)">${esc(job.message || "The render did not finish.")}</div></div>`;
  }
  const look = facelessFind(st.catalog?.looks, st.spec.look)?.label || st.spec.look;
  return `<div class="fl-progress-card">
    <div class="rowline"><b>${esc(facelessStageLabel(job.stage, status))}</b><span class="pill warn">${pct}%</span></div>
    <div class="fl-bar"><i id="faceless-progress-bar" style="width:${Math.max(3, pct)}%"></i></div>
    <div class="hint" id="faceless-progress-msg" style="margin-top:7px">${esc(job.message || "Waiting for a worker…")}</div>
    <div class="hint" style="margin-top:3px">${esc(Number(st.spec.scenes) || 4)} scenes · ${esc(look)} · keep this page open while it renders.</div>
  </div>`;
}

function facelessPaintProgress() {
  const st = facelessState();
  const job = st.activeJob;
  if (!job) return;
  const pct = Math.max(0, Math.min(100, Math.round((Number(job.progress) || 0) * 100)));
  const box = document.getElementById("faceless-progress");
  if (box) box.innerHTML = facelessProgressHtml(st);
  document.querySelectorAll(`[data-fl-job-bar="${job.id}"]`).forEach((el) => { el.style.width = `${Math.max(4, pct)}%`; });
  const stageEl = document.getElementById("fl-result-stage");
  if (stageEl) stageEl.textContent = facelessStageLabel(job.stage, job.status);
  const pctEl = document.getElementById("fl-result-pct");
  if (pctEl) pctEl.textContent = `${pct}%`;
  const msgEl = document.getElementById("fl-result-msg");
  if (msgEl) msgEl.textContent = job.message || "Working…";
  const barEl = document.getElementById("fl-result-bar");
  if (barEl) barEl.style.width = `${Math.max(3, pct)}%`;
}

function facelessResultHtml(st) {
  const videos = st.videos || [];
  const v = videos.find((x) => x.id === st.activeVideoId) || videos[0];
  if (!v) {
    return `<div class="rowline"><h3>Your video</h3></div>
      <div class="hint" style="padding:8px 0 2px;line-height:19px">Nothing rendered yet. Answer the seven steps on the left and press Generate to create a real faceless video with voiceover, captions and music.</div>`;
  }
  const result = v.result || {};
  const job = v.job || {};
  const watching = st.activeJob && st.activeJob.id === job.id ? st.activeJob : null;
  const running = (watching && ["queued", "running"].includes(watching.status || "queued"))
    || (!watching && facelessJobActive(job) && ["queued", "running"].includes(v.status || "queued"));
  const failed = !running && (v.status === "failed" || job.status === "failed" || (watching && watching.status === "failed"));
  const title = v.title || result.title || v.topic || "Faceless video";
  if (running) {
    const stage = watching ? watching.stage : job.stage;
    const status = watching ? (watching.status || "queued") : (job.status || "queued");
    const pct = Math.round((Number(watching ? watching.progress : job.progress) || 0) * 100);
    const message = (watching ? watching.message : job.message) || "Waiting for a worker…";
    return `<div class="rowline"><h3>Your video</h3><span class="pill warn">Rendering</span></div>
      <div class="fl-result-active">
        <span class="spinner"></span>
        <div style="flex:1;min-width:0">
          <b id="fl-result-stage">${esc(facelessStageLabel(stage, status))}</b> <span class="hint" id="fl-result-pct">${pct}%</span>
          <div class="hint" id="fl-result-msg" style="margin-top:3px">${esc(message)}</div>
          <div class="fl-bar"><i id="fl-result-bar" style="width:${Math.max(3, pct)}%"></i></div>
        </div>
      </div>
      <div class="hint" style="margin-top:8px">${esc(title)}</div>`;
  }
  if (failed) {
    const err = result.error || job.message || (watching && watching.message) || "The render did not finish.";
    return `<div class="rowline"><h3>Your video</h3><span class="pill bad">Failed</span></div>
      <div class="alert" style="margin-top:8px">${esc(err)}</div>
      <div class="fl-result-actions"><button type="button" class="btn small" data-action="faceless-new">${ic("refresh", 13)} Try again</button></div>`;
  }
  if (!v.present || !v.url) {
    return `<div class="rowline"><h3>Your video</h3><span class="pill warn">Missing file</span></div>
      <div class="hint" style="margin-top:6px">The record exists but the MP4 is no longer on disk. Render it again from the left.</div>
      <div class="fl-result-actions"><button type="button" class="btn small" data-action="faceless-new">${ic("refresh", 13)} Generate another</button></div>`;
  }
  const scenes = Array.isArray(result.scenes) ? result.scenes : [];
  const sched = result.schedule || {};
  const look = result.look?.label || facelessFind(st.catalog?.looks, v.spec?.look)?.label || "";
  const voice = result.voice?.label || facelessFind(st.catalog?.voices, v.spec?.voice)?.label || "";
  const poster = result.poster_url || (scenes[0] && scenes[0].image_url) || "";
  const scheduleText = sched.posted
    ? "Posted through Postiz."
    : sched.error
      ? `Saved locally. Postiz could not post it: ${sched.error}`
      : sched.note || (sched.mode === "draft" ? "Saved as a draft on this computer." : sched.mode === "schedule" && sched.at ? `Scheduled for ${new Date(sched.at).toLocaleString()}.` : "Saved on this computer.");
  return `<div class="rowline"><h3>Your video</h3><span class="pill ok">${sched.posted ? "Posted" : "Ready"}</span></div>
    <video class="fl-video" controls playsinline preload="metadata" ${poster ? `poster="${esc(poster)}"` : ""} src="${esc(v.url)}"></video>
    <div style="margin-top:10px"><b style="font-size:14px;color:var(--fg)">${esc(title)}</b>
      <div class="hint" style="margin-top:3px">${esc(mmss(result.duration_ms || 0))} · ${esc(result.width || 0)}×${esc(result.height || 0)} · ${esc(look)} · ${esc(voice)} · ${esc(mb(v.bytes || result.bytes || 0))}</div>
    </div>
    <div class="fl-result-actions">
      <a class="btn small" href="${esc(v.url)}" download>${ic("download", 13)} Download MP4</a>
      <button type="button" class="btn ghost small" data-action="faceless-regenerate" data-id="${esc(v.id)}">${ic("refresh", 13)} Regenerate</button>
      <button type="button" class="btn ghost small" data-action="faceless-new">${ic("sparkles", 13)} Generate another</button>
    </div>
    <div class="fl-schedule-line">${ic(sched.posted ? "check" : "folder", 13)}<span>${esc(scheduleText)}</span></div>
    ${scenes.length ? `<details class="fl-script"><summary>Script · ${scenes.length} scenes · ${esc(result.script_source === "pollinations" ? "AI written" : "template")}</summary>
      <ol>${scenes.map((s) => `<li><span class="fl-scene-time">${esc(((Number(s.start_ms) || 0) / 1000).toFixed(1))}s</span>${esc(s.narration || "")}</li>`).join("")}</ol>
    </details>` : ""}
    ${Array.isArray(result.captions?.preview) && result.captions.preview.length ? `<div class="hint" style="margin-top:8px">Captions: ${esc(result.captions.style || "")} · ${esc(result.captions.cues || 0)} cues · “${esc(result.captions.preview[0])}”</div>` : ""}`;
}

function facelessVideoRowHtml(v, st) {
  const result = v.result || {};
  const job = v.job || {};
  const watching = st.activeJob && st.activeJob.id === job.id ? st.activeJob : null;
  const status = watching && !["done", "failed", "cancelled"].includes(watching.status || "")
    ? (watching.status || "queued")
    : (v.status || job.status || "queued");
  const running = ["queued", "running"].includes(status);
  const failed = status === "failed";
  const poster = result.poster_url || (Array.isArray(result.scenes) && result.scenes[0] && result.scenes[0].image_url) || "";
  const pct = Math.max(4, Math.round((Number(watching ? watching.progress : job.progress) || 0) * 100));
  const lookLabel = result.look?.label || facelessFind(st.catalog?.looks, v.spec?.look)?.label || "";
  const dur = result.duration_ms ? mmss(result.duration_ms) : "";
  const meta = [running ? "Rendering" : status === "done" ? "Ready" : failed ? "Failed" : "Queued", dur, lookLabel, ago(v.created_at)].filter(Boolean).join(" · ");
  return `<div class="fl-video-row ${v.id === st.activeVideoId ? "on" : ""}">
    <button type="button" class="fl-video-thumb" data-action="faceless-open" data-id="${esc(v.id)}" title="Open video">
      ${poster ? `<img src="${esc(poster)}" alt="" loading="lazy">` : `<span>${ic(running ? "pulse" : "play", 18)}</span>`}
      ${v.present ? `<span class="fl-video-play">${ic("play", 12)}</span>` : ""}
    </button>
    <div class="fl-video-info">
      <div class="fl-video-title">${esc(v.title || v.topic || "Untitled faceless video")}</div>
      <div class="hint" style="margin-top:2px">${esc(meta)}</div>
      ${running && job.id ? `<div class="fl-bar small"><i data-fl-job-bar="${esc(job.id)}" style="width:${pct}%"></i></div>` : ""}
      ${failed ? `<div class="hint" style="color:var(--red);margin-top:2px">${esc(result.error || job.message || "Render failed")}</div>` : ""}
    </div>
    <div class="fl-video-actions">
      ${v.present && v.url ? `<a class="btn small ghost" href="${esc(v.url)}" download title="Download MP4">${ic("download", 13)}</a>` : ""}
      <button type="button" class="btn small ghost" data-action="faceless-delete" data-id="${esc(v.id)}" title="Delete video" ${running ? "disabled" : ""}>${ic("trash", 13)}</button>
    </div>
  </div>`;
}

function facelessVideosHtml(st) {
  const videos = st.videos || [];
  if (!videos.length) return `<div class="fl-video-empty">Rendered faceless videos will appear here — with their script, voice, captions and schedule.</div>`;
  return `<div class="fl-video-list">${videos.map((v) => facelessVideoRowHtml(v, st)).join("")}</div>`;
}

function facelessImageTabHtml(st) {
  const img = st.image;
  const hasKey = Boolean(st.ready?.pollinations_key);
  const ratio = facelessRatio(img.ratio);
  return `<div class="faceless-grid">
    <div class="card">
      <div class="rowline"><h3>Create visual</h3><span class="pill ${hasKey ? "ok" : "warn"}">${hasKey ? "Pollinations ready" : "Key needed"}</span></div>
      <div class="field" style="margin-top:12px">
        <label for="faceless-studio-prompt">Prompt</label>
        <textarea id="faceless-studio-prompt" rows="4" spellcheck="false" placeholder="Describe the faceless scene…">${esc(img.prompt)}</textarea>
      </div>
      <div class="field">
        <label>Quick ideas</label>
        <div class="pchips">${FACELESS_IDEAS.map((idea, i) => `<button type="button" class="tchip" data-action="faceless-idea" data-idea="${i}">${esc(idea.label)}</button>`).join("")}</div>
      </div>
      <div class="field">
        <label>Aspect ratio</label>
        <div class="seg" style="margin-top:0">${FACELESS_RATIOS.map((r) => `<button type="button" class="segbtn ${img.ratio === r.id ? "on" : ""}" data-action="faceless-ratio" data-ratio="${esc(r.id)}">${esc(r.label)}</button>`).join("")}</div>
      </div>
      <div class="grid-2">
        <div class="field"><label for="faceless-studio-model">Model (optional)</label><input id="faceless-studio-model" value="${esc(img.model)}" placeholder="flux" spellcheck="false"></div>
        <div class="field"><label for="faceless-studio-size">Size</label><input id="faceless-studio-size" value="${ratio.w} × ${ratio.h}" disabled></div>
      </div>
      <div class="keyrow" style="margin-top:6px">
        <button class="btn" type="button" data-action="faceless-studio-generate" ${hasKey && !img.busy ? "" : "disabled"}>${ic("sparkles", 15)} Generate image</button>
      </div>
      <div id="faceless-studio-msg" class="hint" style="margin-top:10px">${img.error ? `<span style="color:var(--danger)">${esc(img.error)}</span>` : hasKey ? "Images are saved on this computer." : "Save a Pollinations key first."}</div>
    </div>
    <div>
      <div class="card" id="faceless-studio-preview">${facelessImagePreviewHtml(img.current)}</div>
      <div class="card" style="margin-top:16px">
        <div class="rowline"><h3>Recent images</h3><span class="hint" id="faceless-studio-count">${(img.images || []).length} generated</span></div>
        <div id="faceless-studio-gallery" style="margin-top:10px">${facelessGalleryHtml(img.images || [], img.current)}</div>
      </div>
    </div>
  </div>`;
}

function facelessViewHtml(st) {
  const hasKey = Boolean(st.ready?.pollinations_key);
  const tab = st.tab === "image" ? "image" : "wizard";
  return `<div class="page faceless-page" id="faceless-root">
    <div class="page-head">
      <div>
        <span class="kicker">Faceless studio</span>
        <h1 style="font-size:26px;margin-top:6px">Faceless videos</h1>
        <div class="sub">Answer seven quick questions and TwistClip writes, voices, captions and renders a real faceless video.</div>
      </div>
      <div class="page-actions">
        <button class="btn ghost" type="button" data-action="faceless-reload">${ic("refresh", 15)} Refresh</button>
        <a class="btn ghost" href="#/settings/ai">AI setup</a>
      </div>
    </div>
    ${!hasKey ? `<div class="card alert" style="display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-bottom:16px">
      <div><b>No Pollinations key yet.</b><div class="hint" style="margin-top:4px">Add a key in AI setup to generate faceless videos and images.</div></div>
      <a class="btn" href="#/settings/ai">Open AI setup</a>
    </div>` : ""}
    <div class="tabs2 faceless-tabs" role="tablist" aria-label="Faceless studio mode">
      <button type="button" role="tab" aria-selected="${tab === "wizard"}" class="${tab === "wizard" ? "on" : ""}" data-action="faceless-tab" data-tab="wizard">${ic("wand", 14)} Guided video</button>
      <button type="button" role="tab" aria-selected="${tab === "image"}" class="${tab === "image" ? "on" : ""}" data-action="faceless-tab" data-tab="image">${ic("sparkles", 14)} Quick image</button>
    </div>
    ${tab === "image" ? facelessImageTabHtml(st) : `
      <div class="faceless-wizard">
        <div class="card faceless-flow" id="faceless-flow">
          ${facelessStepperHtml(st)}
          <div class="fl-step" id="faceless-step-body">${facelessStepHtml(st, Number(st.step) || 0)}</div>
          ${facelessNavHtml(st)}
          <div id="faceless-progress">${facelessProgressHtml(st)}</div>
        </div>
        <div class="faceless-side">
          <div class="card" id="faceless-preview">${facelessPreviewHtml(st)}</div>
          <div class="card" id="faceless-result" style="margin-top:16px">${facelessResultHtml(st)}</div>
        </div>
      </div>
      <div class="card" style="margin-top:18px">
        <div class="rowline"><h3>Recent faceless videos</h3><span class="hint">${(st.videos || []).length} saved</span></div>
        <div id="faceless-videos" style="margin-top:10px">${facelessVideosHtml(st)}</div>
      </div>`}
  </div>`;
}

function facelessAttachInputs() {
  const topic = document.getElementById("fl-topic");
  if (topic) {
    topic.addEventListener("input", () => {
      const st = facelessState();
      st.spec.topic = topic.value;
      facelessSaveDraft(st);
      const count = document.getElementById("fl-topic-count");
      if (count) count.textContent = `${topic.value.length}/400`;
      facelessPaintPreview();
    });
  }
  const name = document.getElementById("fl-name");
  if (name) {
    name.addEventListener("input", () => {
      const st = facelessState();
      st.spec.name = name.value;
      facelessSaveDraft(st);
      facelessPaintPreview();
    });
  }
  const at = document.getElementById("fl-schedule-at");
  if (at) {
    at.addEventListener("change", () => {
      const st = facelessState();
      st.spec.schedule_at = at.value;
      facelessSaveDraft(st);
      facelessPaintPreview();
    });
  }
  const lang = document.getElementById("fl-language");
  if (lang) {
    lang.addEventListener("change", () => {
      const st = facelessState();
      st.spec.language = lang.value;
      facelessSaveDraft(st);
      facelessPaintPreview();
    });
  }
  const musicFile = document.getElementById("fl-music-file");
  if (musicFile) {
    musicFile.addEventListener("change", async () => {
      const f = musicFile.files?.[0];
      if (!f) return;
      const st = facelessState();
      if (st.busy) return;
      st.busy = true;
      st.error = "";
      facelessPaintPage();
      toast(`Uploading ${f.name} (${mb(f.size)})…`);
      try {
        const fd = new FormData();
        fd.append("file", f, f.name);
        const res = await api("/faceless/music", { method: "POST", form: fd });
        st.busy = false;
        if (st.soundPreview?.audio) { try { st.soundPreview.audio.pause(); } catch {} st.soundPreview = null; }
        st.spec.soundtrack = "custom";
        st.spec.soundtrack_file = res.filename;
        st.spec.soundtrack_name = res.name || f.name;
        facelessSaveDraft(st);
        toast("Music added.");
      } catch (err) {
        st.busy = false;
        st.error = err.message;
        toast(err.message, true);
      }
      facelessPaintPage();
    });
  }
  const prompt = document.getElementById("faceless-studio-prompt");
  if (prompt) prompt.addEventListener("input", () => { facelessState().image.prompt = prompt.value; });
  const model = document.getElementById("faceless-studio-model");
  if (model) model.addEventListener("input", () => { facelessState().image.model = model.value; });
}

function facelessPaintPreview() {
  const box = document.getElementById("faceless-preview");
  if (!box) return;
  box.innerHTML = facelessPreviewHtml(facelessState());
}

function facelessPaintPage(opts = {}) {
  if (!document.getElementById("view")) return;
  const st = facelessState();
  const main = document.querySelector(".main");
  const keep = main ? main.scrollTop : 0;
  view().innerHTML = facelessViewHtml(st);
  facelessAttachInputs();
  if (opts.scroll === "flow") document.getElementById("faceless-flow")?.scrollIntoView({ behavior: "smooth", block: "start" });
  else if (opts.scroll === "result") document.getElementById("faceless-result")?.scrollIntoView({ behavior: "smooth", block: "center" });
  else if (main) main.scrollTop = keep;
  if (st.tab === "wizard" && Number(st.step) === 6 && (st.spec.schedule_mode || "draft") !== "draft" && st.postiz?.available && !st.integrationsLoaded) {
    facelessLoadIntegrations();
  }
}

async function facelessLoadIntegrations() {
  const st = facelessState();
  if (st.integrationsLoaded || st.integrationsLoading) return;
  st.integrationsLoading = true;
  try {
    const data = await api("/postiz/integrations");
    st.integrations = data.items || [];
    st.integrationsError = data.error || "";
  } catch (err) {
    st.integrationsError = err.message;
  } finally {
    st.integrationsLoading = false;
    st.integrationsLoaded = true;
    if (facelessPageActive()) facelessPaintPage();
  }
}

async function facelessRefreshVideos() {
  const st = facelessState();
  try {
    const data = await api("/faceless/videos?limit=12");
    st.videos = data.items || [];
  } catch (err) {
    st.error = err.message;
  }
}

function facelessWatch(job, videoId) {
  const st = facelessState();
  if (st.es) { try { st.es.close(); } catch {} st.es = null; }
  if (state.es) { try { state.es.close(); } catch {} state.es = null; }
  st.activeVideoId = videoId;
  st.activeJob = {
    id: job.id,
    stage: job.stage || "queued",
    progress: Number(job.progress) || 0,
    message: job.message || "Waiting for a worker…",
    status: job.status || "queued",
  };
  facelessPaintProgress();
  const es = new EventSource(`${API}/jobs/${job.id}/events`);
  st.es = es;
  state.es = es;
  es.addEventListener("progress", (event) => {
    if (st.es !== es) return;
    let d;
    try { d = JSON.parse(event.data); } catch { return; }
    if (st.activeJob && st.activeJob.id === job.id) {
      st.activeJob.stage = d.stage;
      st.activeJob.progress = Number(d.progress) || 0;
      st.activeJob.message = d.message || "";
      if (!["done", "failed", "cancelled"].includes(st.activeJob.status)) st.activeJob.status = "running";
    }
    facelessPaintProgress();
  });
  es.addEventListener("done", async (event) => {
    let d = {};
    try { d = JSON.parse(event.data); } catch {}
    es.close();
    if (st.es === es) st.es = null;
    if (state.es === es) state.es = null;
    if (st.activeJob && st.activeJob.id === job.id) {
      st.activeJob.status = d.status || "done";
      st.activeJob.progress = d.status === "done" ? 1 : (Number(d.progress) || st.activeJob.progress || 0);
      st.activeJob.message = d.message || st.activeJob.message;
      st.activeJob.stage = d.status || "done";
    }
    await facelessRefreshVideos();
    const row = (st.videos || []).find((v) => v.id === videoId);
    if (d.status === "failed") toast(d.message || "The faceless video failed.", true);
    else if (d.status === "cancelled") toast("Render cancelled.");
    else toast("Faceless video ready.");
    if (row && row.result?.error) st.error = row.result.error;
    if (facelessPageActive()) facelessPaintPage();
  });
  es.addEventListener("error", () => {
    if (st.es !== es) return;
    es.close();
    st.es = null;
    if (state.es === es) state.es = null;
  });
}

async function renderFaceless() {
  navTo("faceless");
  const st = facelessState();
  if (!st.catalog) {
    view().innerHTML = `<div class="page"><div class="card hint">Loading Faceless studio…</div></div>`;
  } else {
    facelessPaintPage();
  }
  let cat;
  let vids;
  let s;
  try {
    [cat, vids, s] = await Promise.all([api("/faceless/catalog"), api("/faceless/videos?limit=12"), api("/settings")]);
  } catch (err) {
    st.error = err.message;
    if (facelessPageActive()) {
      facelessPaintPage();
      toast(err.message, true);
    } else {
      view().innerHTML = `<div class="page"><div class="card alert">${esc(err.message)}</div></div>`;
    }
    return;
  }
  if (location.hash.replace(/^#\/?/, "").split("/")[0] !== "faceless") return;
  st.catalog = cat;
  st.ready = cat.ready || { pollinations_key: false, ffmpeg: true };
  st.postiz = cat.postiz || { available: false, oauth_configured: false };
  st.videos = vids.items || [];
  st.error = "";
  const modelDefault = s.keys?.pollinations_model?.value || "flux";
  if (!st.image.model) st.image.model = modelDefault;
  if (st.ready.pollinations_key) {
    try {
      const data = await api("/faceless/images");
      st.image.images = data.items || [];
    } catch {}
    if (st.image.current) {
      const match = (st.image.images || []).find((it) => it.filename === st.image.current.filename);
      if (match) st.image.current = { ...match, ...st.image.current };
    }
    if (!st.image.current && (st.image.images || []).length) st.image.current = st.image.images[0];
  }
  if (location.hash.replace(/^#\/?/, "").split("/")[0] !== "faceless") return;
  st.step = Math.max(0, Math.min(6, Number(st.step) || 0));
  facelessPaintPage();
  const running = (st.videos || []).find((v) => v.job && ["queued", "running"].includes(v.job.status) && ["queued", "running"].includes(v.status));
  if (running) {
    const sameJob = st.activeJob && st.activeJob.id === running.job.id;
    if (!sameJob || !st.es || st.es.readyState === 2) {
      st.activeJob = sameJob ? st.activeJob : null;
      facelessWatch(running.job, running.id);
    }
  }
}



function renderSettings(tab) {

  if (tab) settingsTab = tab;

  stopLog();

  view().innerHTML = `

    <div class="page">

      <div class="page-head">

        <div>

          <h1 style="font-size:26px">Settings &amp; live log</h1>

          <div class="sub">Health, the live log, what the engine found on this computer, and the projects on disk.</div>

        </div>

        <div class="page-actions">

          <button class="btn" data-action="check">${ic("bolt", 15)}Test my AI setup</button>

          <button class="btn ghost" data-action="open-docs">API docs</button>

        </div>

      </div>

      <div class="tabs2">${SETTINGS_TABS.map(([id, label]) => `<button class="${settingsTab === id ? "on" : ""}" data-stab="${id}">${esc(label)}</button>`).join("")}</div>

      <div id="stab">${settingsLoader("Loading settings...")}</div>

    </div>`;



  document.querySelectorAll("[data-stab]").forEach((b) => b.addEventListener("click", () => {

    settingsTab = b.dataset.stab;

    document.querySelectorAll("[data-stab]").forEach((x) => x.classList.toggle("on", x === b));

    stopLog();

    history.replaceState(null, "", `#/settings/${settingsTab}`);

    paintSettingsTab();

  }));

  paintSettingsTab();

}



async function paintSettingsTab() {

  const box = document.getElementById("stab");

  if (!box) return;

  box.innerHTML = settingsLoader(settingsTab === "ai" ? "Loading AI setup..." : "Loading settings...");

  try {

    if (settingsTab === "logs") return paintLogs();

    if (settingsTab === "overview") return await tabOverview(box);

    if (settingsTab === "ai") return await tabAi(box);

    if (settingsTab === "usage") return await tabUsage(box);

    if (settingsTab === "render") return await tabRender(box);

    if (settingsTab === "system") return await tabSystem(box);

    if (settingsTab === "projects") return await tabSettingsProjects(box);

  } catch (err) {

    box.innerHTML = `<div class="card alert">${esc(err.message)}</div>`;

  }

}



function healthRows(diag) {

  const hw = diag.hardware || [];

  const rows = [

    ["ffmpeg", Boolean(diag.ffmpeg) && diag.ffmpeg !== "unavailable", diag.ffmpeg || "missing"],

    ["ffprobe", Boolean(diag.ffprobe_path), diag.ffprobe_path || "missing"],

    ["libx264 encoder", Boolean(diag.libx264), diag.libx264 ? "available" : "missing"],

    ["ass subtitles filter", Boolean(diag.ass), diag.ass ? "available" : "missing — captions cannot burn in"],

    ["loudnorm filter", Boolean(diag.loudnorm), diag.loudnorm ? "available" : "missing — loudness stays as recorded"],

    ["yt-dlp (link import)", Boolean(diag.ytdlp), diag.ytdlp || "missing — links are off"],

    ["hardware encoder", hw.length > 0, hw.length ? hw.join(", ") : "none found — x264 is used"],

  ];

  return rows.map(([label, ok, detail]) => `<div class="hrow ${ok ? "ok" : ""}"><i></i><span class="g"><b>${esc(label)}</b><span>${esc(detail)}</span></span></div>`).join("");

}



async function tabOverview(box) {

  const [diag, use] = await Promise.all([api("/diagnostics"), api("/usage")]);

  const failed = use.jobs?.failed || 0;

  box.innerHTML = `

    ${failed ? `<div class="card alert" style="margin-bottom:16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap">${failed} job${failed > 1 ? "s" : ""} did not finish.<button class="btn small" data-action="settings-logs">See the log</button></div>` : ""}

    <div class="stats">

      ${statCard(use.projects, "projects")}${statCard(use.clips, "clips")}${statCard(use.renders, "exports")}

      ${statCard(`${use.free_gb ?? 0} GB`, "free disk")}${statCard(use.jobs?.done || 0, "jobs done")}

    </div>

    <div class="card" style="margin-top:16px">

      <div class="rowline"><h2>Health</h2><button class="btn small" data-action="diag">Diagnostics</button></div>

      <p class="sub">Green means the engine found it on this computer.</p>

      ${healthRows(diag)}

    </div>`;

}



async function tabAi(box) {

  const [s, diag, inst] = await Promise.all([api("/settings"), api("/diagnostics"), api("/speech/install").catch(() => null)]);

  const keys = s.keys || {};

  state.keyChecks = state.keyChecks || {};

  if (state.groqTestError && !state.keyChecks.groq) state.keyChecks.groq = { ok: false, text: state.groqTestError };


  const localSpeech = Boolean(s.asr.faster_whisper || (inst && inst.installed));

  const groq = keys.groq_key || { set: false };

  const openrouter = keys.or_key || { set: false };

  const postiz = keys.postiz_key || { set: false };
  const postizClientId = keys.postiz_client_id || { set: false };
  const postizClientSecret = keys.postiz_client_secret || { set: false };
  const pollinations = keys.pollinations_key || { set: false };

  state.postizKeySet = !!postiz.set;

  const chosenModel = keys.or_model?.value || "";

  const speech = s.asr.groq ? ["ok", "Groq ready"] : localSpeech ? ["ok", "Local model"] : ["warn", "No speech key"];

  const model = s.llm.key_set ? ["ok", "Key saved"] : ["warn", "Not set — optional"];

  box.innerHTML = `

    <div class="agentgrid">

      <div class="card">

        <div class="rowline"><h3>Groq · speech to text</h3><span class="pill ${speech[0]}">${speech[1]}</span></div>

        <p class="sub">Groq Whisper turns the voice in your video into timed words. The free plan gives about 8 hours a day. This is the same service Oclip asks for.</p>

        <label class="keyfield"><span>Groq API key</span>

          <input type="password" data-key-input="groq" data-key="groq_key" autocomplete="off" spellcheck="false"

            placeholder="${groq.set ? `saved ${esc(groq.mask)} — type a new key to replace it` : "gsk_…"}">

        </label>

        <div class="keyrow">

          <button class="btn" type="button" data-key-save="groq">Save key</button>

          <button class="btn ghost" type="button" data-key-test="groq">Check key</button>

          ${groq.set ? `<button class="btn ghost" type="button" data-key-clear="groq">Remove</button>` : ""}

          <a class="btn ghost" href="https://console.groq.com/keys" target="_blank" rel="noopener">Get a free key</a>

        </div>

        <div class="key-status hint${state.keyChecks.groq ? "" : " hidden"}" id="groq-key-status" data-key-status="groq">${keyStatusMarkup("groq")}</div>

        ${localSpeech
          ? `<div class="hint" style="margin-top:8px"><b>Local speech installed.</b> faster-whisper transcribes on this computer when Groq is not used.</div>`
          : `<div class="hint" style="margin-top:8px">Groq not working or out of quota? Install <code>faster-whisper</code> to transcribe on this computer instead. The first run downloads the speech model.</div>
             <div class="keyrow" style="margin-top:8px">
               <button class="btn" type="button" id="speech-install-btn" data-action="speech-install" ${inst && inst.running ? "disabled" : ""}>${inst && inst.running ? "Installing faster-whisper…" : "Install local speech (faster-whisper)"}</button>
               <button class="btn ghost" type="button" data-action="speech-install-refresh">Refresh status</button>
             </div>
             <div id="speech-install-status" class="hint" style="margin-top:8px"></div>`}

        <div class="hint">Model: <code>${esc(s.asr.model)}</code>${groq.from_env ? ` · key from the ${esc(groq.env)} variable` : ""}${s.asr.faster_whisper ? " · a local model is also installed" : ""}</div>

      </div>

      <div class="card">

        <div class="rowline"><h3>OpenRouter · best moments</h3><span class="pill ${model[0]}">${model[1]}</span></div>

        <p class="sub">The AI reads the transcript and ranks the best moments, then writes the title and headline. One free key is enough.</p>

        <label class="keyfield"><span>OpenRouter API key</span>

          <input type="password" data-key-input="or" data-key="or_key" autocomplete="off" spellcheck="false"

            placeholder="${openrouter.set ? `saved ${esc(openrouter.mask)} — type a new key to replace it` : "sk-or-…"}">

        </label>

        <label class="keyfield"><span>Model (blank = free models in turn)</span>

          <input type="text" data-key-input="or" data-key="or_model" value="${esc(chosenModel)}" placeholder="automatic" spellcheck="false">

        </label>

        <div class="keyrow">

          <button class="btn" type="button" data-key-save="or">Save key</button>

          <button class="btn ghost" type="button" data-key-test="or">Check key</button>

          ${openrouter.set ? `<button class="btn ghost" type="button" data-key-clear="or">Remove</button>` : ""}

          <a class="btn ghost" href="https://openrouter.ai/keys" target="_blank" rel="noopener">Get a free key</a>

        </div>

        <div class="key-status hint${state.keyChecks.or ? "" : " hidden"}" data-key-status="or">${keyStatusMarkup("or")}</div>

        <div class="hint">Endpoint: <code>${esc(s.llm.base_url)}</code>${openrouter.from_env ? ` · key from the ${esc(openrouter.env)} variable` : ""}</div>

      </div>

      <div class="card">

        <div class="rowline"><h3>Postiz · social scheduling</h3><span class="pill ${postiz.set ? "ok" : "warn"}">${postiz.set ? "Key saved" : "Not set — optional"}</span></div>

        <p class="sub">Connect TikTok, YouTube and more in Postiz, then publish rendered clips on a schedule from here.</p>

        <label class="keyfield"><span>Postiz API key</span>

          <input type="password" data-key-input="postiz" data-key="postiz_key" autocomplete="off" spellcheck="false"

            placeholder="${postiz.set ? `saved ${esc(postiz.mask)} — type a new key to replace it` : "your-api-key"}">

        </label>

                <label class="keyfield"><span>Postiz base URL</span>
          <input type="text" data-key-input="postiz" data-key="postiz_base" value="${esc(keys.postiz_base?.value || "")}" placeholder="https://api.postiz.com" spellcheck="false">
        </label>
        <label class="keyfield"><span>Client ID (OAuth, optional)</span>
          <input type="text" data-key-input="postiz" data-key="postiz_client_id" value="${esc(postizClientId.value || "")}" placeholder="pca_…" spellcheck="false">
        </label>
        <label class="keyfield"><span>Client Secret (OAuth, optional)</span>
          <input type="password" data-key-input="postiz" data-key="postiz_client_secret" placeholder="${postizClientSecret.set ? `saved ${esc(postizClientSecret.mask)}` : "pcs_…"}" spellcheck="false">
        </label>
        <div class="keyrow">
          <button class="btn" type="button" data-key-save="postiz">Save</button>
          <button class="btn ghost" type="button" data-key-test="postiz">Check key</button>
          ${postiz.set ? `<button class="btn ghost" type="button" data-key-clear="postiz">Remove key</button>` : ""}
          <button class="btn ghost" type="button" data-action="postiz-connect">Connect with Postiz</button>
          <a class="btn ghost" href="https://docs.postiz.com" target="_blank" rel="noopener">Docs</a>
        </div>

        <div class="key-status hint${state.keyChecks.postiz ? "" : " hidden"}" data-key-status="postiz">${keyStatusMarkup("postiz")}</div>

        <div class="hint">${postiz.from_env ? `key from the ${esc(postiz.env)} variable` : ""}</div>

      </div>

    </div>

    <div class="card" style="margin-top:16px" id="postiz-accounts-card">

      <div class="rowline"><h2>Social accounts (managed in Postiz)</h2><button class="btn ghost" type="button" data-action="postiz-accounts-refresh">Refresh</button></div>

      <p class="sub">Postiz owns the platform logins (TikTok, YouTube, Instagram, Twitch and others). TWISTCLIP reads the list and publishes through them. Connect or disconnect accounts in Postiz, then refresh here.</p>

      <div id="postiz-accounts-list" class="hint"><span class="inline-load"><span class="spinner sm"></span><span class="shimmer-text">Loading accounts...</span></span></div>

      <div class="keyrow" style="margin-top:10px">
        <button class="btn ghost" type="button" data-action="postiz-connect">Connect in Postiz</button>
        <a class="btn ghost" href="https://app.postiz.com" target="_blank" rel="noopener">Open Postiz</a>
      </div>

    </div>

    <div class="card" style="margin-top:16px">

      <div class="rowline"><h3>Pollinations · faceless images</h3><span class="pill ${keys.pollinations_key?.set ? "ok" : "warn"}">${keys.pollinations_key?.set ? "Key saved" : "Not set — optional"}</span></div>

      <p class="sub">Generate a faceless image from a prompt. Save the key, then type a prompt and generate.</p>

      <label class="keyfield"><span>Pollinations API key</span>

        <input type="password" data-key-input="pollinations" data-key="pollinations_key" autocomplete="off" spellcheck="false"

          placeholder="${pollinations.set ? `saved ${esc(pollinations.mask)} — type a new key to replace it` : "sk_…"}">

      </label>

      <label class="keyfield"><span>Base URL</span>

        <input type="text" data-key-input="pollinations" data-key="pollinations_base" value="${esc(keys.pollinations_base?.value || "")}" placeholder="https://gen.pollinations.ai" spellcheck="false">

      </label>

      <label class="keyfield"><span>Model</span>

        <input type="text" data-key-input="pollinations" data-key="pollinations_model" value="${esc(keys.pollinations_model?.value || "")}" placeholder="flux" spellcheck="false">

      </label>

      <div class="keyrow">

        <button class="btn" type="button" data-key-save="pollinations">Save key</button>

        <button class="btn ghost" type="button" data-key-test="pollinations">Check key</button>

        ${pollinations.set ? `<button class="btn ghost" type="button" data-key-clear="pollinations">Remove</button>` : ""}

        <a class="btn ghost" href="https://enter.pollinations.ai/keys" target="_blank" rel="noopener">Get a key</a>

      </div>

      <div class="key-status hint${state.keyChecks.pollinations ? "" : " hidden"}" data-key-status="pollinations">${keyStatusMarkup("pollinations")}</div>

      <div style="margin-top:12px">

        <label class="keyfield"><span>Prompt</span>

          <input type="text" id="faceless-prompt" value="faceless person silhouette, no face, cinematic lighting, high quality" spellcheck="false">

        </label>

        <div class="keyrow" style="margin-top:8px">

          <button class="btn" type="button" data-action="faceless-generate">Generate image</button>

          <a class="btn ghost" href="#/faceless">Open Faceless studio</a>

        </div>

        <div id="faceless-preview" style="margin-top:12px"></div>

      </div>

    </div>

    <div class="card" style="margin-top:16px">

      <h2>Video tools</h2>

      <p class="sub">Clip cutting and captions run on this computer.</p>

      ${healthRows(diag)}

    </div>

    <div class="card" style="margin-top:16px">

      <h2>How the two keys fit together</h2>

      <p class="sub">Both keys are free and both are saved on this computer, in a file only your Windows account can read. They are never shown again after you save them.</p>

      <dl class="kv">

        <dt>No keys</dt><dd>A .srt or .vtt next to the video works, and the local scorer still picks clips.</dd>

        <dt>Groq only</dt><dd>Speech becomes words with timestamps. Clip picking stays local.</dd>

        <dt>Both keys</dt><dd>The AI picks the moments and writes the titles, like Oclip.</dd>

      </dl>

      <p class="sub">File: <code>${esc(s.data_dir)}\\settings.json</code></p>

      <div class="rowtog" style="margin-top:12px">

        <button class="btn" data-action="check">${ic("bolt", 15)}Test my AI setup</button>

        <a class="btn ghost" href="#/agents">${ic("plug", 15)}Connect AI agents</a>

      </div>

    </div>`;



  document.querySelectorAll("[data-key-save]").forEach((b) => b.addEventListener("click", () => saveKey(b.dataset.keySave)));

  document.querySelectorAll("[data-key-test]").forEach((b) => b.addEventListener("click", () => testKey(b.dataset.keyTest)));

  document.querySelectorAll("[data-key-clear]").forEach((b) => b.addEventListener("click", () => clearKey(b.dataset.keyClear)));

  document.querySelectorAll("[data-action='postiz-accounts-refresh']").forEach((b) => b.addEventListener("click", () => loadPostizAccounts()));

  paintSpeechInstall(inst || {});

  if (inst && inst.running) startSpeechPoll();

  loadPostizAccounts();

}

function keyStatusMarkup(kind) {

  const check = state.keyChecks?.[kind];

  if (!check) return "";

  if (check.busy) return `<span class="spinner sm"></span><span>Checking key...</span>`;

  return `${ic(check.ok ? "check" : "close", 14)}<span>${esc(check.text || (check.ok ? "The key works." : "The key did not work."))}</span>`;

}



function paintKeyStatus(kind) {

  const check = state.keyChecks?.[kind];

  const tone = !check ? " hidden" : check.busy ? " busy" : check.ok ? " ok" : " bad";

  document.querySelectorAll(`[data-key-status="${kind}"]`).forEach((node) => {

    node.className = `key-status hint${tone}`;

    node.innerHTML = keyStatusMarkup(kind);

  });

}



let postizAccountsReq = 0;



async function loadPostizAccounts() {

  const box = document.getElementById("postiz-accounts-list");

  if (!box) return;

  if (!state.postizKeySet) {

    box.innerHTML = `<span class="hint">No Postiz key saved. Add one above to list accounts.</span>`;

    return;

  }

  const req = ++postizAccountsReq;

  const btns = Array.from(document.querySelectorAll('[data-action="postiz-accounts-refresh"]'));

  const olds = btns.map((b) => busyButton(b, "Refreshing..."));

  box.innerHTML = `<div class="loadrow" role="status" aria-live="polite"><span class="spinner"></span><span class="shimmer-text">Loading accounts from Postiz...</span></div>`;

  try {

    const data = await api("/postiz/integrations");

    if (req !== postizAccountsReq || !box.isConnected) return;

    if (data.error) {

      box.innerHTML = `<div class="key-status hint bad">${ic("close", 14)}<span>${esc(data.error)}</span></div>`;

      return;

    }

    const items = data.items || data || [];

    if (!Array.isArray(items) || !items.length) {

      box.innerHTML = `<span class="hint">No accounts connected yet. Connect them in Postiz, then refresh.</span>`;

      return;

    }

    box.innerHTML = `<div class="acct-list">${items.map((i) => `<div class="acct-row"><b>${esc(i.name || i.id)}</b><span class="pill ok">${esc(i.type || "account")}</span></div>`).join("")}</div>`;

  } catch (err) {

    if (req !== postizAccountsReq || !box.isConnected) return;

    box.innerHTML = `<div class="key-status hint bad">${ic("close", 14)}<span>${esc(err.message)}</span></div>`;

  } finally {

    btns.forEach((b, i) => restoreButton(b, olds[i]));

  }

}



function keyFields(kind) {

  const body = {};

  document.querySelectorAll(`[data-key-input="${kind}"]`).forEach((input) => {

    const value = input.value.trim();

    if (value) body[input.dataset.key] = value;

  });

  return body;

}



async function saveKey(kind) {

  const body = keyFields(kind);

  if (!Object.keys(body).length) return toast("Type a key first.", true);

  const btns = Array.from(document.querySelectorAll(`[data-key-save="${kind}"]`));

  if (btns.some((b) => b.classList.contains("is-busy"))) return;

  const olds = btns.map((b) => busyButton(b, "Saving..."));

  try {

    await api("/settings/keys", { method: "POST", body });

    state.me = await api("/me");

    const message = kind === "groq"

      ? "Groq key saved. New jobs write the speech."

      : kind === "postiz"

        ? "Postiz key saved."

        : kind === "pollinations"

          ? "Pollinations key saved. Faceless images can be generated."

          : "OpenRouter key saved. New jobs use the AI to pick moments.";

    toast(message);

    if (kind === "groq") state.groqTestError = "";

    state.keyChecks[kind] = { ok: true, text: "Saved on this computer." };

    paintSettingsTab();

    if (kind === "postiz") loadPostizAccounts();

  } catch (err) {

    toast(err.message, true);

    btns.forEach((b, i) => restoreButton(b, olds[i]));

  }

}



const keyTestBusy = {};



async function testKey(kind) {

  if (keyTestBusy[kind]) return;

  keyTestBusy[kind] = true;

  const body = keyFields(kind);

  body.name = kind;

  const btns = Array.from(document.querySelectorAll(`[data-key-test="${kind}"]`));

  const olds = btns.map((b) => busyButton(b, "Checking..."));

  state.keyChecks[kind] = { busy: true };

  paintKeyStatus(kind);

  try {

    const result = await api("/settings/keys/test", { method: "POST", body });

    const ok = Boolean(result.ok);

    const detail = result.detail || (ok ? "The key works." : "The key did not work.");

    state.keyChecks[kind] = { ok, text: detail };

    if (kind === "groq") state.groqTestError = ok ? "" : (result.detail || "Groq check failed.");

    paintKeyStatus(kind);

    toast(detail, !ok);

  } catch (err) {

    state.keyChecks[kind] = { ok: false, text: err.message };

    if (kind === "groq") state.groqTestError = err.message;

    paintKeyStatus(kind);

    toast(err.message, true);

  } finally {

    keyTestBusy[kind] = false;

    btns.forEach((b, i) => restoreButton(b, olds[i]));

  }

}



async function clearKey(kind) {

  const btns = Array.from(document.querySelectorAll(`[data-key-clear="${kind}"]`));

  if (btns.some((b) => b.classList.contains("is-busy"))) return;

  const olds = btns.map((b) => busyButton(b, "Removing..."));

  try {

    await api("/settings/keys/clear", { method: "POST", body: { name: kind } });

    state.me = await api("/me");

    toast("Key removed.");

    if (kind === "groq") state.groqTestError = "";

    delete state.keyChecks[kind];

    paintSettingsTab();

    if (kind === "postiz") loadPostizAccounts();

  } catch (err) {

    toast(err.message, true);

    btns.forEach((b, i) => restoreButton(b, olds[i]));

  }

}

// ----- local speech install (faster-whisper) -----

let speechPollTimer = null;

let speechPolling = false;



function stopSpeechPoll() {

  if (speechPollTimer) clearTimeout(speechPollTimer);

  speechPollTimer = null;

  speechPolling = false;

}



function speechLogLines(st) {

  return (st.log || [])

    .map((line) => String(line || "").replace(/\r/g, " ").trim())

    .filter(Boolean);

}



function speechInstallPhase(logText) {

  const text = logText.toLowerCase();

  if (/successfully installed/.test(text)) return 3;

  if (/installing collected|building wheel|building wheels|created wheel|preparing metadata|running setup\.py/.test(text)) return 2;

  if (/collecting |downloading|using cached|fetching|looking in indexes/.test(text)) return 1;

  return 0;

}



function speechInstallerMarkup(startedAt) {

  return `<div class="ai-installer" role="status" aria-live="polite">

    <div class="ai-inst-head">

      <span class="ai-inst-orb">${ic("download", 18)}</span>

      <div class="ai-inst-title">

        <span class="ai-inst-kicker"><i></i>One-time setup</span>

        <b>Setting up local speech</b>

        <span class="ai-inst-sub">Installing faster-whisper on this computer. You can keep using the app.</span>

      </div>

      <div class="ai-inst-clock">

        <span class="elapsed" data-elapsed-start="${startedAt}">0s</span>

        <small>elapsed</small>

      </div>

    </div>

    <div class="ai-inst-progress" role="progressbar" aria-label="Local speech setup progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="14"><i style="width:14%"></i></div>

    <ol class="ai-inst-steps">

      <li data-inst-step="0" data-state="active"><span class="ai-inst-dot"></span>Prepare</li>

      <li data-inst-step="1" data-state="pending"><span class="ai-inst-dot"></span>Download</li>

      <li data-inst-step="2" data-state="pending"><span class="ai-inst-dot"></span>Install</li>

      <li data-inst-step="3" data-state="pending"><span class="ai-inst-dot"></span>Verify</li>

    </ol>

    <div class="ai-inst-now"><span class="ai-inst-now-tag">Now</span><code class="ai-inst-line">Starting installer...</code></div>

    <details class="ai-inst-details">

      <summary><span>Installer output</span><span class="ai-inst-lines">0 lines</span></summary>

      <pre class="ai-inst-log"></pre>

    </details>

  </div>`;

}



function paintSpeechInstall(st) {

  const box = document.getElementById("speech-install-status");

  if (!box) return;

  const buttons = Array.from(document.querySelectorAll('[data-action="speech-install"]'));

  const rows = Array.from(new Set(buttons.map((b) => b.closest(".keyrow")).filter(Boolean)));

  box.classList.remove("hint");

  buttons.forEach((b) => {

    b.classList.remove("is-busy");

    b.classList.remove("hidden");

  });

  rows.forEach((row) => row.classList.remove("hidden"));

  const allLines = speechLogLines(st);

  const logText = allLines.slice(-40).join("\n");

  if (st.running) {

    buttons.forEach((b) => {

      b.disabled = true;

      b.classList.add("hidden");

      b.dataset.speechPhase = "running";

    });

    rows.forEach((row) => row.classList.add("hidden"));

    const startedAt = st.started_at || Date.now();

    let stage = box.querySelector(".ai-installer");

    if (!stage) {

      box.innerHTML = speechInstallerMarkup(startedAt);

      stage = box.querySelector(".ai-installer");

    }

    const phase = speechInstallPhase(allLines.join("\n"));

    const pct = [14, 38, 68, 92][phase];

    stage.dataset.phase = String(phase);

    const elapsedNode = stage.querySelector("[data-elapsed-start]");

    if (elapsedNode) elapsedNode.dataset.elapsedStart = String(startedAt);

    const bar = stage.querySelector(".ai-inst-progress");

    if (bar) bar.setAttribute("aria-valuenow", String(pct));

    const fill = stage.querySelector(".ai-inst-progress>i");

    if (fill) fill.style.width = `${pct}%`;

    stage.querySelectorAll("[data-inst-step]").forEach((node) => {

      const idx = Number(node.dataset.instStep);

      node.dataset.state = idx < phase ? "done" : idx === phase ? "active" : "pending";

    });

    const lastLine = allLines.length ? allLines[allLines.length - 1] : "Starting installer...";

    const now = stage.querySelector(".ai-inst-line");

    if (now) {

      if (now.textContent !== lastLine) now.textContent = lastLine;

      now.title = lastLine;

    }

    const logNode = stage.querySelector(".ai-inst-log");

    if (logNode) {

      if (logNode.textContent !== logText) {

        logNode.textContent = logText;

        logNode.scrollTop = logNode.scrollHeight;

      }

    }

    const countNode = stage.querySelector(".ai-inst-lines");

    if (countNode) countNode.textContent = `${allLines.length} line${allLines.length === 1 ? "" : "s"}`;

    ensureElapsedTicker();

    return;

  }

  if (st.installed) {

    buttons.forEach((b) => {

      b.disabled = true;

      if (b.dataset.speechPhase !== "installed") {

        b.innerHTML = `${ic("check", 14)} faster-whisper installed`;

        b.dataset.speechPhase = "installed";

      }

    });

    const took = st.started_at && st.finished_at ? Math.max(0, Math.round((st.finished_at - st.started_at) / 1000)) : 0;

    box.innerHTML = `<div class="ai-inst-result" role="status" aria-live="polite">

      <span class="ai-inst-result-orb">${ic("check", 16)}</span>

      <div class="ai-inst-result-copy">

        <b>Local speech is ready</b>

        <span class="hint">${esc(st.detail || "faster-whisper is installed on this computer.")}${took ? ` Finished in ${took}s.` : ""}</span>

      </div>

    </div>`;

    return;

  }

  if (st.state === "failed") {

    buttons.forEach((b) => {

      b.disabled = false;

      if (b.dataset.speechPhase !== "failed") {

        b.innerHTML = `${ic("refresh", 14)} Retry faster-whisper install`;

        b.dataset.speechPhase = "failed";

      }

    });

    box.innerHTML = `<div class="ai-installer ai-failed" role="alert">

      <div class="ai-inst-head">

        <span class="ai-inst-orb fail">${ic("close", 17)}</span>

        <div class="ai-inst-title">

          <span class="ai-inst-kicker fail"><i></i>Setup failed</span>

          <b>Local speech was not installed</b>

          <span class="ai-inst-sub">${esc(st.detail || "Installing faster-whisper failed.")}</span>

        </div>

      </div>

      ${logText ? `<details class="ai-inst-details" open>

        <summary><span>Installer output</span><span class="ai-inst-lines">${allLines.length} line${allLines.length === 1 ? "" : "s"}</span></summary>

        <pre class="ai-inst-log">${esc(logText)}</pre>

      </details>` : ""}

    </div>`;

    return;

  }

  buttons.forEach((b) => {

    b.disabled = false;

    if (b.dataset.speechPhase !== "idle") {

      b.innerHTML = `${ic("download", 14)} Install local speech (faster-whisper)`;

      b.dataset.speechPhase = "idle";

    }

  });

  box.innerHTML = "";

}



function startSpeechPoll() {

  if (speechPolling) return;

  speechPolling = true;

  const tick = async () => {

    if (!document.getElementById("speech-install-status")) { stopSpeechPoll(); return; }

    let st;

    try { st = await api("/speech/install"); }

    catch (err) { stopSpeechPoll(); toast(err.message, true); return; }

    paintSpeechInstall(st);

    if (st.running) { speechPollTimer = setTimeout(tick, 1000); return; }

    stopSpeechPoll();

    if (st.installed) {

      toast("faster-whisper installed. Local speech is ready.");

      state.groqTestError = "";

      delete state.keyChecks.groq;

      paintSettingsTab();

    } else if (st.state === "failed") {

      toast(st.detail || "Installing faster-whisper failed.", true);

    }

  };

  tick();

}



async function installSpeech() {

  const buttons = Array.from(document.querySelectorAll('[data-action="speech-install"]'));

  if (buttons.some((b) => b.classList.contains("is-busy"))) return;

  const olds = buttons.map((b) => busyButton(b, "Starting install..."));

  try {

    const snap = await api("/speech/install", { method: "POST" });

    paintSpeechInstall(snap);

    if (snap.running) {

      startSpeechPoll();

    } else if (snap.installed) {

      toast(snap.detail || "faster-whisper is already installed.");

    } else {

      toast(snap.detail || "The install did not start.", true);

    }

  } catch (err) {

    buttons.forEach((b, i) => restoreButton(b, olds[i]));

    toast(err.message, true);

  }

}

async function tabUsage(box) {

  const use = await api("/usage");

  const jobs = Object.entries(use.jobs || {});

  box.innerHTML = `

    <div class="stats">

      ${statCard(use.projects, "projects")}${statCard(use.clips, "clips")}${statCard(use.renders, "exports")}

      ${statCard(mb(use.render_bytes), "rendered files")}${statCard(mb(use.media_bytes), "source media")}

      ${statCard(`${use.free_gb ?? 0} GB`, `free of ${use.total_gb ?? 0} GB`)}

    </div>

    <div class="card" style="margin-top:16px">

      <h2>Jobs</h2>

      <p class="sub">Every analysis, export and package job this workspace has run.</p>

      ${jobs.length ? jobs.map(([status, n]) => `<div class="jobrow"><div class="t" style="text-transform:capitalize">${esc(status)}</div><div>${esc(n)}</div></div>`).join("") : `<div class="hint">No jobs yet.</div>`}

    </div>`;

}



async function tabRender(box) {

  const [s, diag, kit] = await Promise.all([api("/settings"), api("/diagnostics"), api("/brand")]);

  box.innerHTML = `

    <div class="agentgrid">

      <div class="card">

        <h2>Encoder</h2>

        <p class="sub">H.264 high, CRF 20, AAC 192k. A hardware encoder is used when ffmpeg finds one.</p>

        <dl class="kv">

          <dt>ffmpeg</dt><dd>${esc(diag.ffmpeg)}</dd>

          <dt>x264</dt><dd>${diag.libx264 ? "available" : "missing"}</dd>

          <dt>Hardware</dt><dd>${esc((diag.hardware || []).join(", ") || "none")}</dd>

        </dl>

      </div>

      <div class="card">

        <h2>Output</h2>

        <p class="sub">Allowed ratios and short sides come from the plan.</p>

        <dl class="kv">

          <dt>Ratios</dt><dd>${esc(s.caps.ratios.join(", "))}</dd>

          <dt>Short sides</dt><dd>${esc(s.caps.short_sides.join(", "))} px</dd>

          <dt>Layouts</dt><dd>${esc(s.caps.crop_modes.join(", "))}</dd>

          <dt>Plan</dt><dd>${esc(s.plan)}</dd>

        </dl>

      </div>

    </div>

    <div class="card" style="margin-top:16px">

      <div class="rowline"><h2>Captions</h2><a class="btn small" href="#/brand">Open brand style</a></div>

      <p class="sub">Templates the renderer can burn in: ${esc(s.caps.caption_templates.join(", "))}.</p>

      <dl class="kv">

        <dt>Brand kit</dt><dd>${esc(kit.name)}</dd>

        <dt>Caption font</dt><dd>${esc(kit.caption_font)}</dd>

        <dt>Watermark</dt><dd>${esc(kit.watermark_text || "none")}</dd>

      </dl>

    </div>`;

}



const PC_TIERS = {

  strong: ["Strong", "Clips render quickly on this computer."],

  medium: ["Medium", "This computer clips fine. Long videos take a while."],

  weak: ["Weak", "This computer is on the low side. Close other apps before a long render."],

};



async function tabSystem(box) {

  const [d, s] = await Promise.all([api("/system"), api("/settings")]);

  const [name, line] = PC_TIERS[d.tier] || PC_TIERS.medium;

  const cls = d.tier === "strong" ? "ok" : d.tier === "weak" ? "bad" : "warn";

  const mins = Math.round((d.uptime_seconds || 0) / 60);

  box.innerHTML = `

    <div class="card">

      <div class="rowline"><h2>Your computer</h2><span class="pill ${cls}">${esc(name)}</span></div>

      <p class="sub">${esc(line)}</p>

      <div class="stats">

        ${statCard(d.cores, "CPU cores")}${statCard(d.ram_gb ? `${d.ram_gb} GB` : "—", "memory (RAM)")}

        ${statCard(d.hw ? "Yes" : "No", "hardware encoder")}${statCard(`${d.free_gb ?? 0} GB`, "free disk")}

      </div>

      <dl class="kv" style="margin-top:14px">

        <dt>CPU</dt><dd>${esc(d.cpu)}</dd>

        <dt>System</dt><dd>${esc(d.os)}</dd>

        <dt>Data folder</dt><dd>${esc(s.data_dir)}</dd>

        <dt>Disk</dt><dd>${esc(d.total_gb ?? 0)} GB total</dd>

        <dt>Engine up</dt><dd>${mins} min</dd>

      </dl>

      <div class="hint">Close games, calls and big browsers while a long video renders. Keep the laptop plugged in.</div>

    </div>`;

}



async function tabSettingsProjects(box) {

  const data = await api("/projects");

  box.innerHTML = `

    <div class="card">

      <div class="rowline"><h2>Projects</h2><button class="btn small" data-action="refresh-settings">Refresh</button></div>

      <p class="sub">Deleting a project removes its rendered files too. The source file stays.</p>

      ${data.items.length

        ? data.items.map((p) => `<div class="jobrow">

            <div><div class="t">${esc(p.title || p.id)}</div><div class="d">${esc(p.status)} · ${p.counts?.clips || 0} clips · ${p.counts?.rendered || 0} exported · ${esc(ago(p.updated_at || p.created_at))}</div></div>

            <button class="btn small" data-action="settings-delete" data-id="${esc(p.id)}" data-title="${esc(p.title || "Untitled")}">Delete</button>

          </div>`).join("")

        : `<div class="hint">No projects yet.</div>`}

    </div>`;

}



// ----- live log -----



function lineHtml(e) {

  return `<div class="ll ${esc(e.level)}"><time>${hhmmss(e.t)}</time><span class="tx">${esc(e.text)}</span></div>`;

}



function paintLogs() {

  const box = document.getElementById("stab");

  if (!box) return;

  box.innerHTML = `

    <div class="card">

      <div class="rowline"><h2>Live log</h2><span class="live" id="l-live"><i></i><span>Connecting…</span></span></div>

      <p class="sub">What this engine is doing, line by line. Red lines are errors. The buffer keeps the last 1500 lines and clears on restart.</p>

      <div class="logbar">

        <select id="l-level" aria-label="Show"><option value="">Everything</option><option value="warn">Warnings and errors</option><option value="error">Errors only</option></select>

        <input id="l-q" type="text" placeholder="Search the log" aria-label="Search the log">

        <button class="btn small" id="l-pause">Pause</button>

        <button class="btn small" id="l-copy">Copy</button>

        <button class="btn small" id="l-dl">Download</button>

        <button class="btn small ghost" id="l-clear">Clear</button>

      </div>

      <div class="logbox" id="logbox" tabindex="0"></div>

    </div>`;

  paintLog();

  startLog();

  const level = document.getElementById("l-level");

  if (level) {

    level.value = LOG.level;

    level.addEventListener("change", (e) => { LOG.level = e.target.value; paintLog(); });

  }

  const q = document.getElementById("l-q");

  if (q) q.addEventListener("input", (e) => { LOG.q = e.target.value; paintLog(); });

  const pause = document.getElementById("l-pause");

  if (pause) pause.addEventListener("click", () => {

    LOG.paused = !LOG.paused;

    pause.textContent = LOG.paused ? "Resume" : "Pause";

    if (!LOG.paused) paintLog();

  });

  const copy = document.getElementById("l-copy");

  if (copy) copy.addEventListener("click", () => {

    const text = LOG.items.filter(lineOk).map((x) => `${new Date(x.t).toISOString().replace("T", " ").slice(0, 19)} ${x.level.toUpperCase()} ${x.text}`).join("\n");

    copyText(text || "The log is empty.");

  });

  const dl = document.getElementById("l-dl");

  if (dl) dl.addEventListener("click", () => {

    const text = LOG.items.map((x) => `${new Date(x.t).toISOString().replace("T", " ").slice(0, 19)} ${x.level.toUpperCase()} ${x.text}`).join("\n");

    const a = document.createElement("a");

    a.href = URL.createObjectURL(new Blob([text || ""], { type: "text/plain" }));

    a.download = `twistclip-log-${new Date().toISOString().slice(0, 10)}.txt`;

    a.click();

    URL.revokeObjectURL(a.href);

  });

  const clear = document.getElementById("l-clear");

  if (clear) clear.addEventListener("click", async () => {

    if (!confirm("Clear the log on the server?")) return;

    try {

      await api("/logs/clear", { method: "POST" });

      LOG.items = [];

      LOG.after = 0;

      paintLog();

    } catch (err) { toast(err.message, true); }

  });

}



function paintLog() {

  const box = document.getElementById("logbox");

  if (!box) return;

  const rows = LOG.items.filter(lineOk);

  box.innerHTML = rows.length

    ? rows.map(lineHtml).join("")

    : `<div class="logempty">${LOG.items.length ? "No lines match." : "Nothing yet. Lines appear here as the app works."}</div>`;

  box.scrollTop = box.scrollHeight;

}



function appendLog(e) {

  const box = document.getElementById("logbox");

  if (!box) return;

  const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 40;

  if (!box.querySelector(".ll")) box.innerHTML = "";

  box.insertAdjacentHTML("beforeend", lineHtml(e));

  while (box.children.length > 2000) box.firstChild.remove();

  if (stick) box.scrollTop = box.scrollHeight;

}



function setLive(on) {

  const node = document.getElementById("l-live");

  if (!node) return;

  node.classList.toggle("on", on);

  node.lastElementChild.textContent = on ? "Live" : "Disconnected, retrying…";

}



function startLog() {

  stopLog();

  LOG.items = [];

  LOG.after = 0;

  LOG.paused = false;

  const es = new EventSource(`${API}/logs/stream?after=0`);

  LOG.es = es;

  es.onopen = () => setLive(true);

  es.addEventListener("line", (event) => {

    let e;

    try { e = JSON.parse(event.data); } catch { return; }

    if (!e.seq || e.seq <= LOG.after) return;

    LOG.after = e.seq;

    LOG.items.push(e);

    if (LOG.items.length > 1500) LOG.items.shift();

    if (!LOG.paused && lineOk(e)) appendLog(e);

  });

  es.onerror = () => setLive(false);

}



function stopLog() {

  if (LOG.es) { LOG.es.close(); LOG.es = null; }

}



// ----- test my AI setup -----



const CHECK_STEPS = [

  { id: "tools", label: "Video tools", hint: "ffmpeg and ffprobe cut and caption the clips." },

  { id: "speech", label: "Speech to text", hint: "Turns the voice in your video into words." },

  { id: "model", label: "Model scoring", hint: "Optional. Ranks windows with an AI model." },

  { id: "disk", label: "Disk space", hint: "Renders and posters need room." },

];



let checkModalSeq = 0;



function openCheck() {

  const root = document.getElementById("modal-root");

  if (!root) return;

  const modalKey = String(++checkModalSeq);

  const results = {};

  let running = false;

  let activeId = null;

  let activeLabel = "";

  let startedAt = 0;

  let finishedAt = 0;

  let ticker = null;



  const isOpen = () => Boolean(root.querySelector(`[data-check-modal="${modalKey}"]`));

  const doneCount = () => CHECK_STEPS.filter((step) => results[step.id]).length;

  const stepState = (step) => {

    const r = results[step.id];

    if (r) return r.skipped ? "skip" : r.ok ? (r.warn ? "warn" : "ok") : "bad";

    return activeId === step.id ? "run" : "pending";

  };

  const stateMark = (stateId) => stateId === "ok" ? "✓" : stateId === "bad" ? "✕" : stateId === "warn" ? "!" : stateId === "skip" ? "–" : "";



  const paintClock = () => {

    const node = document.getElementById("aq-elapsed");

    if (!node) return;

    const end = running ? Date.now() : (finishedAt || Date.now());

    const seconds = Math.max(0, (end - (startedAt || end)) / 1000);

    node.textContent = `${seconds.toFixed(1)}s`;

  };



  const row = (step) => {

    const r = results[step.id];

    const st = stepState(step);

    const cls = st === "run" ? " active" : st === "pending" ? " pending" : "";

    const tag = st === "run" ? `<span class="chk-tag">checking</span>` : st === "skip" ? `<span class="chk-tag">skipped</span>` : "";

    return `<div class="it${cls}">

      <span class="mk ${st}">${stateMark(st)}</span>

      <div class="g">

        <b>${esc(step.label)}${tag}</b>

        <div class="d">${r ? esc(r.detail || "") : st === "run" ? "Checking now..." : esc(step.hint)}</div>

        ${st === "run" ? `<div class="runbar"><i></i></div>` : ""}

        ${r && r.fix ? `<div class="fix"><b>What to do:</b> ${esc(r.fix)}</div>` : ""}

        ${step.id === "speech" && r && (r.warn || !r.ok) ? `<div style="margin-top:10px"><button class="btn small" type="button" id="speech-install-btn" data-action="speech-install">Install local speech (faster-whisper)</button><div id="speech-install-status" class="hint" style="margin-top:6px"></div></div>` : ""}

      </div>

    </div>`;

  };



  const paint = (done) => {

    const bad = Object.values(results).filter((r) => !r.ok && !r.skipped).length;

    const total = CHECK_STEPS.length;

    const doneN = doneCount();

    const pct = done ? 100 : Math.min(99, Math.round(((doneN + (activeId ? 0.35 : 0)) / total) * 100));

    const statusText = done

      ? "Check complete"

      : activeLabel

        ? `Checking <b>${esc(activeLabel)}</b> <span class="chk-count">${Math.min(doneN + 1, total)}/${total}</span>`

        : "Starting checks...";

    root.innerHTML = `<div class="modal-back"><div class="modal chk" data-check-modal="${modalKey}" role="dialog" aria-modal="true" aria-label="Test my AI setup">

      <h2>Test my AI setup</h2>

      <div class="sub">Checks everything a clip needs on this computer. It takes a few seconds.</div>

      <div class="chk-progress">

        <div class="chk-progress-head">

          <span id="aq-statusline">${statusText}</span>

          <span class="elapsed" id="aq-elapsed">0.0s</span>

        </div>

        <div class="ai-progress${done ? "" : " running"}" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i id="aq-bar" style="width:${pct}%"></i></div>

      </div>

      <div class="chk-list">${CHECK_STEPS.map(row).join("")}</div>

      ${done ? `<div class="sumh ${bad ? "bad" : "ok"}">${bad ? `${bad} thing${bad > 1 ? "s" : ""} to fix. Follow the "What to do" lines.` : "Everything works. You are ready to make clips."}</div>` : ""}

      <div class="foot">

        <button class="btn ghost" data-action="close-modal">Close</button>

        <a class="btn" href="#/settings/ai">Open AI setup</a>

        <button class="btn primary" id="aq-again" ${done ? "" : "disabled"}>${done ? "Test again" : `<span class="spinner sm"></span> Testing...`}</button>

      </div>

    </div></div>`;

    const again = document.getElementById("aq-again");

    if (again) again.addEventListener("click", run);

    paintClock();

  };



  async function run() {

    if (running) return;

    running = true;

    Object.keys(results).forEach((k) => delete results[k]);

    startedAt = Date.now();

    finishedAt = 0;

    activeId = null;

    activeLabel = "";

    paint(false);

    if (ticker) clearInterval(ticker);

    ticker = setInterval(() => {

      if (!isOpen()) { clearInterval(ticker); ticker = null; return; }

      if (running) paintClock();

    }, 100);

    for (const step of CHECK_STEPS) {

      if (!isOpen()) { running = false; if (ticker) { clearInterval(ticker); ticker = null; } return; }

      activeId = step.id;

      activeLabel = step.label;

      paint(false);

      let r;

      try { r = await api("/check", { method: "POST", body: { step: step.id } }); }

      catch (err) { r = { ok: false, detail: err.message }; }

      results[step.id] = r;

      if (!isOpen()) { running = false; if (ticker) { clearInterval(ticker); ticker = null; } return; }

    }

    activeId = null;

    activeLabel = "";

    running = false;

    finishedAt = Date.now();

    if (ticker) { clearInterval(ticker); ticker = null; }

    paint(true);

  }



  run();

}

// --------------------------------------------------------------------------

// connect AI agents

// --------------------------------------------------------------------------



async function renderSocial() {

  try {

    const s = await api("/settings");

    const keys = s.keys || {};

    state.postizKeySet = !!(keys.postiz_key && keys.postiz_key.set);

  } catch (e) { state.postizKeySet = false; }

  try {

    const st = await api("/postiz/status");

    state.postizTokenType = st.token_type || "none";

  } catch (e) { state.postizTokenType = "none"; }

  const oauthLinked = state.postizTokenType === "oauth";



  view().innerHTML = `

    <div class="page">

      <div class="page-head">

        <div>

          <h1 style="font-size:26px">Social profiles</h1>

          <div class="sub">Connect TikTok, YouTube and other accounts through Postiz. TWISTCLIP then publishes rendered clips on a schedule.</div>

        </div>

        <div class="page-actions">

          <button class="btn" data-action="postiz-connect">${ic("plug", 15)}Connect with Postiz</button>

          <button class="btn ghost" data-action="postiz-accounts-refresh">${ic("refresh", 15)}Refresh</button>

        </div>

      </div>

      <div class="card" style="padding:16px">

        <div class="rowline"><h3 style="margin:0">Postiz connection</h3><span id="postiz-state" class="pill warn">Checking…</span></div>

        <p class="sub" style="margin:8px 0 10px">${oauthLinked ? "Your Postiz is linked with OAuth, so there is no API key to copy. If the link stops working, press Connect with Postiz again and approve access." : "Postiz runs your social accounts. If your Postiz shows a public API key, paste it here: Settings → Developers → Public API. If it only shows an OAuth app, use Connect with Postiz."}</p>

        <div style="display:flex;gap:8px;flex-wrap:wrap">

          <input id="postiz-key" type="password" placeholder="${oauthLinked ? "API key (only if Postiz gives you one)" : "Paste your Postiz API key"}" style="flex:1;min-width:220px" autocomplete="off" spellcheck="false">

          <button class="btn" data-action="postiz-save-key">Save key</button>

          <button class="btn ghost" data-action="postiz-check">Check</button>

          <a class="btn ghost" href="https://app.postiz.com/settings/developers" target="_blank" rel="noopener">Open Postiz keys</a>

        </div>

        <div id="postiz-note" class="hint" style="margin-top:8px">${oauthLinked ? "Linked by OAuth. The key box is optional." : ""}</div>

      </div>

      <div class="card" style="padding:16px;margin-top:16px">

        <h3 style="margin:0 0 8px">Connected accounts</h3>

        <div id="social-accounts"><div class="hint">Click Refresh to load connected accounts.</div></div>

      </div>

      <div class="card" style="padding:16px;margin-top:16px">

        <h3 style="margin:0 0 8px">Rendered clips ready to post</h3>

        <div id="social-clips"><div class="hint">Loading…</div></div>

      </div>

      <div class="card" style="padding:16px;margin-top:16px">

        <h3 style="margin:0 0 8px">How it works</h3>

        <div class="hint">Connect accounts in Postiz. Pick a rendered clip below. Choose TikTok, YouTube or another account. Set text, time and schedule. TWISTCLIP uploads and schedules the post.</div>

      </div>

    </div>`;

  document.querySelectorAll("[data-action='postiz-accounts-refresh']").forEach((b) => b.addEventListener("click", () => loadSocialAccounts()));

  const box = document.getElementById("social-accounts");

  if (box) box.textContent = "Loading…";

  await loadSocialAccounts();

  await loadSocialClips();

}


async function loadSocialClips() {

  const box = document.getElementById("social-clips");

  if (!box) return;

  box.textContent = "Loading…";

  try {

    const data = await api("/exports");

    const items = data.items || [];

    if (!items.length) {

      box.innerHTML = `<div class="hint">No rendered clips yet. Export a clip and it will show up here.</div>`;

      return;

    }

    box.innerHTML = `<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px">

      ${items.map((it) => `

        <div class="card" style="padding:10px">

          <div style="font-size:12px;color:var(--muted);margin-bottom:6px">${esc(it.id)}</div>

          <div style="font-size:11px;color:var(--muted)">${it.bytes ? (it.bytes/1024/1024).toFixed(1) + " MB" : "—"}</div>

          ${it.url ? `<a class="btn ghost" style="margin-top:8px;display:inline-block" href="${esc(it.url)}" download>Download</a>` : `<span class="hint">File missing</span>`}

          <button class="btn" style="margin-top:8px;display:block" data-action="publish-export" data-clip="${esc(it.clip_id)}">Publish / schedule</button>

        </div>`).join("")}

    </div>`;

  } catch (err) {

    box.innerHTML = `<div class="hint" style="color:var(--danger)">${esc(err.message)}</div>`;

  }

}


function setPostizState(kind, text) {

  const pill = document.getElementById("postiz-state");

  if (!pill) return;

  pill.className = `pill ${kind}`;

  pill.textContent = text;

}



async function loadSocialAccounts() {

  const box = document.getElementById("social-accounts");

  if (!box) return;

  if (!state.postizKeySet) {

    setPostizState("warn", "No key saved");

    box.innerHTML = `<div class="hint">No Postiz key saved. Paste one above.</div>`;

    return;

  }

  setPostizState("warn", "Checking…");

  box.textContent = "Loading…";

  try {

    const data = await api("/postiz/integrations");

    if (data.error) {

      setPostizState("warn", "Needs attention");

      box.innerHTML = `<div class="hint" style="color:var(--danger)">${esc(data.error)}</div>`;

      return;

    }

    setPostizState("ok", "Key works");

    const note = document.getElementById("postiz-note");

    if (note) note.textContent = "";

    const items = Array.isArray(data) ? data : (data.items || []);

    if (!items.length) {

      box.innerHTML = `<div class="hint">No accounts connected yet. Connect them in Postiz, then refresh.</div>`;

      return;

    }

    box.innerHTML = items.map((i) => `<div style="padding:6px 0;border-bottom:1px solid var(--line)">${esc(i.name || i.id)} <span class="pill ok" style="margin-left:8px">${esc(i.type || "account")}</span></div>`).join("");

  } catch (err) {

    box.innerHTML = `<div class="hint" style="color:var(--danger)">${esc(err.message)}</div>`;

  }

}


function flashCopy(btn) {
  if (!btn) return;
  if (!btn.dataset.copyLabel) btn.dataset.copyLabel = btn.innerHTML;
  btn.innerHTML = `${ic("check", 13)}<span>Copied</span>`;
  btn.classList.add("copied");
  clearTimeout(btn._copyTimer);
  btn._copyTimer = setTimeout(() => {
    btn.innerHTML = btn.dataset.copyLabel;
    btn.classList.remove("copied");
  }, 1500);
}

function mcpSnippets(info) {
  const py = info.command;
  const script = info.args[0];
  const engine = info.engine;
  const stdio = { mcpServers: { twistclip: { command: py, args: [script], env: { TWISTCLIP_URL: engine } } } };
  return [
    {
      tag: "FB",
      name: "Freebuff",
      how: "Put this in .agents/mcp.json, or paste it in Settings \u2192 MCP \u2192 Add server.",
      code: JSON.stringify(stdio, null, 2),
    },
    {
      tag: "OC",
      name: "OpenCode",
      how: "Add this block to opencode.json.",
      code: JSON.stringify({ $schema: "https://opencode.ai/config.json", mcp: { twistclip: { type: "local", command: [py, script], enabled: true, environment: { TWISTCLIP_URL: engine } } } }, null, 2),
    },
    {
      tag: "CC",
      name: "Claude Code",
      how: "Run this in a terminal.",
      code: `claude mcp add twistclip -- "${py}" "${script}"`,
    },
    {
      tag: "CX",
      name: "Codex CLI",
      how: "Add this to ~/.codex/config.toml.",
      code: `[mcp_servers.twistclip]\ncommand = ${JSON.stringify(py)}\nargs = [${JSON.stringify(script)}]`,
    },
    {
      tag: "CU",
      name: "Cursor \u00b7 Claude Desktop",
      how: "Same JSON shape. Cursor: .cursor/mcp.json. Claude Desktop: claude_desktop_config.json.",
      code: JSON.stringify(stdio, null, 2),
    },
    {
      tag: "HTTP",
      name: "Any HTTP client",
      how: "For clients that take a remote server. No Python path needed. Keep TWISTCLIP open.",
      code: info.http_url,
    },
  ];
}

function mcpLoadingMarkup() {
  return `<div class="ag-loading" role="status" aria-live="polite">
    <div class="loadrow"><span class="spinner"></span><span class="shimmer-text">Reading MCP server details</span></div>
    <div class="skel" style="width:52%;height:12px"></div>
    <div class="skel" style="width:100%;height:86px;border-radius:10px"></div>
  </div>`;
}

function mcpToolsLoadingMarkup() {
  const chips = Array.from({ length: 8 }, (_, i) => `<span class="skel" style="width:${64 + (i % 4) * 14}px;height:22px"></span>`).join("");
  return `<span class="ag-label">Available tools</span><div class="ag-tool-skels">${chips}</div>`;
}

function loadMcp() {
  state.mcpSnippets = [];
  state.mcpInfo = null;
  const status = document.getElementById("mcp-state");
  if (status) {
    status.className = "pill ag-status is-loading";
    status.innerHTML = `<span class="spinner sm"></span>checking`;
  }
  const tools = document.getElementById("mcp-tools");
  if (tools) tools.innerHTML = mcpToolsLoadingMarkup();
  const clients = document.getElementById("mcp-clients");
  if (clients) clients.innerHTML = mcpLoadingMarkup();
  api("/mcp").then(paintMcp).catch(paintMcpError);
}

function paintMcp(info) {
  const card = document.getElementById("mcp-card");
  if (!card) return;
  state.mcpInfo = info;
  state.mcpSnippets = mcpSnippets(info);
  const status = document.getElementById("mcp-state");
  if (status) {
    status.textContent = "ready";
    status.className = "pill ok ag-status";
  }
  const proto = document.getElementById("mcp-proto");
  if (proto) proto.textContent = info.protocol;
  const count = document.getElementById("mcp-count");
  if (count) count.textContent = `${info.tools.length} available`;
  const total = document.getElementById("ag-mcp-total");
  if (total) total.textContent = `${info.tools.length} MCP tools`;
  const tools = document.getElementById("mcp-tools");
  if (tools) {
    tools.innerHTML = `<span class="ag-label">Available tools <em>${info.tools.length}</em></span>
      <div class="ag-toolchips">${info.tools.map((name) => `<code class="ag-tool">${esc(name)}</code>`).join("")}</div>`;
  }
  paintMcpClients();
}

function paintMcpClients() {
  const box = document.getElementById("mcp-clients");
  if (!box) return;
  const snippets = state.mcpSnippets || [];
  if (!snippets.length) return;
  const idx = Math.min(Math.max(0, Number(state.mcpClientIdx) || 0), snippets.length - 1);
  state.mcpClientIdx = idx;
  const active = snippets[idx];
  box.innerHTML = `
    <div class="ag-tabs" role="tablist" aria-label="MCP clients">
      ${snippets.map((c, i) => `<button class="ag-tab${i === idx ? " on" : ""}" type="button" role="tab" aria-selected="${i === idx}" data-action="mcp-tab" data-idx="${i}"><span class="ag-tab-tag">${esc(c.tag)}</span>${esc(c.name)}</button>`).join("")}
    </div>
    <div class="ag-client" role="tabpanel">
      <div class="ag-client-head">
        <div class="ag-client-copy">
          <b>${esc(active.name)}</b>
          <span>${esc(active.how)}</span>
        </div>
        <button class="btn small ag-copybtn" type="button" data-action="copy-mcp" data-idx="${idx}">${ic("copy", 13)}<span>Copy snippet</span></button>
      </div>
      <pre class="code ag-snippet">${esc(active.code)}</pre>
    </div>`;
}

function paintMcpError(err) {
  const status = document.getElementById("mcp-state");
  if (status) {
    status.textContent = "offline";
    status.className = "pill bad ag-status";
  }
  const proto = document.getElementById("mcp-proto");
  if (proto) proto.textContent = "\u2014";
  const count = document.getElementById("mcp-count");
  if (count) count.textContent = "\u2014";
  const total = document.getElementById("ag-mcp-total");
  if (total) total.textContent = "MCP tools";
  const tools = document.getElementById("mcp-tools");
  if (tools) tools.innerHTML = "";
  const box = document.getElementById("mcp-clients");
  if (!box) return;
  box.innerHTML = `<div class="ag-empty">
    <span class="ag-empty-ic">${ic("plug", 16)}</span>
    <div class="ag-empty-copy">
      <b>Could not read the MCP server</b>
      <span>${esc(err?.message || "The engine did not answer.")}</span>
    </div>
    <button class="btn small" type="button" data-action="mcp-reload">${ic("refresh", 13)}Retry</button>
  </div>`;
}

function renderAgents() {
  api("/docs/url").then((r) => { state.docsUrl = r.url; }).catch(() => {});
  const base = `${location.origin}${API}`;
  state.apiBase = base;
  const example = [
    "# list projects",
    `curl -s ${base}/projects -H "x-twistclip: 1"`,
    "",
    "# make a project from a file on this computer",
    `curl -s -X POST ${base}/projects \\`,
    '  -H "content-type: application/json" -H "x-twistclip: 1" \\',
    "  -d '{\"title\":\"Agent clip\",\"path\":\"C:/videos/talk.mp4\",\"options\":{\"clip_count\":3}}'",
  ].join("\n");
  state.agentExample = `TWISTCLIP local API: ${base}\nHeader for writes: x-twistclip: 1\nSchema: open TWISTCLIP > Agents > Open API docs (private link)\n\n${example}`;
  const caps = [
    ["GET", "/projects", "List projects with clip counts and a poster."],
    ["POST", "/projects", "Start an analysis from a path or a link."],
    ["GET", "/projects/{id}", "Read clips, scores and exports."],
    ["PATCH", "/clips/{id}", "Change the title, headline or edit state."],
    ["POST", "/projects/{id}/render", "Export the clips to MP4."],
    ["GET", "/jobs/{id}/events", "Follow a job as it runs."],
  ];
  state.mcpClientIdx = 0;
  view().innerHTML = `
    <div class="page agents-page">
      <section class="ag-hero">
        <div class="ag-hero-main">
          <span class="kicker ag-kicker"><i class="ag-pulse"></i>Agents &amp; local automation</span>
          <h1>Connect <span>AI agents</span></h1>
          <p class="ag-lead">Let an assistant or a script start projects, read clips and export them on this computer.</p>
          <div class="ag-hero-actions">
            <button class="btn primary" type="button" data-action="copy-agent">${ic("copy", 15)}<span>Copy the example</span></button>
            <button class="btn" type="button" data-action="open-docs">${ic("list", 15)}<span>Open API docs</span></button>
          </div>
        </div>
        <div class="ag-hub" aria-hidden="true">
          <div class="ag-hub-ring r1"></div>
          <div class="ag-hub-ring r2"></div>
          <span class="ag-hub-node n1">${ic("bolt", 12)}</span>
          <span class="ag-hub-node n2">${ic("sparkles", 12)}</span>
          <span class="ag-hub-node n3">${ic("list", 12)}</span>
          <span class="ag-hub-core">${ic("plug", 20)}</span>
          <span class="ag-hub-cap">stdio + HTTP</span>
        </div>
      </section>

      <ol class="ag-steps">
        <li class="done">
          <span class="ag-step-no">01</span>
          <div><b>TWISTCLIP is ready</b><small>The engine is running on this computer.</small></div>
        </li>
        <li>
          <span class="ag-step-no">02</span>
          <div><b>Pick a connection</b><small>Call the local API directly or plug in the MCP server.</small></div>
        </li>
        <li>
          <span class="ag-step-no">03</span>
          <div><b>Prompt your agent</b><small>Copy a snippet, restart the client and start clipping.</small></div>
        </li>
      </ol>

      <div class="ag-grid">
        <section class="ag-card ag-api">
          <div class="ag-card-head">
            <span class="ag-ico">${ic("bolt", 17)}</span>
            <div class="ag-card-title">
              <span class="ag-kicker">Direct HTTP</span>
              <h2>Local API</h2>
            </div>
            <span class="pill ok ag-status"><i class="ag-dot"></i>ready</span>
          </div>
          <p class="ag-sub">Every screen in this app calls the same API. Point an agent or a script at this address on your computer.</p>
          <div class="ag-field">
            <span class="ag-label">Base URL</span>
            <div class="ag-copyline">
              <code class="ag-mono">${esc(base)}</code>
              <button class="btn small ag-copybtn" type="button" data-action="copy-api-url">${ic("copy", 13)}<span>Copy</span></button>
            </div>
          </div>
          <div class="ag-field">
            <span class="ag-label">Header for writes</span>
            <div class="ag-copyline">
              <code class="ag-mono">x-twistclip: 1</code>
              <button class="btn small ag-copybtn" type="button" data-action="copy-header">${ic("copy", 13)}<span>Copy</span></button>
            </div>
          </div>
          <div class="ag-docs-row">
            <span class="ag-docs-ico">${ic("list", 16)}</span>
            <div class="ag-docs-copy">
              <b>Private API reference</b>
              <span>Interactive OpenAPI schema. The one-time link expires after 2 minutes.</span>
            </div>
            <button class="btn small" type="button" data-action="open-docs">Open docs ${ic("right", 13)}</button>
          </div>
          <div class="ag-codehead">
            <span class="ag-label">Quick example \u00b7 curl</span>
            <button class="btn small ghost ag-copybtn" type="button" data-action="copy-agent">${ic("copy", 13)}<span>Copy</span></button>
          </div>
          <pre class="code ag-code">${esc(example)}</pre>
        </section>

        <section class="ag-card ag-mcp" id="mcp-card">
          <div class="ag-card-head">
            <span class="ag-ico">${ic("sparkles", 17)}</span>
            <div class="ag-card-title">
              <span class="ag-kicker">Model Context Protocol</span>
              <h2>MCP server</h2>
            </div>
            <span class="pill ag-status is-loading" id="mcp-state"><span class="spinner sm"></span>checking</span>
          </div>
          <p class="ag-sub">One server, two ways in. Point any MCP client at the bundled server file or connect over HTTP.</p>
          <div class="ag-stats">
            <div class="ag-stat"><span>Protocol</span><b id="mcp-proto">\u2026</b></div>
            <div class="ag-stat"><span>Transports</span><b>stdio \u00b7 HTTP</b></div>
            <div class="ag-stat"><span>Tools</span><b id="mcp-count">\u2026</b></div>
          </div>
          <div id="mcp-tools" class="ag-tools-wrap"></div>
          <div class="ag-subhead">
            <span class="ag-label">Connect your client</span>
            <span class="hint">Pick your assistant and copy the snippet.</span>
          </div>
          <div id="mcp-clients" class="ag-clients"></div>
          <div class="ag-footnote">Start TWISTCLIP before you connect. Tools return plain JSON; errors say what went wrong.</div>
        </section>
      </div>

      <section class="ag-caps-card">
        <div class="ag-sec-head">
          <div>
            <span class="kicker">REST API</span>
            <h2>What an agent can do</h2>
          </div>
          <span class="pill"><i class="ag-dot"></i>Live now</span>
        </div>
        <div class="ag-caps">
          ${caps.map(([method, path, desc]) => `
            <div class="ag-cap">
              <span class="ag-method ${method.toLowerCase()}">${method}</span>
              <code class="ag-path">${esc(path)}</code>
              <span class="ag-desc">${esc(desc)}</span>
            </div>`).join("")}
        </div>
        <div class="ag-caps-foot">
          <span><b id="ag-mcp-total">MCP tools</b> also cover projects, clips, renders and jobs.</span>
          <span>Local only \u00b7 plain JSON \u00b7 no cloud relay</span>
        </div>
      </section>
    </div>`;
  loadMcp();
}



// --------------------------------------------------------------------------

// popover

// --------------------------------------------------------------------------



function pick(anchor, items, onPick) {

  document.querySelectorAll(".pop").forEach((n) => n.remove());

  const rect = anchor.getBoundingClientRect();

  const node = document.createElement("div");

  node.className = "pop";

  node.style.top = `${Math.min(window.innerHeight - 60, rect.bottom + 6)}px`;

  node.style.left = `${Math.min(window.innerWidth - 240, rect.right - 210)}px`;

  node.innerHTML = items.map((it) => `<button class="${it.on ? "on" : ""}" data-v="${esc(it.value)}">${esc(it.label)}${it.on ? ic("check", 14) : ""}</button>`).join("");

  document.body.appendChild(node);

  node.querySelectorAll("button").forEach((b) => b.addEventListener("click", (e) => {

    e.stopPropagation();

    const item = items.find((x) => String(x.value) === b.dataset.v);

    node.remove();

    if (item) onPick(item);

  }));

  setTimeout(() => document.addEventListener("click", function off() {

    node.remove();

    document.removeEventListener("click", off);

  }), 0);

}



// --------------------------------------------------------------------------

// actions

// --------------------------------------------------------------------------



async function runJob(path, body) {

  try {

    const job = await api(path, { method: "POST", body });

    if (state.project) {

      state.project.jobs = [job, ...(state.project.jobs || [])];

      renderProcessing(state.project, job);

      watch(job);

    }

  } catch (err) {

    toast(err.message, true);

  }

}



function selectedIds() {

  const all = (state.project?.clips || []).map((c) => c.id);

  return state.picked.size ? all.filter((id) => state.picked.has(id)) : all;

}



document.addEventListener("click", async (event) => {

  const target = event.target.closest("[data-action]");

  if (target) {

    const action = target.dataset.action;

    const project = state.project;

    const clipEl = target.closest("[data-clip]");

    const clip = project?.clips?.find((c) => c.id === clipEl?.dataset.clip);



    switch (action) {

      case "new": location.hash = "#/new"; return;

      case "diag": showDiagnostics(); return;

      case "settings": showHelp(); return;

      case "open-docs": {

        try {

          const r = await api("/docs/url");

          state.docsUrl = r.url;

          window.open(r.url, "_blank", "noopener");

        } catch (err) { toast(err.message, true); }

        return;

      }

      case "check": openCheck(); return;

      case "speech-install": installSpeech(); return;

      case "speech-install-refresh": startSpeechPoll(); return;

      case "tools": openTools(target); return;

      case "copy-agent": {
        await copyText(state.agentExample || "");
        flashCopy(target);
        return;
      }
      case "copy-api-url": {
        await copyText(state.apiBase || `${location.origin}${API}`);
        flashCopy(target);
        return;
      }
      case "copy-header": {
        await copyText("x-twistclip: 1");
        flashCopy(target);
        return;
      }
      case "mcp-tab": {
        state.mcpClientIdx = Number(target.dataset.idx) || 0;
        paintMcpClients();
        return;
      }
      case "mcp-reload": loadMcp(); return;

      case "refresh-settings": paintSettingsTab(); return;

      case "settings-logs": location.hash = "#/settings/logs"; return;

      case "settings-delete": {

        const id = target.dataset.id;

        if (!id || !(await confirmAction(`Delete “${target.dataset.title || "this project"}”? Rendered files go too.`))) return;

        try {

          await api(`/projects/${id}`, { method: "DELETE" });

          toast("Deleted.");

          await refreshProjects();

          paintSettingsTab();

        } catch (err) { toast(err.message, true); }

        return;

      }

      case "close-drawer": document.getElementById("drawer-root").innerHTML = ""; return;

      case "close-modal": closeModal(); return;
      case "explain-clip": {
        const id = target.dataset.clip || clip?.id;
        if (id) showExplain(id);
        return;
      }
      case "mode-clip": state.autoEdit = false; renderHome(false); return;
      case "mode-auto": state.autoEdit = true; renderHome(false); return;
      case "keys-not-now": localStorage.setItem("twistclip.keysModalDismissed", "1"); closeModal(); startTour(); return;
      case "keys-open-settings": closeModal(); location.hash = "#/settings/ai"; return;
      case "keys-tour": localStorage.setItem("twistclip.keysModalDismissed", "1"); closeModal(); startTour(); return;
      case "tour-open": {
        document.getElementById("drawer-root").innerHTML = "";
        document.querySelectorAll(".pop").forEach((n) => n.remove());
        startTour(true);
        return;
      }
      case "tour-back":
        state.tourIndex = Math.max(0, (Number(state.tourIndex) || 0) - 1);
        paintTour();
        return;
      case "tour-next":
        state.tourIndex++;
        if (state.tourIndex >= TOUR_STEPS.length) {
          localStorage.setItem("twistclip.tourDone", "1");
          closeModal();
        } else {
          paintTour();
        }
        return;
      case "tour-skip": localStorage.setItem("twistclip.tourDone", "1"); closeModal(); return;
      case "faceless-tab": {
        const st = facelessState();
        st.tab = target.dataset.tab === "image" ? "image" : "wizard";
        facelessPaintPage();
        return;
      }
      case "faceless-step": {
        const st = facelessState();
        const step = Number(target.dataset.step);
        if (!Number.isInteger(step) || step < 0 || step > 6) return;
        if (step > 0 && !(st.spec.topic || "").trim()) {
          toast("Pick a topic first.", true);
          st.step = 0;
          facelessPaintPage({ scroll: "flow" });
          return;
        }
        st.tab = "wizard";
        st.step = step;
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-prev": {
        const st = facelessState();
        st.step = Math.max(0, (Number(st.step) || 0) - 1);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-next": {
        const st = facelessState();
        if ((Number(st.step) || 0) === 0 && !(st.spec.topic || "").trim()) {
          toast("Pick a topic first.", true);
          document.getElementById("fl-topic")?.focus();
          return;
        }
        st.step = Math.min(6, (Number(st.step) || 0) + 1);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-idea-pick": {
        const st = facelessState();
        const idea = (st.catalog?.topic_ideas || [])[Number(target.dataset.index)];
        if (!idea) return;
        st.spec.topic = idea;
        facelessSaveDraft(st);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-set": {
        const st = facelessState();
        const field = target.dataset.field || "";
        const value = target.dataset.value || "";
        if (field === "scenes") st.spec.scenes = Math.max(3, Math.min(6, Number(value) || 4));
        else if (field === "target_duration") st.spec.target_duration = [30, 60, 120].includes(Number(value)) ? Number(value) : 30;
        else if (["voice", "language", "soundtrack", "look", "caption_style", "ratio", "schedule_mode"].includes(field)) st.spec[field] = value;
        else return;
        if (field === "soundtrack" && st.soundPreview?.audio) { try { st.soundPreview.audio.pause(); } catch {} st.soundPreview = null; }
        if (field === "schedule_mode" && value === "draft") st.spec.integration_ids = [];
        facelessSaveDraft(st);
        facelessPaintPage();
        return;
      }
      case "faceless-music-pick": {
        document.getElementById("fl-music-file")?.click();
        return;
      }
      case "faceless-sound-preview": {
        const st = facelessState();
        const mood = target.dataset.value || "";
        if (!mood || mood === "none") return;
        const file = mood === "custom" ? (st.spec.soundtrack_file || "") : "";
        if (mood === "custom" && !file) { toast("Upload a music file first.", true); return; }
        const key = mood === "custom" ? `custom:${file}` : mood;
        const wasPlaying = st.soundPreview?.audio && !st.soundPreview.audio.paused;
        const same = st.soundPreview?.mood === key;
        if (st.soundPreview?.audio) { try { st.soundPreview.audio.pause(); } catch {} }
        if (wasPlaying && same) {
          st.soundPreview = null;
          facelessPaintPage();
          return;
        }
        const src = mood === "custom"
          ? `/api/v1/faceless/music/${encodeURIComponent(file)}`
          : `/api/v1/faceless/soundtrack/${encodeURIComponent(mood)}`;
        const audio = new Audio(src);
        st.soundPreview = { mood: key, audio };
        audio.addEventListener("ended", () => {
          if (state.faceless?.soundPreview?.audio === audio) {
            state.faceless.soundPreview = null;
            if (state.faceless.tab === "wizard") facelessPaintPage();
          }
        });
        audio.play().catch(() => {
          st.soundPreview = null;
          toast("Could not play the soundtrack preview.", true);
          facelessPaintPage();
        });
        facelessPaintPage();
        return;
      }
      case "faceless-toggle-extra": {
        const st = facelessState();
        const id = target.dataset.value || "";
        const set = new Set(Array.isArray(st.spec.extras) ? st.spec.extras : []);
        if (set.has(id)) set.delete(id); else set.add(id);
        const order = (st.catalog?.extras || []).map((x) => x.id);
        st.spec.extras = [...set].sort((a, b) => order.indexOf(a) - order.indexOf(b));
        facelessSaveDraft(st);
        facelessPaintPage();
        return;
      }
      case "faceless-toggle-integration": {
        const st = facelessState();
        const id = target.dataset.value || "";
        const list = Array.isArray(st.spec.integration_ids) ? [...st.spec.integration_ids] : [];
        const at = list.indexOf(id);
        if (at >= 0) list.splice(at, 1); else list.push(id);
        st.spec.integration_ids = list;
        facelessSaveDraft(st);
        facelessPaintPage();
        return;
      }
      case "faceless-create": {
        const st = facelessState();
        if (st.busy) return;
        if (facelessJobActive(st.activeJob)) { toast("A video is already rendering — wait for it to finish.", true); return; }
        const topic = (st.spec.topic || "").trim();
        if (!topic) {
          st.step = 0;
          st.tab = "wizard";
          facelessPaintPage({ scroll: "flow" });
          toast("Pick a topic first.", true);
          return;
        }
        if (!st.ready?.pollinations_key) { toast("Add a Pollinations key in AI setup first.", true); return; }
        if (st.ready?.ffmpeg === false) { toast("ffmpeg is not configured on this computer.", true); return; }
        const mode = st.spec.schedule_mode || "draft";
        let scheduleMs = null;
        if (mode === "schedule") {
          const raw = st.spec.schedule_at || "";
          const ms = raw ? new Date(raw).getTime() : NaN;
          if (!raw || !Number.isFinite(ms)) { toast("Pick a date and time for the schedule.", true); return; }
          if (ms <= Date.now() - 60000) { toast("Pick a future date and time for the schedule.", true); return; }
          scheduleMs = ms;
        }
        const force = !!st.forceCreate;
        st.forceCreate = false;
        const payload = {
          topic,
          scenes: Number(st.spec.scenes) || 4,
          target_duration: Number(st.spec.target_duration) || 30,
          voice: st.spec.voice,
          language: st.spec.language,
          soundtrack: st.spec.soundtrack,
          look: st.spec.look,
          caption_style: st.spec.caption_style,
          extras: Array.isArray(st.spec.extras) ? st.spec.extras : [],
          ratio: st.spec.ratio,
          name: (st.spec.name || "").trim(),
          schedule_mode: mode,
          integration_ids: mode === "draft" ? [] : (Array.isArray(st.spec.integration_ids) ? st.spec.integration_ids : []),
        };
        if (st.spec.soundtrack === "custom") {
          if (!st.spec.soundtrack_file) {
            st.step = 2;
            facelessPaintPage({ scroll: "flow" });
            toast("Upload a music file first.", true);
            return;
          }
          payload.soundtrack_file = st.spec.soundtrack_file;
          payload.soundtrack_name = st.spec.soundtrack_name || "";
        }
        if (scheduleMs != null) payload.schedule_at = scheduleMs;
        if (force) payload.force = true;
        st.busy = true;
        st.error = "";
        facelessPaintPage();
        try {
          const res = await api("/faceless/videos", { method: "POST", body: payload });
          st.busy = false;
          const video = res.video;
          st.videos = [video, ...(st.videos || []).filter((v) => v.id !== video.id)].slice(0, 12);
          if (res.reused) {
            toast("This video already exists — showing the saved one.");
            if (facelessPageActive()) facelessPaintPage();
          } else if (res.job) {
            facelessWatch(res.job, video.id);
            if (facelessPageActive()) {
              facelessPaintPage();
              document.getElementById("faceless-progress")?.scrollIntoView({ behavior: "smooth", block: "center" });
            }
            toast("Rendering your faceless video…");
          } else {
            if (facelessPageActive()) facelessPaintPage();
            toast("Video ready.");
          }
        } catch (err) {
          st.busy = false;
          st.error = err.message;
          if (facelessPageActive()) facelessPaintPage();
          toast(err.message, true);
        }
        return;
      }
      case "faceless-regenerate": {
        const st = facelessState();
        const id = target.dataset.id || "";
        const v = (st.videos || []).find((x) => x.id === id);
        if (!v || !v.spec) { toast("No saved spec to regenerate.", true); return; }
        st.spec = { ...facelessDefaultSpec(), ...v.spec };
        st.forceCreate = true;
        const genBtn = document.querySelector('[data-action="faceless-create"]');
        if (genBtn) genBtn.click();
        else toast("Generate button not found.", true);
        return;
      }
      case "faceless-open": {
        const st = facelessState();
        const id = target.dataset.id || "";
        if (!(st.videos || []).some((v) => v.id === id)) return;
        st.activeVideoId = id;
        st.tab = "wizard";
        facelessPaintPage({ scroll: "result" });
        return;
      }
      case "faceless-new": {
        const st = facelessState();
        const defaults = facelessDefaultSpec();
        const keep = {
          voice: st.spec.voice,
          language: st.spec.language,
          soundtrack: st.spec.soundtrack,
          soundtrack_file: st.spec.soundtrack_file || "",
          soundtrack_name: st.spec.soundtrack_name || "",
          look: st.spec.look,
          caption_style: st.spec.caption_style,
          extras: [...(st.spec.extras || [])],
          ratio: st.spec.ratio,
        };
        st.spec = { ...defaults, ...keep, topic: "", name: "", schedule_mode: "draft", schedule_at: "", integration_ids: [] };
        st.step = 0;
        st.tab = "wizard";
        st.activeVideoId = null;
        st.activeJob = null;
        st.error = "";
        facelessSaveDraft(st);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-delete": {
        const st = facelessState();
        const id = target.dataset.id || "";
        const row = (st.videos || []).find((v) => v.id === id);
        if (!row) return;
        try {
          await api(`/faceless/videos/${encodeURIComponent(id)}`, { method: "DELETE" });
          st.videos = (st.videos || []).filter((v) => v.id !== id);
          if (st.activeVideoId === id) st.activeVideoId = null;
          if (row.job && st.activeJob && st.activeJob.id === row.job.id) st.activeJob = null;
          toast("Video deleted.");
        } catch (err) {
          toast(err.message, true);
        }
        if (facelessPageActive()) facelessPaintPage();
        return;
      }
      case "faceless-studio-generate": {
        const st = facelessState();
        const img = st.image;
        const promptEl = document.getElementById("faceless-studio-prompt");
        const modelEl = document.getElementById("faceless-studio-model");
        const msg = document.getElementById("faceless-studio-msg");
        const previewBox = document.getElementById("faceless-studio-preview");
        const btn = target;
        if (img.busy) return;
        const prompt = (promptEl?.value || "").trim();
        if (!prompt) {
          if (msg) msg.textContent = "Type a prompt first.";
          return;
        }
        img.prompt = prompt;
        img.model = (modelEl?.value || "").trim();
        const ratio = facelessRatio(img.ratio);
        img.busy = true;
        img.error = "";
        btn.disabled = true;
        const oldLabel = btn.innerHTML;
        btn.innerHTML = `<span class="spinner"></span> Generating…`;
        if (msg) msg.textContent = "Creating image with Pollinations… this can take up to a minute.";
        if (previewBox) previewBox.innerHTML = `<div class="faceless-loading"><span class="spinner"></span><span>Generating image…</span></div>`;
        try {
          const res = await api("/faceless/image", { method: "POST", body: { prompt, model: img.model || undefined, width: ratio.w, height: ratio.h } });
          img.current = res;
          img.images = [res, ...(img.images || []).filter((it) => it.filename !== res.filename)];
          if (previewBox) previewBox.innerHTML = facelessImagePreviewHtml(img.current);
          const gallery = document.getElementById("faceless-studio-gallery");
          if (gallery) gallery.innerHTML = facelessGalleryHtml(img.images, img.current);
          const count = document.getElementById("faceless-studio-count");
          if (count) count.textContent = `${img.images.length} generated`;
          if (msg) msg.textContent = `Done · ${res.width}×${res.height} · ${Math.max(1, Math.round((res.bytes || 0) / 1024))} KB`;
          toast("Image generated.");
        } catch (err) {
          img.error = err.message;
          if (previewBox) previewBox.innerHTML = facelessImagePreviewHtml(img.current);
          if (msg) msg.innerHTML = `<span style="color:var(--danger)">${esc(err.message)}</span>`;
          toast(err.message, true);
        } finally {
          img.busy = false;
          btn.disabled = false;
          btn.innerHTML = oldLabel;
        }
        return;
      }
      case "faceless-idea": {
        const idea = FACELESS_IDEAS[Number(target.dataset.idea)];
        const textarea = document.getElementById("faceless-studio-prompt");
        if (idea && textarea) {
          textarea.value = idea.prompt;
          facelessState().image.prompt = idea.prompt;
          textarea.focus();
        }
        return;
      }
      case "faceless-ratio": {
        const id = target.dataset.ratio;
        if (!FACELESS_RATIOS.some((r) => r.id === id)) return;
        const img = facelessState().image;
        img.ratio = id;
        document.querySelectorAll('[data-action="faceless-ratio"]').forEach((b) => b.classList.toggle("on", b.dataset.ratio === id));
        const dim = facelessRatio(id);
        const size = document.getElementById("faceless-studio-size");
        if (size) size.value = `${dim.w} × ${dim.h}`;
        return;
      }
      case "faceless-pick": {
        const img = facelessState().image;
        const item = (img.images || []).find((it) => it.filename === target.dataset.filename);
        if (!item) return;
        img.current = item;
        const previewBox = document.getElementById("faceless-studio-preview");
        if (previewBox) previewBox.innerHTML = facelessImagePreviewHtml(item);
        document.querySelectorAll(".faceless-thumb").forEach((b) => b.classList.toggle("on", b.dataset.filename === item.filename));
        return;
      }
      case "faceless-reload": {
        const st = facelessState();
        st.integrationsLoaded = false;
        st.integrationsError = "";
        renderFaceless();
        return;
      }
      case "faceless-generate": {

        if (target.classList.contains("is-busy")) return;

        const prompt = (document.getElementById("faceless-prompt")?.value || "").trim();

        const preview = document.getElementById("faceless-preview");

        const old = busyButton(target, "Generating image...");

        if (preview) preview.innerHTML = `<div class="faceless-loading ai-gen-loading" role="status" aria-live="polite"><span class="spinner"></span><div><b class="shimmer-text">Generating faceless image...</b><span class="hint">This can take up to a minute.</span></div></div>`;

        try {

          const res = await api("/faceless/image", { method: "POST", body: { prompt } });

          if (preview) preview.innerHTML = `<div class="ai-gen-result"><img src="${esc(res.url)}" alt="Generated faceless image"><div class="hint">${esc(res.filename)} · ${esc(res.width)}×${esc(res.height)}</div></div>`;

          toast("Image generated.");

        } catch (err) {

          if (preview) preview.innerHTML = `<div class="key-status hint bad">${ic("close", 14)}<span>${esc(err.message)}</span></div>`;

          toast(err.message, true);

        } finally {

          restoreButton(target, old);

        }

        return;

      }



      case "postiz-connect": {

        if (target.classList.contains("is-busy")) return;

        const old = busyButton(target, "Opening Postiz...");

        try {

          const res = await api("/postiz/oauth/url");

          window.open(res.url, "_blank", "noopener");

          toast("Complete the connection in the opened tab.");

        } catch (err) {

          toast(err.message, true);

        } finally {

          restoreButton(target, old);

        }

        return;

      }

      case "postiz-save-key": {

        const input = document.getElementById("postiz-key");

        const key = (input?.value || "").trim();

        if (!key) { toast("Paste the Postiz key first.", true); return; }

        try {

          await api("/settings/keys", { method: "POST", body: { postiz_key: key } });

          state.postizKeySet = true;

          if (input) input.value = "";

          toast("Postiz key saved.");

          await loadSocialAccounts();

        } catch (err) { toast(err.message, true); }

        return;

      }

      case "postiz-check": await loadSocialAccounts(); return;

      case "health-refresh": await renderHealth(); return;

      case "publish-export": openPublish(target.dataset.clip); return;

      case "do-publish": await doPublish(target.dataset.clip); return;


      case "upload": document.getElementById("file")?.click(); return;

      case "drive-import": openDriveImport(); return;

      case "live-import": openLiveImport(); return;

      case "do-drive-import": await doDriveImport(); return;

      case "do-live-import": await doLiveImport(); return;

      case "cancel-draft": state.draft = null; location.hash = "#/home"; return;

      case "plan": location.hash = "#/settings"; return;

      case "open-editor": {

        const first = state.projects.find((p) => p.counts?.clips);

        if (!first) { toast("Make a project first — the editor works on clips."); return; }

        const full = await api(`/projects/${first.id}`);

        state.project = full;

        if (full.clips?.length) openEditor(full.clips[0]);

        else toast("That project has no clips yet.");

        return;

      }

      case "cancel-job":

        if (state.job) {

          try { await api(`/jobs/${state.job.id}/cancel`, { method: "POST" }); toast("Cancelling after this stage."); }

          catch (err) { toast(err.message, true); }

        }

        return;

      case "retry-job": {

        const jobId = target.dataset.job;

        if (!jobId) { if (project) await runJob(`/projects/${project.id}/analyse`, {}); return; }

        try {

          const job = await api(`/jobs/${jobId}/retry`, { method: "POST" });

          if (state.project) {

            state.project.jobs = [job, ...(state.project.jobs || [])];

            state.project.error = null;

            renderProcessing(state.project, job);

            watch(job);

          }

        } catch (err) { toast(err.message, true); }

        return;

      }

      case "reanalyse":

        if (project) await runJob(`/projects/${project.id}/analyse`, {});

        return;

      case "auto-edit":

        if (project) await runJob(`/projects/${project.id}/auto-edit`, { silence: true, fillers: true, clean_audio: true, headline: true, caption_template: "word-cut" });

        return;

      case "export-all": openExport([]); return;

      case "zip":

        if (project) await runJob(`/projects/${project.id}/package`, { mode: "zip" });

        return;

      case "join":

        if (project) await runJob(`/projects/${project.id}/package`, { mode: "join" });

        return;

      case "bulk-export": openExport([...state.picked]); return;

      case "bulk-join":

        if (project) await runJob(`/projects/${project.id}/package`, { mode: "join", clip_ids: [...state.picked] });

        return;

      case "pick-all": {

        const clips = project?.clips || [];

        state.picked = state.picked.size === clips.length ? new Set() : new Set(clips.map((c) => c.id));

        clips.forEach((c) => document.querySelector(`[data-clip='${c.id}']`)?.classList.toggle("picked", state.picked.has(c.id)));

        updateBulk();

        return;

      }

      case "pick": {

        const id = target.dataset.clip;

        if (state.picked.has(id)) state.picked.delete(id); else state.picked.add(id);

        clipEl?.classList.toggle("picked", state.picked.has(id));

        updateBulk();

        return;

      }

      case "play": {
        const url = target.dataset.url;
        const root = document.getElementById("modal-root");
        root.innerHTML = `<div class="player" role="dialog" aria-modal="true" aria-label="Clip preview">
          <div class="in"><button class="x" type="button" data-action="close-modal" aria-label="Close preview">${ic("close", 16)}</button><video src="${esc(url)}" controls autoplay playsinline preload="auto"></video></div></div>`;
        const playerEl = root.querySelector(".player");
        playerEl?.addEventListener("click", (e) => {
          if (e.target === playerEl) closeModal();
        });
        const onPlayerKey = (e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            closeModal();
          }
        };
        state.playerKeyHandler = onPlayerKey;
        document.addEventListener("keydown", onPlayerKey);
        const player = root.querySelector(".player video");
        if (player) {
          player.muted = false;
          player.volume = 1;
          player.play().catch(() => {});
        }
        return;
      }

      case "render-clip":

        if (clip) openExport([clip.id]);

        return;

      case "edit":

        if (clip) openEditor(clip);

        return;

      case "timeline": openTimeline(); return;

      case "copy-mcp": {
        const snippet = (state.mcpSnippets || [])[Number(target.dataset.idx)];
        if (snippet) {
          await copyText(snippet.code);
          flashCopy(target);
        }
        return;
      }

      case "tl-split": {

        const c = (state.project.clips || []).find((x) => x.id === target.dataset.id);

        if (!c) return;

        const row = target.closest("[data-tl-row]");

        const field = row ? row.querySelector("[data-tl-at]") : null;

        const rel = field ? Number(field.value) : Number.NaN;

        if (!Number.isFinite(rel) || rel <= 0) { toast("Type a split time in seconds.", true); return; }

        try {

          await api(`/clips/${c.id}/split`, { method: "POST", body: { at_ms: Math.round(c.start_ms + rel * 1000) } });

          await loadProject(state.project.id);

          openTimeline();

          toast("Clip split in half.");

        } catch (err) { toast(err.message, true); }

        return;

      }

      case "tl-join": {

        const ids = (state.project.clips || []).map((c) => c.id);

        try {

          await api(`/projects/${state.project.id}/package`, { method: "POST", body: { mode: "join", clip_ids: ids } });

          toast("Joining the timeline. Watch the job list.");

        } catch (err) { toast(err.message, true); }

        return;

      }

      case "close-editor": state.editor = null; document.getElementById("drawer-root").innerHTML = ""; return;

      case "save-clip": await saveClip(); return;

      case "editor-export":

        if (state.editor) openExport([state.editor.clip.id]);

        return;

      case "delete-project":

        if (!project) return;

        if (!(await confirmAction(`Delete “${project.title}”? Rendered files go too.`))) return;

        try {

          await api(`/projects/${project.id}`, { method: "DELETE" });

          state.project = null;

          await refreshProjects();

          location.hash = "#/home";

          toast("Deleted.");

        } catch (err) { toast(err.message, true); }

        return;

      case "do-export": {

        const job = state.exporting;

        if (!job || !state.project) return;

        closeModal();

        await runJob(`/projects/${state.project.id}/render`, {

          clip_ids: job.clipIds.length ? job.clipIds : undefined,

          short_side: job.short_side,

        });

        if (state.editor) { state.editor = null; document.getElementById("drawer-root").innerHTML = ""; }

        return;

      }

      case "brand-save":

        try {

          const body = {

            name: document.getElementById("b-name").value,

            primary: document.getElementById("b-primary").value,

            accent: document.getElementById("b-accent").value,

            background: document.getElementById("b-bg").value,

            caption_font: document.getElementById("b-font").value,

            watermark_text: document.getElementById("b-watermark").value || null,

            logo_position: document.getElementById("b-pos").value,

            logo_scale: Number(document.getElementById("b-scale").value) || 0.12,

            extras: {

              logo_opacity: Number(document.getElementById("b-logo-opacity").value) || 1,

              wm_opacity: Number(document.getElementById("b-wm-opacity").value) || 0.35,

              wm_position: document.getElementById("b-wm-pos").value,

              wm_use_logo: !!document.getElementById("b-wm-use-logo")?.checked,

              cap_size: Number(document.getElementById("b-cap-size").value) || 1,

              cap_outline: Number(document.getElementById("b-cap-outline").value) || 2.5,

              cap_shadow: Number(document.getElementById("b-cap-shadow").value) || 0,

              cap_box: Number(document.getElementById("b-cap-box").value) || 0,

              cap_align: document.getElementById("b-cap-align").value,

              handle: document.getElementById("b-handle").value,

              cta: document.getElementById("b-cta").value,

              website: document.getElementById("b-website").value,

              notes: document.getElementById("b-notes").value,

            },

          };

          await api("/brand", { method: "PUT", body });

          toast("Brand kit saved.");

        } catch (err) { toast(err.message, true); }

        return;

      default: break;

    }

  }



  const projCard = event.target.closest("[data-project]");

  if (projCard) location.hash = `#/project/${projCard.dataset.project}`;



  const res = event.target.closest("[data-res]");

  if (res && state.exporting) {

    state.exporting.short_side = Number(res.dataset.res);

    document.querySelectorAll("[data-res]").forEach((b) => b.classList.toggle("on", b === res));

    paintMatrix();

  }

});



// a poster that fails to generate leaves an empty frame rather than a broken icon

const hideBroken = (event) => {

  const t = event.target;

  if (t && (t.tagName === "IMG" || t.tagName === "VIDEO") && t.closest(".th")) t.style.visibility = "hidden";

};

document.addEventListener("error", hideBroken, true);



document.addEventListener("mouseover", (event) => {

  const video = event.target.closest(".cc .th video");

  if (video) video.play().catch(() => {});

});

document.addEventListener("mouseout", (event) => {

  const video = event.target.closest(".cc .th video");

  if (video) { video.pause(); video.currentTime = 0; }

});



boot();

