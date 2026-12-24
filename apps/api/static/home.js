// Home: bring a video in, carry on with the last one, or make one with no camera.

const SITES = [
  [/(^|\.)(youtube\.com|youtu\.be)$/, "YouTube"], [/(^|\.)tiktok\.com$/, "TikTok"], [/(^|\.)instagram\.com$/, "Instagram"],
  [/(^|\.)(twitter|x)\.com$/, "X"], [/(^|\.)twitch\.tv$/, "Twitch"], [/(^|\.)vimeo\.com$/, "Vimeo"],
  [/(^|\.)(facebook\.com|fb\.watch)$/, "Facebook"], [/(^|\.)drive\.google\.com$/, "Google Drive"], [/(^|\.)kick\.com$/, "Kick"],
];

export function readLink(text) {
  const raw = String(text || "").trim();
  if (!raw) return { state: "empty" };
  let url;
  try { url = new URL(/^https?:\/\//i.test(raw) ? raw : `https://${raw}`); } catch { return { state: "bad" }; }
  if (/\s/.test(raw) || !/^[^.]+(\.[^.]+)+$/.test(url.hostname)) return { state: "bad" };
  const site = SITES.find(([re]) => re.test(url.hostname.toLowerCase()));
  return { state: "ok", url: url.href, site: site ? site[1] : url.hostname.replace(/^www\./, "") };
}

const SHAPES = { "9:16": "tall", "1:1": "square", "4:5": "portrait", "16:9": "wide" };

function presetSays(o) {
  const parts = [];
  if (o.clip_count) parts.push(`${o.clip_count} ${SHAPES[o.ratio] || ""} clips`.replace("  ", " "));
  if (o.crop_mode) parts.push(o.crop_mode === "fit" ? "the whole picture stays in view" : "the picture fills the screen");
  if (o.min_duration_ms && o.max_duration_ms) parts.push(`${o.min_duration_ms / 60000} to ${o.max_duration_ms / 60000} minutes each`);
  else if (o.min_duration_ms) parts.push(`at least ${o.min_duration_ms / 1000} seconds each`);
  if (o.normalize_audio) parts.push("the sound is evened out");
  return `${parts.join(", ")}.`;
}

const activeJob = (p) => (p.jobs || []).find((j) => j.status === "queued" || j.status === "running");

export function createHome({ state, view, api, API, esc, mmss, ago, ic, presets, defaultOptions, uploadFile, autoEdit, openDrive, openClip }) {
  let timer = null;
  let strip = null; // the project on the strip, with its clips

  const here = () => Boolean(document.querySelector(".hm"));

  function composer(focus) {
    const auto = state.autoEdit;
    const linkOn = state.me?.features?.url_import;
    return `
      <div class="hm-modes" role="group" aria-label="What to do with the video">
        <button type="button" data-action="mode-clip" aria-pressed="${!auto}">Make short clips</button>
        <button type="button" data-action="mode-auto" aria-pressed="${auto}">Clean up one video</button>
      </div>
      <form class="hm-box" id="srcform" autocomplete="off" novalidate>
        <div class="hm-line">
          <label class="hm-link">
            ${ic("link", 18)}<span class="sr">Video link</span>
            <input id="link" inputmode="url" spellcheck="false" placeholder="Paste a video link" ${linkOn ? "" : "disabled"} ${focus ? "autofocus" : ""}>
            <output id="hm-site" class="hm-site" hidden></output>
          </label>
          <button class="hm-go" id="go" type="submit" ${linkOn ? "" : "disabled"}>${auto ? "Clean it up" : "Make clips"}</button>
        </div>
        <div id="lerr" role="alert">${linkOn ? "" : `<p class="hm-err">Links are off because yt-dlp is missing. Uploading a file still works.</p>`}</div>
        <div class="hm-ways">
          <button type="button" class="hm-way" data-action="upload">${ic("upload", 17)}Upload a file</button>
          <button type="button" class="hm-way" data-action="drive-import">${ic("drive", 17)}Google Drive</button>
          <button type="button" class="hm-way" data-action="live-import">${ic("pulse", 17)}Live stream</button>
          <span class="hm-dropsay">or drop a video anywhere on this page</span>
        </div>
        <input id="file" type="file" accept="video/*,audio/*" hidden>
      </form>
      <p class="hm-next">${auto
        ? "TwistClip takes out the pauses and filler words and gives you one tidy video."
        : "Next you choose the size, length and captions, and see how it will look before anything is made."}</p>
      ${auto ? "" : `<div class="hm-presets">
        <span id="hm-pl">Start with ready-made settings</span>
        <div role="group" aria-labelledby="hm-pl">${presets.map((p) => `<button type="button" data-preset="${p.id}" aria-pressed="${state.draft?.preset === p.name}">${esc(p.name)}</button>`).join("")}</div>
        <p id="hm-psay" aria-live="polite">${presetLine()}</p>
      </div>`}`;
  }

  function presetLine() {
    const on = presets.find((p) => p.name === state.draft?.preset);
    return on ? `${esc(on.name)}: ${esc(presetSays(on.opts))} Now add a video.` : "";
  }

  // ---- the last project, as a strip of film --------------------------------

  // One shape that covers every clip, so the strip needs only one bright copy.
  function clipShape(clips, total) {
    const at = (ms) => `${Math.max(0, Math.min(100, (ms / total) * 100)).toFixed(2)}%`;
    const points = ["0% 0%"];
    [...clips].sort((a, b) => a.start_ms - b.start_ms).forEach((c) => {
      const a = at(c.start_ms);
      const b = at(c.end_ms);
      points.push(`${a} 0%`, `${a} 100%`, `${b} 100%`, `${b} 0%`);
    });
    return `polygon(${points.join(",")})`;
  }

  // Sound between two trim brackets, which close in when the button is pointed at.
  const TRIM = `<svg class="hm-trim" viewBox="0 0 28 18" width="28" height="18" aria-hidden="true">
    <path class="in" d="M6 1.5H3.5a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2H6"/><path d="M9.5 7v4M14 4.5v9M18.5 6.5v5"/><path class="out" d="M22 1.5h2.5a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H22"/></svg>`;

  function stripHtml(p) {
    const total = p.source?.duration_ms || 1;
    const job = activeJob(p);
    const frames = Array.from({ length: 8 }, (_, i) => `<img src="${API}/projects/${esc(p.id)}/frames/${i}" alt="" data-frame>`).join("");
    const clips = job ? [] : [...(p.clips || [])].sort((a, b) => a.start_ms - b.start_ms);
    const lit = job ? `inset(0 ${(100 - (job.progress || 0) * 100).toFixed(1)}% 0 0)` : clipShape(clips, total);
    const out = clips.filter((c) => c.renders?.some((r) => r.present)).length;
    const say = job
      ? `${esc(job.message || "Waiting to start")}, ${Math.round((job.progress || 0) * 100)}%`
      : `${mmss(total)} of video, ${clips.length} clip${clips.length === 1 ? "" : "s"} found${out ? `, ${out} exported` : ""}`;
    return `
      <div class="hm-head">
        <h2>${job ? "Working on" : "Carry on with"} ${esc(p.title || "your video")}</h2>
        <div class="hm-acts">
          <a class="hm-open" href="#/project/${esc(p.id)}">${job ? "See the progress" : "Open project"}</a>
          ${clips.length ? `<button type="button" class="hm-edit" data-action="home-clip" data-project="${esc(p.id)}" data-clip="${esc(clips[0].id)}">${TRIM}Open editor</button>` : ""}
        </div>
      </div>
      <p class="hm-say" id="hm-jobsay">${say}</p>
      <div class="hm-strip">
        <div class="hm-film" aria-hidden="true">${frames}</div>
        <div class="hm-film lit" id="hm-lit" aria-hidden="true" style="clip-path:${lit}">${frames}</div>
        ${clips.map((c, i) => `<button type="button" class="hm-mark" data-action="home-clip" data-project="${esc(p.id)}" data-clip="${esc(c.id)}"
            style="left:${((c.start_ms / total) * 100).toFixed(2)}%;width:${(((c.end_ms - c.start_ms) / total) * 100).toFixed(2)}%"
            aria-label="Edit clip ${i + 1}, ${esc(c.title || "")}, from ${mmss(c.start_ms)} to ${mmss(c.end_ms)}"><i>${i + 1}</i></button>`).join("")}
      </div>
      ${clips.length ? `<div class="hm-scale" aria-hidden="true"><span>0:00</span><span>${mmss(total)}</span></div>
      <ol class="hm-clips">${clips.slice(0, 6).map((c, i) => `
        <li><button type="button" data-action="home-clip" data-project="${esc(p.id)}" data-clip="${esc(c.id)}">
          <span class="hm-poster"><img src="${API}/clips/${esc(c.id)}/poster" alt="" loading="lazy" data-frame></span>
          <span class="hm-ct"><b>${i + 1}. ${esc(c.title || "Clip")}</b><span>${mmss(c.end_ms - c.start_ms)} long, starts at ${mmss(c.start_ms)}</span></span>
        </button></li>`).join("")}</ol>` : ""}`;
  }

  // Before the first project the same strip explains what TwistClip does.
  function explainerHtml() {
    const bars = Array.from({ length: 96 }, (_, i) => {
      const h = 16 + Math.abs(Math.sin(i * 0.61) * 38 + Math.sin(i * 1.93) * 22);
      const on = (i > 11 && i < 27) || (i > 43 && i < 55) || (i > 72 && i < 91);
      return `<rect x="${i * 10 + 3}" y="${(60 - h / 2).toFixed(1)}" width="4" height="${h.toFixed(1)}" rx="2"${on ? ' class="on"' : ""}/>`;
    }).join("");
    return `
      <div class="hm-head"><h2>What happens to your video</h2></div>
      <svg class="hm-wave" viewBox="0 0 960 120" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>
      <ol class="hm-how">
        <li><b>It listens</b><span>Every word is written down, on your computer or by an AI you choose.</span></li>
        <li><b>It picks the best parts</b><span>The bright parts above: strong openings, clear ideas, good pace.</span></li>
        <li><b>You get short clips</b><span>Cut to size with captions on, ready to change or post.</span></li>
      </ol>`;
  }

  function ready() {
    const f = state.me?.features || {};
    const speech = f.keys?.speech ? `${f.asr?.listeners?.[0] || "An AI"} writes down the words` : f.asr?.faster_whisper ? "This computer writes down the words" : "";
    const row = (ok, text) => `<li class="${ok ? "ok" : ""}">${ic(ok ? "check" : "bolt", 15)}<span>${text}</span></li>`;
    return `<section class="hm-ready" aria-label="What is set up">
      <ul>
        ${row(speech, speech || "Speech to words is not set up yet")}
        ${row(f.keys?.model, f.keys?.model ? "AI picks the best moments" : "Built-in rules pick the moments")}
        ${row(state.homeFaceless, state.homeFaceless ? "Faceless videos are ready" : "Faceless videos need an AI that draws")}
      </ul>
      <a href="#/settings/ai">Open AI setup</a>
    </section>`;
  }

  function faceless() {
    const looks = ["cinematic", "anime", "clay-3d", "comic-stickman", "pixel-art", "lego", "modern-cartoon", "creepy-comic"];
    return `<a class="hm-face" href="#/faceless">
      <span class="hm-looks" aria-hidden="true">${looks.map((l) => `<img src="/static/faceless-looks/${l}.jpg" alt="" loading="lazy">`).join("")}</span>
      <span class="hm-facetext"><b>No camera? Give it a topic</b>
        <span>TwistClip writes the story, reads it aloud, draws every scene and adds music and captions.</span>
        <span class="hm-facego">Make a faceless video</span></span>
    </a>`;
  }

  function card(p) {
    const job = activeJob(p);
    const n = p.counts?.clips || 0;
    const made = p.counts?.rendered || 0;
    const what = job ? `${Math.round((job.progress || 0) * 100)}% done`
      : p.error ? "Stopped with a problem"
      : p.auto_edit ? "Cleaned-up video"
      : n ? `${n} clip${n === 1 ? "" : "s"}${made ? `, ${made} exported` : ""}` : "No clips yet";
    return `<a class="hm-card ${p.error && !job ? "bad" : ""}" href="#/project/${esc(p.id)}" data-pid="${esc(p.id)}">
      <span class="hm-thumb"><img src="${API}/projects/${esc(p.id)}/frames/2" alt="" loading="lazy" data-frame>
        ${p.source?.duration_ms ? `<i>${mmss(p.source.duration_ms)}</i>` : ""}
        <span class="hm-bar" ${job ? "" : "hidden"}><span style="width:${(job?.progress || 0) * 100}%"></span></span></span>
      <b>${esc(p.title || p.id)}</b>
      <span class="hm-meta"><span data-what>${what}</span><time>${esc(ago(p.updated_at || p.created_at))}</time></span>
    </a>`;
  }

  // A still that does not exist yet leaves its dark place instead of a broken picture.
  function quietImages(root) {
    root.querySelectorAll("img[data-frame]").forEach((img) => {
      img.addEventListener("error", () => { img.style.visibility = "hidden"; }, { once: true });
    });
  }

  // ---- drawing -------------------------------------------------------------

  function render(focus) {
    clearTimeout(timer);
    state.project = null;
    const [first, ...rest] = state.projects;
    const more = (first && !(first.counts?.clips || activeJob(first)) ? state.projects : rest).slice(0, 6);
    view().innerHTML = `
      <div class="hm">
        <section class="hm-top">
          <h1>Turn a long video into short clips</h1>
          ${composer(focus)}
        </section>
        <section class="hm-last" id="hm-last" aria-live="off">${first ? "" : explainerHtml()}</section>
        ${ready()}
        ${faceless()}
        ${more.length ? `<section class="hm-more">
          <div class="hm-head"><h2>Your projects</h2><a href="#/projects">See all</a></div>
          <div class="hm-grid">${more.map(card).join("")}</div></section>` : ""}
        <div class="hm-drop" aria-hidden="true"><div>${ic("upload", 34)}<b>Drop it to start</b></div></div>
      </div>`;
    quietImages(view());
    bind();
    if (first) loadStrip(first);
    if (state.homeFaceless === undefined) askFaceless();
    follow();
  }

  async function askFaceless() {
    try {
      const cat = await api("/faceless/catalog");
      state.homeFaceless = Boolean(cat.ready?.pictures?.length);
    } catch { return; }
    const old = document.querySelector(".hm-ready");
    if (old && state.homeFaceless) old.outerHTML = ready();
  }

  async function loadStrip(p) {
    const box = document.getElementById("hm-last");
    if (!p.counts?.clips && !activeJob(p)) { box.hidden = true; return; }
    if (strip?.id !== p.id || strip.updated_at !== p.updated_at) {
      box.innerHTML = `<div class="hm-strip waiting"></div>`;
      try { strip = await api(`/projects/${p.id}`); } catch { box.hidden = true; return; }
    }
    if (!box.isConnected) return;
    box.innerHTML = stripHtml(strip);
    quietImages(box);
  }

  // While something is running, the numbers on this page keep moving.
  async function follow() {
    clearTimeout(timer);
    if (!state.projects.some(activeJob)) return;
    timer = setTimeout(async () => {
      if (!here()) return;
      const before = state.projects.filter(activeJob).map((p) => p.id);
      try { state.projects = (await api("/projects")).items || []; } catch { return follow(); }
      if (!here()) return;
      const finished = before.some((id) => !activeJob(state.projects.find((p) => p.id === id) || {}));
      if (finished && !document.getElementById("link")?.value) return render(false);
      state.projects.forEach((p) => {
        const job = activeJob(p);
        if (!job) return;
        const pct = Math.round((job.progress || 0) * 100);
        const el = view().querySelector(`[data-pid="${p.id}"]`);
        if (el) {
          el.querySelector("[data-what]").textContent = `${pct}% done`;
          el.querySelector(".hm-bar").hidden = false;
          el.querySelector(".hm-bar span").style.width = `${pct}%`;
        }
        if (strip?.id === p.id && document.getElementById("hm-lit")) {
          document.getElementById("hm-lit").style.clipPath = `inset(0 ${100 - pct}% 0 0)`;
          document.getElementById("hm-jobsay").textContent = `${job.message || "Waiting to start"}, ${pct}%`;
        }
      });
      follow();
    }, 2000);
  }

  function complain(text) {
    document.getElementById("lerr").innerHTML = text ? `<p class="hm-err">${esc(text)}</p>` : "";
    document.getElementById("link").setAttribute("aria-invalid", String(Boolean(text)));
  }

  function bind() {
    const root = document.querySelector(".hm");
    const input = document.getElementById("link");
    const site = document.getElementById("hm-site");
    const file = document.getElementById("file");
    file.addEventListener("change", () => { uploading(file.files?.[0]); uploadFile(file.files?.[0]); });
    input.addEventListener("input", () => {
      const link = readLink(input.value);
      site.hidden = link.state !== "ok";
      site.textContent = link.state === "ok" ? link.site : "";
      complain("");
    });
    document.getElementById("srcform").addEventListener("submit", (event) => {
      event.preventDefault();
      const link = readLink(input.value);
      if (link.state !== "ok") {
        complain(link.state === "empty" ? "Paste a link first, or upload a file." : "That is not a web link. Copy the address of the video page and paste it here.");
        input.focus();
        return;
      }
      if (link.site === "Google Drive") { openDrive(link.url); return; }
      const title = link.url.slice(0, 80);
      if (state.autoEdit) { autoEdit({ title, url: link.url, analyse: false, options: defaultOptions() }); return; }
      state.draft = { url: link.url, title, options: { ...(state.draft?.options || defaultOptions()), source_range: null }, preset: state.draft?.preset, mode: state.draft?.mode || "clips" };
      location.hash = "#/options";
    });
    root.querySelectorAll("[data-preset]").forEach((chip) => chip.addEventListener("click", () => {
      const preset = presets.find((p) => p.id === chip.dataset.preset);
      const off = state.draft?.preset === preset.name;
      state.draft = off ? null : { options: { ...defaultOptions(), ...preset.opts }, title: preset.name, preset: preset.name, mode: "clips" };
      root.querySelectorAll("[data-preset]").forEach((b) => b.setAttribute("aria-pressed", String(!off && b === chip)));
      document.getElementById("hm-psay").innerHTML = presetLine();
    }));
    let depth = 0;
    const hasFile = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
    root.addEventListener("dragenter", (e) => { if (hasFile(e)) { depth += 1; root.classList.add("over"); } });
    root.addEventListener("dragover", (e) => { if (hasFile(e)) e.preventDefault(); });
    root.addEventListener("dragleave", () => { depth = Math.max(0, depth - 1); if (!depth) root.classList.remove("over"); });
    root.addEventListener("drop", (e) => {
      depth = 0;
      root.classList.remove("over");
      const dropped = e.dataTransfer?.files?.[0];
      if (!dropped) return;
      e.preventDefault();
      uploading(dropped);
      uploadFile(dropped);
    });
  }

  function uploading(file) {
    if (!file || state.busy) return;
    document.getElementById("srcform")?.classList.add("sending");
    complain("");
    const box = document.getElementById("lerr");
    if (box) box.innerHTML = `<p class="hm-sending" role="status"><span class="spinner"></span>Adding ${esc(file.name)}</p>`;
  }

  function uploadEnded() {
    document.getElementById("srcform")?.classList.remove("sending");
    const said = document.querySelector("#lerr .hm-sending");
    if (said) said.remove();
  }

  // Keeps what was typed when the choice above the box changes.
  function setMode(auto) {
    const typed = document.getElementById("link")?.value || "";
    state.autoEdit = auto;
    render(false);
    const input = document.getElementById("link");
    if (typed && input) { input.value = typed; input.dispatchEvent(new Event("input")); }
    document.querySelector(`[data-action="${auto ? "mode-auto" : "mode-clip"}"]`)?.focus();
  }

  async function editClip(projectId, clipId) {
    const full = strip?.id === projectId ? strip : await api(`/projects/${projectId}`);
    state.project = full;
    const clip = full.clips.find((c) => c.id === clipId);
    if (clip) openClip(clip);
  }

  return { render, setMode, editClip, uploadEnded, card, quietImages };
}
