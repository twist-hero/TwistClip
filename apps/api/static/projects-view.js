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

  const DIRECT = {
    youtube: {
      name: "YouTube", id: "youtube_client_id", secret: "youtube_client_secret", idName: "Client ID", secretName: "Client secret",
      says: "Videos go straight to your channel, now or at a time you choose. Free.",
      steps: () => [
        `Open <a href="https://console.cloud.google.com/auth/overview/personal" target="_blank" rel="noopener">Google's sign-in setup</a> with the Google account that owns your channel. Choose <b>Desktop app</b>, tick the terms and press Continue. Google shows the secret only once, so keep that page open.`,
        `Open <a href="https://console.cloud.google.com/apis/library/youtube.googleapis.com" target="_blank" rel="noopener">YouTube Data API v3</a> in the same project and press Enable.`,
        "Copy the Client ID and the Client secret into the boxes below.",
      ],
    },
    tiktok: {
      name: "TikTok", id: "tiktok_client_key", secret: "tiktok_client_secret", idName: "Client key", secretName: "Client secret",
      says: "Videos go to your TikTok inbox. You add the text and press Post in the TikTok app. Up to 5 videos can wait there each day.",
      steps: () => [
        `Sign in at <a href="https://developers.tiktok.com/apps/" target="_blank" rel="noopener">TikTok for Developers</a> and create an app. Switch it to <b>Sandbox</b> and create a sandbox. No review is needed.`,
        "Add the products <b>Login Kit</b> and <b>Content Posting API</b>.",
        `In Login Kit choose <b>Desktop</b> and paste this address:<span class="so-copy"><code>http://127.0.0.1:*/callback/tiktok/</code><button type="button" class="fv-btn" data-action="copy-text" data-text="http://127.0.0.1:*/callback/tiktok/">${ic("copy", 16)}Copy</button></span>`,
        "Under Sandbox settings add your own TikTok account as a target user, then press Apply changes. TikTok can take up to an hour to show it.",
        "Copy the sandbox's Client key and Client secret into the boxes below.",
      ],
    },
  };

  // TwistClip's own TikTok app, once twistclip.site offers it: { tiktok, approved }.
  let onePress = {};

  function directCard(p, now) {
    const d = DIRECT[p];
    // Someone connected with their own app keeps that card, so "Connect again" stays with their app.
    const quick = p === "tiktok" && (now.one_press || (onePress.tiktok && !now.connected));
    const box = `<ol class="so-steps">${d.steps().map((s) => `<li>${s}</li>`).join("")}</ol>
      <div class="so-key"><input id="so-${p}-id" type="text" placeholder="${d.idName}" aria-label="${d.name} ${d.idName}" autocomplete="off" spellcheck="false">
        <input id="so-${p}-secret" type="password" placeholder="${d.secretName}" aria-label="${d.name} ${d.secretName}" autocomplete="off" spellcheck="false">
        <button type="button" class="${now.configured ? "fv-btn" : "fv-make"}" data-action="direct-save" data-platform="${p}">${ic("plug", 16)}Save and connect</button></div>`;
    const pill = now.connected ? ["ok", "Connected"] : ["warn", now.configured ? "Ready to connect" : "Not connected"];
    return `<div class="so-state"><h2>${d.name}</h2><span class="pill ${pill[0]}">${pill[1]}</span></div>
      ${now.connected ? `<ul class="su-accounts"><li><b>${esc(now.name || d.name)}</b><span>${d.name}</span></li></ul>` : ""}
      <p class="pg-lead">${d.says}</p>
      ${quick ? `${onePress.tiktok && !onePress.approved && !now.connected ? `<p class="fv-note">This is still being tested, so TikTok only lets in accounts that TwistClip has added. If TikTok refuses yours, use your own TikTok app below.</p>` : ""}
        <div class="fv-acts">
          ${onePress.tiktok ? `<button type="button" class="${now.connected ? "fv-btn" : "fv-make"}" data-action="direct-connect" data-platform="${p}" data-one-press="1">${ic("plug", 16)}${now.connected ? "Connect again" : `Connect ${d.name}`}</button>` : ""}
          ${now.connected ? `<button type="button" class="fv-btn" data-action="direct-disconnect" data-platform="${p}">Disconnect</button>` : ""}</div>
        <details class="fv-more"${now.configured && !now.connected ? " open" : ""}><summary>Use your own ${d.name} app instead</summary>
          ${now.configured ? `<div class="fv-acts"><button type="button" class="fv-btn" data-action="direct-connect" data-platform="${p}">${ic("plug", 16)}Connect with my own app</button></div>` : ""}${box}</details>` : now.configured ? `<div class="fv-acts">
          <button type="button" class="${now.connected ? "fv-btn" : "fv-make"}" data-action="direct-connect" data-platform="${p}">${ic("plug", 16)}${now.connected ? "Connect again" : `Connect ${d.name}`}</button>
          ${now.connected ? `<button type="button" class="fv-btn" data-action="direct-disconnect" data-platform="${p}">Disconnect</button>` : ""}</div>
        <details class="fv-more"><summary>Change the ${d.idName} and secret</summary>${box}</details>` : box}`;
  }

  async function paintDirect(only) {
    const got = await api("/direct/status");
    Object.keys(DIRECT).filter((p) => !only || p === only).forEach((p) => {
      const box = document.getElementById(`so-${p}`);
      if (box) box.innerHTML = directCard(p, got[p] || {});
    });
    return got;
  }

  /** Ask twistclip.site without holding the page up. Nothing changes when it cannot be reached. */
  async function offerOnePress() {
    const got = await api("/direct/one-press").catch(() => ({}));
    const changed = Boolean(got.tiktok) !== Boolean(onePress.tiktok) || Boolean(got.approved) !== Boolean(onePress.approved);
    onePress = got;
    const typing = [...document.querySelectorAll("#so-tiktok input")].some((i) => i.value || i === document.activeElement);
    if (changed && !typing) await paintDirect("tiktok");
  }

  // Signing in happens in another tab, so ask until it is done.
  const signInTurn = {};
  async function waitForDirect(platform) {
    const turn = signInTurn[platform] = (signInTurn[platform] || 0) + 1;
    const before = (await api("/direct/status"))[platform] || {};
    if (before.connected) return;
    for (let i = 0; i < 200 && turn === signInTurn[platform] && location.hash.startsWith("#/social"); i++) {
      await new Promise((done) => setTimeout(done, 2000));
      const now = await api("/direct/status").catch(() => null);
      if (now?.[platform]?.connected) { if (turn === signInTurn[platform]) await paintDirect(platform); return DIRECT[platform].name; }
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
    const [set, link, direct] = await Promise.all([api("/settings").catch(() => ({})), api("/postiz/status").catch(() => ({})), api("/direct/status").catch(() => ({}))]);
    state.postizKeySet = Boolean(set.keys?.postiz_key?.set);
    state.postizTokenType = link.token_type || "none";
    // Signing in only works with a client ID from Postiz. Everyone else uses a key.
    const signIn = Boolean(link.oauth_configured);
    const keyBox = `<p class="pg-lead">In Postiz, open Settings, Developers, Public API. Copy the key and paste it here. Postiz needs an active plan for this.</p>
            <div class="so-key"><input id="postiz-key" type="password" placeholder="Your Postiz key" aria-label="Postiz key" autocomplete="off" spellcheck="false">
            <button type="button" class="fv-btn" data-action="postiz-save-key">Save key</button></div>`;
    if (!location.hash.startsWith("#/social")) return;
    view().innerHTML = `
      <div class="pg" id="so">
        <h1>Post to social media</h1>
        <p class="pg-lead">Connect an account once, then post any finished video from here. Your sign-in stays on this computer.</p>
        ${Object.keys(DIRECT).map((p) => `<section class="so-link" id="so-${p}">${directCard(p, direct[p] || {})}</section>`).join("")}
        <section class="so-link">
          <div class="so-state"><h2>More accounts with Postiz</h2><span id="postiz-state" class="pill">Checking</span></div>
          <p class="pg-lead">For Instagram, Facebook, X and others. Postiz is a separate paid service that holds those accounts for you.</p>
          <div id="social-accounts"></div>
          ${signIn || state.postizKeySet ? `<div class="fv-acts">
            ${signIn ? `<button type="button" class="fv-btn" data-action="postiz-connect">${ic("plug", 16)}${state.postizKeySet ? "Connect again" : "Connect with Postiz"}</button>` : ""}
            <a class="fv-btn" href="https://app.postiz.com" target="_blank" rel="noopener">Add an account in Postiz</a>
            <button type="button" class="fv-btn" data-action="postiz-check">${ic("refresh", 16)}Check again</button>
          </div>` : ""}
          <details class="fv-more"><summary>${state.postizKeySet ? "Change the Postiz key" : "Use a Postiz key"}</summary>
            ${keyBox}</details>
        </section>
        <section><h2>Ready to post</h2><div id="social-clips"></div></section>
      </div>`;
    await Promise.all([offerOnePress(), loadAccounts(), finished(document.getElementById("social-clips"), `<p class="pg-lead">No finished videos yet. Export a clip and it shows up here.</p>`)]);
  }

  async function loadAccounts() {
    const box = document.getElementById("social-accounts");
    if (!box) return;
    const say = (kind, pill, html) => {
      const p = document.getElementById("postiz-state");
      if (p) { p.className = `pill ${kind}`; p.textContent = pill; }
      box.innerHTML = html;
    };
    if (!state.postizKeySet) { say("", "Optional", ""); return; }
    say("warn", "Checking", "");
    try {
      const data = await api("/postiz/integrations");
      if (data.error || data.warning) throw new Error(data.error || data.warning);
      const items = (data.items || []).filter((i) => !i.direct);
      say("ok", "Connected", items.length
        ? `<ul class="su-accounts">${items.map((i) => `<li><b>${esc(i.name || i.id)}</b><span>${esc(i.type || "Account")}</span></li>`).join("")}</ul>`
        : `<p class="pg-lead">Postiz is connected, but it has no accounts yet. Add one in Postiz, then press Check again.</p>`);
    } catch (err) { say("bad", "Needs attention", `<p class="su-said bad">${ic("close", 16)}<span>${esc(err.message)}</span></p>`); }
  }

  return { renderList, renderProject, renderLibrary, renderSocial, loadAccounts, paintDirect, saveDirect, waitForDirect, updateBulk };
}
