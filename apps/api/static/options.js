// The Make clips screen. The picture shows what will come out: the video's own
// frame, cut to the chosen shape, with the real captions and logo, drawn at true
// size on a phone or a computer. Every choice redraws it.
import { TEMPLATE_NAMES, assHtml, placeLogo } from "/static/captions.js";

const SHAPES = [
  { id: "9:16", name: "Tall", use: "TikTok, Reels, Shorts" },
  { id: "4:5", name: "Portrait", use: "Instagram feed" },
  { id: "1:1", name: "Square", use: "Facebook, X" },
  { id: "16:9", name: "Wide", use: "YouTube, TV" },
];
const LENGTHS = [
  { label: "Auto", hint: "30 to 90 seconds", min: 30000, max: 90000 },
  { label: "Very short", hint: "10 to 29 seconds", min: 10000, max: 29000 },
  { label: "Short", hint: "30 to 59 seconds", min: 30000, max: 59000 },
  { label: "Medium", hint: "60 to 89 seconds", min: 60000, max: 89000 },
  { label: "Long", hint: "1½ to 3 minutes", min: 90000, max: 180000 },
  { label: "Very long", hint: "3 to 5 minutes", min: 180000, max: 300000 },
];
const SCALE_MS = 300000;
const GENRES = [
  { id: "auto", label: "Any", help: "Looks for strong openings, useful facts and clean endings." },
  { id: "qa", label: "Q&A", help: "Prefers clips that open with a question and include the answer." },
  { id: "podcast", label: "Podcast", help: "Prefers stories, opinions and honest moments." },
  { id: "motivational", label: "Motivation", help: "Prefers punchy, emotional lines." },
  { id: "tutorial", label: "Tutorial", help: "Prefers clear steps and how-to parts." },
];
const MODES = [
  { id: "clips", icon: "scissors", label: "Clip into shorts", help: "Find the best moments" },
  { id: "shorten", icon: "wand", label: "Shorten into one video", help: "Cut silence and filler words" },
  { id: "split", icon: "join", label: "Split into parts", help: "Even parts, nothing left out" },
];
const SCREENS = { phone: 9 / 19.5, computer: 16 / 9 };
const SAMPLE_AT = 1000; // the moment of the sample sentence that is drawn

// Stands in for the picture until a linked video has been downloaded.
const STAND_IN = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><rect width="960" height="540" fill="#33505C"/><path d="M0 0h340v540H0z" fill="#29424D"/><path d="M70 90h200v150H70zM690 70h180v300H690z" fill="#3E606E"/><path d="M0 440h960v100H0z" fill="#20343D"/><path d="M300 540c0-130 70-196 180-196s180 66 180 196z" fill="#D8A25E"/><circle cx="480" cy="226" r="92" fill="#EBC9A0"/><path d="M386 218c0-76 40-112 94-112s94 36 94 112c-28-34-60-50-94-50s-66 16-94 50z" fill="#2B2320"/></svg>')}`;

const ratioOf = (id) => { const [a, b] = id.split(":").map(Number); return a / b; };
const pct = (n) => (n > 0 && n < 0.01 ? "less than 1%" : `${Math.round(n * 100)}%`);
const even = (n) => Math.round(n / 2) * 2;
const span = (ms) => {
  const s = Math.round(ms / 1000);
  if (s < 90) return `${s} seconds`;
  const m = s / 60;
  return `${m < 10 && m % 1 ? m.toFixed(1).replace(".0", "") : Math.round(m)} minutes`;
};

/** "90", "1:30" or "1:02:30" as milliseconds, or null. */
const clock = (text) => {
  const bits = String(text).trim().split(":");
  if (bits.length > 3 || !bits.every((b) => /^\d+$/.test(b)) || bits.slice(1).some((b) => Number(b) > 59)) return null;
  return bits.reduce((n, b) => n * 60 + Number(b), 0) * 1000;
};

export function createOptions({ state, view, api, API, esc, mmss, mb, ic, pick, langs, create }) {
  let look = null; // captions and logo for the current choices
  let asked = 0;
  let timer = 0;
  let still = 2;
  let screen = "phone";
  let watch = null;
  let part = { on: false, from: "0:00", to: "10:00" }; // what is typed for a part of a link

  const draft = () => state.draft;
  const opts = () => state.draft.options;
  const mode = () => state.draft.mode || "clips";
  const el = (s) => document.querySelector(`.mk ${s}`);

  /** Shape of the source. A link is taken as wide until it is downloaded, except a Shorts or TikTok link. */
  function sourceRatio() {
    const src = draft().source;
    if (src?.width && src?.height) return src.width / src.height;
    return /\/shorts\/|tiktok\.com|instagram\.com\/reel/i.test(draft().url || "") ? 9 / 16 : 16 / 9;
  }

  /** Everything about the finished video that can be worked out before making it. */
  function result() {
    const d = draft();
    const o = opts();
    const src = d.source;
    const own = sourceRatio();
    const ar = mode() === "shorten" ? own : ratioOf(o.ratio);
    const short = mode() === "shorten" && src ? Math.min(1080, src.width, src.height) : 1080;
    const w = even(ar >= 1 ? short * ar : short);
    const h = even(ar >= 1 ? short : short / ar);
    const fit = mode() !== "shorten" && o.crop_mode === "fit";
    const same = Math.abs(ar / own - 1) < 0.01;
    // Share of the source picture that survives the cut, or of the frame that has picture in it.
    const kept = Math.min(ar / own, own / ar);
    const scr = SCREENS[screen];
    const covers = Math.min(ar / scr, scr / ar);
    let min = o.min_duration_ms;
    let max = o.max_duration_ms;
    if (mode() === "shorten") { min = 0; max = src?.duration_ms || 0; }
    if (mode() === "split") { min = max = src ? src.duration_ms / o.clip_count : 0; }
    // Megabytes per minute at the export quality: calm talking heads sit low, fast action high.
    const area = (w * h) / 1e6;
    return { ar, w, h, fit, same, kept, own, covers, min, max, mbLow: area * 12, mbHigh: area * 30, count: mode() === "shorten" ? 1 : o.clip_count };
  }

  const size = (n) => (n < 10 ? Math.max(1, Math.round(n)) : n < 1000 ? Math.round(n / 5) * 5 : `${(n / 1000).toFixed(1)} GB`);
  function megabytes(r) {
    if (!r.max) return `Roughly ${size(r.mbLow)} to ${size(r.mbHigh)} MB for each minute`;
    const low = size((r.mbLow * (r.min || r.max * 0.6)) / 60000);
    const high = size((r.mbHigh * r.max) / 60000);
    const unit = (v) => (typeof v === "string" ? v : `${v} MB`);
    return `Roughly ${typeof high === "number" && typeof low === "number" ? low : unit(low)} to ${unit(high)}${r.count > 1 ? " each" : ""}`;
  }

  // ---- the page --------------------------------------------------------------

  function open() {
    // Face tracking is not built yet, so an old draft that asked for it gets what it really makes.
    if (opts().crop_mode === "subject") opts().crop_mode = "fill";
    draft().mode = mode();
    still = 2;
    look = null;
    const range = opts().source_range;
    part = { on: Boolean(range), from: range ? mmss(range[0]) : "0:00", to: range ? mmss(range[1]) : "10:00" };
    const d = draft();
    const src = d.source;
    const line = src ? `${mmss(src.duration_ms)} long, ${src.width}×${src.height}, ${mb(src.size_bytes)}` : d.url || "No video yet";
    view().innerHTML = `
    <div class="page mk">
      <div class="page-head">
        <div>
          <h1 style="font-size:26px">Make clips</h1>
          <div class="sub mk-src"><b>${esc(d.title && d.title !== d.url ? d.title : "Your video")}</b> <span>${esc(line)}</span>${src && !src.has_audio ? " <span>No sound</span>" : ""}</div>
        </div>
        <div class="page-actions"><button class="btn ghost" data-action="cancel-draft">Cancel</button></div>
      </div>
      <div class="mk-modes" role="group" aria-label="What do you want to make?">${MODES.map((m) => `<button type="button" data-mk="mode" data-v="${m.id}">${ic(m.icon, 18)}<span>${m.label}<small>${m.help}</small></span></button>`).join("")}</div>
      <div class="mk-grid">
        <section class="mk-view" aria-label="How the finished video will look">
          <div class="mk-screens" role="group" aria-label="See it on"><button type="button" data-mk="screen" data-v="phone">On a phone</button><button type="button" data-mk="screen" data-v="computer">On a computer</button></div>
          <div class="mk-stage"><div class="mk-dev"><div class="mk-glass"><div class="mk-out"><img class="mk-pic" alt=""><img class="ved-logo" alt="" hidden><div class="mk-caps" aria-hidden="true"></div></div></div></div></div>
          <div class="mk-facts" aria-live="polite"></div>
          <div class="mk-kept"></div>
        </section>
        <section class="mk-set"></section>
      </div>
    </div>`;
    const page = view().querySelector(".mk");
    page.addEventListener("click", onClick);
    page.addEventListener("change", onChange);
    const pic = page.querySelector(".mk-pic");
    pic.addEventListener("error", () => { if (pic.src !== STAND_IN) pic.src = STAND_IN; });
    watch?.disconnect();
    watch = new ResizeObserver(() => { if (!page.isConnected) watch.disconnect(); else drawStage(); });
    watch.observe(page.querySelector(".mk-stage"));
    refresh();
    askLook(0);
  }

  function refresh() {
    if (!draft() || !el(".mk-set")) return;
    drawSettings();
    drawPicture();
    document.querySelectorAll(".mk [data-mk=mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === mode())));
    document.querySelectorAll(".mk [data-mk=screen]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === screen)));
  }

  /** The server lays out sample captions with the same code an export uses. */
  function askLook(wait = 120) {
    clearTimeout(timer);
    const mine = (asked += 1);
    timer = setTimeout(async () => {
      if (!draft()) return;
      try {
        const got = await api("/look", { method: "POST", body: { options: opts(), mode: mode(), source_id: draft().source?.id || null } });
        if (mine !== asked || !el(".mk-caps")) return;
        look = got;
      } catch { if (mine === asked) look = null; }
      if (el(".mk-caps")) drawStage();
    }, wait);
  }

  // ---- the picture -----------------------------------------------------------

  const pictureUrl = () => (draft().source ? `${API}/sources/${encodeURIComponent(draft().source.id)}/frames/${still}` : STAND_IN);

  function drawPicture() {
    const r = result();
    const d = draft();
    const pic = el(".mk-pic");
    if (pic.getAttribute("src") !== pictureUrl()) pic.src = pictureUrl();
    pic.style.objectFit = r.fit ? "contain" : "cover";
    el(".mk-dev").className = `mk-dev ${screen}`;
    drawStage();

    const where = screen === "phone" ? "phone" : "computer";
    const big = r.covers > 0.7 ? "Big" : r.covers > 0.4 ? "Medium" : "Small";
    const inside = r.fit && !r.same ? ` The picture itself covers ${pct(r.covers * r.kept)}.` : "";
    const lengths = mode() === "shorten"
      ? (d.source ? `Shorter than ${mmss(d.source.duration_ms)}` : "Shorter than your video")
      : mode() === "split" ? (r.max ? `About ${mmss(r.max)} each` : `${r.count} even parts`)
        : `${LENGTHS.find((l) => l.min === r.min && l.max === r.max)?.hint || `${span(r.min)} to ${span(r.max)}`} each`;
    el(".mk-facts").innerHTML = `
      <h2>${big} on a ${where}</h2>
      <p>It covers ${pct(r.covers)} of the screen${screen === "phone" ? " when you hold the phone upright" : ""}.${inside}</p>
      <dl><dt>Size</dt><dd>${r.w} × ${r.h}</dd><dt>Length</dt><dd>${lengths}</dd><dt>File</dt><dd>${megabytes(r)}</dd></dl>`;

    el(".mk-kept").innerHTML = keptHtml(r, d);
  }

  /** Which part of the original makes it into the finished video. */
  function keptHtml(r, d) {
    const sides = r.own > r.ar;
    const title = r.same ? "Nothing is cut off"
      : r.fit ? `Nothing is cut off, with black bars ${sides ? "above and below" : "on the sides"}`
        : `${pct(1 - r.kept)} of your picture is cut off ${sides ? "at the sides" : "at the top and bottom"}`;
    const w = r.fit || r.same || !sides ? 100 : r.kept * 100;
    const h = r.fit || r.same || sides ? 100 : r.kept * 100;
    const help = r.same || r.fit ? "" : "The bright part stays. You can move it for each clip in the editor.";
    return `
      <div class="mk-orig" style="aspect-ratio:${r.own.toFixed(4)};${r.own < 1 ? `width:${Math.round(150 * r.own)}px` : ""}"><img src="${esc(pictureUrl())}" alt="Your video"><i style="width:${w}%;height:${h}%"></i></div>
      <div><b>${title}</b>${help ? `<p>${help}</p>` : ""}
      ${d.source ? `<button type="button" class="mk-link" data-mk="still">Show another moment</button>` : `<p>Your video is not downloaded yet, so this is a sample picture and a guess of its shape.</p>`}</div>`;
  }

  /** Sizes only: the screen, the video on it, and the captions at that scale. */
  function drawStage() {
    const stage = el(".mk-stage");
    if (!stage || !draft()) return;
    const r = result();
    const scr = SCREENS[screen];
    const edge = screen === "phone" ? 6 : 7;
    const foot = screen === "phone" ? 0 : 34;
    const maxW = stage.clientWidth - edge * 2;
    const maxH = stage.clientHeight - edge * 2 - foot;
    const gw = Math.min(maxW, maxH * scr);
    const gh = gw / scr;
    Object.assign(el(".mk-glass").style, { width: `${gw}px`, height: `${gh}px` });
    const vw = Math.min(gw, gh * r.ar);
    Object.assign(el(".mk-out").style, { width: `${vw}px`, height: `${vw / r.ar}px` });
    placeLogo(el(".ved-logo"), look?.logo || null, API);
    const plan = look?.look;
    const caps = el(".mk-caps");
    if (!plan || Math.abs(plan.play_w / plan.play_h / r.ar - 1) > 0.02) { caps.innerHTML = ""; return; } // still for the last shape
    caps.innerHTML = plan.cues.filter((c) => SAMPLE_AT >= c.start_ms && SAMPLE_AT < c.end_ms)
      .map((c) => assHtml(c, plan.styles[c.style] || plan.styles.base, vw / plan.play_w, SAMPLE_AT, esc)).join("");
  }

  // ---- the choices -----------------------------------------------------------

  const on = (yes) => `aria-pressed="${Boolean(yes)}"`;
  const switchRow = (key, name, help, yes, off) => `<button type="button" class="mk-sw" role="switch" aria-checked="${Boolean(yes)}" data-mk="flag" data-v="${key}" ${off ? "disabled" : ""}><span>${name}${help ? `<small>${help}</small>` : ""}</span><span class="switch ${yes ? "on" : ""}"></span></button>`;

  function drawSettings() {
    const d = draft();
    const o = opts();
    const m = mode();
    const src = d.source;
    const focus = document.activeElement?.closest?.(".mk-set [data-mk]");
    const back = focus ? `[data-mk="${focus.dataset.mk}"]${focus.dataset.v ? `[data-v="${CSS.escape(focus.dataset.v)}"]` : ""}` : "";

    const shape = m === "shorten" ? `<div class="mk-block"><h3>Shape</h3><p class="mk-help">Your video keeps its own shape. Choose Clip into shorts or Split into parts to change it.</p></div>` : `
      <div class="mk-block"><h3>Shape</h3>
        <div class="mk-shapes" role="group" aria-label="Shape">${SHAPES.map((s) => { const a = ratioOf(s.id); return `<button type="button" data-mk="ratio" data-v="${s.id}" ${on(o.ratio === s.id)}><span class="mk-ico"><i style="width:${a >= 1 ? 46 : 46 * a}px;height:${a >= 1 ? 46 / a : 46}px"></i></span><b>${s.name} <span>${s.id}</span></b><small>${s.use}</small></button>`; }).join("")}</div>
        <div class="mk-two" role="group" aria-label="How the picture sits in the shape">
          <button type="button" data-mk="layout" data-v="fill" ${on(o.crop_mode !== "fit")}><b>Fill the shape</b><small>Cuts off what does not fit</small></button>
          <button type="button" data-mk="layout" data-v="fit" ${on(o.crop_mode === "fit")}><b>Show everything</b><small>Adds black bars</small></button>
        </div>
      </div>`;

    const link = d.url && !src && !d.live_seconds;
    const some = !link ? "" : `
      <div class="mk-block"><h3>How much of the video</h3>
        <div class="mk-two" role="group" aria-label="How much of the video">
          <button type="button" data-mk="part" data-v="" ${on(!part.on)}><b>All of it</b><small>Downloads the whole video</small></button>
          <button type="button" data-mk="part" data-v="1" ${on(part.on)}><b>Only a part</b><small>Much faster for long videos</small></button>
        </div>
        ${part.on ? `<div class="mk-part"><label>From<input data-mk="from" value="${esc(part.from)}" maxlength="8" autocomplete="off"></label><label>To<input data-mk="to" value="${esc(part.to)}" maxlength="8" autocomplete="off"></label></div>
        <p class="mk-help">Minutes and seconds, like 12:30. For hours, 1:12:30.</p><p class="mk-warn mk-badpart" role="alert" hidden></p>` : ""}
      </div>`;

    const genre = GENRES.find((g) => g.id === o.genre) || GENRES[0];
    const words = genre.id !== "auto" && genre.id !== "qa" && o.language !== "en" && !state.me?.features?.keys?.model ? " This works best with English speech." : "";
    const room = src ? Math.floor(src.duration_ms / o.min_duration_ms) : 0;
    const short = src && src.duration_ms < o.min_duration_ms;
    const tight = src && !short && room < o.clip_count;
    const lengthNote = short ? `Your video is only ${span(src.duration_ms)} long, so no clip can be this long. Pick a shorter length.`
      : tight ? `Your video has room for ${room === 1 ? "only 1 clip" : `about ${room} clips`} of this length.` : "";
    const lengthAndGenre = m !== "clips" ? "" : `
      <div class="mk-block"><h3>Length of each clip</h3>
        <div class="mk-lens" role="group" aria-label="Length">${LENGTHS.map((l, i) => `<button type="button" data-mk="length" data-v="${i}" ${on(l.min === o.min_duration_ms && l.max === o.max_duration_ms)} class="${src && src.duration_ms < l.min ? "far" : ""}"><b>${l.label}</b><span class="mk-bar"><i style="left:${(l.min / SCALE_MS) * 100}%;width:${((l.max - l.min) / SCALE_MS) * 100}%"></i></span><span class="mk-hint">${l.hint}</span></button>`).join("")}
          <div class="mk-axis" aria-hidden="true"><span></span><span class="mk-ticks">${["0", "1", "2", "3", "4", "5 min"].map((t) => `<i>${t}</i>`).join("")}</span><span></span></div></div>
        ${lengthNote ? `<p class="mk-warn" role="status">${lengthNote}</p>` : ""}
      </div>
      <div class="mk-block"><h3>What kind of video is it?</h3>
        <div class="mk-chips" role="group" aria-label="Genre">${GENRES.map((g) => `<button type="button" data-mk="genre" data-v="${g.id}" ${on(g === genre)}>${esc(g.label)}</button>`).join("")}</div>
        <p class="mk-help">${genre.help}${words}</p>
      </div>`;

    const key = Boolean(state.me?.features?.keys?.model);
    const count = m === "shorten" ? "" : `<div class="mk-line"><span>${m === "split" ? "How many parts" : "How many clips"}</span><span class="stepper"><button type="button" data-mk="step" data-v="-1" aria-label="Fewer">−</button><input data-mk="count" type="number" min="1" max="20" value="${o.clip_count}" aria-label="Number of ${m === "split" ? "parts" : "clips"}"><button type="button" data-mk="step" data-v="1" aria-label="More">+</button></span></div>`;
    const lang = (langs.find(([id]) => id === o.language) || [, "English"])[1];
    const more = `
      <div class="mk-block mk-rows">${count}
        ${m === "shorten" ? "" : switchRow("captions", "Captions", "The spoken words on the video", o.captions)}
        ${o.captions || m === "shorten" ? `<button type="button" class="mk-line" data-mk="template"><span>Caption style</span><span class="rt">${esc(TEMPLATE_NAMES[o.caption_template] || o.caption_template)}${ic("right", 14)}</span></button>` : ""}
        <button type="button" class="mk-line" data-mk="language"><span>Spoken language</span><span class="rt">${esc(lang)}${ic("right", 14)}</span></button>
        <label class="mk-words">Names to spell right<input data-mk="words" value="${esc(o.spell_words || "")}" maxlength="300" placeholder="Ama Mensah, Kumasi, TwistClip" autocomplete="off" spellcheck="false"><small>People, places and brands said in the video. The captions will use your spelling.</small></label>
        ${m === "shorten" ? "" : switchRow("normalize_audio", "Even out the volume", "Good for TikTok, Reels and Shorts", o.normalize_audio)}
        ${m === "clips" ? switchRow("ai", "Let AI rank the clips", key ? "Uses your saved OpenRouter key" : "Add an OpenRouter key in Settings to use this", key && o.scorer !== "heuristic", !key) : ""}
      </div>`;

    const verb = m === "shorten" ? "Shorten video" : m === "split" ? `Split into ${o.clip_count} ${o.clip_count === 1 ? "part" : "parts"}` : `Make ${o.clip_count} ${o.clip_count === 1 ? "clip" : "clips"}`;
    el(".mk-set").innerHTML = `${some}${shape}${lengthAndGenre}${more}
      <div class="mk-go"><button type="button" class="btn-white" id="create" data-mk="create">${verb}</button><p>By continuing, you confirm you have the rights to use this video.</p></div>`;
    if (back) el(`.mk-set ${back}`)?.focus({ preventScroll: true });
  }

  // ---- actions ---------------------------------------------------------------

  /** Puts the typed times into the project. False, with a message, when they do not work. */
  function keepPart() {
    const d = draft();
    const link = d.url && !d.source && !d.live_seconds;
    const [a, b] = [clock(part.from), clock(part.to)];
    const wrong = !link || !part.on ? "" : a === null || b === null ? "Write the times like 12:30." : b - a < 5000 ? "The end must be at least 5 seconds after the start." : "";
    opts().source_range = link && part.on && !wrong ? [a, b] : null;
    const box = el(".mk-badpart");
    if (box) { box.hidden = !wrong; box.textContent = wrong; }
    return !wrong;
  }

  function onClick(ev) {
    const b = ev.target.closest("[data-mk]");
    if (!b || !draft() || b.disabled) return;
    const o = opts();
    const v = b.dataset.v;
    const redraw = () => { refresh(); askLook(); };
    switch (b.dataset.mk) {
      case "mode": draft().mode = v; redraw(); break;
      case "screen": screen = v; refresh(); break;
      case "still": still = (still + 1) % 8; drawPicture(); break;
      case "ratio": o.ratio = v; redraw(); break;
      case "layout": o.crop_mode = v; refresh(); break;
      case "length": { const l = LENGTHS[Number(v)]; o.min_duration_ms = l.min; o.max_duration_ms = l.max; refresh(); break; }
      case "genre": o.genre = v; refresh(); break;
      case "step": o.clip_count = Math.max(1, Math.min(20, o.clip_count + Number(v))); refresh(); break;
      case "flag":
        if (v === "ai") o.scorer = o.scorer === "heuristic" ? "auto" : "heuristic";
        else o[v] = !o[v];
        redraw();
        break;
      case "template":
        ev.stopPropagation();
        pick(b, (state.caps?.caption_templates || []).map((t) => ({ label: TEMPLATE_NAMES[t.id] || t.id, value: t.id, on: o.caption_template === t.id })), (it) => { o.caption_template = it.value; redraw(); });
        break;
      case "language":
        ev.stopPropagation();
        pick(b, langs.map(([id, name]) => ({ label: name, value: id, on: o.language === id })), (it) => { o.language = it.value; refresh(); });
        break;
      case "part": part.on = Boolean(v); refresh(); keepPart(); if (part.on) el("[data-mk=from]").select(); break;
      case "create": if (keepPart()) create(); else el("[data-mk=from]").focus(); break;
      default:
    }
  }

  function onChange(ev) {
    if (!draft()) return;
    const kind = ev.target.dataset.mk;
    // No redraw for typed words: it would swallow a click on the button below.
    if (kind === "words") { opts().spell_words = ev.target.value.trim(); return; }
    if (kind === "from" || kind === "to") { part[kind] = ev.target.value; keepPart(); return; }
    if (kind !== "count") return;
    opts().clip_count = Math.max(1, Math.min(20, Math.round(Number(ev.target.value)) || 6));
    refresh();
  }

  return { open, refresh };
}
