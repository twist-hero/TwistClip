// Everything you have made: the list of projects, one project with its clips,
// the finished videos, and posting them.

const RATIO = { "9:16": 9 / 16, "4:5": 4 / 5, "1:1": 1, "16:9": 16 / 9 };
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const running = (p) => (p.jobs || []).find((j) => j.status === "queued" || j.status === "running");
const present = (clip) => (clip.renders || []).find((r) => r.present);

const GROUPS = [
  ["all", "All", () => true, "list"],
  ["progress", "Working", (p) => Boolean(running(p)), "refresh"],
  ["ready", "Ready to export", (p) => !running(p) && !p.error && p.counts?.clips && !p.counts?.rendered, "scissors"],
  ["exported", "Exported", (p) => !running(p) && !p.error && p.counts?.rendered, "check"],
  ["failed", "Stopped", (p) => !running(p) && p.error, "alert"],
];
const SORTS = [
  ["newest", "Last changed", (a, b) => (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0)],
  ["oldest", "Oldest first", (a, b) => (a.created_at || 0) - (b.created_at || 0)],
  ["title", "Name", (a, b) => String(a.title || "").localeCompare(String(b.title || ""))],
];

export function createProjects({ state, view, api, API, esc, mmss, ago, mb, ic, quietImages, uploadMany, reload, projectError, confirmAction, toast }) {
  const list = { q: "", group: "all", sort: "newest", naming: null };
  const gone = new Set();  // deleted here; a slower answer from the server must not bring one back
  const leaving = new Set();  // being deleted right now
  let timer = null;

  // ---- every project ---------------------------------------------------------

  const kept = () => state.projects.filter((p) => !gone.has(p.id));

  function status(p) {
    const job = running(p);
    if (job) return ["busy", "refresh", job.status === "queued" ? "Waiting" : `Working, ${Math.round((job.progress || 0) * 100)}%`];
    if (p.error) return ["bad", "alert", "Stopped"];
    if (p.counts?.rendered) return ["done", "check", "Exported"];
    if (p.counts?.clips) return ["ready", "scissors", "Ready to export"];
    if (p.auto_edit) return ["done", "wand", "Cleaned up"];
    return ["", "folder", "No clips yet"];
  }

  function projectCard(p) {
    const id = esc(p.id);
    const name = esc(p.title || p.id);
    const job = running(p);
    const [kind, icon, words] = status(p);
    const clips = p.counts?.clips || 0;
    const made = p.counts?.rendered || 0;
    return `<article class="pc${leaving.has(p.id) ? " leaving" : ""}" data-card="${id}">
      <a class="pc-pic" href="#/project/${id}" tabindex="-1" aria-hidden="true">
        ${ic("play", 26)}<img src="${API}/projects/${id}/frames/2" alt="" loading="lazy" data-frame>
        <span class="pc-state ${kind}">${ic(icon, 15)}${words}</span>
        ${p.source?.duration_ms ? `<i>${mmss(p.source.duration_ms)}</i>` : ""}
        ${job ? `<span class="hm-bar"><span style="width:${(job.progress || 0) * 100}%"></span></span>` : ""}
      </a>
      <div class="pc-body">
        ${list.naming === p.id ? `<form class="pc-name" data-name="${id}">
          <input value="${name}" maxlength="200" aria-label="Project name" autocomplete="off">
          <button type="submit" aria-label="Save the name" title="Save">${ic("check", 19)}</button>
          <button type="button" data-pc="keep" data-id="${id}" aria-label="Keep the old name" title="Cancel">${ic("close", 19)}</button>
        </form>` : `<div class="pc-top"><a class="pc-title" href="#/project/${id}">${name}<span class="sr">, ${words}</span></a>
          <span class="pc-acts">
            <button type="button" data-pc="rename" data-id="${id}" aria-label="Rename ${name}" title="Rename">${ic("pencil", 18)}</button>
            <button type="button" class="del" data-pc="delete" data-id="${id}" aria-label="Delete ${name}" title="Delete">${ic("trash", 18)}</button>
          </span></div>`}
        <ul class="pc-facts">
          <li>${ic("scissors", 15)}${plural(clips, "clip")}</li>
          ${made ? `<li>${ic("download", 15)}${made} exported</li>` : ""}
          <li>${ic("clock", 15)}<time>${esc(ago(p.updated_at || p.created_at))}</time></li>
        </ul>
      </div>
    </article>`;
  }

  async function removeProject(id) {
    const p = kept().find((x) => x.id === id);
    if (!p || leaving.has(id)) return;
    const message = `${running(p) ? "It is still being worked on, and deleting it stops that. " : ""}Its clips and finished videos are deleted too. This cannot be undone.`;
    const sure = await confirmAction(message, { title: `Delete ${p.title || "this project"}?` });
    const button = () => document.querySelector(`#plist [data-pc="delete"][data-id="${CSS.escape(id)}"]`);
    if (!sure) { button()?.focus(); return; }
    const cards = [...document.querySelectorAll("#plist [data-card]")].map((el) => el.dataset.card);
    const at = cards.indexOf(id);
    const next = cards[at + 1] || cards[at - 1];
    if (leaving.has(id)) return;
    leaving.add(id);
    button()?.closest("[data-card]")?.classList.add("leaving");
    try {
      await api(`/projects/${id}`, { method: "DELETE" });
    } catch (err) {
      toast(err, true);
      await reload();
      leaving.delete(id);
      paintList();
      return;
    }
    leaving.delete(id);
    gone.add(id);
    state.projects = kept();
    toast(`Deleted ${p.title || "the project"}.`);
    if (!document.getElementById("pj-list")) return;
    if (!state.projects.length) renderList(); else paintList();
    (document.querySelector(`#plist [data-card="${CSS.escape(next || "")}"] .pc-title`) || document.querySelector("#plist .pc-title, #pj-list .fv-make"))?.focus();
  }

  async function saveName(form) {
    const id = form.dataset.name;
    const p = state.projects.find((x) => x.id === id);
    const title = form.querySelector("input").value.trim();
    if (p && title && title !== p.title) {
      try {
        await api(`/projects/${id}`, { method: "PATCH", body: { title } });
        p.title = title;
      } catch (err) { toast(err, true); return; }
    }
    stopNaming(id);
  }

  function stopNaming(id) {
    list.naming = null;
    paintList();
    document.querySelector(`#plist [data-pc="rename"][data-id="${CSS.escape(id)}"]`)?.focus();
  }

  function totals() {
    const all = kept();
    const sum = (key) => all.reduce((n, p) => n + (p.counts?.[key] || 0), 0);
    return `<li>${ic("folder", 17)}${plural(all.length, "project")}</li><li>${ic("scissors", 17)}${plural(sum("clips"), "clip")}</li><li>${ic("download", 17)}${sum("rendered")} exported</li>`;
  }

  function renderList() {
    state.project = null;
    list.naming = null;
    clearTimeout(timer);
    const any = kept().length > 0;
    view().innerHTML = `
      <div class="pg" id="pj-list">
        <div class="pj-head"><div><h1>Your projects</h1>
          ${any ? `<ul class="pc-facts pj-sum" id="pj-sum"></ul>` : ""}</div>
          ${any ? `<a class="fv-make" href="#/home">${ic("plus", 18)}New project</a>` : ""}</div>
        ${any ? `
        <div class="pj-find">
          <label class="pg-search">${ic("search", 18)}<span class="sr">Search projects</span><input id="pq" type="search" placeholder="Search by name" value="${esc(list.q)}"></label>
          <label class="pj-sort"><span>Sort by</span><select id="ps">${SORTS.map(([id, name]) => `<option value="${id}" ${id === list.sort ? "selected" : ""}>${name}</option>`).join("")}</select></label>
        </div>
        <p class="sr" id="pj-said" role="status"></p>
        <div class="hm-modes pj-groups" role="group" aria-label="Which projects" id="pj-groups"></div>
        <div id="plist"></div>` : `<div class="pg-empty pj-none">${ic("folder", 40)}<h2>Nothing here yet</h2>
          <p>Add a video on Home, or add several at once below. Each one becomes a project you can come back to.</p>
          <a class="fv-make" href="#/home">${ic("plus", 18)}New project</a></div>`}
        <section class="pj-batch" id="pj-batch">
          <span class="pj-mark">${ic("upload", 24)}</span>
          <div><h2>Add several videos at once</h2>
            <p>Each one becomes its own project, with the standard settings: tall clips with captions.</p>
            <p id="batchStatus" role="status"></p>
            <div id="batchJobs"></div></div>
          <div class="fv-acts">
            <label class="fv-btn" for="batchFiles">${ic("folder", 16)}<span id="batchFileCount">Choose files</span></label>
            <input id="batchFiles" type="file" multiple accept="video/*,audio/*" class="sr">
            <button type="button" class="fv-make" id="batchBtn" disabled>${ic("scissors", 17)}Upload and make clips</button>
          </div>
        </section>
      </div>`;
    const root = document.getElementById("pj-list");
    document.getElementById("pq")?.addEventListener("input", (e) => { list.q = e.target.value; paintList(); });
    document.getElementById("ps")?.addEventListener("change", (e) => { list.sort = e.target.value; paintList(); });
    root.addEventListener("submit", (e) => {
      const form = e.target.closest("[data-name]");
      if (!form) return;
      e.preventDefault();
      saveName(form);
    });
    root.addEventListener("keydown", (e) => {
      const form = e.target.closest("[data-name]");
      if (form && e.key === "Escape") { e.preventDefault(); stopNaming(form.dataset.name); }
    });
    root.addEventListener("click", (e) => {
      const act = e.target.closest("[data-pc]");
      if (act?.dataset.pc === "delete") { removeProject(act.dataset.id); return; }
      if (act?.dataset.pc === "keep") { stopNaming(act.dataset.id); return; }
      if (act?.dataset.pc === "rename") {
        list.naming = act.dataset.id;
        paintList();
        root.querySelector("[data-name] input")?.select();
        return;
      }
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
    const found = kept().filter((p) => (p.title || "").toLowerCase().includes(list.q.trim().toLowerCase()));
    const groups = GROUPS.map(([id, name, test, icon]) => [id, name, found.filter(test), icon]).filter(([id, , items]) => id === "all" || items.length);
    if (!groups.some(([id]) => id === list.group)) list.group = "all";
    document.getElementById("pj-groups").innerHTML = groups.map(([id, name, items, icon]) => `<button type="button" data-group="${id}" aria-pressed="${id === list.group}">${ic(icon, 16)}${name} <span>${items.length}</span></button>`).join("");
    const items = [...groups.find(([id]) => id === list.group)[2]].sort(SORTS.find(([id]) => id === list.sort)[2]);
    document.getElementById("pj-sum").innerHTML = totals();
    const said = document.getElementById("pj-said");
    const words = `${plural(items.length, "project")} shown`;
    if (said.textContent !== words) said.textContent = words;
    box.innerHTML = items.length ? `<div class="pc-grid">${items.map(projectCard).join("")}</div>` : `<p class="pg-lead">No project has “${esc(list.q)}” in its name.</p>`;
    quietImages(box);
  }

  // The page redraws while something is being made; whoever is on a button stays on it.
  function repaintQuietly() {
    const on = document.activeElement?.closest?.("#pj-list a, #pj-list button");
    const card = on?.closest("[data-card]")?.dataset.card;
    const spot = on?.dataset.group ? `[data-group="${on.dataset.group}"]`
      : card ? `[data-card="${CSS.escape(card)}"] ${on.dataset.pc ? `[data-pc="${on.dataset.pc}"]` : ".pc-title"}` : "";
    paintList();
    if (spot) document.querySelector(`#pj-list ${spot}`)?.focus({ preventScroll: true });
  }

  function follow() {
    if (!kept().some(running)) return;
    timer = setTimeout(async () => {
      if (!document.getElementById("pj-list")) return;
      await reload();
      if (!document.getElementById("pj-list")) return;
      if (!list.naming) repaintQuietly();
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
          <a class="fv-btn" href="${API}/projects/${encodeURIComponent(project.id)}/auto-edit/file" download="auto.mp4">${ic("download", 16)}Save to this ${state.me?.phone ? "phone" : "computer"}</a></section>` : ""}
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
          <a class="fv-btn" href="#/social">${ic("upload", 16)}Social profiles</a></header>
        <div id="lb-box"></div>
      </div>`;
    const got = await finished(document.getElementById("lb-box"), `<div class="pg-empty"><h2>No finished videos yet</h2><p>Open a project and press Export. The finished video shows up here, ready to play, save or post.</p><a class="fv-make" href="#/projects">Open your projects</a></div>`);
    const say = document.getElementById("lb-say");
    if (!got || !say || !got.here.length) return;
    say.textContent = `${plural(got.here.length, "finished video")}, ${mb(got.here.reduce((n, it) => n + (it.bytes || 0), 0))} in all.${got.gone ? ` ${plural(got.gone, "older one is", "older ones are")} no longer on this computer.` : ""}`;
  }

  // ---- posting ---------------------------------------------------------------

  const MARKS = {
    youtube: '<path d="M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.5 12 3.5 12 3.5s-7.5 0-9.4.6A3 3 0 0 0 .5 6.2 31 31 0 0 0 0 12a31 31 0 0 0 .5 5.8 3 3 0 0 0 2.1 2.1c1.9.6 9.4.6 9.4.6s7.5 0 9.4-.6a3 3 0 0 0 2.1-2.1A31 31 0 0 0 24 12a31 31 0 0 0-.5-5.8zM9.6 15.6V8.4l6.2 3.6z"/>',
    tiktok: '<path d="M12.5 0h3.9c.1 1.5.6 3.1 1.8 4.2 1.1 1.1 2.7 1.6 4.2 1.8v4c-1.4 0-2.9-.3-4.2-1-.6-.2-1.1-.6-1.6-.9v8.8a7.6 7.6 0 0 1-1.4 3.9 7.4 7.4 0 0 1-10 2.2 7.5 7.5 0 0 1-3.6-5.7v-1.5a7.5 7.5 0 0 1 8.7-6.7v4.5a3.4 3.4 0 0 0-4.4 2.1c-.2.5-.1 1.1-.1 1.6a3.4 3.4 0 0 0 6.2 1.3c.2-.4.4-.7.4-1.1.1-1.8.1-3.6.1-5.4z"/>',
  };
  const mark = (p, size) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="currentColor" aria-hidden="true">${MARKS[p]}</svg>`;
  const away = (url, words) => `<a class="fv-btn" href="${url}" target="_blank" rel="noopener">${words}</a>`;

  const DIRECT = {
    youtube: {
      name: "YouTube", id: "youtube_client_id", secret: "youtube_client_secret", idName: "Client ID", secretName: "Client secret",
      says: "Post to your channel, now or at a time you choose.",
      sees: "TwistClip sees your channel's name and uploads only the videos you choose. It does not change or delete your other videos.",
      rules: [["YouTube terms", "https://www.youtube.com/t/terms"], ["Google privacy policy", "https://policies.google.com/privacy"]],
      testing: "Google has not checked TwistClip yet, so it shows a warning before you sign in, and only a limited number of people can connect. You can also use your own YouTube app.",
      steps: [
        ["Make a sign-in at Google", "Use the Google account that owns your channel. Choose <b>Desktop app</b>, tick the terms and press Continue. Google shows the secret only once, so keep that page open.",
          away("https://console.cloud.google.com/auth/overview/personal", "Open Google's sign-in setup")],
        ["Turn on uploads", "Press Enable on this page, in the same Google project.",
          away("https://console.cloud.google.com/apis/library/youtube.googleapis.com", "Open YouTube Data API v3")],
      ],
    },
    tiktok: {
      name: "TikTok", id: "tiktok_client_key", secret: "tiktok_client_secret", idName: "Client key", secretName: "Client secret",
      says: "Send clips to your TikTok inbox, or straight to your profile.",
      sees: "TwistClip sees your TikTok name and sends only the videos you choose. It does not read your other videos or messages.",
      rules: [["TikTok terms", "https://www.tiktok.com/legal/terms-of-service"]],
      testing: "TikTok has not approved TwistClip yet, so it may only let in accounts that TwistClip has added. If TikTok says something about a sandbox, yours is not added: use your own TikTok app.",
      steps: [
        ["Make a TikTok app", "Sign in and create an app. Switch it to <b>Sandbox</b> and create a sandbox. No review is needed.",
          away("https://developers.tiktok.com/apps/", "Open TikTok for Developers")],
        ["Add two products", "Add <b>Login Kit</b> and <b>Content Posting API</b>. In Login Kit choose <b>Desktop</b> and paste this address:",
          `<code>http://127.0.0.1:*/callback/tiktok/</code><button type="button" class="fv-btn" data-action="copy-text" data-text="http://127.0.0.1:*/callback/tiktok/">${ic("copy", 16)}Copy</button>`],
        ["Add your own account", "Under Sandbox settings add your TikTok account as a target user, then press Apply changes. TikTok can take up to an hour to show it."],
      ],
    },
  };

  // TwistClip's own apps, as far as twistclip.site offers them: { youtube: { approved }, tiktok: { approved } }.
  let onePress = {};
  const opened = new Set(); // the platforms whose setup steps are open

  // TikTok asks for exactly these words, next to its logo.
  const TIKTOK_LABEL = "Continue with TikTok";
  const connectWords = (d) => d.name === "TikTok" ? TIKTOK_LABEL : `Connect ${d.name}`;

  const connectButton = (p, words, { quick, profile, main } = {}) =>
    `<button type="button" class="${main ? "fv-make" : "so-quiet"}" data-action="direct-connect" data-platform="${p}"${quick ? ` data-one-press="1"` : ""}${profile ? ` data-profile="1"` : ""}>${main ? (words === TIKTOK_LABEL ? mark("tiktok", 17) : ic("plug", 16)) : ""}${words}</button>`;

  /** What TwistClip gets from the account, shown before and after connecting. Google asks for this inside the app. */
  const privacyNote = (d) => `<p class="so-says so-note">${d.sees} ${[["TwistClip privacy policy", "https://twistclip.site/privacy"], ...d.rules]
    .map(([words, url]) => `<a href="${url}" target="_blank" rel="noopener">${words}</a>`).join(" ")}</p>`;

  /** One place a video can go. */
  const place = (on, name, says, act = "") => `<li class="${on ? "on" : ""}"><i>${on ? ic("check", 15) : ""}</i><div><b>${name}</b><p>${says}</p>${act}</div></li>`;

  function places(p, now) {
    if (p === "youtube") return place(true, "Your channel", "Public, unlisted or private, now or at a time you choose.");
    const limit = now.one_press && onePress.tiktok?.approved ? "" : ` Until TikTok approves ${now.one_press ? "TwistClip" : "your app"}, only you can see these videos and your TikTok account must be private.`;
    // One press needs twistclip.site for this step, so there is no button while it is out of reach.
    const act = now.profile || (now.one_press && !onePress.tiktok) ? "" : `
      ${now.one_press ? "" : `<p>First open <b>Content Posting API</b> in your TikTok app, turn on <b>Direct Post</b> and press Apply changes.</p>`}
      ${connectButton("tiktok", "Allow posting to my profile", { quick: now.one_press, profile: true, main: true })}`;
    return place(true, "Your TikTok inbox", "You add the text and press Post in the TikTok app. Up to 5 videos can wait there each day.")
      + place(now.profile, "Straight to your profile", `TwistClip posts it for you.${now.profile ? " Choose it when you press Post." : ""}${limit}`, act);
  }

  function setupSteps(p, now) {
    const d = DIRECT[p];
    return `<ol class="su-steps">${d.steps.map(([title, says, act]) => `<li><b>${title}</b><p>${says}</p>${act ? `<div class="fv-acts">${act}</div>` : ""}</li>`).join("")}
      <li><b>Paste the two codes</b><p>They are kept encrypted on this computer.</p><div class="so-key">
        <input id="so-${p}-id" type="text" placeholder="${d.idName}" aria-label="${d.name} ${d.idName}" autocomplete="off" spellcheck="false">
        <input id="so-${p}-secret" type="password" placeholder="${d.secretName}" aria-label="${d.name} ${d.secretName}" autocomplete="off" spellcheck="false">
        <button type="button" class="${now.configured ? "fv-btn" : "fv-make"}" data-action="direct-save" data-platform="${p}">${ic("plug", 16)}Save and connect</button></div></li></ol>`;
  }

  function directCard(p, now) {
    const d = DIRECT[p];
    // Someone connected with their own app keeps that card, so "Connect again" stays with their app.
    const offer = onePress[p];
    const quick = now.one_press || (offer && !now.connected);
    const name = now.connected ? now.name || d.name : d.name;
    const main = !now.connected;
    const connect = quick
      ? (offer ? connectButton(p, main ? connectWords(d) : "Connect again", { quick, profile: now.profile, main }) : "")
      : now.configured ? connectButton(p, main ? connectWords(d) : "Connect again", { profile: now.profile, main }) : "";
    const own = quick && now.configured ? connectButton(p, "Connect with my own app") : "";
    const words = now.configured ? "Change the codes" : quick ? `Use your own ${d.name} app` : `Set up ${d.name}`;
    const open = opened.has(p);
    return `<div class="so-who">
        <span class="so-face"${now.connected ? "" : " data-off"}>${now.connected ? `${esc([...name.trim()][0] || d.name[0]).toUpperCase()}<i>${mark(p, 15)}</i>` : mark(p, 30)}</span>
        <div><h2 dir="auto">${esc(name)}</h2><p class="so-is${now.connected ? " on" : ""}">${now.connected ? `Connected to ${d.name}` : now.configured ? "Ready to connect" : "Not connected"}</p></div>
      </div>
      ${now.connected ? `<ul class="so-to">${places(p, now)}</ul>` : `<p class="so-says">${d.says}</p>`}
      ${quick && offer && !offer.approved && !now.connected ? `<p class="so-says">${d.testing}</p>` : ""}
      ${privacyNote(d)}
      <div class="so-acts">${connect}
        ${now.connected ? `<button type="button" class="so-quiet" data-action="direct-disconnect" data-platform="${p}">Disconnect</button>` : ""}
        ${own}<button type="button" class="${main && !connect ? "fv-make" : "so-quiet"}" data-action="direct-setup" data-platform="${p}" aria-expanded="${open}" aria-controls="so-${p}-setup">${words}</button></div>
      <div class="so-setup" id="so-${p}-setup"${open ? "" : " hidden"}>${setupSteps(p, now)}</div>`;
  }

  const cardClass = (now) => `so-one${now.connected ? " on" : ""}`;

  /** Open or close the setup steps without painting the card again, so typed codes stay. */
  function toggleSetup(button) {
    const p = button.dataset.platform, open = !opened.has(p);
    opened[open ? "add" : "delete"](p);
    button.setAttribute("aria-expanded", String(open));
    document.getElementById(`so-${p}-setup`).hidden = !open;
  }

  async function paintDirect(only, fresh = false) {
    const got = await api("/direct/status");
    Object.keys(DIRECT).filter((p) => !only || p === only).forEach((p) => {
      const box = document.getElementById(`so-${p}`), now = got[p] || {};
      if (!box) return;
      if (fresh) opened.delete(p);
      box.className = cardClass(now) + (fresh ? " fresh" : "");
      box.innerHTML = directCard(p, now);
    });
    return got;
  }

  /** Ask twistclip.site without holding the page up. Nothing changes when it cannot be reached. */
  async function offerOnePress() {
    const got = await api("/direct/one-press").catch(() => ({}));
    const old = onePress;
    onePress = got;
    for (const p of Object.keys(DIRECT)) {
      const typing = [...document.querySelectorAll(`#so-${p} input`)].some((i) => i.value || i === document.activeElement);
      if (JSON.stringify(got[p]) !== JSON.stringify(old[p]) && !typing) await paintDirect(p);
    }
  }

  // Signing in happens in another tab, so ask until it is done.
  const signInTurn = {};
  async function waitForDirect(platform, profile = false) {
    const turn = signInTurn[platform] = (signInTurn[platform] || 0) + 1;
    const before = (await api("/direct/status"))[platform] || {};
    const ready = (now) => now?.connected && (!profile || now.profile);
    if (ready(before)) return;
    for (let i = 0; i < 200 && turn === signInTurn[platform] && location.hash.startsWith("#/social"); i++) {
      await new Promise((done) => setTimeout(done, 2000));
      const now = await api("/direct/status").catch(() => null);
      if (ready(now?.[platform])) { if (turn === signInTurn[platform]) await paintDirect(platform, true); return DIRECT[platform].name; }
    }
    return "";
  }

  async function saveDirect(platform) {
    const d = DIRECT[platform];
    const read = (what) => (document.getElementById(`so-${platform}-${what}`)?.value || "").trim();
    const id = read("id"), secret = read("secret");
    if (!id || !secret) throw new Error(`Paste both the ${d.idName} and the ${d.secretName}.`);
    // A sign-in belongs to the codes it was made with.
    await api(`/direct/${platform}/disconnect`, { method: "POST" });
    await api("/settings/keys", { method: "POST", body: { [d.id]: id, [d.secret]: secret } });
    await paintDirect(platform);
  }

  async function renderSocial() {
    const direct = await api("/direct/status").catch(() => ({}));
    if (!location.hash.startsWith("#/social")) return;
    // The connected ones first.
    const order = Object.keys(DIRECT).sort((a, b) => Boolean(direct[b]?.connected) - Boolean(direct[a]?.connected));
    view().innerHTML = `
      <div class="pg" id="so">
        <h1>Social profiles</h1>
        <p class="pg-lead">Connect a profile once, then post any finished video to it. Your sign-in stays on this computer.</p>
        <div class="so-list">${order.map((p) => `<section class="${cardClass(direct[p] || {})}" id="so-${p}">${directCard(p, direct[p] || {})}</section>`).join("")}</div>
        <section><h2>Ready to post</h2><div id="social-clips"></div></section>
      </div>`;
    await Promise.all([offerOnePress(), finished(document.getElementById("social-clips"), `<p class="pg-lead">No finished videos yet. Export a clip and it shows up here.</p>`)]);
  }

  return { renderList, renderProject, renderLibrary, renderSocial, paintDirect, toggleSetup, saveDirect, waitForDirect, updateBulk };
}
