// Settings, one screen per tab, and the Health page.

import { TEMPLATE_LOOK, TEMPLATE_NAMES } from "/static/captions.js";

const TABS = [
  ["overview", "Overview"], ["ai", "AI setup"], ["render", "Exports"], ["usage", "Storage"],
  ["system", "Your computer"], ["projects", "Projects"], ["account", "Account"], ["updates", "Updates"], ["logs", "Live log"],
];
const SHAPES = { "9:16": ["Tall", "TikTok, Reels, Shorts"], "4:5": ["Portrait", "Instagram feed"], "1:1": ["Square", "Feeds, WhatsApp"], "16:9": ["Wide", "YouTube, TV"] };
const SIZES = { 360: "Smallest file", 480: "Small file", 540: "Small file", 720: "Fine on a phone", 1080: "Best for most posts", 1440: "Extra sharp", 2160: "4K, the biggest file" };
const JOBS = { analyze: "Finding clips", render: "Exporting", package: "Packing a zip", split: "Splitting a clip", batch: "Adding several videos", faceless_regen: "Making a scene again", auto_edit: "Cleaning up a video", faceless: "Making a faceless video", publish: "Posting" };
const STATES = { done: "finished", failed: "did not finish", running: "running now", queued: "waiting", cancelled: "cancelled", canceled: "cancelled" };
const RANK = { info: 0, warn: 1, error: 2 };

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const gb = (n) => `${Number(n || 0) >= 100 ? Math.round(n) : Number(n || 0).toFixed(1)} GB`;
const uptime = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min` : `${Math.max(1, Math.floor(s / 60))} min`);
const has = (v) => Boolean(v) && v !== "unavailable" && v !== "missing";

export function createSettings({ view, api, API, esc, ic, mb, ago, toast, copyText, confirmAction, quietImages, setup, account, news, loader, nav }) {
  let tab = "overview";
  const log = { es: null, items: [], paused: false, level: "", q: "", after: 0 };

  // Each row says what a part does for the person, not what the program is called.
  function checks(diag) {
    const speech = diag.asr || {};
    return [
      [has(diag.ffmpeg) && has(diag.ffprobe_path) && diag.libx264, "Cutting and exporting videos", "Ready", "ffmpeg is missing. Close TwistClip and start it again, and it will be downloaded."],
      [speech.listeners?.length || speech.faster_whisper, "Hearing what is said", speech.listeners?.length ? `Ready, with ${speech.listeners.join(", then ")}` : "Ready, on this computer", "Not set up yet. Add a free key in AI setup."],
      [diag.ass, "Putting captions on videos", "Ready", "This copy of ffmpeg cannot draw captions."],
      [diag.loudnorm, "Evening out the sound", "Ready", "Not available. The sound stays as it was recorded."],
      [has(diag.ytdlp), "Downloading from links", "Ready", "Not available. You can still upload files."],
    ].map(([ok, name, good, bad]) => ({ ok: Boolean(ok), name, say: ok ? good : bad }));
  }

  const checkList = (rows) => `<ul class="st-checks">${rows.map((r) => `<li class="${r.ok ? "ok" : "bad"}"><i aria-hidden="true">${ic(r.ok ? "check" : "close", 15)}</i><b>${r.name}</b><span>${esc(r.say)}</span></li>`).join("")}</ul>`;
  const facts = (rows) => `<dl class="st-facts">${rows.filter(Boolean).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>`;
  const head = (title, lead, side = "") => `<header class="pj-head"><div><h1>${title}</h1>${lead ? `<p class="pg-lead">${lead}</p>` : ""}</div>${side}</header>`;

  // ---- tabs ----------------------------------------------------------------

  async function overview(box) {
    const [diag, use] = await Promise.all([api("/diagnostics"), api("/usage")]);
    const rows = checks(diag);
    const wrong = rows.filter((r) => !r.ok).length;
    const failed = use.jobs?.failed || 0;
    box.innerHTML = `
      ${head(wrong ? `${plural(wrong, "thing")} to look at` : "Everything is working", `${plural(use.projects, "project")}, ${plural(use.clips, "clip")} and ${plural(use.renders, "finished video")} on this computer. ${gb(use.free_gb)} of space is free.`)}
      ${checkList(rows)}
      ${failed ? `<div class="st-note">${ic("alert", 18)}<p><b>${plural(failed, "job")} did not finish.</b> The Health page says what went wrong.</p><a class="fv-btn" href="#/health">See why</a></div>` : ""}
      <div class="fv-acts st-end"><button class="fv-make" type="button" data-action="check">Test my AI setup</button><button class="fv-btn" type="button" data-action="settings">How to set it up</button><button class="fv-btn" type="button" data-action="diag">Technical details</button></div>`;
  }

  async function usage(box) {
    const use = await api("/usage");
    const out = use.render_bytes || 0;
    const src = use.media_bytes || 0;
    const all = out + src;
    const used = use.total_gb ? Math.min(100, 100 - (use.free_gb / use.total_gb) * 100) : 0;
    const jobs = Object.entries(use.jobs || {}).filter(([, n]) => n);
    box.innerHTML = `
      ${head(`TwistClip is using ${mb(all)}`, `Everything is kept on this computer. ${gb(use.free_gb)} of ${gb(use.total_gb)} is still free.`)}
      <div class="st-bar" role="img" aria-label="Finished videos ${mb(out)}, original videos ${mb(src)}">${all ? `<i class="a" style="flex:${out}"></i><i class="b" style="flex:${src}"></i>` : ""}</div>
      <ul class="st-key">
        <li><i class="a"></i><b>Finished videos</b><span>${mb(out)} in ${plural(use.renders, "file")}</span></li>
        <li><i class="b"></i><b>Original videos</b><span>${mb(src)} in ${plural(use.projects, "project")}</span></li>
      </ul>
      <section><h2>This disk</h2>
        <div class="st-disk ${used >= 90 ? "low" : ""}"><i style="width:${used.toFixed(1)}%"></i></div>
        <p>${Math.round(used)}% full.${used >= 90 ? " Delete projects you no longer need, or move other files off this disk." : ""}</p>
        <div class="fv-acts"><button class="fv-btn" type="button" data-stab="projects">Choose projects to delete</button></div></section>
      <section><h2>Work done so far</h2>${jobs.length ? facts(jobs.map(([s, n]) => [(STATES[s] || s).replace(/^./, (c) => c.toUpperCase()), plural(n, "job")])) : "<p>Nothing yet. Jobs show here after your first video.</p>"}</section>`;
  }

  async function exportsTab(box) {
    const [s, kit] = await Promise.all([api("/settings"), api("/brand")]);
    const shape = (id) => { const [w, h] = id.split(":").map(Number); const a = w / h; return [a >= 1 ? 56 : 56 * a, a >= 1 ? 56 / a : 56]; };
    box.innerHTML = `
      ${head("What your exports can be", "You pick these when you make or export a clip. Every export is an MP4 that plays on phones, computers and every social app.")}
      <section class="st-first"><h2>Shapes</h2><ul class="st-shapes">${s.caps.ratios.map((id) => { const [w, h] = shape(id); const [name, use] = SHAPES[id] || [id, ""]; return `<li><span><i style="width:${w}px;height:${h}px"></i></span><b>${name}</b><small>${id}</small><small>${use}</small></li>`; }).join("")}</ul></section>
      <section><h2>Sizes</h2>${facts(s.caps.short_sides.filter((n) => n >= 540).map((n) => [`${n}p`, SIZES[n] || ""]))}</section>
      <section><h2>Caption styles</h2><ul class="st-caps">${s.caps.caption_templates.map((id) => { const [text, hot, caps] = TEMPLATE_LOOK[id] || ["#fff", "#fff", 0]; return `<li><span style="color:${text};${caps ? "text-transform:uppercase" : ""}" class="${id === "boxed" ? "box" : ""}">Say it <em style="color:${hot}">loud</em></span><b>${esc(TEMPLATE_NAMES[id] || id)}</b></li>`; }).join("")}</ul></section>
      <section class="st-brand"><div><h2>Your brand style</h2><p>${kit.extras?.hide_captions ? "Captions are hidden on every video." : `Captions use the ${esc(kit.caption_font || "Inter")} font.`} ${kit.watermark_text ? `The watermark says ${esc(kit.watermark_text)}.` : "The watermark is your logo."}</p></div><a class="fv-btn" href="#/brand">Change brand style</a></section>`;
  }

  const TIERS = {
    strong: ["This is a fast computer", "Clips export quickly here, even at large sizes."],
    medium: ["This computer does the job", "Clips export fine. A long video takes a while."],
    weak: ["This computer is on the slow side", "It works, but be patient. Close other programs before you export a long video, and choose 720p."],
  };

  async function system(box) {
    const [d, s] = await Promise.all([api("/system"), api("/settings")]);
    const [title, line] = TIERS[d.tier] || TIERS.medium;
    box.innerHTML = `
      ${head(title, line)}
      <div class="st-two"><section class="st-first">${facts([
        ["Processor", `${esc(d.cores)} cores<small>${esc(d.cpu)}</small>`],
        ["Memory", d.ram_gb ? `${Math.round(d.ram_gb)} GB` : "Could not be read"],
        ["Free space", `${gb(d.free_gb)} of ${gb(d.total_gb)}`],
        ["System", esc(d.os)],
        ["TwistClip has been on for", uptime(d.uptime_seconds || 0)],
      ])}</section>
      <section class="st-first st-tips"><h2>Make exports faster</h2><ul><li>Close games, video calls and big browser windows.</li><li>Keep a laptop plugged in.</li><li>Use 1080p. A 4K export can take four times as long.</li></ul></section></div>
      <section><h2>Where your files are</h2><p>Your projects, videos and settings are all in this folder. Copy it to keep a backup.</p><div class="st-copy"><code>${esc(s.data_dir)}</code><button class="fv-btn" type="button" data-st="copy" data-v="${esc(s.data_dir)}">Copy</button></div></section>`;
  }

  async function projectsTab(box) {
    const { items } = await api("/projects");
    box.innerHTML = `
      ${head("Projects on this computer", items.length ? "Deleting a project also deletes its finished videos, so save the ones you want first." : "")}
      ${items.length ? `<ul class="st-rows">${items.map((p) => `<li>
        <a href="#/project/${esc(p.id)}"><img src="${API}/projects/${esc(p.id)}/frames/2" alt="" loading="lazy" data-frame></a>
        <div><a href="#/project/${esc(p.id)}">${esc(p.title || "Untitled")}</a><span>${plural(p.counts?.clips || 0, "clip")}, ${p.counts?.rendered || 0} exported</span><span>Changed ${esc(ago(p.updated_at || p.created_at))}${p.source?.size_bytes ? `, original is ${mb(p.source.size_bytes)}` : ""}</span></div>
        <button class="fv-btn" type="button" data-action="settings-delete" data-id="${esc(p.id)}" data-title="${esc(p.title || "Untitled")}">Delete</button></li>`).join("")}</ul>`
      : `<div class="pg-empty"><h2>No projects yet</h2><p>Add a video and TwistClip finds the best parts for you.</p><a class="fv-make" href="#/home">Add a video</a></div>`}`;
    quietImages?.(box);
  }

  // ---- live log ------------------------------------------------------------

  const stamp = (t) => new Date(t).toISOString().replace("T", " ").slice(0, 19);
  const shown = (e) => RANK[e.level] >= (RANK[log.level] || 0) && (!log.q || e.text.toLowerCase().includes(log.q.toLowerCase()));
  const line = (e) => `<div class="ll ${esc(e.level)}"><time>${new Date(e.t).toTimeString().slice(0, 8)}</time><span class="tx">${esc(e.text)}</span></div>`;
  const asText = (items) => items.map((x) => `${stamp(x.t)} ${x.level.toUpperCase()} ${x.text}`).join("\n");

  function logs(box) {
    box.innerHTML = `
      ${head("Live log", "Everything TwistClip does, as it happens. If something goes wrong, copy the log and send it to whoever is helping you.", `<span class="st-live" id="l-live" role="status"><i></i><span>Connecting</span></span>`)}
      <div class="st-logbar">
        <label class="pg-search">${ic("search", 17)}<span class="sr">Search the log</span><input id="l-q" type="search" placeholder="Search the log" value="${esc(log.q)}"></label>
        <select id="l-level" aria-label="Which lines to show"><option value="">All lines</option><option value="warn">Warnings and errors</option><option value="error">Errors only</option></select>
      </div>
      <div class="logbox st-log" id="logbox" tabindex="0" aria-label="Log lines"></div>
      <div class="fv-acts"><button class="fv-btn" type="button" id="l-pause">Pause</button><button class="fv-btn" type="button" id="l-copy">Copy</button><button class="fv-btn" type="button" id="l-dl">Save as a file</button><button class="fv-btn" type="button" id="l-clear">Clear</button></div>`;
    const el = (id) => box.querySelector(`#${id}`);
    el("l-level").value = log.level;
    el("l-level").addEventListener("change", (e) => { log.level = e.target.value; paintLog(); });
    el("l-q").addEventListener("input", (e) => { log.q = e.target.value; paintLog(); });
    el("l-pause").addEventListener("click", (e) => {
      log.paused = !log.paused;
      e.target.textContent = log.paused ? "Carry on" : "Pause";
      setLive(true);
      if (!log.paused) paintLog();
    });
    el("l-copy").addEventListener("click", () => copyText(asText(log.items.filter(shown)) || "The log is empty."));
    el("l-dl").addEventListener("click", () => {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([asText(log.items)], { type: "text/plain" }));
      a.download = `twistclip-log-${new Date().toISOString().slice(0, 10)}.txt`;
      a.click();
      URL.revokeObjectURL(a.href);
    });
    el("l-clear").addEventListener("click", async () => {
      if (!(await confirmAction("The lines are removed for good. Your projects and videos are not touched.", { title: "Clear the log?", yes: "Clear" }))) return;
      try {
        await api("/logs/clear", { method: "POST" });
        log.items = [];
        log.after = 0;
        paintLog();
      } catch (err) { toast(err, true); }
    });
    paintLog();
    startLog();
  }

  function paintLog() {
    const box = document.getElementById("logbox");
    if (!box) return;
    const rows = log.items.filter(shown);
    box.innerHTML = rows.length ? rows.map(line).join("") : `<div class="logempty">${log.items.length ? "No lines match your search." : "Nothing yet. Lines show here as TwistClip works."}</div>`;
    box.scrollTop = box.scrollHeight;
  }

  function addLine(e) {
    const box = document.getElementById("logbox");
    if (!box) return;
    const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    if (!box.querySelector(".ll")) box.innerHTML = "";
    box.insertAdjacentHTML("beforeend", line(e));
    while (box.children.length > 2000) box.firstChild.remove();
    if (stick) box.scrollTop = box.scrollHeight;
  }

  function setLive(on) {
    const node = document.getElementById("l-live");
    if (!node) return;
    node.classList.toggle("on", on && !log.paused);
    node.lastElementChild.textContent = !on ? "Lost the connection, trying again" : log.paused ? "Paused" : "Live";
  }

  function startLog() {
    stopLog();
    Object.assign(log, { items: [], after: 0, paused: false });
    const es = new EventSource(`${API}/logs/stream?after=0`);
    log.es = es;
    es.onopen = () => setLive(true);
    es.addEventListener("line", (event) => {
      let e;
      try { e = JSON.parse(event.data); } catch { return; }
      if (!e.seq || e.seq <= log.after) return;
      log.after = e.seq;
      log.items.push(e);
      if (log.items.length > 1500) log.items.shift();
      if (!log.paused && shown(e)) addLine(e);
    });
    es.onerror = () => setLive(false);
  }

  function stopLog() {
    if (log.es) { log.es.close(); log.es = null; }
  }

  // ---- the frame around the tabs -------------------------------------------

  function open(id) {
    tab = TABS.some(([t]) => t === id) ? id : "overview";
    stopLog();
    if (tab === "ai") setup.home();
    nav(tab === "ai" ? "ai" : "settings");
    view().querySelectorAll(".st-tabs [data-stab]").forEach((b) => b.toggleAttribute("aria-current", b.dataset.stab === tab));
    view().querySelector(`.st-tabs [data-stab="${tab}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
    return paint();
  }

  async function paint() {
    const box = document.getElementById("stab");
    if (!box) return;
    const mine = tab;
    box.innerHTML = loader(tab === "ai" ? "Loading AI setup" : "Loading");
    // A slow answer must not paint over a tab opened after it.
    const slot = document.createElement("div");
    try {
      if (mine === "logs" || mine === "ai") { box.innerHTML = ""; await (mine === "ai" ? setup.render(box) : logs(box)); return; }
      await { overview, usage, render: exportsTab, system, projects: projectsTab, account: account.render, updates: news.render }[mine](slot);
    } catch (err) {
      slot.innerHTML = `${head("This page could not load", esc(err.message))}<div class="fv-acts st-end"><button class="fv-make" type="button" data-action="refresh-settings">Try again</button></div>`;
    }
    if (tab === mine && box.isConnected) box.replaceChildren(...slot.childNodes);
  }

  function render(id) {
    view().innerHTML = `<div class="pg stg">
      <nav class="st-tabs" aria-label="Settings">${TABS.map(([t, label]) => `<button type="button" data-stab="${t}">${label}</button>`).join("")}</nav>
      <div id="stab"></div></div>`;
    view().querySelector(".stg").addEventListener("click", (e) => {
      const go = e.target.closest("[data-stab]");
      if (go) { history.replaceState(null, "", `#/settings/${go.dataset.stab}`); open(go.dataset.stab); return; }
      const b = e.target.closest("[data-st=copy]");
      if (b) { copyText(b.dataset.v); b.textContent = "Copied"; setTimeout(() => { b.textContent = "Copy"; }, 1500); }
    });
    return open(id || tab);
  }

  // ---- health --------------------------------------------------------------

  async function health() {
    let h;
    try { h = await api("/health"); } catch (err) {
      view().innerHTML = `<div class="pg stg">${head("TwistClip is not answering", esc(err.message))}<div class="fv-acts st-end"><button class="fv-make" type="button" data-action="health-refresh">Try again</button></div></div>`;
      return;
    }
    const e = h.engine || {};
    const d = h.disk || {};
    const db = h.database || {};
    const speech = e.speech || {};
    const failed = h.failed_jobs || [];
    const errors = h.errors || [];
    const low = Number(d.free_gb || 0) < 5;
    const rows = [
      { ok: e.ffmpeg && e.ffprobe, name: "Video tools", say: e.ffmpeg && e.ffprobe ? "Ready" : "Missing. Close TwistClip and start it again to download them." },
      { ok: Boolean(speech.listeners?.length || speech.faster_whisper), name: "Speech to text", say: speech.listeners?.length ? `Ready, with ${speech.listeners.join(", then ")}` : speech.faster_whisper ? "Ready, on this computer" : "Not set up. Add a free key in AI setup." },
      { ok: Boolean(e.live_stream), name: "Links and live streams", say: e.live_stream ? "Ready" : "The downloader was not found. You can still upload files." },
      { ok: !low, name: "Space on this disk", say: `${gb(d.free_gb)} free of ${gb(d.total_gb)}${low ? ". Make room before you export." : ""}` },
    ];
    const wrong = rows.filter((r) => !r.ok).length;
    const busy = h.jobs?.running || 0;
    view().innerHTML = `<div class="pg stg">
      ${head(wrong ? `${plural(wrong, "thing")} to fix` : "TwistClip is healthy", `It has been on for ${uptime(e.uptime_seconds || 0)} and ${busy ? `is working on ${plural(busy, "job")} now` : "is waiting for your next video"}.`, `<button class="fv-btn" type="button" data-action="health-refresh">${ic("refresh", 16)}Check again</button>`)}
      ${checkList(rows)}
      <section><h2>Jobs that did not finish</h2>${failed.length ? `<ul class="st-bad">${failed.map((j) => `<li><b>${esc(JOBS[j.kind] || j.kind)}</b><span>${esc(ago(j.finished_at))}</span><p>${esc(j.error || j.message || "No reason was saved.")}</p>${j.project_id ? `<a href="#/project/${esc(j.project_id)}">Open the project</a>` : ""}</li>`).join("")}</ul>` : "<p>None. Every job has finished.</p>"}</section>
      <section><h2>Errors since it started</h2>${errors.length ? `<ul class="st-bad">${errors.map((r) => `<li><span>${esc(ago(r.t))}</span><p>${esc(r.text)}</p></li>`).join("")}</ul>` : "<p>None.</p>"}</section>
      <section><h2>What is saved</h2>${facts([["Projects", db.projects ?? 0], ["Clips", db.clips ?? 0], ["Finished videos", db.renders ?? 0], ["Your files", `<small>${esc(d.path || "")}</small>`], ["Version", esc(e.version || "unknown")]])}</section>
    </div>`;
  }

  return { render, paint, health, stopLog };
}
