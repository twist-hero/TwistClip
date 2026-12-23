// Everything you have made: the list of projects, one project with its clips,
// the finished videos, and posting them.

const RATIO = { "9:16": 9 / 16, "4:5": 4 / 5, "1:1": 1, "16:9": 16 / 9 };
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const running = (p) => (p.jobs || []).find((j) => j.status === "queued" || j.status === "running");
const present = (clip) => (clip.renders || []).find((r) => r.present);

const GROUPS = [
  ["all", "All", () => true],
  ["progress", "Working", (p) => Boolean(running(p))],
  ["ready", "Ready to export", (p) => !running(p) && !p.error && p.counts?.clips && !p.counts?.rendered],
  ["exported", "Exported", (p) => !running(p) && !p.error && p.counts?.rendered],
  ["failed", "Stopped", (p) => !running(p) && p.error],
];
const SORTS = [
  ["newest", "Last changed", (a, b) => (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0)],
  ["oldest", "Oldest first", (a, b) => (a.created_at || 0) - (b.created_at || 0)],
  ["title", "Name", (a, b) => String(a.title || "").localeCompare(String(b.title || ""))],
];

export function createProjects({ state, view, api, API, esc, mmss, ago, mb, ic, card, quietImages, uploadMany, reload, projectError }) {
  const list = { q: "", group: "all", sort: "newest" };
  let timer = null;

  // ---- every project ---------------------------------------------------------

  function renderList() {
    state.project = null;
    clearTimeout(timer);
    view().innerHTML = `
      <div class="pg" id="pj-list">
        <h1>Your projects</h1>
        ${state.projects.length ? `
        <div class="pj-find">
          <label class="pg-search">${ic("search", 18)}<span class="sr">Search projects</span><input id="pq" type="search" placeholder="Search by name" value="${esc(list.q)}"></label>
          <label class="pj-sort"><span>Sort by</span><select id="ps">${SORTS.map(([id, name]) => `<option value="${id}" ${id === list.sort ? "selected" : ""}>${name}</option>`).join("")}</select></label>
        </div>
        <div class="hm-modes pj-groups" role="group" aria-label="Which projects" id="pj-groups"></div>
        <div id="plist" aria-live="polite"></div>` : `<p class="pg-lead">Nothing here yet. Add a video on Home, or add several at once below.</p>`}
        <section class="pj-batch" id="pj-batch">
          <div><h2>Add several videos at once</h2>
            <p>Each one becomes its own project, with the standard settings: tall clips with captions.</p>
            <p id="batchStatus" role="status"></p>
            <div id="batchJobs"></div></div>
          <div class="fv-acts">
            <label class="fv-btn" for="batchFiles">${ic("folder", 16)}<span id="batchFileCount">Choose files</span></label>
            <input id="batchFiles" type="file" multiple accept="video/*,audio/*" class="sr">
            <button type="button" class="fv-make" id="batchBtn" disabled>Upload and make clips</button>
          </div>
        </section>
      </div>`;
    const root = document.getElementById("pj-list");
    document.getElementById("pq")?.addEventListener("input", (e) => { list.q = e.target.value; paintList(); });
    document.getElementById("ps")?.addEventListener("change", (e) => { list.sort = e.target.value; paintList(); });
    root.addEventListener("click", (e) => {
      const b = e.target.closest("[data-group]");
      if (!b) return;
      list.group = b.dataset.group;
      paintList();
      root.querySelector(`[data-group="${list.group}"]`)?.focus();
    });
    bindBatch();
    paintList();
    follow();
  }

  function paintList() {
    const box = document.getElementById("plist");
    if (!box) return;
    const found = state.projects.filter((p) => (p.title || "").toLowerCase().includes(list.q.trim().toLowerCase()));
    const groups = GROUPS.map(([id, name, test]) => [id, name, found.filter(test)]).filter(([id, , items]) => id === "all" || items.length);
    if (!groups.some(([id]) => id === list.group)) list.group = "all";
    document.getElementById("pj-groups").innerHTML = groups.map(([id, name, items]) => `<button type="button" data-group="${id}" aria-pressed="${id === list.group}">${name} <span>${items.length}</span></button>`).join("");
    const items = [...groups.find(([id]) => id === list.group)[2]].sort(SORTS.find(([id]) => id === list.sort)[2]);
    box.innerHTML = items.length ? `<div class="hm-grid">${items.map(card).join("")}</div>` : `<p class="pg-lead">No project has “${esc(list.q)}” in its name.</p>`;
    quietImages(box);
  }

  function follow() {
    if (!state.projects.some(running)) return;
    timer = setTimeout(async () => {
      if (!document.getElementById("pj-list")) return;
      await reload();
      if (!document.getElementById("pj-list")) return;
      paintList();
      follow();
    }, 3000);
  }

  function bindBatch() {
    const input = document.getElementById("batchFiles");
    const btn = document.getElementById("batchBtn");
    const box = document.getElementById("pj-batch");
    let files = [];
    const chosen = (next) => {
      files = [...next];
      document.getElementById("batchFileCount").textContent = files.length ? plural(files.length, "file") : "Choose files";
      btn.disabled = !files.length;
      document.getElementById("batchStatus").textContent = files.length ? files.map((f) => f.name).join(", ") : "";
    };
    input.addEventListener("change", () => chosen(input.files || []));
    btn.addEventListener("click", async () => {
      await uploadMany(files);
      if (!box.isConnected) return;
      const said = document.getElementById("batchStatus").textContent;
      const more = document.getElementById("batchJobs").innerHTML;
      renderList();
      document.getElementById("batchStatus").textContent = said;
      document.getElementById("batchJobs").innerHTML = more;
    });
    box.addEventListener("dragover", (e) => { e.preventDefault(); box.classList.add("over"); });
    box.addEventListener("dragleave", (e) => { if (!box.contains(e.relatedTarget)) box.classList.remove("over"); });
    box.addEventListener("drop", (e) => {
      e.preventDefault();
      box.classList.remove("over");
      chosen(e.dataTransfer?.files || []);
    });
  }

  // ---- one project -----------------------------------------------------------

  function renderProject(project) {
    const clips = project.clips || [];
    const src = project.source;
    const busy = running(project);
    const out = clips.filter(present).length;
    if (state.pickedFor !== project.id) { state.picked = new Set(); state.pickedFor = project.id; }
    state.picked = new Set([...state.picked].filter((id) => clips.some((c) => c.id === id)));
    const about = src ? `${mmss(src.duration_ms)} of ${src.width ? "video" : "sound"}, ${plural(clips.length, "clip")}${out ? `, ${out} exported` : ""}${src.has_audio ? "" : ". This video has no sound"}` : "The video is not here yet";
    const tool = (action, icon, name, on) => `<button type="button" data-action="${action}" ${on ? "" : "disabled"}>${ic(icon, 16)}${name}</button>`;
    view().innerHTML = `
      <div class="pg pj">
        <header class="pj-head">
          <div><h1>${esc(project.title || "Untitled")}</h1><p class="pg-lead">${esc(about)}.</p></div>
          ${clips.length ? `<button type="button" class="fv-make" data-action="export-all">${ic("download", 17)}Export all clips</button>` : ""}
        </header>
        ${project.error ? projectError(project) : ""}
        ${clips.length && src?.duration_ms ? stripHtml(project, clips) : ""}
        <div class="pj-tools" role="group" aria-label="More for this project">
          ${clips.length ? `${tool("join", "join", "Join into one video", true)}${tool("timeline", "sliders", "Reorder and split", true)}${tool("zip", "zip", "Pack as a zip", true)}` : ""}
          ${tool("auto-edit", "sparkles", "Clean up the full video", src)}
          ${tool("reanalyse", "refresh", clips.length ? "Find clips again" : "Find clips", src && !busy)}
          ${tool("delete-project", "trash", "Delete", true)}
        </div>
        ${clips.length ? `
          <section>
            <div class="pj-bar"><h2 id="bulk-count"></h2>
              <span><button type="button" data-action="pick-all" id="pj-all"></button>
              <button type="button" data-action="bulk-export">Export them</button>
              <button type="button" data-action="bulk-join">Join them</button>
              <button type="button" data-action="bulk-post-text" id="pj-posts"></button></span></div>
            <div class="pj-clips">${clips.map(clipCard).join("")}</div>
          </section>` : `<p class="pg-lead">${busy ? "TwistClip is looking for clips now." : "There are no clips yet. Press “Find clips” to look for them."}</p>`}
        ${project.auto_edit ? `<section class="pj-auto"><h2>The full video, cleaned up</h2>
          <video src="${API}/projects/${encodeURIComponent(project.id)}/auto-edit/file" controls playsinline preload="metadata"></video>
          <a class="fv-btn" href="${API}/projects/${encodeURIComponent(project.id)}/auto-edit/file" download="auto.mp4">${ic("download", 16)}Save to this computer</a></section>` : ""}
        <section class="pj-out" id="exports"></section>
      </div>`;
    quietImages(view());
    view().querySelector(".pj-auto video")?.addEventListener("error", (e) => e.target.closest("section").remove());
    view().querySelectorAll("[data-goto]").forEach((b) => b.addEventListener("click", () => {
      const to = document.getElementById(`clip-${b.dataset.goto}`);
      const calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
      to?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "center" });
      to?.focus({ preventScroll: true });
    }));
    updateBulk();
    loadExports(project);
  }

  // The whole video as film. The bright parts are the clips.
  function stripHtml(project, clips) {
    const total = project.source.duration_ms;
    const at = (ms) => `${Math.max(0, Math.min(100, (ms / total) * 100)).toFixed(2)}%`;
    const frames = Array.from({ length: 8 }, (_, i) => `<img src="${API}/projects/${esc(project.id)}/frames/${i}" alt="" data-frame>`).join("");
    const shape = ["0% 0%", ...[...clips].sort((a, b) => a.start_ms - b.start_ms).flatMap((c) => [`${at(c.start_ms)} 0%`, `${at(c.start_ms)} 100%`, `${at(c.end_ms)} 100%`, `${at(c.end_ms)} 0%`])];
    return `<div class="hm-strip pj-strip">
        <div class="hm-film" aria-hidden="true">${frames}</div>
        <div class="hm-film lit" aria-hidden="true" style="clip-path:polygon(${shape.join(",")})">${frames}</div>
        ${clips.map((c, i) => `<button type="button" class="hm-mark" data-goto="${esc(c.id)}" style="left:${at(c.start_ms)};width:${at(c.end_ms - c.start_ms)}"
          aria-label="Go to clip ${i + 1}, from ${mmss(c.start_ms)} to ${mmss(c.end_ms)}"><i>${i + 1}</i></button>`).join("")}
      </div><div class="hm-scale" aria-hidden="true"><span>0:00</span><span>${mmss(total)}</span></div>`;
  }

  function clipCard(clip, index) {
    const file = present(clip);
    const poster = `${API}/clips/${clip.id}/poster`;
    const ratio = RATIO[clip.state?.ratio] || 9 / 16;
    const mark = (name, v) => `<li><span>${name}</span><i><b style="width:${Math.max(3, Math.min(100, v))}%"></b></i></li>`;
    const act = (action, icon, name) => `<button type="button" class="pj-act" data-action="${action}" data-clip="${esc(clip.id)}">${ic(icon, 15)}${name}</button>`;
    return `<article class="cc pj-clip ${ratio > 1 ? "wide" : ""} ${state.picked.has(clip.id) ? "picked" : ""}" id="clip-${esc(clip.id)}" data-clip="${esc(clip.id)}" tabindex="-1">
      <div class="th" style="aspect-ratio:${ratio.toFixed(4)}">
        ${file
          ? `<video src="${esc(file.url)}" poster="${poster}" muted loop playsinline preload="none"></video><button type="button" class="pj-play" data-action="play" data-url="${esc(file.url)}" aria-label="Play clip ${index + 1}">${ic("play", 20)}</button>`
          : `<img src="${poster}" alt="" loading="lazy" data-poster>`}
        <button type="button" class="pick" data-action="pick" data-clip="${esc(clip.id)}" aria-pressed="${state.picked.has(clip.id)}" aria-label="Choose clip ${index + 1}">${ic("check", 15)}</button>
        <span class="dur">${mmss(clip.duration_ms)}</span>
      </div>
      <div class="pj-say">
        <h3><i>${index + 1}</i>${esc(clip.title || "Untitled clip")}</h3>
        <p>${esc(clip.rationale || "")}</p>
        <div class="pj-score"><strong aria-label="Score ${Math.round(clip.score)} out of 100">${Math.round(clip.score)}</strong>
          <ul>${mark("Opening", clip.hook)}${mark("Flow", clip.flow)}${mark("Value", clip.value)}${mark("Trend", clip.trend)}</ul></div>
        <div class="fv-acts">
          ${file
            ? `<button type="button" class="fv-make" data-action="edit">${ic("scissors", 16)}Edit</button><a class="fv-btn" href="${esc(file.url)}" download>${ic("download", 16)}Save</a>`
            : `<button type="button" class="fv-make" data-action="render-clip">${ic("download", 16)}Export</button><button type="button" class="fv-btn" data-action="edit">${ic("scissors", 16)}Edit</button>`}
        </div>
        <div class="pj-acts">${file ? act("render-clip", "refresh", "Export again") : ""}${act("post-text", "copy", clip.post ? "See post text" : "Write post text")}${act("explain-clip", "sparkles", "Why this clip?")}</div>
      </div>
    </article>`;
  }

  function updateBulk() {
    const count = document.getElementById("bulk-count");
    if (!count) return;
    const total = state.project?.clips?.length || 0;
    const n = state.picked.size;
    count.textContent = n ? `${n} of ${plural(total, "clip")} chosen` : plural(total, "clip");
    count.closest(".pj-bar").classList.toggle("on", n > 0);
    document.getElementById("pj-all").textContent = n === total ? "Choose none" : "Choose all";
    document.getElementById("pj-posts").textContent = n ? "Write post texts for them" : "Write post texts for all";
    document.querySelectorAll("[data-action='bulk-export'],[data-action='bulk-join']").forEach((b) => { b.hidden = !n; });
    document.querySelectorAll(".pj-clip .pick").forEach((b) => b.setAttribute("aria-pressed", String(state.picked.has(b.dataset.clip))));
  }

  async function loadExports(project) {
    let packs = [];
    try { packs = (await api(`/projects/${project.id}/exports`)).items || []; } catch { /* the clips below still show */ }
    const box = document.getElementById("exports");
    if (!box || state.project?.id !== project.id) return;
    const files = (project.clips || []).flatMap((clip) => {
      const r = present(clip);
      return r ? [{ ...r, clip_id: clip.id, title: clip.title, duration_ms: clip.duration_ms }] : [];
    });
    if (!files.length && !packs.length) { box.remove(); return; }
    box.innerHTML = `<h2>Finished files</h2>
      ${files.length ? `<div class="lb-grid">${files.map(tile).join("")}</div>` : ""}
      ${packs.length ? `<ul class="pj-packs">${packs.map((p) => `<li><b>${esc(p.name)}</b><span>${mb(p.bytes)}</span><a class="fv-btn" href="${esc(p.url)}" download>${ic("download", 16)}Save</a></li>`).join("")}</ul>` : ""}`;
    quietImages(box);
  }

  // ---- finished videos -------------------------------------------------------

  function tile(it) {
    return `<article class="lb-item">
      <button type="button" class="lb-pic" data-action="play" data-url="${esc(it.url)}" aria-label="Play ${esc(it.title || "video")}">
        <img src="${API}/clips/${esc(it.clip_id)}/poster" alt="" loading="lazy" data-frame><span class="pj-play">${ic("play", 20)}</span>
        ${it.duration_ms ? `<i>${mmss(it.duration_ms)}</i>` : ""}</button>
      <b>${esc(it.title || "Clip")}</b>
      <span class="lb-meta">${it.project_title ? `<a href="#/project/${esc(it.project_id)}">${esc(it.project_title)}</a>` : ""}<span>${it.short_side ? `${it.short_side}p, ` : ""}${mb(it.bytes)}</span></span>
      <span class="lb-acts"><a href="${esc(it.url)}" download>${ic("download", 15)}Save</a><button type="button" data-action="publish-export" data-clip="${esc(it.clip_id)}">${ic("upload", 15)}Post</button></span>
    </article>`;
  }

  const waiting = `<div class="lb-grid" aria-hidden="true">${`<span class="lb-wait"></span>`.repeat(4)}</div>`;

  async function finished(box, empty) {
    box.innerHTML = waiting;
    try {
      const items = (await api("/exports")).items || [];
      if (!box.isConnected) return null;
      const here = items.filter((it) => it.url);
      box.innerHTML = here.length ? `<div class="lb-grid">${here.map(tile).join("")}</div>` : empty;
      quietImages(box);
      return { here, gone: items.length - here.length };
    } catch (err) {
      if (box.isConnected) box.innerHTML = `<p class="su-said bad">${ic("close", 16)}<span>${esc(err.message)}</span></p>`;
      return null;
    }
  }

  async function renderLibrary() {
    view().innerHTML = `
      <div class="pg" id="lb">
        <header class="pj-head"><div><h1>Asset library</h1><p class="pg-lead" id="lb-say">Every video you exported.</p></div>
          <a class="fv-btn" href="#/social">${ic("upload", 16)}Social accounts</a></header>
        <div id="lb-box"></div>
      </div>`;
    const got = await finished(document.getElementById("lb-box"), `<div class="pg-empty"><h2>No finished videos yet</h2><p>Open a project and press Export. The finished video shows up here, ready to play, save or post.</p><a class="fv-make" href="#/projects">Open your projects</a></div>`);
    const say = document.getElementById("lb-say");
    if (!got || !say || !got.here.length) return;
    say.textContent = `${plural(got.here.length, "finished video")}, ${mb(got.here.reduce((n, it) => n + (it.bytes || 0), 0))} in all.${got.gone ? ` ${plural(got.gone, "older one is", "older ones are")} no longer on this computer.` : ""}`;
  }

  // ---- posting ---------------------------------------------------------------

  async function renderSocial() {
    const [set, link] = await Promise.all([api("/settings").catch(() => ({})), api("/postiz/status").catch(() => ({}))]);
    state.postizKeySet = Boolean(set.keys?.postiz_key?.set);
    state.postizTokenType = link.token_type || "none";
    // Signing in only works with a client ID from Postiz. Everyone else uses a key.
    const signIn = Boolean(link.oauth_configured);
    const keyBox = `<p class="pg-lead">In Postiz, open Settings, Developers, Public API. Copy the key and paste it here. Postiz needs an active plan for this.</p>
            <div class="so-key"><input id="postiz-key" type="password" placeholder="Your Postiz key" aria-label="Postiz key" autocomplete="off" spellcheck="false">
            <button type="button" class="${signIn || state.postizKeySet ? "fv-btn" : "fv-make"}" data-action="postiz-save-key">Save key</button></div>`;
    if (!location.hash.startsWith("#/social")) return;
    view().innerHTML = `
      <div class="pg" id="so">
        <h1>Post to social media</h1>
        <p class="pg-lead">Postiz is the service that holds your TikTok, YouTube and other accounts. Connect it once, then post any finished video now or at a time you choose.</p>
        <section class="so-link">
          <div class="so-state"><h2>Your accounts</h2><span id="postiz-state" class="pill warn">Checking</span></div>
          <div id="social-accounts"></div>
          ${signIn || state.postizKeySet ? "" : keyBox}
          <div class="fv-acts">
            ${signIn ? `<button type="button" class="${state.postizKeySet ? "fv-btn" : "fv-make"}" data-action="postiz-connect">${ic("plug", 16)}${state.postizKeySet ? "Connect again" : "Connect with Postiz"}</button>` : ""}
            <a class="fv-btn" href="https://app.postiz.com" target="_blank" rel="noopener">Add an account in Postiz</a>
            <button type="button" class="fv-btn" data-action="postiz-check">${ic("refresh", 16)}Check again</button>
          </div>
          ${signIn || state.postizKeySet ? `<details class="fv-more"><summary>${state.postizKeySet ? "Change the Postiz key" : "Use a Postiz key instead"}</summary>
            ${keyBox}</details>` : ""}
        </section>
        <section><h2>Ready to post</h2><div id="social-clips"></div></section>
      </div>`;
    await Promise.all([loadAccounts(), finished(document.getElementById("social-clips"), `<p class="pg-lead">No finished videos yet. Export a clip and it shows up here.</p>`)]);
  }

  async function loadAccounts() {
    const box = document.getElementById("social-accounts");
    if (!box) return;
    const say = (kind, pill, html) => {
      const p = document.getElementById("postiz-state");
      if (p) { p.className = `pill ${kind}`; p.textContent = pill; }
      box.innerHTML = html;
    };
    if (!state.postizKeySet) { say("warn", "Not connected", `<p class="pg-lead">Postiz is not connected yet.</p>`); return; }
    say("warn", "Checking", "");
    try {
      const data = await api("/postiz/integrations");
      if (data.error) throw new Error(data.error);
      const items = Array.isArray(data) ? data : data.items || [];
      say("ok", "Connected", items.length
        ? `<ul class="su-accounts">${items.map((i) => `<li><b>${esc(i.name || i.id)}</b><span>${esc(i.type || "Account")}</span></li>`).join("")}</ul>`
        : `<p class="pg-lead">Postiz is connected, but it has no accounts yet. Add one in Postiz, then press Check again.</p>`);
    } catch (err) { say("bad", "Needs attention", `<p class="su-said bad">${ic("close", 16)}<span>${esc(err.message)}</span></p>`); }
  }

  return { renderList, renderProject, renderLibrary, renderSocial, loadAccounts, updateBulk };
}
