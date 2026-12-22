// Brand style: every change shows at once on a real frame of the person's own
// video. The server lays the picture out with the code an export uses.

import { TEMPLATE_NAMES, assHtml, placeLogo } from "/static/captions.js";

const PLACES = [["top-left", "Top left"], ["top-right", "Top right"], ["center", "Middle"], ["bottom-left", "Bottom left"], ["bottom-right", "Bottom right"]];
const FONTS = ["Inter", "Arial", "Arial Black", "Impact", "Segoe UI", "Verdana", "Georgia", "Comic Sans MS"];
const COLOURS = ["#FFFFFF", "#FFD400", "#FF3B30", "#FF9500", "#34C759", "#00C7FF", "#007AFF", "#AF52DE"];
const SAMPLE_AT = 900;
const times = (v) => `${Number(v).toFixed(1)}×`;
const share = (v) => `${Math.round(v * 100)}%`;
const plain = (v) => String(Number(v));

export function createBrand({ state, view, api, API, esc, ic, toast }) {
  let kit = null;
  let saved = ""; // what the form said when it was last in step with the server
  let asked = 0;
  let timer = null;
  let look = null;
  let template = "word-cut";
  let touched = new Set();
  let watch = null;

  const $ = (id) => document.getElementById(id);
  const ex = () => kit.extras || {};

  const slider = (id, name, value, min, max, step, say, help = "") => `
    <label class="br-slide" for="${id}"><span>${name}<output id="${id}-out"></output></span>
      <input id="${id}" type="range" min="${min}" max="${max}" step="${step}" value="${value}" data-say="${say}">${help ? `<small>${help}</small>` : ""}</label>`;
  const place = (id, name, value) => `
    <fieldset class="br-place" id="${id}"><legend>${name}</legend>
      <div>${PLACES.map(([v, label]) => `<label class="${v}" title="${label}"><input type="radio" name="${id}" value="${v}" ${v === value ? "checked" : ""}><span class="sr">${label}</span><i></i></label>`).join("")}</div></fieldset>`;
  const colour = (id, name, value, help) => `
    <div class="br-colour"><b id="${id}-l">${name}</b><p>${help}</p>
      <div class="br-dots" role="group" aria-labelledby="${id}-l">
        ${COLOURS.map((c) => `<button type="button" data-colour="${c}" data-for="${id}" style="--c:${c}" aria-label="${c}"></button>`).join("")}
        <label class="br-any" title="Any colour"><input id="${id}-c" type="color" value="${esc(value)}"><span class="sr">${name}, any colour</span></label>
        <input id="${id}" class="br-hex" value="${esc(value)}" maxlength="7" spellcheck="false" aria-label="${name}, as a code">
      </div></div>`;
  const toggle = (id, name, help, on) => `<label class="br-switch"><input id="${id}" type="checkbox" role="switch" ${on ? "checked" : ""}><span>${name}<small>${help}</small></span></label>`;
  const text = (id, name, value, hint, extra = "") => `<label class="br-text" for="${id}"><span>${name}</span><input id="${id}" value="${esc(value || "")}" placeholder="${hint}" ${extra}></label>`;

  async function render() {
    try { kit = await api("/brand"); } catch (err) { toast(err, true); return; }
    if (!location.hash.startsWith("#/brand")) return;
    const x = ex();
    const last = state.projects.find((p) => p.source?.width);
    template = last?.options?.caption_template || "word-cut";
    touched = new Set();
    look = null;
    const templates = (state.caps?.caption_templates || []).map((t) => t.id);
    view().innerHTML = `
      <div class="pg br" id="br">
        <h1>Brand style</h1>
        <p class="pg-lead">Your look for every clip you export. Change something and watch the video beside it.</p>
        <div class="br-grid">
          <form class="br-form" autocomplete="off">
            <section><h2>Captions</h2>
              ${toggle("b-hide-caps", "Hide captions on every video", "To hide them on one clip only, turn Captions off in the editor.", x.hide_captions)}
              ${colour("b-primary", "Text", kit.primary, "White keeps the colour of each caption style.")}
              ${colour("b-accent", "Highlighted word", kit.accent, "Yellow keeps the colour of each caption style.")}
              <div class="br-two">
                ${slider("b-cap-size", "Size", x.cap_size ?? 1, 0.5, 2, 0.1, "times")}
                ${slider("b-cap-outline", "Outline", x.cap_outline ?? 2.5, 0, 6, 0.5, "plain")}
                ${slider("b-cap-box", "Dark box behind", x.cap_box ?? 0, 0, 1, 0.05, "share")}
                ${slider("b-cap-shadow", "Shadow", x.cap_shadow ?? 0, 0, 6, 0.5, "plain", "Shows when there is no box.")}
              </div>
              <div class="br-two">
                <label class="br-text" for="b-cap-align"><span>Where they sit</span><select id="b-cap-align">${[["bottom", "Near the bottom"], ["center", "In the middle"], ["top", "Near the top"]].map(([v, n]) => `<option value="${v}" ${v === (x.cap_align || "bottom") ? "selected" : ""}>${n}</option>`).join("")}</select></label>
                ${text("b-font", "Font", kit.caption_font, "Inter", 'list="b-fonts"')}<datalist id="b-fonts">${FONTS.map((f) => `<option value="${f}">`).join("")}</datalist>
              </div>
            </section>
            <section><h2>Watermark</h2>
              <p>Your name or handle on every clip. Leave it empty to use the TwistClip logo.</p>
              ${text("b-watermark", "Watermark text", kit.watermark_text, "@yourname", 'maxlength="80"')}
              ${toggle("b-wm-use-logo", "Use the logo as the watermark", "The logo takes the place of the text.", x.wm_use_logo)}
              <div class="br-two">
                ${place("b-wm-pos", "Corner", x.wm_position || "bottom-right")}
                <div>${slider("b-wm-size", "Size", x.wm_size ?? 1, 0.5, 4, 0.1, "times")}
                ${slider("b-wm-opacity", "How solid", x.wm_opacity ?? 0.35, 0, 1, 0.05, "share")}</div>
              </div>
            </section>
            <section><h2>Logo</h2>
              <p id="b-logo-help"></p>
              <div class="br-file"><img src="${kit.logo_path ? `${API}/assets/${encodeURIComponent(kit.logo_path.split(/[\\/]/).pop())}` : "/static/logo.png"}" alt="Your logo now">
                <div><b>${kit.logo_path ? esc(kit.logo_path.split(/[\\/]/).pop()) : "TwistClip logo"}</b>
                  <span class="fv-acts"><button type="button" class="fv-btn" id="b-logo-pick">${ic("upload", 16)}${kit.logo_path ? "Change" : "Choose a picture"}</button>
                  ${kit.logo_path ? `<button type="button" class="fv-btn" id="b-logo-off">Remove</button>` : ""}</span></div></div>
              <input id="b-logo-file" type="file" accept="image/*" hidden>
              <div class="br-two" id="b-logo-own">
                ${place("b-pos", "Corner", kit.logo_position)}
                <div>${slider("b-logo-opacity", "How solid", x.logo_opacity ?? 1, 0, 1, 0.05, "share")}</div>
              </div>
              ${slider("b-scale", "Logo width", kit.logo_scale, 0.02, 1, 0.01, "share")}
            </section>
            <section><h2>Intro and outro</h2>
              <p>A short video of your own, up to 30 seconds, at the start or end of every clip you export. It is saved as soon as you choose it.</p>
              <div class="br-two" id="b-bumpers"></div>
            </section>
            <section><h2>Follow line</h2>
              <p>Small text burned into every clip.</p>
              <div class="br-two">${text("b-handle", "Social handle", x.handle, "@yourbrand")}${text("b-cta", "Call to action", x.cta, "Subscribe for more")}</div>
            </section>
            <details class="fv-more br-notes"><summary>Notes for yourself</summary>
              <div class="br-two">${text("b-name", "Name of this style", kit.name, "Default")}${text("b-website", "Website", x.website, "https://")}</div>
              <label class="br-text" for="b-notes"><span>Notes</span><textarea id="b-notes" rows="3" placeholder="How your brand sounds, what to avoid">${esc(x.notes || "")}</textarea></label>
              <p>These stay here. They are not shown on your videos.</p></details>
          </form>
          <aside class="br-side">
            <div class="br-phone" id="b-prev"><img class="br-pic" alt="" src="${last ? `${API}/projects/${esc(last.id)}/frames/2` : "/static/faceless-looks/cinematic.jpg"}">
              <img class="ved-logo" alt="" hidden><div class="mk-caps" aria-hidden="true"></div></div>
            <label class="br-try"><span>Caption style</span><select id="b-try">${templates.map((t) => `<option value="${esc(t)}" ${t === template ? "selected" : ""}>${esc(TEMPLATE_NAMES[t] || t)}</option>`).join("")}</select></label>
            <p id="b-say" role="status"></p>
            <button type="button" class="fv-make" id="b-save" data-action="brand-save">Save brand style</button>
          </aside>
        </div>
      </div>`;
    const root = $("br");
    root.querySelector(".br-pic").addEventListener("error", (e) => { e.target.src = "/static/faceless-looks/cinematic.jpg"; }, { once: true });
    root.querySelector("form").addEventListener("submit", (e) => e.preventDefault());
    root.addEventListener("input", onInput);
    root.addEventListener("click", (e) => {
      const dot = e.target.closest("[data-colour]");
      if (dot) { $(dot.dataset.for).value = dot.dataset.colour; changed(dot.dataset.for); }
    });
    $("b-logo-pick").addEventListener("click", () => $("b-logo-file").click());
    $("b-logo-file").addEventListener("change", pickLogo);
    $("b-logo-off")?.addEventListener("click", () => setLogo(null));
    paintBumpers();
    watch?.disconnect();
    watch = new ResizeObserver(() => { if (root.isConnected) draw(); else watch.disconnect(); });
    watch.observe($("b-prev"));
    saved = JSON.stringify(values(true));
    says();
    askLook(0);
  }

  // ---- reading the form ------------------------------------------------------

  const num = (id, fallback) => { const n = Number($(id).value); return Number.isFinite(n) ? n : fallback; };
  const picked = (id) => document.querySelector(`input[name="${id}"]:checked`)?.value;

  /** The form as the server wants it. Caption numbers nobody touched stay with the caption style. */
  function values(all = false) {
    const caps = { cap_size: num("b-cap-size", 1), cap_outline: num("b-cap-outline", 2.5), cap_shadow: num("b-cap-shadow", 0), cap_box: num("b-cap-box", 0), cap_align: $("b-cap-align").value };
    const ids = { cap_size: "b-cap-size", cap_outline: "b-cap-outline", cap_shadow: "b-cap-shadow", cap_box: "b-cap-box", cap_align: "b-cap-align" };
    const own = Object.fromEntries(Object.entries(caps).filter(([k]) => all || k in ex() || touched.has(ids[k])));
    const hex = (id, old) => (/^#[0-9a-f]{6}$/i.test($(id).value.trim()) ? $(id).value.trim().toUpperCase() : old);
    return {
      name: $("b-name").value.trim() || "Default",
      primary: hex("b-primary", kit.primary), accent: hex("b-accent", kit.accent),
      caption_font: $("b-font").value.trim() || "Inter",
      watermark_text: $("b-watermark").value.trim() || null,
      logo_position: picked("b-pos") || kit.logo_position, logo_scale: num("b-scale", 0.12),
      extras: {
        ...own, hide_captions: $("b-hide-caps").checked,
        wm_use_logo: $("b-wm-use-logo").checked, wm_size: num("b-wm-size", 1), wm_opacity: num("b-wm-opacity", 0.35), wm_position: picked("b-wm-pos") || "bottom-right",
        logo_opacity: num("b-logo-opacity", 1),
        handle: $("b-handle").value, cta: $("b-cta").value, website: $("b-website").value, notes: $("b-notes").value,
      },
    };
  }

  function onInput(e) {
    const id = e.target.name || e.target.id;
    if (id === "b-try") { template = e.target.value; askLook(0); return; }
    if (e.target.type === "file") return;
    if (id.endsWith("-c")) { $(id.slice(0, -2)).value = e.target.value.toUpperCase(); changed(id.slice(0, -2)); return; }
    changed(id);
  }

  function changed(id) {
    touched.add(id);
    says();
    askLook();
  }

  /** The words around the controls. */
  function says() {
    if (!$("br")) return;
    const say = { times, share, plain };
    document.querySelectorAll(".br-slide input").forEach((i) => {
      $(`${i.id}-out`).textContent = say[i.dataset.say](i.value);
      i.style.setProperty("--at", `${((i.value - i.min) / (i.max - i.min)) * 100}%`);
    });
    for (const id of ["b-primary", "b-accent"]) {
      const v = $(id).value.trim().toUpperCase();
      const ok = /^#[0-9A-F]{6}$/.test(v);
      $(id).setAttribute("aria-invalid", String(!ok));
      if (ok) $(`${id}-c`).value = v.toLowerCase();
      document.querySelectorAll(`[data-for="${id}"]`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.colour === v)));
    }
    // Without a picture of your own, the logo follows the watermark's corner and strength.
    const useLogo = $("b-wm-use-logo").checked;
    const own = Boolean(kit.logo_path) && !useLogo;
    $("b-logo-own").hidden = !own;
    const words = $("b-watermark").value.trim();
    $("b-logo-help").textContent = own ? "Shown on every clip, next to your watermark text."
      : !useLogo && words ? "Your watermark text is on your clips now, so this logo is not shown."
        : "It sits where the watermark sits. Change its corner and strength above.";
    const dirty = JSON.stringify(values(true)) !== saved;
    $("b-save").disabled = !dirty;
    $("b-say").textContent = dirty ? "Not saved yet." : "Saved. New exports use this.";
  }

  // ---- the picture -----------------------------------------------------------

  function askLook(wait = 120) {
    clearTimeout(timer);
    const mine = (asked += 1);
    timer = setTimeout(async () => {
      if (!$("br")) return;
      try {
        const got = await api("/look", { method: "POST", body: { options: { ratio: "9:16", caption_template: template }, brand: values() } });
        if (mine !== asked) return;
        look = got;
        draw();
      } catch { /* the last good picture stays */ }
    }, wait);
  }

  function draw() {
    const frame = $("b-prev");
    if (!frame || !look) return;
    placeLogo(frame.querySelector(".ved-logo"), look.logo, API);
    const plan = look.look;
    frame.querySelector(".mk-caps").innerHTML = !plan ? "" : plan.cues.filter((c) => SAMPLE_AT >= c.start_ms && SAMPLE_AT < c.end_ms)
      .map((c) => assHtml(c, plan.styles[c.style] || plan.styles.base, frame.clientWidth / plan.play_w, SAMPLE_AT, esc)).join("");
  }

  // ---- saving ----------------------------------------------------------------

  async function save() {
    if (!$("br")) return;
    const btn = $("b-save");
    btn.disabled = true;
    try {
      kit = await api("/brand", { method: "PUT", body: values() });
      saved = JSON.stringify(values(true));
      toast("Brand style saved.");
    } catch (err) { toast(err, true); }
    says();
  }

  // A new logo is stored at once. Other changes on the page are kept as they are.
  async function setLogo(path) {
    try {
      const body = { ...values(), logo_path: path };
      await api("/brand", { method: "PUT", body });
      toast(path ? "Logo saved." : "Logo removed.");
      await render();
    } catch (err) { toast(err, true); }
  }

  async function pickLogo() {
    const file = $("b-logo-file").files?.[0];
    if (!file) return;
    const btn = $("b-logo-pick");
    btn.disabled = true;
    btn.textContent = "Adding your logo";
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      await setLogo((await api("/assets", { method: "POST", form })).path);
    } catch (err) { toast(err, true); render(); }
  }

  function paintBumpers() {
    const root = $("b-bumpers");
    if (!root) return;
    root.innerHTML = [["intro", "Intro, plays first"], ["outro", "Outro, plays last"]].map(([kind, label]) => {
      const have = ex()[kind];
      return `<div class="br-bump" data-bumper="${kind}"><b>${label}</b>
        ${have ? `<video src="${API}/assets/${encodeURIComponent(have.file)}" controls playsinline preload="metadata"></video><p>${esc(have.name)}, ${(have.duration_ms / 1000).toFixed(1)} seconds</p>` : `<button type="button" class="br-none" data-pick>${ic("upload", 20)}Choose a video</button>`}
        ${have ? `<span class="fv-acts"><button type="button" class="fv-btn" data-pick>Change</button><button type="button" class="fv-btn" data-off>Remove</button></span>` : ""}
        <input type="file" accept="video/*" hidden></div>`;
    }).join("");
    root.querySelectorAll("[data-bumper]").forEach((row) => {
      const kind = row.dataset.bumper;
      const input = row.querySelector("input");
      const send = async (request, done) => {
        row.querySelectorAll("button").forEach((b) => { b.disabled = true; });
        try {
          // Only these two are drawn again, so unsaved changes in the form survive.
          const extras = (await request()).extras;
          for (const k of ["intro", "outro"]) { if (extras[k]) kit.extras = { ...ex(), [k]: extras[k] }; else delete ex()[k]; }
          toast(done);
        } catch (err) { toast(err, true); }
        paintBumpers();
      };
      row.querySelector("[data-pick]").addEventListener("click", () => input.click());
      row.querySelector("[data-off]")?.addEventListener("click", () => send(() => api(`/brand/${kind}`, { method: "DELETE" }), `Your ${kind} is off.`));
      input.addEventListener("change", () => {
        const file = input.files?.[0];
        if (!file) return;
        toast(`Adding ${file.name}`);
        const form = new FormData();
        form.append("file", file, file.name);
        send(() => api(`/brand/${kind}`, { method: "POST", form }), `Your ${kind} is saved.`);
      });
    });
  }

  return { render, save };
}
