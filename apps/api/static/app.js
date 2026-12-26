// TWISTCLIP app — vanilla DOM, no build step, no inline handlers.

// Screen-for-screen layout modelled on the reference app (home composer,

// options step, processing, results grid, editor) on top of the local API.



import { errorCard, toast } from "/static/notices.js";
import { createProgress } from "/static/progress.js";
import { createEditor } from "/static/editor.js";

import { createOptions } from "/static/options.js";

import { createHome } from "/static/home.js";

import { IMAGE_IDEAS, IMAGE_RATIOS, createFacelessView, jobActive } from "/static/faceless-view.js";

import { createLogo } from "/static/logo.js";

import { createSettings } from "/static/settings-view.js";

import { createAccount } from "/static/account-view.js";
import { createAgents } from "/static/agents-view.js";
import { createPhone } from "/static/phone-view.js";
import { sendVideo } from "/static/send-video.js";

import { createGuide } from "/static/guide.js";
import { createNews } from "/static/news.js";
import { createClosed, onThisComputer } from "/static/closed.js";

import { createBrand } from "/static/brand-view.js";

import { createProjects } from "/static/projects-view.js";

import { createSetup } from "/static/setup.js";

import { createTikTokPost } from "/static/tiktok-post.js";

const API = "/api/v1";



const state = {

  caps: null,

  me: null,

  projects: [],

  project: null,

  draft: null,

  job: null,

  es: null,

  picked: new Set(),

  exporting: null,

  busy: false,

  autoEdit: false,

  agentExample: "",

  apiBase: "",

  mcpInfo: null,

  mcpSnippets: [],

  mcpClientIdx: 0,



  keysModalOpen: false,

  playerKeyHandler: null,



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

  let res;
  try {
    res = await fetch(API + path, { method, headers, body: payload });
  } catch (cause) {
    const err = new Error("The page could not reach TwistClip.");
    err.code = "offline";
    err.detail = String(cause?.message || cause);
    throw err;
  }

  const text = await res.text();

  let data = null;

  try { data = text ? JSON.parse(text) : null; } catch { data = { message: text }; }

  if (!res.ok) {

    const err = new Error(data?.message || `${res.status} ${res.statusText}`);

    err.code = data?.code;

    err.detail = data?.detail;

    // The PC removed this phone. The first page asks for a new code.
    if (err.code === "phone_not_paired") location.replace("/");

    throw err;

  }

  if (method === "POST" && path !== "/look") logo.started();

  return data;

}



const logo = createLogo({ api });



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

  alert: '<path d="M12 4 2.8 20h18.4L12 4z"/><path d="M12 10.5v4M12 17.3v.1"/>',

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

  user: '<circle cx="12" cy="8" r="3.6"/><path d="M5 20a7 7 0 0 1 14 0"/>',
  phone: '<rect x="7" y="3" width="10" height="18" rx="2.5"/><path d="M11 18h2"/>',

  plus: '<path d="M12 5v14M5 12h14"/>',
  pencil: '<path d="m4 20 1-4L16 5l3 3L8 19z"/><path d="m14 7 3 3"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 1.5"/>',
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
  power: '<path d="M12 3.500v8.500"/><path d="M7 6.300a8 8 0 1 0 10 0"/>',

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

  logo.check();

  try {

    const [caps, me] = await Promise.all([api("/capabilities"), api("/me")]);

    state.caps = caps;

    state.me = me;
    phone.settle();
    account.letter();

    const e = me.entitlements;


    document.getElementById("pill-plan").textContent = `Videos up to ${Math.round(e.max_input_seconds / 3600)} hours, exports up to ${e.max_output_height >= 2160 ? "4K" : `${e.max_output_height}p`}`;

    const engine = document.getElementById("pill-engine");

    engine.classList.toggle("off", !me.features?.url_import);

    engine.title = me.features?.url_import ? "Ready" : "The link downloader is missing. You can still upload files.";

  } catch (err) {

    toast(`Cannot reach the engine: ${err.message}`, true);

  }

  if (!phone.here()) api("/docs/url").then((r) => { state.docsUrl = r.url; }).catch(() => {});

  await refreshProjects();

  route();

  await window.twistclipOpening?.ready();
  // The tour and the key question are about the PC.
  if (phone.here()) return;
  const keysModalShown = guide.askForKeys();

  if (!keysModalShown) guide.start();
  // The tour and the key question come first. The message then waits for the next start.
  if (!keysModalShown && !document.getElementById("tour")) news.tell();

}



async function refreshProjects() {

  try {

    const data = await api("/projects");

    state.projects = data.items || [];

  } catch (err) {

    toast(err, true);

  }

}



function navTo(name) {

  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("on", a.dataset.nav === name));

}



function route() {

  if (state.es) { state.es.close(); state.es = null; }

  settings.stopLog();

  closeModal();

  document.querySelectorAll(".pop").forEach((n) => n.remove());

  const hash = location.hash.replace(/^#\/?/, "");

  const [head, id] = hash.split("/");



  // A new page starts at its top.

  if (state.lastPage !== hash) { state.lastPage = hash; document.querySelector(".main").scrollTop = 0; }

  // Music that is being tried out stops when its page is left.

  if (head !== "faceless" && state.faceless?.soundPreview) {

    state.faceless.soundPreview.audio?.pause();

    state.faceless.soundPreview = null;

  }

  const CRUMBS = {

    home: "Home", new: "Home", options: "Make clips", projects: "My projects",

    brand: "Brand style", library: "Asset library", settings: "Settings", logs: "Logs",

    faceless: "Faceless videos",

    health: "Health",

    agents: "Connect AI agents", phone: "Use on your phone", social: "Social profiles", project: "Project",

  };

  const crumb = document.getElementById("crumb");

  if (crumb) crumb.textContent = CRUMBS[head] || "Home";

  if (head === "project" && id) return loadProject(id);

  if (head === "options" && state.draft) return renderOptions(), navTo("");

  if (phone.blocks(head)) return navTo("");
  if (head === "settings") return settings.render(id || "overview");
  if (head === "logs") return settings.render("logs"), navTo("logs");

  if (head === "health") return settings.health(), navTo("health");

  if (head === "phone") return phone.render(), navTo("phone");
  if (head === "agents") return agents.render(), navTo("agents");
  if (head === "social") return projects.renderSocial(), navTo("social");

  if (head === "projects") return projects.renderList(), navTo("projects");

  if (head === "brand") return brand.render(), navTo("brand");

  if (head === "library") return projects.renderLibrary(), navTo("library");

  if (head === "faceless") return renderFaceless();

  if (head === "new") return renderHome(true), navTo("home");

  renderHome(false);

  navTo("home");

}



// The editor covers the page, so the browser's Back button has to close it first.

window.addEventListener("hashchange", (e) => {

  if (editor.isOpen()) {

    editor.close();

    if (editor.isOpen()) { history.pushState(null, "", e.oldURL); return; }

  }

  route();

});



// --------------------------------------------------------------------------

// home

// --------------------------------------------------------------------------



const PRESETS = [

  { id: "talking", name: "Talking head", opts: { crop_mode: "fill", clip_count: 4, ratio: "9:16" } },

  { id: "podcast", name: "Podcast", opts: { crop_mode: "fit", clip_count: 6, ratio: "9:16" } },

  { id: "tutorial", name: "Tutorial", opts: { crop_mode: "fill", clip_count: 6, ratio: "9:16" } },

  { id: "clean", name: "Clean audio", opts: { normalize_audio: true, min_duration_ms: 20000 } },

  { id: "long", name: "Longer clips", opts: { min_duration_ms: 60000, max_duration_ms: 180000, clip_count: 3 } },

];



const home = createHome({

  state, view, api, API, esc, mmss, ago, ic, presets: PRESETS, defaultOptions,

  uploadFile: async (file) => { await uploadFile(file); home.uploadEnded(); },

  autoEdit: (body) => startAutoEditProject(body),

  openDrive: (url) => { openDriveImport(); document.getElementById("drive-link").value = url; },

  openClip: (clip) => openEditor(clip),

});

const renderHome = (focus) => home.render(focus);



function openTools(anchor) {

  document.querySelectorAll(".pop").forEach((n) => n.remove());

  const rect = anchor.getBoundingClientRect();

  const width = 236;

  const height = 320;

  const left = Math.max(12, Math.min(window.innerWidth - width - 12, rect.right + 10));

  const below = rect.bottom + 8;

  const top = below + height > window.innerHeight ? Math.max(12, rect.top - height - 8) : below;

  const node = document.createElement("div");

  node.className = "pop menu";

  node.style.top = `${top}px`;

  node.style.left = `${left}px`;

  node.innerHTML = `

    ${account.menu()}

    <a href="#/settings">${ic("gear", 16)}Settings</a>

    <button type="button" data-action="tour-open">${ic("play", 16)}Quick tour</button>

    <button type="button" data-action="check">${ic("bolt", 16)}Test my AI setup</button>

    <a href="#/agents">${ic("plug", 16)}Connect AI agents</a>
    <a href="#/phone">${ic("phone", 16)}Use on your phone</a>

    <button type="button" data-action="settings">${ic("list", 16)}Set up and help</button>
    ${onThisComputer() ? `<button type="button" data-action="quit">${ic("power", 16)}Quit TwistClip</button>` : ""}`;

  document.body.appendChild(node);

  node.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => node.remove()));

  setTimeout(() => document.addEventListener("click", function off() {

    node.remove();

    document.removeEventListener("click", off);

  }), 0);

}



const tiktokPost = createTikTokPost({ api, esc });

const closed = createClosed({ api, confirmAction, toast });

const projects = createProjects({

  state, view, api, API, esc, mmss, ago, mb, ic, projectError,

  quietImages: home.quietImages, confirmAction, toast,

  uploadMany: runBatchUpload, reload: refreshProjects,

});



// --------------------------------------------------------------------------

// options step

// --------------------------------------------------------------------------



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

    normalize_audio: true, target_lufs: -14, source_range: null, spell_words: "",

    scorer: "auto", genre: "auto",

  };

}



const makeClips = createOptions({ state, view, api, API, esc, mmss, mb, ic, pick, langs: LANGS, create: () => createProject() });



function renderOptions() {

  makeClips.open();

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

    toast(err, true);

  } finally {

    state.busy = false;

  }

}



/** A phone sends a video in pieces, because its connection can drop. The computer itself sends it in one go. */
async function postVideo(file) {
  if (phone.here()) {
    let shown = 0;
    return sendVideo(api, file, (part) => {
      const now = Math.floor(part * 100);
      if (part < 1 && now >= shown + 5) toast(`Uploading ${file.name}, ${shown = now}%. Keep this page open.`);
    });
  }
  const fd = new FormData();
  fd.append("file", file, file.name);
  return api("/uploads", { method: "POST", form: fd });
}

async function uploadFile(file) {

  if (!file) return;

  if (state.busy) return;

  if (state.autoEdit) {

    state.busy = true;

    toast(`Uploading ${file.name} (${mb(file.size)})…`);

    try {

      const res = await postVideo(file);

      state.busy = false;

      await startAutoEditProject({ title: file.name.replace(/\.[^.]+$/, ""), source_id: res.source.id, analyse: false, options: defaultOptions() });

    } catch (err) {

      toast(err, true);

      state.busy = false;

    }

    return;

  }

  state.busy = true;

  toast(`Uploading ${file.name} (${mb(file.size)})…`);

  try {

    const res = await postVideo(file);

    state.draft = { source: res.source, title: file.name.replace(/\.[^.]+$/, ""), options: { ...(state.draft?.options || defaultOptions()), source_range: null }, preset: state.draft?.preset, mode: state.draft?.mode || "clips" };

    location.hash = "#/options";

  } catch (err) {

    toast(err, true);

  } finally {

    state.busy = false;

  }

}



async function uploadSource(file) {

  const res = await postVideo(file);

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

      if (status) status.textContent = "Starting…";

      const batch = await api("/projects/batch", { method: "POST", body: { items, analyse: true } });

      if (status) status.textContent = `${batch.count} project${batch.count === 1 ? "" : "s"} started${failed.length ? `, ${failed.length} could not be uploaded` : ""}.`;


      await refreshProjects();

    } else if (status) {

      status.textContent = "Nothing was uploaded.";

    }

    if (failed.length) parts.push(`<div class="hint bad" style="margin-top:6px">${failed.map(esc).join("<br>")}</div>`);

    if (jobsBox) jobsBox.innerHTML = parts.join("");

  } catch (err) {

    toast(err, true);

    if (status) status.textContent = err.message;

  } finally {

    state.busy = false;

    if (btn) { btn.disabled = false; btn.textContent = "Upload and make clips"; }

    const input = document.getElementById("batchFiles");

    if (input) input.value = "";

    const count = document.getElementById("batchFileCount");

    if (count) count.textContent = "Choose files";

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

    toast(err, true);

    btn.disabled = false;

    makeClips.refresh();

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

    else projects.renderProject(project);

    refreshProjects();

    if (active) watch(active);

  } catch (err) {

    toast(err, true);

    location.hash = "#/home";

  }

}



const progress = createProgress({ state, view, api, esc, mmss, ic, API });

function renderProcessing(project, job) {
  progress.open(project, job);
}

function watch(job) {

  if (state.es) state.es.close();

  const es = new EventSource(`${API}/jobs/${job.id}/events`);

  state.es = es;

  es.addEventListener("progress", (event) => {

    const d = JSON.parse(event.data);

    progress.update(d.progress, d.message, d.stage, "running");

  });

  es.addEventListener("done", (event) => {

    const d = JSON.parse(event.data);

    es.close();

    state.es = null;

    progress.update(d.progress, d.message, d.status || "done", d.status || "done");

    if (d.status !== "failed") (job.kind === "publish" && d.status !== "cancelled" ? postedNote(job) : Promise.resolve(d.status === "cancelled" ? "Stopped." : "Done.")).then((said) => toast(said));

    if (state.project) loadProject(state.project.id).then(() => {
      // The reason is shown on the page. This is only for a failure that left none.
      if (d.status === "failed" && !state.project?.error) toast({ code: "internal", message: d.message }, true);
    });

  });

  es.addEventListener("error", () => { es.close(); state.es = null; });

}



function projectError(project) {
  const failed = (project.jobs || []).find((j) => j.status === "failed" || j.status === "cancelled");
  return errorCard(project.error, `<button class="btn small" data-action="${failed ? "retry-job" : "reanalyse"}" data-job="${esc(failed?.id || "")}">Try again</button>`);
}

// --------------------------------------------------------------------------

// editor overlay

// --------------------------------------------------------------------------



const editor = createEditor({
  api, API, esc, ic, toast, confirmAction, openExport,
  caps: () => state.caps,
  source: () => state.project?.source,
  otherClips: (id) => (state.project?.clips || []).filter((c) => c.id !== id),
  onSaved: (clip) => {
    const clips = state.project?.clips || [];
    const i = clips.findIndex((c) => c.id === clip.id);
    if (i >= 0) clips[i] = clip;
  },
  onClosed: (changed) => {
    if (changed && state.project && location.hash.startsWith(`#/project/${state.project.id}`)) projects.renderProject(state.project);
  },
});

const openEditor = (clip) => editor.open(clip);

function openTimeline() {

  const project = state.project;

  if (!project) return;

  const clips = project.clips || [];

  const rows = clips.map((c, i) => {

    const dur = (c.duration_ms || 0) / 1000;

    return `<div class="tlrow" data-tl-row data-id="${esc(c.id)}" draggable="false">

      <span class="tlgrip" title="Drag to move" draggable="true" data-tl-grip>⠿</span>

      <span class="tl-no">${i + 1}</span>

      <div style="flex:1;min-width:0"><div style="font-weight:600;color:var(--fg)">${esc(c.title || "Clip")}</div>

      <div class="hint">${mmss(c.start_ms)} to ${mmss(c.end_ms)}, ${dur.toFixed(1)} seconds</div></div>

      <span class="hint" style="display:flex;align-items:center;gap:3px;white-space:nowrap">at

        <input type="number" data-tl-at value="${(dur / 2).toFixed(1)}" min="0.5" max="${Math.max(0.6, dur - 0.5).toFixed(1)}" step="0.1" inputmode="decimal"

          aria-label="Split time inside this clip, in seconds"

          class="tl-at">s</span>

      <button class="btn small ghost" data-action="tl-split" data-id="${esc(c.id)}">Split</button>

    </div>`;

  }).join("");

  drawer(`<h2>Reorder and split</h2>

    <div class="sub">Drag the clips into the order you want, then join them into one video. Split cuts a clip in two at the time you type.</div>

    <div style="margin-bottom:12px" data-tl-list>${rows || '<div class="hint">No clips yet.</div>'}</div>

    <div class="rowtog"><button class="btn primary" data-action="tl-join">Join in this order</button>

    <button class="btn ghost" data-action="close-drawer">Close</button></div>

    <div class="hint" style="margin-top:14px">The time is counted in seconds from the start of that clip.</div>`);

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

      } catch (err) { toast(err, true); }

    });

  });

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

    <div class="modal ex" role="dialog" aria-modal="true" aria-labelledby="ex-t">

      <h2 id="ex-t">Export ${clipIds.length ? `${clipIds.length} clip${clipIds.length === 1 ? "" : "s"}` : "all clips"}</h2>

      <div class="sub">Choose how sharp the video should be. Bigger videos take longer and use more space.</div>

      <div class="ex-row"><div class="ex-pic" id="export-pic" aria-hidden="true"></div><div class="ex-list" role="group" aria-label="Size">

        ${options.map((n) => `<button type="button" class="res ${n === state.exporting.short_side ? "on" : ""}" aria-pressed="${n === state.exporting.short_side}" data-res="${n}"><b>${n === 2160 ? "4K" : `${n}p`}</b><span>${n >= 2160 ? "Biggest file" : n > 1080 ? "Extra sharp" : n === 1080 ? "Best for most posts" : n === 720 ? "Fine on a phone" : "Small file"}</span></button>`).join("")}

      </div></div>

      <div class="ex-size" id="export-matrix" aria-live="polite"></div>

      <div class="foot">

        <button class="btn ghost" data-action="close-modal">Cancel</button>

        <button class="btn primary" data-action="do-export">Export</button>

      </div>

    </div>

  </div>`;

  paintMatrix();

}



function paintMatrix() {

  const m = document.getElementById("export-matrix");

  if (!m || !state.exporting) return;

  const h = state.exporting.short_side;

  // The number is the short side: 1080p tall video is 1080×1920.

  const only = state.exporting.clipIds.length === 1 ? state.project?.clips?.find((c) => c.id === state.exporting.clipIds[0]) : null;

  const ratio = only?.state?.ratio || state.project?.options?.ratio || "9:16";

  const [a, b] = ratio.split(":").map(Number);

  const even = (n) => Math.round(n / 2) * 2;

  const [w, tall] = a <= b ? [h, even((h * b) / a)] : [even((h * a) / b), h];

  m.textContent = `The video will be ${w} × ${tall} pixels. If nothing changed since your last export, you get the same file straight away.`;

  const pic = document.getElementById("export-pic");

  const poster = state.project?.clips?.find((c) => !state.exporting.clipIds.length || state.exporting.clipIds.includes(c.id));

  // A bigger size is drawn bigger.
  const most = Math.max(...[...document.querySelectorAll("[data-res]")].map((x) => Number(x.dataset.res)));

  const k = (156 / Math.max(w, tall)) * (0.45 + 0.55 * (h / most));

  if (pic) pic.innerHTML = `<i style="width:${Math.round(w * k)}px;height:${Math.round(tall * k)}px">${poster ? `<img src="${API}/clips/${esc(poster.id)}/poster" alt="">` : ""}</i>`;

}



function publishSettingsFields(integration) {

  const t = (integration.type || "").toLowerCase();

  const id = integration.id;

  if (t === "youtube") {

    return `

      <div class="card" style="margin:8px 0">

        <div class="hint" style="margin-bottom:6px"><b>${esc(integration.name || id)}</b> on YouTube</div>

        <label class="field"><span>Title</span><input id="pub-yt-title-${esc(id)}" value="" placeholder="Leave empty to use the video's name"></label>

        <label class="field"><span>Privacy</span><select id="pub-yt-type-${esc(id)}"><option value="public">Public</option><option value="unlisted">Unlisted</option><option value="private">Private</option></select></label>

        <label class="field"><span>Tags (comma separated)</span><input id="pub-yt-tags-${esc(id)}" placeholder="tech, clips"></label>

      </div>`;

  }

  return tiktokPost.card(integration);

}

function renderPublishSettings() {

  const box = document.getElementById("pub-settings");

  if (!box) return;

  const checked = [...document.querySelectorAll("#pub-accounts input:checked")].map((x) => x.value);

  const ints = state.publishIntegrations || [];

  // Leave the other cards alone, so nothing typed there is lost.
  for (const el of [...box.children]) if (!checked.includes(el.dataset.account)) el.remove();
  for (const id of checked) {
    const integration = ints.find((i) => i.id === id);
    if (!integration || [...box.children].some((el) => el.dataset.account === id)) continue;
    const el = document.createElement("div");
    el.dataset.account = id;
    el.innerHTML = publishSettingsFields(integration);
    box.append(el);
    if (integration.type === "tiktok") tiktokPost.open(integration, state.publishClip);
  }

  tiktokPost.refresh();

}



async function openPublish(clipId) {

  const root = document.getElementById("modal-root");

  root.innerHTML = `<div class="modal-back"><div class="modal"><h2>Post this video</h2><div class="sub">Loading accounts…</div></div></div>`;

  let integrations = [];

  try {

    const data = await api("/social/accounts");

    integrations = data.items || [];

  } catch (err) {

    root.innerHTML = `<div class="modal-back"><div class="modal"><h2>Post this video</h2><div class="sub">${esc(err.message)}</div><div class="foot"><button class="btn ghost" data-action="close-modal">Close</button></div></div></div>`;

    return;

  }

    if (!integrations.length) {
    root.innerHTML = `<div class="modal-back"><div class="modal"><h2>Connect your accounts first</h2><div class="sub">Connect YouTube or TikTok once, then every finished video can be posted from here.</div><div class="foot"><button class="btn ghost" data-action="close-modal">Not now</button><a class="btn primary" href="#/social">Connect an account</a></div></div></div>`;
    return;
  }

  state.publishIntegrations = integrations;

  state.publishClip = clipId;

  const now = new Date();

  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

  root.innerHTML = `<div class="modal-back"><div class="modal">

    <h2>Post this video</h2>

    <div class="sub">Choose the accounts, write the text, and post it now or later.</div>

    <label class="field"><span>Accounts</span><div id="pub-accounts" class="rowtog" style="flex-wrap:wrap">${integrations.map((i) => `<label style="display:inline-flex;align-items:center;gap:6px;margin:4px"><input type="checkbox" value="${esc(i.id)}" data-type="${esc(i.type || "")}"> ${esc(i.name || i.id)} (${esc({ youtube: "YouTube", tiktok: "TikTok" }[i.type] || i.type || "")})</label>`).join("")}</div></label>

    <div id="pub-settings"></div>

    <label class="field"><span>Text</span><textarea id="pub-text" rows="3" style="width:100%"></textarea></label>

    <label class="field"><span>When</span><select id="pub-type"><option value="schedule">At the time below</option><option value="now">Now</option><option value="draft">Keep it as a private draft</option></select></label>

    <label class="field"><span>Date and time</span><input id="pub-date" type="datetime-local" value="${esc(local)}"></label>

    <div class="hint" id="pub-why" role="status"></div>

    <div class="foot">

      <button class="btn ghost" data-action="close-modal">Cancel</button>

      <button class="btn primary" data-action="do-publish" data-clip="${esc(clipId)}">Post</button>

    </div>

  </div></div>`;

  document.getElementById("pub-accounts").addEventListener("change", renderPublishSettings);

  const box = root.querySelector(".modal");
  box.addEventListener("change", (event) => {
    if (event.target.name === "tt-way") tiktokPost.open(integrations.find((i) => i.type === "tiktok"), clipId);
    else tiktokPost.refresh();
  });
  box.addEventListener("input", () => tiktokPost.refresh());

  fillPublishText(clipId);

}



async function fillPublishText(clipId) {

  try {

    const clip = await api(`/clips/${clipId}`);

    const box = document.getElementById("pub-text");

    if (box && !box.value && clip.post) box.value = postAsText(clip.post);

  } catch (e) { /* the box can be filled in by hand */ }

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
    }
    if (t === "tiktok") Object.assign(settings, tiktokPost.collect());

    out[id] = settings;
  }
  return out;
}



/** What is left to do after a post, such as opening the TikTok inbox. */
async function postedNote(job) {
  const done = await api(`/jobs/${job.id}`).catch(() => null);
  return (done?.result?.direct || []).map((d) => d.note).join(" ") || "Posted.";
}

/** Say how a post went when no project is open to show it. */
function followPost(job) {
  const es = new EventSource(`${API}/jobs/${job.id}/events`);
  es.addEventListener("done", (event) => {
    const d = JSON.parse(event.data);
    es.close();
    if (d.status === "failed") toast({ code: "publish_refused", message: d.message }, true);
    else if (d.status === "cancelled") toast("Stopped.");
    else postedNote(job).then((said) => toast(said));
  });
  es.addEventListener("error", () => es.close());
}

async function doPublish(clipId) {

  const ids = [...document.querySelectorAll("#pub-accounts input:checked")].map((x) => x.value);

  if (!ids.length) { toast("Pick at least one account.", true); return; }

  const why = tiktokPost.problem();

  if (why) { toast(why, true); return; }

  const content = document.getElementById("pub-text").value;

  const type = document.getElementById("pub-type").value;

  const dateVal = document.getElementById("pub-date").value;

  const date = dateVal ? new Date(dateVal).toISOString() : null;

  const integration_settings = collectPublishSettings();

  tiktokPost.remember();

  closeModal();

  try {

    const job = await api("/social/publish", { method: "POST", body: { clip_id: clipId, integration_ids: ids, content, type, date, integration_settings } });

    toast("Posting it now. You can carry on.");

    if (state.project) { state.project.jobs = [job, ...(state.project.jobs || [])]; watch(job); }
    else followPost(job);

  } catch (err) {

    toast(err, true);

  }

}



function openDriveImport() {

  const root = document.getElementById("modal-root");

  root.innerHTML = `<div class="modal-back"><div class="modal">

    <h2>Import from Google Drive</h2>

    <div class="sub">In Google Drive, share the video with “Anyone with the link”. Then paste the link here.</div>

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

    <div class="sub">Paste a live stream page or stream link. TwistClip records it from now on, then finds the clips.</div>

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

  beginSourceImport({ url, title: `Live stream, ${minutes} minutes`, live_seconds: minutes * 60 });

}



function beginSourceImport({ url, title, live_seconds }) {

  closeModal();

  if (state.autoEdit) {

    startAutoEditProject({ title, url, analyse: false, options: defaultOptions(), live_seconds });

    return;

  }

  state.draft = { url, title, options: { ...(state.draft?.options || defaultOptions()), source_range: null }, preset: state.draft?.preset, live_seconds, mode: state.draft?.mode || "clips" };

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
}


function postAsText(post) {

  return [post?.description, (post?.hashtags || []).map((t) => `#${t}`).join(" ")].filter(Boolean).join("\n\n");

}



function rememberPost(clipId, post) {

  const clip = state.project?.clips?.find((c) => c.id === clipId);

  if (!clip) return;

  clip.post = post.description || post.hashtags.length ? post : null;

  document.querySelectorAll(`[data-action="post-text"][data-clip="${clipId}"]`).forEach((b) => { b.innerHTML = `${ic("copy", 13)}${clip.post ? "Post text" : "Write post"}`; });

}



async function showPostText(clipId) {

  const root = document.getElementById("modal-root");

  const clip = state.project?.clips?.find((c) => c.id === clipId);

  if (!root || !clip) return;

  root.innerHTML = `<div class="modal-back"><div class="modal" style="max-width:560px" role="dialog" aria-modal="true" aria-label="Post text">

    <h2>Post text</h2>

    <div class="sub" style="margin:4px 0 12px">${esc(clip.title || "Untitled clip")}</div>

    <div class="field"><label for="pt-desc">Description</label><textarea id="pt-desc" rows="4" maxlength="600" style="width:100%"></textarea></div>

    <div class="field"><label for="pt-tags">Hashtags</label><textarea id="pt-tags" rows="2" style="width:100%"></textarea></div>

    <div class="hint" id="pt-status" role="status" style="min-height:20px"></div>

    <div class="foot">

      <button class="btn ghost" type="button" data-action="close-modal">Close</button>

      <button class="btn" type="button" id="pt-write"></button>

      <button class="btn" type="button" id="pt-save">Save</button>

      <button class="btn primary" type="button" id="pt-copy">${ic("copy", 14)}Copy</button>

    </div></div></div>`;

  const desc = document.getElementById("pt-desc");

  const tags = document.getElementById("pt-tags");

  const status = document.getElementById("pt-status");

  const writeBtn = document.getElementById("pt-write");

  const buttons = [writeBtn, document.getElementById("pt-save"), document.getElementById("pt-copy")];

  const fill = (post) => {

    desc.value = post?.description || "";

    tags.value = (post?.hashtags || []).map((t) => `#${t}`).join(" ");

    writeBtn.innerHTML = `${ic("sparkles", 14)}${post ? "Write again" : "Write with AI"}`;

  };

  const run = async (busyText, request, doneText) => {

    buttons.forEach((b) => { b.disabled = true; });

    status.innerHTML = `<span class="inline-load"><span class="spinner sm"></span>${esc(busyText)}</span>`;

    let post = null;

    try {

      post = await request();

      rememberPost(clipId, post);

      if (desc.isConnected) { fill(clip.post); status.textContent = doneText; }

    } catch (err) {

      if (status.isConnected) status.innerHTML = `${esc(err.message)}${err.code === "llm_not_configured" ? ` <a href="#/settings/ai" data-action="close-modal">Open AI setup</a>` : ""}`;

    }

    buttons.forEach((b) => { b.disabled = false; });

    return post;

  };

  const write = (fresh) => run("Writing… this can take a minute.", () => api(`/clips/${clipId}/post`, { method: "POST", body: { fresh } }), "Saved with this clip. Read it before you post.");

  const save = () => run("Saving…", () => api(`/clips/${clipId}/post`, { method: "PUT", body: { description: desc.value, hashtags: tags.value } }), "Saved.");

  writeBtn.addEventListener("click", () => write(!!clip.post));

  document.getElementById("pt-save").addEventListener("click", save);

  document.getElementById("pt-copy").addEventListener("click", async () => {

    const post = await save();

    if (!post) return;

    const text = postAsText(post);

    if (text) await copyText(text);

    else status.textContent = "There is nothing to copy yet.";

  });

  fill(clip.post);

  if (!clip.post) write(false);

}



async function writeAllPosts(button) {

  const project = state.project;

  const chosen = (project?.clips || []).filter((c) => !state.picked.size || state.picked.has(c.id));

  const todo = chosen.filter((c) => !c.post);

  if (!todo.length) { toast("These clips already have post text. Open one to write it again."); return; }

  button.disabled = true;

  let done = 0;

  let failed = 0;

  // One at a time: free models refuse several requests at once.
  for (const clip of todo) {

    button.textContent = `Writing ${done + failed + 1} of ${todo.length}…`;

    try {

      rememberPost(clip.id, await api(`/clips/${clip.id}/post`, { method: "POST", body: {} }));

      done += 1;

    } catch (err) {

      failed += 1;

      if (err.code === "llm_not_configured") { toast(err, true); break; }

    }

    if (state.project?.id !== project.id) break;

  }

  if (done) toast(`Post text written for ${done} clip${done === 1 ? "" : "s"}.${failed ? ` ${failed} did not work; try those again.` : ""}`, !!failed);

  else if (failed) toast("The AI could not write the post text. Try again in a minute.", true);

  button.disabled = false;

  button.textContent = state.picked.size ? "Write posts for selected" : "Write posts for all";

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

    toast(err, true);

    return;

  }

  const says = { Hook: "Does the first line make people stay?", Flow: "Is it easy to follow from start to end?", Value: "Do people learn or feel something?", Trend: "Is it the kind of clip people share?" };

  const names = { Hook: "Opening" };

  const axes = (data.axes || []).map((a) => `<li><b>${esc(names[a.label] || a.label)}</b><span>${esc(says[a.label] || "")}</span><strong>${a.value.toFixed(0)}</strong><i><em style="width:${Math.max(0, Math.min(100, a.value))}%"></em></i></li>`).join("");

  const secs = Math.round((data.duration_ms || 0) / 1000);

  const rank = data.rank ? (data.rank === 1 ? "The best" : `Number ${data.rank}`) + ` of ${data.total_clips} clips, ${secs} seconds long.` : `${secs} seconds long.`;

  root.innerHTML = `<div class="modal-back" data-explain="backdrop"><div class="modal wy" role="dialog" aria-modal="true" aria-labelledby="wy-t">

    <h2 id="wy-t">Why this clip was picked</h2>

    <p class="sub">${esc(data.title || "Untitled clip")}</p>

    <div class="wy-top"><strong>${Math.round(data.score)}</strong><p>out of 100. ${rank} ${esc(data.rationale || "It was the strongest part of this stretch.")}</p></div>

    <ul class="wy-axes">${axes}</ul>

    ${data.transcript ? `<details><summary>What is said in it (${data.word_count} words)</summary><p>${esc(data.transcript)}</p></details>` : ""}

    <div class="foot"><button class="btn" data-action="close-modal">Close</button></div>

  </div></div>`;



  root.querySelector(".foot .btn").focus();

  const backdrop = root.querySelector("[data-explain='backdrop']");

  backdrop?.addEventListener("click", (event) => { if (event.target === backdrop) closeModal(); });

  const onKey = (event) => { if (event.key === "Escape") { document.removeEventListener("keydown", onKey); closeModal(); } };

  document.addEventListener("keydown", onKey);

}


function confirmAction(message, { title = "Are you sure?", yes = "Delete" } = {}) {

  return new Promise((resolve) => {

    const root = document.getElementById("modal-root");

    if (!root) { resolve(window.confirm(message)); return; }

    root.innerHTML = `<div class="modal-back" data-confirm="backdrop"><div class="modal" style="max-width:420px" role="dialog" aria-modal="true">

      <h2>${esc(title)}</h2>

      <p class="sub" style="margin:8px 0 18px">${esc(message)}</p>

      <div style="display:flex;gap:10px;justify-content:flex-end">

        <button class="btn ghost" data-confirm="cancel">Cancel</button>

        <button class="btn primary ${yes === "Delete" ? "danger" : ""}" data-confirm="ok">${esc(yes)}</button>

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



// --------------------------------------------------------------------------

// brand + library

// --------------------------------------------------------------------------



const brand = createBrand({ state, view, api, API, esc, ic, toast });



// diagnostics + help

// --------------------------------------------------------------------------



function drawer(html, labelledBy = "") {

  const root = document.getElementById("drawer-root");

  const back = document.activeElement;

  root.innerHTML = `<div class="drawer-back open" data-action="close-drawer"></div><aside class="drawer open" role="dialog" aria-modal="true" ${labelledBy ? `aria-labelledby="${labelledBy}"` : `aria-label="Panel"`} tabindex="-1">${html}</aside>`;

  root.querySelector(".drawer").focus({ preventScroll: true });

  const onKey = (e) => {

    if (!root.innerHTML) { document.removeEventListener("keydown", onKey); return; }

    if (e.key !== "Escape" || document.getElementById("modal-root").innerHTML) return;

    root.innerHTML = "";

    document.removeEventListener("keydown", onKey);

    if (back?.isConnected) back.focus({ preventScroll: true });

  };

  document.addEventListener("keydown", onKey);

}



// --------------------------------------------------------------------------

// settings & live log

// --------------------------------------------------------------------------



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
// faceless studio: guided video wizard + quick image studio
// --------------------------------------------------------------------------

const FACELESS_DEFAULT_PROMPT = "faceless person silhouette, no face, cinematic lighting, high quality";
const FACELESS_DRAFT_KEY = "twistclip.facelessDraft";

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
      ready: { pictures: [], voice: "", ffmpeg: true },
      social: { available: false },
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

function facelessRatio(id) {
  return IMAGE_RATIOS.find((r) => r.id === id) || IMAGE_RATIOS[0];
}

function facelessPageActive() {
  return location.hash.replace(/^#\/?/, "").split("/")[0] === "faceless";
}

const facelessView = createFacelessView({ state, esc, ic, mmss, mb, ago });

const { canCreate: facelessCanCreate, stageLabel: facelessStageLabel, imagePreviewHtml: facelessImagePreviewHtml, galleryHtml: facelessGalleryHtml } = facelessView;



function facelessPaintProgress() {

  const st = facelessState();

  const job = st.activeJob;

  if (!job) return;

  const box = document.getElementById("faceless-progress");

  if (box) box.innerHTML = facelessView.progressHtml(st);

  const pct = Math.max(4, Math.min(100, Math.round((Number(job.progress) || 0) * 100)));

  document.querySelectorAll(`[data-fl-job-bar="${job.id}"]`).forEach((el) => { el.style.width = `${pct}%`; });

}



function facelessPaintPreview() {

  facelessView.touch(facelessState());

}



function facelessPaintPage(opts = {}) {

  if (!document.getElementById("view")) return;

  const st = facelessState();

  const main = document.querySelector(".main");

  const keep = main ? main.scrollTop : 0;

  // The page is drawn again after each choice, so put the keyboard back where it was.

  const at = document.activeElement?.closest?.("#faceless-root [data-action]");

  const same = at ? `[data-action="${at.dataset.action}"]${["value", "tab", "ratio"].filter((k) => at.dataset[k] !== undefined).map((k) => `[data-${k}="${CSS.escape(at.dataset[k])}"]`).join("")}` : "";

  view().innerHTML = facelessView.viewHtml(st);

  facelessAttachInputs();

  if (st.tab !== "image") facelessView.play(facelessState);

  if (opts.scroll === "flow") {

    document.querySelector("#faceless-step-body h2")?.focus({ preventScroll: true });

    const flow = document.getElementById("faceless-flow");

    if (main && flow && flow.getBoundingClientRect().top < main.getBoundingClientRect().top) flow.scrollIntoView({ block: "start" });

    else if (main) main.scrollTop = keep;

  } else {

    if (same) document.querySelector(`#faceless-root ${same}`)?.focus({ preventScroll: true });

    if (opts.scroll === "result") document.getElementById("faceless-result")?.scrollIntoView({ behavior: "smooth", block: "center" });

    else if (main) main.scrollTop = keep;

  }

  if (st.tab === "wizard" && Number(st.step) === 6 && (st.spec.schedule_mode || "draft") !== "draft" && st.social?.available && !st.integrationsLoaded) {

    facelessLoadIntegrations();

  }

}



/** Only the ideas are drawn again, so somebody who is typing a topic is not disturbed. */
function facelessPaintIdeas() {
  const box = document.getElementById("fv-need");
  if (!box) return;
  const at = document.activeElement?.closest?.("#fv-need [data-action]");
  box.innerHTML = facelessView.ideasHtml(facelessState());
  if (!at) return;
  const value = at.dataset.value === undefined ? "" : `[data-value="${CSS.escape(at.dataset.value)}"]`;
  box.querySelector(`[data-action="${at.dataset.action}"]${value}`)?.focus({ preventScroll: true });
}

async function facelessWriteIdeas() {
  const st = facelessState();
  if (st.ideasBusy) return;
  const kind = st.ideaKind || "mix";
  const body = { kind, about: facelessView.ownTopic(st), language: st.spec.language, avoid: facelessView.ideas(st) };
  st.ideasBusy = true;
  facelessPaintIdeas();
  try {
    st.ideasNew = { ...await api("/faceless/ideas", { method: "POST", body }), about: body.about };
  } catch (err) {
    toast(err, true);
  }
  st.ideasBusy = false;
  facelessPaintIdeas();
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
        toast(err, true);
      }
      facelessPaintPage();
    });
  }
  const prompt = document.getElementById("faceless-studio-prompt");
  if (prompt) prompt.addEventListener("input", () => { facelessState().image.prompt = prompt.value; });
  const model = document.getElementById("faceless-studio-model");
  if (model) model.addEventListener("input", () => { facelessState().image.model = model.value; });
}

async function facelessLoadIntegrations() {
  const st = facelessState();
  if (st.integrationsLoaded || st.integrationsLoading || phone.here()) return;
  st.integrationsLoading = true;
  try {
    const data = await api("/social/accounts");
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

  facelessPaintPreview();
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
    [cat, vids, s] = await Promise.all([api("/faceless/catalog"), api("/faceless/videos?limit=12"), phone.here() ? {} : api("/settings")]);
  } catch (err) {
    st.error = err.message;
    if (facelessPageActive()) {
      facelessPaintPage();
      toast(err, true);
    } else {
      view().innerHTML = `<div class="page"><div class="card alert">${esc(err.message)}</div></div>`;
    }
    return;
  }
  if (location.hash.replace(/^#\/?/, "").split("/")[0] !== "faceless") return;
  st.catalog = cat;
  st.ready = cat.ready || { pictures: [], voice: "", ffmpeg: true };
  st.social = cat.social || { available: false };
  st.videos = vids.items || [];
  st.error = "";
  const modelDefault = s.keys?.pollinations_model?.value || "flux";
  if (!st.image.model) st.image.model = modelDefault;
  if (st.ready.pictures?.length) {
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



const setup = createSetup({

  state, api, esc, ic, toast,

  paintSpeechInstall: (st) => paintSpeechInstall(st), startSpeechPoll: () => startSpeechPoll(),

});



const account = createAccount({ state, api, esc, ic, toast });
const news = createNews({ api, esc, ic });
const settings = createSettings({ view, api, API, esc, ic, mb, ago, toast, copyText, confirmAction, setup, account, news, quietImages: home.quietImages, loader: settingsLoader, nav: navTo });

const agents = createAgents({ state, view, api, API, esc, ic });
const phone = createPhone({ state, view, api, esc, ic, ago, toast });

const guide = createGuide({ state, api, esc, ic, toast, drawer, closeModal });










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


        <b>Setting up speech on this computer</b>

        <span class="ai-inst-sub">You only do this once. You can keep using TwistClip while it works.</span>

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

      <summary><span>Show the details</span><span class="ai-inst-lines">0 lines</span></summary>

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

        b.innerHTML = `${ic("check", 14)} Installed`;

        b.dataset.speechPhase = "installed";

      }

    });

    const took = st.started_at && st.finished_at ? Math.max(0, Math.round((st.finished_at - st.started_at) / 1000)) : 0;

    box.innerHTML = `<div class="ai-inst-result" role="status" aria-live="polite">

      <span class="ai-inst-result-orb">${ic("check", 16)}</span>

      <div class="ai-inst-result-copy">

        <b>Speech on this computer is ready</b>

        <span class="hint">${esc(st.detail || "faster-whisper is installed on this computer.")}${took ? ` Finished in ${took}s.` : ""}</span>

      </div>

    </div>`;

    return;

  }

  if (st.state === "failed") {

    buttons.forEach((b) => {

      b.disabled = false;

      if (b.dataset.speechPhase !== "failed") {

        b.innerHTML = `${ic("refresh", 14)} Try again`;

        b.dataset.speechPhase = "failed";

      }

    });

    box.innerHTML = `<div class="ai-installer ai-failed" role="alert">

      <div class="ai-inst-head">

        <span class="ai-inst-orb fail">${ic("close", 17)}</span>

        <div class="ai-inst-title">


          <b>Speech was not installed</b>

          <span class="ai-inst-sub">${esc(st.detail || "Installing faster-whisper failed.")}</span>

        </div>

      </div>

      ${logText ? `<details class="ai-inst-details" open>

        <summary><span>Show the details</span><span class="ai-inst-lines">${allLines.length} line${allLines.length === 1 ? "" : "s"}</span></summary>

        <pre class="ai-inst-log">${esc(logText)}</pre>

      </details>` : ""}

    </div>`;

    return;

  }

  buttons.forEach((b) => {

    b.disabled = false;

    if (b.dataset.speechPhase !== "idle") {

      b.innerHTML = `${ic("download", 14)} Install it here`;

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

    catch (err) { stopSpeechPoll(); toast(err, true); return; }

    paintSpeechInstall(st);

    if (st.running) { speechPollTimer = setTimeout(tick, 1000); return; }

    stopSpeechPoll();

    if (st.installed) {

      toast("Speech on this computer is ready.");


      settings.paint();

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

      toast(snap.detail || "It is already installed.");

    } else {

      toast(snap.detail || "The install did not start.", true);

    }

  } catch (err) {

    buttons.forEach((b, i) => restoreButton(b, olds[i]));

    toast(err, true);

  }

}

// ----- live log -----



// ----- test my AI setup -----



const CHECK_STEPS = [

  { id: "tools", label: "Video tools", hint: "Cut the clips and draw the captions." },

  { id: "speech", label: "Hearing what is said", hint: "Turns the speech in your video into words." },

  { id: "model", label: "Choosing the best moments", hint: "Uses your AI models, from the top of your list." },

  { id: "disk", label: "Space on this disk", hint: "Finished videos need room." },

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

        ${step.id === "speech" && r && (r.warn || !r.ok) ? `<div style="margin-top:10px"><button class="btn small" type="button" id="speech-install-btn" data-action="speech-install">Install it here</button><div id="speech-install-status" class="hint" style="margin-top:6px"></div></div>` : ""}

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

      <div class="sub">This tries out everything a clip needs. It takes a few seconds.</div>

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

    toast(err, true);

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

      case "diag": guide.details(); return;

      case "settings": guide.help(); return;

      case "quit": closed.quit(); return;

      case "open-docs": {

        try {

          const r = await api("/docs/url");

          state.docsUrl = r.url;

          window.open(r.url, "_blank", "noopener");

        } catch (err) { toast(err, true); }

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
        agents.paintClients();
        return;
      }
      case "mcp-reload": agents.load(); return;

      case "refresh-settings": settings.paint(); return;

      case "settings-logs": location.hash = "#/settings/logs"; return;

      case "settings-delete": {

        const id = target.dataset.id;

        if (!id || !(await confirmAction(`Its clips and finished videos are deleted too. This cannot be undone.`, { title: `Delete ${target.dataset.title || "this project"}?` }))) return;

        try {

          await api(`/projects/${id}`, { method: "DELETE" });

          toast("Deleted.");

          await refreshProjects();

          settings.paint();

        } catch (err) { toast(err, true); }

        return;

      }

      case "close-drawer": document.getElementById("drawer-root").innerHTML = ""; return;

      case "close-modal": closeModal(); return;
      case "post-text": showPostText(target.dataset.clip); return;

      case "bulk-post-text": writeAllPosts(target); return;

      case "explain-clip": {
        const id = target.dataset.clip || clip?.id;
        if (id) showExplain(id);
        return;
      }
      case "mode-clip": home.setMode(false); return;
      case "mode-auto": home.setMode(true); return;

      case "home-clip": await home.editClip(target.dataset.project, target.dataset.clip); return;
      case "keys-not-now": localStorage.setItem("twistclip.keysModalDismissed", "1"); closeModal(); guide.start(); return;
      case "keys-open-settings": closeModal(); location.hash = "#/settings/ai"; return;
      case "keys-tour": localStorage.setItem("twistclip.keysModalDismissed", "1"); closeModal(); guide.start(true); return;
      case "tour-open": {
        document.getElementById("drawer-root").innerHTML = "";
        document.querySelectorAll(".pop").forEach((n) => n.remove());
        guide.start(true);
        return;
      }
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
        const idea = target.dataset.value;
        if (!idea) return;
        st.spec.topic = idea;
        st.ideaPicked = idea;
        facelessSaveDraft(st);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-idea-kind":
        facelessState().ideaKind = target.dataset.value;
        facelessPaintIdeas();
        return;
      case "faceless-idea-more": {
        const st = facelessState();
        // From the AI's ideas back to the list, or on to the next few.
        if (st.ideasNew) st.ideasNew = null;
        st.ideaPage = (st.ideaPage || 0) + 1;
        facelessPaintIdeas();
        return;
      }
      case "faceless-idea-write": return facelessWriteIdeas();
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
        if (jobActive(st.activeJob)) { toast("A video is already rendering — wait for it to finish.", true); return; }
        const topic = (st.spec.topic || "").trim();
        if (!topic) {
          st.step = 0;
          st.tab = "wizard";
          facelessPaintPage({ scroll: "flow" });
          toast("Pick a topic first.", true);
          return;
        }
        if (!st.ready?.pictures?.length) { toast("Add an AI that draws pictures in AI setup first.", true); return; }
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
          toast(err, true);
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
        if (target.dataset.sure !== "1") {

          target.dataset.sure = "1";

          target.textContent = "Delete it?";

          return;

        }

        try {
          await api(`/faceless/videos/${encodeURIComponent(id)}`, { method: "DELETE" });
          st.videos = (st.videos || []).filter((v) => v.id !== id);
          if (st.activeVideoId === id) st.activeVideoId = null;
          if (row.job && st.activeJob && st.activeJob.id === row.job.id) st.activeJob = null;
          toast("Video deleted.");
        } catch (err) {
          toast(err, true);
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
        if (msg) msg.textContent = `${st.ready.pictures[0]} is drawing. This can take up to a minute.`;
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
          if (msg) msg.textContent = `${res.by} drew it. The picture is saved on this computer.`;
          toast("Image generated.");
        } catch (err) {
          img.error = err.message;
          if (previewBox) previewBox.innerHTML = facelessImagePreviewHtml(img.current);
          if (msg) msg.innerHTML = `<span style="color:var(--danger)">${esc(err.message)}</span>`;
          toast(err, true);
        } finally {
          img.busy = false;
          btn.disabled = false;
          btn.innerHTML = oldLabel;
        }
        return;
      }
      case "faceless-idea": {
        const idea = IMAGE_IDEAS[Number(target.dataset.idea)];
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
        if (!IMAGE_RATIOS.some((r) => r.id === id)) return;
        const img = facelessState().image;
        img.ratio = id;
        document.querySelectorAll('[data-action="faceless-ratio"]').forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.ratio === id)));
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
      case "copy-text": await copyText(target.dataset.text); return;
      case "copy-post-text": await copyText(document.getElementById("pub-text")?.value || ""); return;
      case "direct-save":
      case "direct-connect": {
        if (target.classList.contains("is-busy")) return;
        const platform = target.dataset.platform;
        const old = busyButton(target, "Opening the sign-in...");
        try {
          if (action === "direct-save") await projects.saveDirect(platform);
          const ask = new URLSearchParams();
          if (target.dataset.onePress) ask.set("one_press", "true");
          if (target.dataset.profile) ask.set("profile", "true");
          const res = await api(`/direct/${platform}/connect?${ask}`, { method: "POST" });
          window.open(res.url, "_blank", "noopener");
          toast("Finish signing in on the page that opened.");
          projects.waitForDirect(platform, Boolean(target.dataset.profile)).then((name) => { if (name) { facelessState().integrationsLoaded = false; toast(target.dataset.profile ? "TikTok can now post to your profile." : `${name} is connected.`); } }).catch(() => {});
        } catch (err) { toast(err, true); } finally { if (target.isConnected) restoreButton(target, old); }
        return;
      }
      case "direct-setup": projects.toggleSetup(target); return;
      case "direct-disconnect": {
        const platform = target.dataset.platform;
        try {
          await api(`/direct/${platform}/disconnect`, { method: "POST" });
          facelessState().integrationsLoaded = false;
          await projects.paintDirect(platform);
          toast("Disconnected.");
        } catch (err) { toast(err, true); }
        return;
      }
      case "health-refresh": await settings.health(); return;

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

          catch (err) { toast(err, true); }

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

        } catch (err) { toast(err, true); }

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

        projects.updateBulk();

        return;

      }

      case "pick": {

        const id = target.dataset.clip;

        if (state.picked.has(id)) state.picked.delete(id); else state.picked.add(id);

        clipEl?.classList.toggle("picked", state.picked.has(id));

        projects.updateBulk();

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

        } catch (err) { toast(err, true); }

        return;

      }

      case "tl-join": {

        const ids = (state.project.clips || []).map((c) => c.id);

        try {

          await api(`/projects/${state.project.id}/package`, { method: "POST", body: { mode: "join", clip_ids: ids } });

          toast("Joining the timeline. Watch the job list.");

        } catch (err) { toast(err, true); }

        return;

      }

      case "delete-project":

        if (!project) return;

        if (!(await confirmAction(`Its clips and finished videos are deleted too. This cannot be undone.`, { title: `Delete ${project.title}?` }))) return;

        try {

          await api(`/projects/${project.id}`, { method: "DELETE" });

          state.project = null;

          await refreshProjects();

          location.hash = "#/home";

          toast("Deleted.");

        } catch (err) { toast(err, true); }

        return;

      case "do-export": {

        const job = state.exporting;

        if (!job || !state.project) return;

        closeModal();

        await runJob(`/projects/${state.project.id}/render`, {

          clip_ids: job.clipIds.length ? job.clipIds : undefined,

          short_side: job.short_side,

        });

        editor.close(true);

        return;

      }

      case "brand-save": await brand.save(); return;

      default: break;

    }

  }



  const projCard = event.target.closest("[data-project]");

  if (projCard) location.hash = `#/project/${projCard.dataset.project}`;



  const res = event.target.closest("[data-res]");

  if (res && state.exporting) {

    state.exporting.short_side = Number(res.dataset.res);

    document.querySelectorAll("[data-res]").forEach((b) => { b.classList.toggle("on", b === res); b.setAttribute("aria-pressed", String(b === res)); });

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
closed.watch();
