// The clip editor. It plays the clip before any export, and every tool changes
// one plain object (`doc`) that is saved as the clip's state. Undo is a list of
// copies of that object, so a new tool gets undo for free.
//
// Two clocks are used. "Clip time" counts from the clip's first frame and is
// what gets saved. "Finished time" is what a viewer sees after trims, cuts and
// speed; captions from the server use it.
import { explain, errorCard } from "/static/notices.js";

import { EM, TEMPLATE_LOOK, TEMPLATE_NAMES, assColour, assHtml, placeLogo } from "/static/captions.js";

const FPS = 30;
// How the shortcuts are written on this computer. On a Mac, Cmd+Y belongs to the browser.
const MAC = /^Mac/.test(navigator.platform);
const UNDO = MAC ? "⌘Z" : "Ctrl+Z", REDO = MAC ? "⇧⌘Z" : "Ctrl+Y", SAVE = MAC ? "⌘S" : "Ctrl+S";

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const copy = (v) => JSON.parse(JSON.stringify(v));
const TABS = [
  ["script", "Script", "list"], ["captions", "Captions", "cc"], ["text", "Text", "type"], ["motion", "Motion", "sparkles"], ["zoom", "Zoom", "search"],
  ["frame", "Frame", "crop"], ["colour", "Colour", "sliders"], ["sound", "Sound", "audio"], ["speed", "Speed", "bolt"],
];
// Styles with their own highlight colour. The rest use the standard yellow.
const OWN_HIGHLIGHT = { neon: "&H00FF00FF", "lime-pop": "&H003BFFB6", punch: "&H00303BFF" };
const LANGS = [["es", "Spanish"], ["fr", "French"], ["de", "German"], ["pt", "Portuguese"], ["it", "Italian"], ["hi", "Hindi"], ["ar", "Arabic"], ["id", "Indonesian"], ["tr", "Turkish"], ["ru", "Russian"], ["ja", "Japanese"], ["ko", "Korean"], ["zh", "Chinese"], ["en", "English"]];
const LOOKS = [["none", "Original"], ["warm", "Warm"], ["cool", "Cool"], ["vivid", "Vivid"], ["cinema", "Cinema"], ["vintage", "Vintage"], ["mono", "Black and white"], ["noir", "Noir"]];
const SWATCHES = ["#FFFFFF", "#FFD700", "#B6FF3B", "#39D98A", "#5CC8FF", "#FF7AC6", "#FF3B30", "#000000"];
// The moving graphics: name, picture for the button, and what a new one starts with.
// The server draws them (twistclip/media/motion.py); `in` is how long each takes to arrive.
const KINDS = {
  title: { name: "Big title", in: 1000, y: 0.3, stay: 2400, text: "Your title", detail: "", second: "Small line under it",
    pic: '<rect x="8" y="9" width="32" height="8" fill="currentColor"/><rect x="5" y="18" width="38" height="8" fill="currentColor"/><rect x="14" y="28" width="20" height="4" opacity=".45" fill="currentColor"/>' },
  name: { name: "Name tag", in: 1000, y: 0.62, stay: 2600, text: "Name", detail: "What they do", second: "What they do",
    pic: '<rect x="6" y="12" width="3" height="16" fill="currentColor"/><rect x="11" y="12" width="26" height="9" fill="currentColor"/><rect x="11" y="23" width="18" height="5" opacity=".45" fill="currentColor"/>' },
  number: { name: "Rolling number", in: 1700, y: 0.3, stay: 2200, text: "100%", detail: "what it means", second: "What the number means",
    pic: '<rect x="5" y="8" width="38" height="24" rx="4" opacity=".28" fill="currentColor"/><text x="24" y="26" text-anchor="middle" font-size="16" font-weight="800" fill="currentColor">123</text>' },
  quote: { name: "Quote", in: 2000, y: 0.36, stay: 3000, text: "Write the quote here", detail: "", second: "Who said it",
    pic: '<path d="M8 18v-5c0-3 2-5 5-5v3c-1.600 0-2 1-2 2h2v5zM16 18v-5c0-3 2-5 5-5v3c-1.600 0-2 1-2 2h2v5z" fill="currentColor"/><rect x="8" y="21" width="32" height="4" opacity=".45" fill="currentColor"/><rect x="8" y="28" width="22" height="4" opacity=".45" fill="currentColor"/>' },
  follow: { name: "Follow button", in: 2200, y: 0.24, stay: 1800, text: "@yourname", detail: null,
    pic: '<rect x="3" y="12" width="42" height="16" rx="8" opacity=".28" fill="currentColor"/><rect x="25" y="14.500" width="17.500" height="11" rx="5.500" fill="currentColor"/><rect x="9" y="18" width="12" height="4" fill="currentColor"/>' },
  list: { name: "List", in: 2200, y: 0.36, stay: 3400, text: "Remember this", detail: "First point\nSecond point\nThird point", second: "Points, one on each line, up to 5",
    pic: '<rect x="8" y="8" width="6" height="6" rx="1.500" fill="currentColor"/><rect x="8" y="17" width="6" height="6" rx="1.500" fill="currentColor"/><rect x="8" y="26" width="6" height="6" rx="1.500" fill="currentColor"/><rect x="18" y="9" width="22" height="4" opacity=".45" fill="currentColor"/><rect x="18" y="18" width="18" height="4" opacity=".45" fill="currentColor"/><rect x="18" y="27" width="20" height="4" opacity=".45" fill="currentColor"/>' },
};
const OUT_MS = 400;
const MAX_MOTION = 12;
const PAUSES = [[1000, "1 s"], [600, "0.6 s"], [350, "0.35 s"]];
const DEFAULTS = {
  trim: null, ratio: "9:16", show_headline: false, cuts: [], texts: [], zooms: [], motion: [], caption_cues: null,
  crop: { mode: "fill", zoom: 1, focus_x: 0.5, focus_y: 0.5 },
  captions: { enabled: true, template: "word-cut", font: null, uppercase: false, highlight: "&H0000D7FF", offset_y: 0, headline_position: "top", headline_size: 1, translate_to: "", keywords: [] },
  audio: { normalize: true, target_lufs: -14, highpass_hz: 80, deess: true, music_asset: null, music_gain_db: -18, duck: true, original_gain_db: 0, dub: false, denoise: false },
  effects: { look: "none", vignette: false, sharpen: 0, fade_in: 0, fade_out: 0, brightness: 0, contrast: 1, saturation: 1, mirror: false, speed: 1, upscale: false, upscale_strength: 0.5, broll: false, broll_every_s: 7, broll_len_s: 2 },
};

// ---- colour: one matrix that does what the export's filters do ---------------
const IDENT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0];
const mul = (a, b) => { // apply b first, then a
  const out = [];
  for (let r = 0; r < 3; r += 1) for (let c = 0; c < 4; c += 1) out.push(a[r * 4] * b[c] + a[r * 4 + 1] * b[4 + c] + a[r * 4 + 2] * b[8 + c] + (c === 3 ? a[r * 4 + 3] : 0));
  return out;
};
// ffmpeg's eq filter: brightness and contrast move the light only, never the colour,
// and it rounds brightness to whole steps in this exact way.
const grade = (contrast, light, sat) => {
  const weight = [0.2126, 0.7152, 0.0722];
  const lift = contrast === 1 && !light ? 0 : (Math.trunc((Math.trunc(100 * Math.fround(light) + 100) * 511) / 200) - 256) / 219;
  const o = 0.5114 * (1 - contrast) + lift;
  return [0, 1, 2].flatMap((r) => [...weight.map((w, c) => (r === c ? sat : 0) + w * (contrast - sat)), o]);
};
// Fitted to what ffmpeg really makes of each look in plans.py, so refit these if a look changes there.
const LOOK_MATRIX = {
  none: IDENT,
  warm: [1.057, -0.065, -0.011, 0.002, -0.02, 1.019, -0.009, 0.01, -0.013, -0.049, 1.088, -0.026],
  cool: [1.005, 0.006, 0.006, -0.01, -0.001, 0.999, -0.001, 0.002, -0.007, -0.008, 0.992, 0.013],
  mono: grade(1, 0, 0),
  vivid: [1.235, -0.157, -0.014, -0.042, -0.045, 1.122, -0.015, -0.033, -0.043, -0.157, 1.266, -0.044],
  cinema: [1.076, 0.056, 0.031, -0.054, 0.005, 1.076, 0.002, -0.045, -0.019, -0.011, 1.02, -0.049],
  vintage: [0.812, 0.106, 0.018, 0.058, 0.027, 0.878, 0.009, 0.057, 0.016, 0.076, 0.77, 0.037],
  noir: [0.28, 0.945, 0.092, -0.183, 0.28, 0.945, 0.092, -0.183, 0.28, 0.945, 0.092, -0.183],
};
const svgFilter = (id, m) => {
  const row = (r) => `${m[r * 4].toFixed(4)} ${m[r * 4 + 1].toFixed(4)} ${m[r * 4 + 2].toFixed(4)} 0 ${m[r * 4 + 3].toFixed(4)}`;
  return `<filter id="${id}" color-interpolation-filters="sRGB"><feColorMatrix type="matrix" values="${row(0)} ${row(1)} ${row(2)} 0 0 0 1 0"/></filter>`;
};

// ---- the caption look (ASS), drawn as HTML -----------------------------------
const hexToAss = (hex) => `&H00${hex.slice(5, 7)}${hex.slice(3, 5)}${hex.slice(1, 3)}`.toUpperCase();
const assToHex = (v) => {
  if (/^#[0-9a-f]{6}$/i.test(v || "")) return v.toUpperCase();
  const m = /&H(?:[0-9A-F]{2})?([0-9A-F]{2})([0-9A-F]{2})([0-9A-F]{2})/i.exec(v || "");
  return m ? `#${m[3]}${m[2]}${m[1]}`.toUpperCase() : "#FFD400";
};

export function createEditor(deps) {
  const { api, API, esc, ic, toast, confirmAction, openExport, caps, source, onSaved, onClosed, otherClips } = deps;
  let ed = null;

  const el = (sel) => ed?.root.querySelector(sel);
  const all = (sel) => [...(ed?.root.querySelectorAll(sel) || [])];
  const st = () => ed.doc.state;
  const dur = () => Math.max(1, ed.clip.duration_ms);
  const trim = () => { const t = st().trim; return Array.isArray(t) ? [clamp(t[0], 0, dur()), clamp(t[1], 0, dur())] : [0, dur()]; };
  const tm = (ms) => { const s = Math.max(0, ms) / 1000; return `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`; };
  const secs = (ms) => `${(ms / 1000).toFixed(ms < 9950 ? 1 : 0)} s`;

  // ---- opening, closing, saving ------------------------------------------------
  function open(clip) {
    if (ed) destroy();
    const root = document.getElementById("drawer-root");
    const saved = clip.state || {};
    const state = { ...DEFAULTS, ...saved };
    for (const key of ["crop", "captions", "audio", "effects"]) state[key] = { ...DEFAULTS[key], ...(saved[key] || {}) };
    const doc = copy({ title: clip.title || "", headline: clip.headline || state.headline || "", state });
    ed = {
      clip, root, doc, tab: "script", past: [], future: [], last: JSON.stringify(doc), saved: JSON.stringify(doc),
      words: null, quiet: [], wave: null, look: null, auto: [], sel: null, cueSel: -1, scale: 1, gap: 600, mark: null, raf: 0, draftNo: 0,
      draftTimer: 0, saving: false, find: "", swap: "", off: new AbortController(), music: null, brandHides: false, wordAt: 0,
      draws: new Map(), kit: null, engine: null, engineTimer: 0,
    };
    root.innerHTML = shell();
    wire();
    renderPane();
    renderTimeline();
    paintStage();
    paintTop();
    loadVideo();
    draft(0);
    const mine = ed;
    api(`/clips/${clip.id}/words`).then((d) => {
      if (ed !== mine) return;
      ed.words = d.words || [];
      ed.quiet = d.quiet || [];
      if (!ed.words.length && ed.tab === "script") ed.tab = "captions";
      renderPane();
    }).catch(() => { if (ed === mine) { ed.words = []; renderPane(); } });
    api(`/clips/${clip.id}/envelope`).then((d) => { if (ed === mine) { ed.wave = d; drawWave(); } }).catch(() => {});
    api("/brand").then((kit) => { if (ed !== mine) return; ed.kit = kit; if (kit?.extras?.hide_captions) { ed.brandHides = true; renderPane(); } }).catch(() => {});
  }

  function destroy() {
    if (!ed) return;
    cancelAnimationFrame(ed.raf);
    clearTimeout(ed.draftTimer);
    clearTimeout(ed.engineTimer);
    ed.off.abort();
    ed.watch?.disconnect();
    ed.music?.pause();
    const v = ed.root.querySelector("video");
    if (v) { v.pause(); v.removeAttribute("src"); v.load(); }
    ed.root.innerHTML = "";
    ed = null;
  }

  const dirty = () => Boolean(ed) && JSON.stringify(ed.doc) !== ed.saved;

  function close(force = false) {
    if (!ed) return;
    if (!force && dirty()) { askSave(); return; }
    const touched = ed.touched;
    destroy();
    onClosed(Boolean(touched));
  }

  function askSave() {
    if (el(".ved-ask")) return;
    const box = document.createElement("div");
    box.className = "ved-ask";
    box.innerHTML = `<div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="ved-ask-t"><h2 id="ved-ask-t">Save your edits?</h2>
      <p class="sub">You changed this clip and did not save it.</p>
      <div class="foot"><button class="btn ghost" data-do="ask-stay">Keep editing</button><button class="btn" data-do="ask-drop">Don't save</button><button class="btn primary" data-do="ask-save">Save</button></div></div>`;
    el(".ved").appendChild(box);
    box.querySelector(".primary").focus();
  }

  async function save(quiet = false) {
    if (!ed || ed.saving) return false;
    if (!dirty()) { if (!quiet) toast("Everything is saved."); return true; }
    commit();
    const mine = ed;
    const sent = JSON.stringify(ed.doc);
    ed.saving = true;
    paintTop();
    try {
      const updated = await api(`/clips/${ed.clip.id}`, { method: "PATCH", body: { title: ed.doc.title.trim() || "Untitled clip", headline: ed.doc.headline, state: sendable() } });
      onSaved(updated);
      if (ed !== mine) return true;
      ed.clip = updated;
      ed.saved = sent;
      ed.touched = true;
      if (!quiet) toast("Saved. Export to get the new video.");
      return true;
    } catch (err) {
      toast(err, true);
      return false;
    } finally {
      mine.saving = false;
      if (ed === mine) paintTop();
    }
  }

  /** The state as the server accepts it: no half-typed lines. */
  function sendable() {
    const out = copy(st());
    const [a, b] = trim();
    out.trim = a <= 0 && b >= dur() ? null : [Math.round(a), Math.round(b)];
    out.texts = out.texts.filter((t) => t.text.trim() && t.end_ms > t.start_ms);
    out.motion = out.motion.filter((m) => m.text.trim() && m.end_ms > m.start_ms);
    if (out.caption_cues) out.caption_cues = out.caption_cues.filter((c) => c.text.trim() && c.end_ms > c.start_ms).sort((x, y) => x.start_ms - y.start_ms);
    return out;
  }

  // ---- changing things ---------------------------------------------------------
  const at = (path) => (path[0] === "@" ? [ed.doc, path.slice(1).split(".")] : [ed.doc.state, path.split(".")]);
  const get = (path) => { const [base, keys] = at(path); return keys.reduce((o, k) => o?.[k], base); };
  function set(path, value) {
    const [base, keys] = at(path);
    const last = keys.pop();
    keys.reduce((o, k) => o[k], base)[last] = value;
    changed();
  }

  /** Something moved: repaint now, ask the server for new captions soon. */
  function changed() {
    paintStage();
    paintTop();
    draft();
  }

  /** End of one action: remember where we were, so it can be undone. */
  function commit() {
    const now = JSON.stringify(ed.doc);
    if (now === ed.last) return;
    ed.past.push(ed.last);
    if (ed.past.length > 100) ed.past.shift();
    ed.future = [];
    ed.last = now;
    paintTop();
  }

  function act(fn) {
    fn(ed.doc.state);
    commit();
    renderPane();
    renderTimeline();
    changed();
  }

  function step(from, to) {
    commit();
    if (!from().length) return;
    to().push(ed.last);
    ed.last = from().pop();
    ed.doc = JSON.parse(ed.last);
    if (ed.sel && !st()[ed.sel.kind]?.[ed.sel.i]) ed.sel = null;
    renderPane();
    renderTimeline();
    changed();
  }
  const undo = () => step(() => ed.past, () => ed.future);
  const redo = () => step(() => ed.future, () => ed.past);

  // ---- time --------------------------------------------------------------------
  const overlap = (a, b, spans) => spans.reduce((n, [x, y]) => n + Math.max(0, Math.min(b, y) - Math.max(a, x)), 0);
  const kept = (ms) => { const [a] = trim(); return Math.max(0, ms - a - overlap(a, ms, st().cuts)); };
  const finished = (ms) => kept(clamp(ms, ...trim())) / (st().effects.speed || 1);
  const bodyMs = () => finished(trim()[1]);
  const now = () => { const v = el("video"); return v && Number.isFinite(v.currentTime) && ed.ready ? clamp(v.currentTime * 1000, 0, dur()) : ed.seekTo || 0; };

  function addCut(cuts, a, b) {
    const list = [...cuts, [Math.max(0, Math.round(a)), Math.min(dur(), Math.round(b))]].filter(([x, y]) => y > x).sort((p, q) => p[0] - q[0]);
    const out = [];
    for (const [x, y] of list) { const last = out[out.length - 1]; if (last && x <= last[1]) last[1] = Math.max(last[1], y); else out.push([x, y]); }
    return out;
  }
  const dropCut = (cuts, a, b) => cuts.flatMap(([x, y]) => (y <= a || x >= b ? [[x, y]] : [[x, Math.round(a)], [Math.round(b), y]].filter(([p, q]) => q - p > 20)));

  function setCuts(cuts, note) {
    if (cuts.length > 500) { toast("That is too many cuts for one clip. Try longer pauses.", true); return; }
    if (dur() - overlap(0, dur(), cuts) < 500) { toast({ code: "nothing_left" }, true); return; }
    act((s) => { s.cuts = cuts; });
    if (note) toast(note);
  }

  const isCut = (a, b) => overlap(a, b, st().cuts) * 2 > Math.max(1, b - a);
  function cutWords(i, j, on) {
    const w = ed.words;
    const from = w[i].start_ms;
    const next = w[j + 1];
    let cuts = st().cuts;
    if (on) cuts = addCut(cuts, from, next && next.start_ms - w[j].end_ms < 400 ? next.start_ms : w[j].end_ms + 40);
    else cuts = dropCut(cuts, i ? w[i - 1].end_ms : 0, next ? next.start_ms : dur());
    return cuts;
  }

  /** Silent parts at least this long, with a little air left on both sides. */
  function pauses(min) {
    const w = ed.words || [];
    const gaps = [];
    if (w.length) {
      if (w[0].start_ms >= min) gaps.push([0, w[0].start_ms - 120]);
      for (let i = 1; i < w.length; i += 1) if (w[i].start_ms - w[i - 1].end_ms >= min) gaps.push([w[i - 1].end_ms + 90, w[i].start_ms - 90]);
      const end = w[w.length - 1].end_ms;
      if (dur() - end >= min + 200) gaps.push([end + 250, dur()]);
    } else for (const [a, b] of ed.quiet) if (b - a >= min) gaps.push([a + 100, b - 100]);
    return gaps.filter(([a, b]) => b - a >= 100 && !isCut(a, b));
  }

  // ---- captions from the server ------------------------------------------------
  function draft(wait = 260) {
    clearTimeout(ed.draftTimer);
    const mine = ed;
    ed.draftTimer = setTimeout(async () => {
      const no = ++mine.draftNo;
      try {
        const state = sendable();
        const data = await api(`/clips/${mine.clip.id}/captions/draft`, { method: "POST", body: { state, headline: mine.doc.headline } });
        if (ed !== mine) return;
        state.motion.forEach((m, i) => { if (data.motion?.[i]) ed.draws.set(drawKey(m, state.ratio), data.motion[i]); });
        if (no !== mine.draftNo) return;
        ed.look = data.look || null;
        paintLogo(data.logo);
        const fresh = JSON.stringify(data.editable_cues || []);
        const moved = fresh !== JSON.stringify(ed.auto);
        ed.auto = data.editable_cues || [];
        ed.warn = null;
        if (moved && !st().caption_cues) { renderTimeline(); if (ed.tab === "captions" && !el(".ved-pane").contains(document.activeElement)) renderPane(); }
      } catch (err) {
        if (ed !== mine || no !== mine.draftNo) return;
        ed.warn = explain(err);
      }
      paintWarn();
      paint();
    }, wait);
  }

  function paintWarn() {
    const box = el(".ved-warn");
    box.hidden = !ed.warn;
    if (ed.warn) box.innerHTML = `<b>${esc(ed.warn.title)}</b> ${esc(ed.warn.help)}`;
  }

  const cues = () => st().caption_cues || ed.auto;
  function editCues(fn) {
    const list = copy(cues()).map((c) => ({ start_ms: c.start_ms, end_ms: c.end_ms, text: c.text }));
    fn(list);
    st().caption_cues = list;
  }

  // ---- page --------------------------------------------------------------------
  function shell() {
    return `<div class="ved" role="dialog" aria-label="Clip editor">
      <svg class="ved-defs" aria-hidden="true"><defs id="ved-grade"></defs><defs>${LOOKS.map(([id]) => svgFilter(`vl-${id}`, LOOK_MATRIX[id])).join("")}</defs></svg>
      <header class="ved-top">
        <button class="btn small ghost" data-do="close">${ic("back", 15)}Back</button>
        <input class="ved-title" data-path="@title" value="${esc(ed.doc.title)}" maxlength="120" aria-label="Clip title" spellcheck="false">
        <span class="ved-state" aria-live="polite"></span>
        <span class="ved-undo">
          <button data-do="undo" aria-label="Undo" title="Undo (${UNDO})"><svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 5 4 9l4 4"/><path d="M4 9h10a5.5 5.5 0 0 1 0 11h-3"/></svg></button>
          <button data-do="redo" aria-label="Redo" title="Redo (${REDO})"><svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m16 5 4 4-4 4"/><path d="M20 9H10a5.5 5.5 0 0 0 0 11h3"/></svg></button>
          <button data-do="keys" aria-label="Keyboard shortcuts" title="Keyboard shortcuts">?</button>
        </span>
        <button class="btn small" data-do="save">Save</button>
        <button class="btn small primary" data-do="export">${ic("download", 14)}Export</button>
      </header>
      <div class="ved-body">
        <nav class="ved-tabs" role="tablist" aria-label="Tools" aria-orientation="vertical">${TABS.map(([id, name, icon]) => `<button role="tab" data-tab="${id}" id="vt-${id}">${ic(icon, 18)}<span>${name}</span></button>`).join("")}</nav>
        <section class="ved-pane" role="tabpanel" tabindex="-1"></section>
        <div class="ved-stage">
          <div class="ved-warn" role="alert" hidden></div>
          <div class="ved-fit"><div class="ved-frame">
            <div class="ved-zoom"><div class="ved-pic"><video playsinline preload="auto" poster="${API}/clips/${esc(ed.clip.id)}/poster?w=720"></video></div><i class="ved-vig"></i></div>
            <img class="ved-logo" alt="" hidden><div class="ved-caps" aria-hidden="true"></div><div class="ved-texts"></div><div class="ved-motion"></div><i class="ved-fade"></i>
            <div class="ved-wait"><span class="spinner"></span>Getting the clip ready</div>
          </div></div>
          <div class="ved-play">
            <button data-do="start" aria-label="Go to the start" title="Go to the start (Home)"><svg viewBox="0 0 24 24" width="17" height="17" fill="currentColor" aria-hidden="true"><path d="M6 6h2.2v12H6zM19 6.5v11L9.6 12z"/></svg></button>
            <button class="ved-pp" data-do="play" aria-label="Play" title="Play or pause (Space)"></button>
            <span class="ved-time"><b>0:00.0</b> of <span>0:00.0</span></span>
          </div>
        </div>
      </div>
      <footer class="ved-tl">
        <div class="ved-tlbar"><button data-do="trim-in" title="Start the clip here (I)">Start here</button><button data-do="trim-out" title="End the clip here (O)">End here</button><button data-do="mark" title="Cut out a part (X)">Cut from here</button><span class="ved-len"></span>
          <span class="ved-scale"><button data-do="zoom-out" aria-label="Show more of the timeline">−</button><button data-do="zoom-in" aria-label="Show the timeline closer">+</button></span></div>
        <div class="ved-lanes"><div class="ved-names"><span></span><span>Sound</span><span>Captions</span><span>Text</span><span>Motion</span><span>Zoom</span></div><div class="ved-scroll"><div class="ved-track"></div></div></div>
      </footer>
    </div>`;
  }

  const ICON_PLAY = '<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><path d="M8 5.4v13.2L19 12z"/></svg>';
  const ICON_PAUSE = '<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><rect x="6.6" y="5" width="4" height="14" rx="1.2"/><rect x="13.4" y="5" width="4" height="14" rx="1.2"/></svg>';

  function paintTop() {
    const state = el(".ved-state");
    const d = dirty();
    state.textContent = ed.saving ? "Saving" : d ? "Not saved" : "Saved";
    state.classList.toggle("open", d);
    el('[data-do="undo"]').disabled = !ed.past.length && JSON.stringify(ed.doc) === ed.last;
    el('[data-do="redo"]').disabled = !ed.future.length;
    el('[data-do="save"]').disabled = !d || ed.saving;
    const gone = dur() / (st().effects.speed || 1) - bodyMs();
    el(".ved-len").textContent = `Finished clip: ${tm(bodyMs())}${gone > 90 ? `, ${secs(gone)} shorter` : ""}`;
    const m = el('[data-do="mark"]');
    m.textContent = ed.mark === null ? "Cut from here" : `Cut from ${tm(ed.mark)} to here`;
    m.classList.toggle("on", ed.mark !== null);
  }

  // ---- the picture -------------------------------------------------------------
  function loadVideo() {
    const v = el("video");
    const mine = ed;
    const url = `${API}/clips/${ed.clip.id}/preview`;
    const on = (name, fn) => v.addEventListener(name, () => { if (ed === mine) fn(); }, { signal: ed.off.signal });
    on("loadeddata", () => { ed.ready = true; el(".ved-wait")?.remove(); if (!v.currentTime) v.currentTime = (ed.seekTo ?? trim()[0]) / 1000 + 0.001; paintStage(); });
    on("error", async () => {
      if (!v.getAttribute("src")) return;
      const wait = el(".ved-wait");
      let err = { code: "preview_failed", message: "" };
      try { await api(`/clips/${mine.clip.id}/preview`); } catch (e) { err = e; }
      if (ed === mine && wait) { wait.classList.add("bad"); wait.innerHTML = errorCard(err, `<button class="btn small" data-do="reload">Try again</button>`); }
    });
    for (const name of ["play", "pause", "seeked", "timeupdate"]) on(name, () => { if (name === "play" || name === "pause") playIcon(); tick(); });
    v.src = url;
    playIcon();
  }
  const playIcon = () => { const b = el(".ved-pp"); const p = el("video").paused; b.innerHTML = p ? ICON_PLAY : ICON_PAUSE; b.setAttribute("aria-label", p ? "Play" : "Pause"); };

  function seek(ms) {
    const v = el("video");
    ed.seekTo = clamp(ms, 0, dur() - 20);
    if (ed.ready) v.currentTime = ed.seekTo / 1000 + 0.001;
    paint(ed.seekTo);
  }

  function toggle() {
    const v = el("video");
    if (!ed.ready) return;
    if (!v.paused) { v.pause(); return; }
    const [a, b] = trim();
    if (now() >= b - 60 || now() < a - 30) v.currentTime = a / 1000 + 0.001;
    v.play().catch(() => {});
  }

  function tick() {
    if (!ed) return;
    cancelAnimationFrame(ed.raf);
    if (!el(".ved")) { destroy(); return; }
    const v = el("video");
    const [a, b] = trim();
    let ms = now();
    if (!v.paused && !v.seeking) {
      const cut = st().cuts.find(([x, y]) => ms >= x - 8 && ms < y - 12);
      if (cut && cut[1] < b) { ms = cut[1]; v.currentTime = ms / 1000 + 0.001; }
      if (ms >= b - 15 || (cut && cut[1] >= b)) { v.pause(); v.currentTime = a / 1000 + 0.001; ms = a; }
    }
    if (!v.paused) ed.raf = requestAnimationFrame(tick);
    syncMusic(v, ms);
    paint(ms);
  }

  function syncMusic(v, ms) {
    const file = st().audio.music_asset;
    const name = file ? file.split(/[\\/]/).pop() : "";
    if (!name) { ed.music?.pause(); ed.music = null; return; }
    if (ed.music?.dataset.name !== name) { ed.music?.pause(); ed.music = new Audio(`${API}/assets/${encodeURIComponent(name)}`); ed.music.dataset.name = name; ed.music.loop = true; }
    ed.music.volume = clamp(10 ** (st().audio.music_gain_db / 20), 0, 1);
    if (v.paused) { ed.music.pause(); return; }
    const want = finished(ms) / 1000;
    if (ed.music.paused) { ed.music.currentTime = ed.music.duration ? want % ed.music.duration : 0; ed.music.play().catch(() => {}); }
  }

  /** What the crop keeps, as the export works it out. */
  function cropBox() {
    const [rw, rh] = st().ratio.split(":").map(Number);
    const { width: W, height: H } = ed.size || source() || { width: 1920, height: 1080 };
    const ar = rw / rh;
    if (st().crop.mode === "fit") return { W, H, ar, fit: true };
    const z = Math.max(1, st().crop.zoom);
    const w = (W / H > ar ? H * ar : W) / z;
    const h = (W / H > ar ? H : W / ar) / z;
    return { W, H, ar, w, h, x: clamp(st().crop.focus_x * W - w / 2, 0, W - w), y: clamp(st().crop.focus_y * H - h / 2, 0, H - h) };
  }

  /** Everything about the picture that does not change with time. */
  function paintStage() {
    const v = el("video");
    const frame = el(".ved-frame");
    const box = cropBox();
    frame.style.aspectRatio = String(box.ar);
    sizeFrame();
    Object.assign(v.style, box.fit
      ? { width: "100%", height: "100%", left: "0", top: "0", objectFit: "contain" }
      : { width: `${(box.W / box.w) * 100}%`, height: `${(box.H / box.h) * 100}%`, left: `${(-box.x / box.w) * 100}%`, top: `${(-box.y / box.h) * 100}%`, objectFit: "fill" });
    const fx = st().effects;
    el(".ved-pic").style.transform = fx.mirror ? "scaleX(-1)" : "";
    const base = grade(fx.contrast, fx.brightness, fx.saturation);
    const m = mul(LOOK_MATRIX[fx.look] || IDENT, base);
    const plain = m.every((n, i) => Math.abs(n - IDENT[i]) < 0.0005);
    el("#ved-grade").innerHTML = plain ? "" : svgFilter("vg", m);
    el(".ved-pic").style.filter = plain ? "" : "url(#vg)";
    el(".ved-vig").hidden = !fx.vignette;
    v.playbackRate = fx.speed;
    v.volume = clamp(10 ** (Math.min(0, st().audio.original_gain_db) / 20), 0, 1);
    frame.classList.toggle("grab", ed.tab === "frame" && !box.fit);
    ed.capKey = ed.textKey = ed.motionKey = "";
    paint();
  }

  function sizeFrame() {
    const fit = el(".ved-fit");
    const frame = el(".ved-frame");
    const [rw, rh] = st().ratio.split(":").map(Number);
    const w = Math.min(fit.clientWidth, (fit.clientHeight * rw) / rh);
    frame.style.width = `${Math.floor(w)}px`;
    ed.frameW = Math.floor(w);
  }

  const canvas = () => { const [a, b] = st().ratio.split(":").map(Number); return a <= b ? [1080, Math.round((1080 * b) / a)] : [Math.round((1080 * a) / b), 1080]; };

  function paint(ms = now()) {
    if (!ed) return;
    const out = finished(ms);
    const head = el(".ved-head");
    if (head) head.style.left = `${(ms / dur()) * 100}%`;
    el(".ved-time b").textContent = tm(out);
    el(".ved-time span").textContent = tm(bodyMs());
    paintZoom(ms);
    paintCaps(out);
    paintTexts(ms);
    paintMotion(out);
    const { fade_in: fi, fade_out: fo } = st().effects;
    const s = out / 1000;
    const total = bodyMs() / 1000;
    el(".ved-fade").style.opacity = String(clamp(Math.max(fi ? 1 - s / fi : 0, fo ? (s - (total - fo)) / fo : 0), 0, 1));
    paintWords(ms);
  }

  function paintZoom(ms) {
    const z = [...st().zooms].sort((a, b) => a.start_ms - b.start_ms).find((q) => ms >= q.start_ms && ms <= q.end_ms);
    let k = 1;
    if (z) {
      const speed = st().effects.speed;
      const [a, b, t] = [z.start_ms, z.end_ms, ms].map((n) => n / 1000 / speed);
      const ease = Math.min(0.18, (b - a) / 3);
      k = 1 + (z.scale - 1) * (z.style === "slow" ? (t - a) / (b - a) : Math.min(1, (t - a) / ease, (b - t) / ease));
    }
    el(".ved-zoom").style.transform = k > 1.0005 ? `scale(${k.toFixed(4)})` : "";
  }

  // ---- captions and texts on the picture ---------------------------------------
  /** Your logo or watermark picture, where the export puts it. */
  function paintLogo(logo) {
    placeLogo(el(".ved-logo"), logo, API);
  }

  function paintCaps(out) {
    const box = el(".ved-caps");
    const look = ed.look;
    if (!look) { box.innerHTML = ""; return; }
    const k = ed.frameW / look.play_w;
    const live = look.cues.filter((c) => out >= c.start_ms && out < c.end_ms);
    const key = `${live.map((c) => `${c.start_ms}|${c.text}`).join("~")}|${k}|${live.some((c) => c.text.includes("\\k")) ? Math.floor(out / 60) : ""}|${ed.draftNo}`;
    if (key === ed.capKey) return;
    ed.capKey = key;
    box.innerHTML = live.map((c) => assHtml(c, look.styles[c.style] || look.styles.base || Object.values(look.styles)[0], k, out, esc)).join("");
  }

  function paintTexts(ms) {
    const box = el(".ved-texts");
    const [cw, ch] = canvas();
    const k = ed.frameW / cw;
    const picked = ed.sel?.kind === "texts" ? ed.sel.i : -1;
    const live = st().texts.map((t, i) => [t, i]).filter(([t, i]) => (ms >= t.start_ms && ms < t.end_ms) || (i === picked && ed.dragging));
    const key = JSON.stringify([live, k, picked]);
    if (key === ed.textKey) return;
    ed.textKey = key;
    const unit = Math.min(cw, (ch * 9) / 16) * 0.085 * k;
    box.innerHTML = live.map(([t, i]) => {
      const size = unit * t.size;
      const edge = t.box ? unit * 0.18 : 2.5 * k;
      return `<div class="ved-text ${i === picked ? "sel" : ""} ${t.box ? "boxed" : ""}" data-text="${i}" style="left:${t.x * 100}%;top:${t.y * 100}%;max-width:${ed.frameW * 0.92}px;color:${esc(t.color)};font-size:${(size * EM).toFixed(2)}px;line-height:${size.toFixed(2)}px;font-family:'${String(st().captions.font || "Inter").replace(/['";<>]/g, "")}',Arial,sans-serif;${t.box ? "" : `-webkit-text-stroke:${edge * 2}px #000`}"><span ${t.box ? `style="padding:${(edge * 0.4).toFixed(1)}px ${edge.toFixed(1)}px"` : ""}>${esc(t.text || " ")}</span></div>`;
    }).join("");
  }

  // ---- moving graphics ---------------------------------------------------------
  const drawKey = (m, ratio = st().ratio) => JSON.stringify([m.kind, m.text, m.detail, m.color, ratio]);

  /** The drawing an export films, played here by hand so it follows the playhead. */
  function paintMotion(out) {
    const box = el(".ved-motion");
    const picked = ed.sel?.kind === "motion" ? ed.sel.i : -1;
    const live = st().motion.map((m, i) => {
      const from = finished(m.start_ms);
      const long = finished(m.end_ms) - from;
      // While words are typed, the last drawing stays until the new one arrives.
      const draw = ed.draws.get(drawKey(m)) || (ed.lastDraw?.[i]?.kind === m.kind ? ed.lastDraw[i].draw : null);
      return { m, i, at: out - from, long, draw };
    }).filter((x) => x.draw && x.long >= 200 && ((x.at >= 0 && x.at < x.long) || (x.i === picked && ed.dragging)));
    live.sort((a, b) => a.m.start_ms - b.m.start_ms);
    const key = JSON.stringify([live.map((x) => [x.i, x.draw.html, x.draw.width]), ed.frameW, picked]);
    if (key !== ed.motionKey) {
      ed.motionKey = key;
      box.innerHTML = "";
      ed.playing = live.map((x) => {
        const host = document.createElement("div");
        const k = ed.frameW / x.draw.width;
        host.dataset.mg = x.i;
        host.style.cssText = `width:${x.draw.width}px;height:${x.draw.height}px;transform:scale(${k})`;
        const inside = host.attachShadow({ mode: "open" });
        inside.innerHTML = `<style>${x.draw.css}.all>*{pointer-events:auto;cursor:move}${x.i === picked ? ".all>*{outline:3px dashed #fff;outline-offset:14px}" : ""}</style>${x.draw.html}`;
        box.appendChild(host);
        const moves = inside.getAnimations ? inside.getAnimations() : [];
        moves.forEach((a) => a.pause());
        return { host, moves, high: (x.draw.height * k) / 2 };
      });
    }
    const tall = el(".ved-frame").clientHeight;
    live.forEach((x, n) => {
      const { host, moves, high } = ed.playing[n];
      host.style.top = `${x.m.y * tall - high}px`;
      const { in_ms: come, out_ms: go } = x.draw;
      const at = clamp(x.at, 0, x.long - 1);
      const t = x.long <= come + go ? at : at < come ? at : at < x.long - go ? come - 1 : come + at - (x.long - go);
      if (host.dataset.t === String(t)) return;
      host.dataset.t = t;
      moves.forEach((a) => { a.currentTime = t; });
      ed.lastDraw = ed.lastDraw || {};
      ed.lastDraw[x.i] = { kind: x.m.kind, draw: x.draw };
    });
  }

  const ink = () => (/^#[0-9a-f]{6}$/i.test(ed.kit?.accent || "") ? ed.kit.accent.toUpperCase() : "#FFD400");
  const handle = () => { const t = (ed.kit?.watermark_text || "").trim(); return t.startsWith("@") ? t : ""; };

  function newMotion(kind, when = now(), more = {}) {
    const k = KINDS[kind];
    const speed = st().effects.speed || 1;
    const long = Math.round((k.in + k.stay + OUT_MS) * speed);
    const start = Math.round(clamp(when, 0, Math.max(0, trim()[1] - long)));
    return { kind, text: k.text, detail: k.detail || "", start_ms: start, end_ms: Math.min(dur(), start + long), y: k.y, color: ink(), ...more };
  }

  /** The sentence being said at the playhead, when it is short enough for a quote. */
  function sentenceHere() {
    const w = (ed.words || []).filter((x) => !isCut(x.start_ms, x.end_ms));
    let i = w.findIndex((x) => x.end_ms > now());
    if (i < 0) return "";
    while (i > 0 && !/[.?!]$/.test(w[i - 1].text)) i -= 1;
    let j = i;
    while (j < w.length - 1 && !/[.?!]$/.test(w[j].text)) j += 1;
    return j - i < 24 ? w.slice(i, j + 1).map((x) => x.text).join(" ") : "";
  }

  /** Graphics from what the clip already has: its headline, numbers that are said, your name. */
  function autoMotion() {
    const out = [];
    const [a, b] = trim();
    const title = (ed.doc.headline || "").trim();
    // A headline that already stands on the video would say the same thing twice.
    if (title && !(st().show_headline && st().captions.enabled)) out.push(newMotion("title", a, { text: title.slice(0, 200) }));
    const w = [];
    // Speech programs often write "$12 ,480" and "85 %": put those back together.
    for (const x of (ed.words || []).filter((y) => !isCut(y.start_ms, y.end_ms))) {
      const before = w[w.length - 1];
      if (before && /\d$/.test(before.text) && /^([.,]\d|%)/.test(x.text)) w[w.length - 1] = { ...before, text: before.text + x.text, end_ms: x.end_ms };
      else w.push(x);
    }
    let free = out.length ? out[0].end_ms + 500 : a + 400;
    const last = handle() ? b - 4600 : b - 1500;
    w.forEach((x, i) => {
      const word = x.text.replace(/[^\p{L}\p{N}$€£¥₵₦%.,+-]/gu, "").replace(/[.,]+$/, "");
      const size = Number(word.replace(/[^\d.]/g, ""));
      const year = /^(19|20)\d\d$/.test(word);
      if (!/\d/.test(word) || !(size >= 10 || /[$€£¥₵₦%]/.test(word)) || year || x.start_ms < free || x.start_ms > last || out.length >= 5) return;
      const after = [];
      for (let j = i + 1; j < w.length && after.length < 5 && !/[.?!,]$/.test(w[j - 1].text); j += 1) after.push(w[j].text);
      const m = newMotion("number", x.start_ms - 200, { text: word, detail: after.join(" ").replace(/[.?!,]+$/, "") });
      out.push(m);
      free = m.end_ms + 2500;
    });
    if (handle() && b - a > 8000) out.push(newMotion("follow", b - 4400, { text: handle() }));
    return out;
  }

  /** One download, asked for once. Adding and seeing graphics works without it. */
  function engineCard() {
    const e = ed.engine;
    if (!e || e.ready) return "";
    if (e.running) return `<div class="ved-get" role="status"><b><span class="spinner"></span>${esc(e.step || "Getting ready")}</b><p>You can keep editing. This takes a minute or two.</p></div>`;
    return `<div class="ved-get"><b>One download before you export</b><p>${e.state === "failed" ? esc(e.detail) : "You can add and watch graphics now. To put them in the finished video, TwistClip needs HyperFrames, a free drawing program. It uses about 150 MB of disk space."}</p><button class="btn small primary" data-do="motion-get">${e.state === "failed" ? "Try again" : "Get moving graphics"}</button></div>`;
  }

  async function checkEngine(start = false) {
    const mine = ed;
    clearTimeout(ed.engineTimer);
    try {
      const was = ed.engine;
      const got = await api("/motion/engine", start ? { method: "POST" } : {});
      if (ed !== mine) return null;
      ed.engine = got;
      if (was?.running && got.ready) toast("Moving graphics are ready. You can export them now.");
      if (got.running) ed.engineTimer = setTimeout(() => { if (ed === mine) checkEngine(); }, 1200);
      if (ed.tab === "motion" && (was?.state !== got.state || was?.step !== got.step || was?.ready !== got.ready)) {
        const old = el(".ved-get-at");
        if (old) old.innerHTML = engineCard();
      }
      return got;
    } catch (err) { if (start) toast(err, true); return null; }
  }

  // ---- tools -------------------------------------------------------------------
  const slider = (path, label, min, max, stepBy, show = (v) => v, hint = "") => {
    const v = get(path);
    return `<label class="ved-sl"><span>${label}</span><output>${esc(show(v))}</output><input type="range" min="${min}" max="${max}" step="${stepBy}" value="${v}" data-path="${path}" data-num data-show="${esc(FORMATS.indexOf(show))}">${hint ? `<small>${hint}</small>` : ""}</label>`;
  };
  const pct = (v) => `${Math.round(v * 100)}%`;
  const signed = (v) => `${v > 0 ? "+" : ""}${Math.round(v * 100)}`;
  const times = (v) => `${Number(v).toFixed(2).replace(/0$/, "")}×`;
  const inS = (v) => (Number(v) ? `${Number(v).toFixed(1)} s` : "Off");
  const db = (v) => `${v > 0 ? "+" : ""}${Number(v)} dB`;
  const hz = (v) => (Number(v) ? `${v} Hz` : "Off");
  const loud = (v) => `${v} LUFS`;
  const FORMATS = [pct, signed, times, inS, db, hz, loud];
  const toggleRow = (path, label, hint = "") => `<button type="button" class="ved-tog" role="switch" aria-checked="${get(path) ? "true" : "false"}" data-tog="${path}"><span><b>${label}</b>${hint ? `<small>${hint}</small>` : ""}</span><i class="switch ${get(path) ? "on" : ""}"></i></button>`;
  const choice = (path, items) => `<div class="ved-seg" role="group">${items.map(([v, label]) => `<button type="button" data-set="${path}" data-val='${esc(JSON.stringify(v))}' aria-pressed="${get(path) === v}">${label}</button>`).join("")}</div>`;
  const head = (text, more = "") => `<h4>${text}${more}</h4>`;

  const PANES = {
    script() {
      if (!ed.words) return `<div class="ved-empty"><span class="spinner"></span></div>`;
      const found = pauses(ed.gap);
      const saves = found.reduce((n, [a, b]) => n + b - a, 0);
      const fill = ed.words.filter((w) => w.filler && !isCut(w.start_ms, w.end_ms)).length;
      return `${head("Cut by words")}
        <p class="ved-p">${ed.words.length ? "Click a word to cut it from the video. Drag across words to cut more. Click again to bring them back." : "No words were found in this clip. You can still remove quiet parts, or cut with the button above the timeline."}</p>
        <div class="ved-quick">
          <div class="ved-gaps"><span>Pauses longer than</span><div class="ved-seg" role="group" aria-label="Pauses longer than">${PAUSES.map(([ms, name]) => `<button type="button" data-gap="${ms}" aria-pressed="${ed.gap === ms}">${name}</button>`).join("")}</div></div>
          <button class="btn small" data-do="pauses" ${found.length ? "" : "disabled"}>${found.length ? `Remove ${found.length} pause${found.length === 1 ? "" : "s"}, ${secs(saves)}` : "No pauses this long"}</button>
          ${ed.words.length ? `<button class="btn small" data-do="fillers" ${fill ? "" : "disabled"}>${fill ? `Remove ${fill} “um” and “uh”` : "No “um” or “uh”"}</button>` : ""}
          <button class="btn small ghost" data-do="uncut" ${st().cuts.length ? "" : "disabled"}>Bring everything back</button>
        </div>
        ${ed.words.length ? `<div class="ved-words" tabindex="0" role="group" aria-label="Transcript. Use the arrow keys to move and Enter to cut or bring back a word.">${wordsHtml()}</div>` : ""}`;
    },
    captions() {
      const c = st().captions;
      const list = cues();
      const own = st().caption_cues !== null;
      const hex = assToHex(c.highlight);
      return `${ed.brandHides ? `<p class="ved-note">Captions are hidden on every video in <a href="#/brand" data-do="leave">Brand style</a>. Turn that off to see them here.</p>` : ""}
        ${toggleRow("captions.enabled", "Show captions")}
        <div class="ved-tpls" role="group" aria-label="Caption style">${(caps()?.caption_templates || []).map((t) => { const [a, b, up] = TEMPLATE_LOOK[t.id] || ["#fff", "#FFD400", 0]; const w = up ? ["THE", "ONE"] : ["the", "one"]; return `<button type="button" data-set="captions.template" data-val='"${esc(t.id)}"' aria-pressed="${c.template === t.id}"><span class="${t.id === "boxed" ? "bx" : ""}" style="color:${a};font-weight:${["simple", "minimal", "podcast"].includes(t.id) ? 500 : 800}">${w[0]} <i style="color:${b}">${w[1]}</i></span>${esc(TEMPLATE_NAMES[t.id] || t.id)}</button>`; }).join("")}</div>
        ${head("Words to highlight")}
        <input data-path="captions.keywords" data-list maxlength="400" value="${esc((c.keywords || []).join(", "))}" placeholder="free, today, secret" aria-label="Words to highlight, with commas between">
        ${swatches("captions.highlight", hex, "Highlight colour")}
        ${slider("captions.offset_y", "Move up", -0.1, 0.5, 0.01, pct)}
        ${toggleRow("captions.uppercase", "Capital letters")}
        <label class="ved-f"><span>Font</span><select data-path="captions.font">${["", "Arial", "Arial Black", "Bahnschrift", "Georgia", "Impact", "Segoe UI", "Trebuchet MS", "Verdana"].concat(c.font && !["Arial", "Arial Black", "Bahnschrift", "Georgia", "Impact", "Segoe UI", "Trebuchet MS", "Verdana"].includes(c.font) ? [c.font] : []).map((f) => `<option value="${esc(f)}" ${(c.font || "") === f ? "selected" : ""}>${f ? esc(f) : "Standard"}</option>`).join("")}</select></label>
        ${head("Caption lines", ` <em>${list.length}</em>`)}
        <div class="ved-find"><input data-find="find" value="${esc(ed.find)}" placeholder="Find" aria-label="Find in captions"><input data-find="swap" value="${esc(ed.swap)}" placeholder="Replace with" aria-label="Replace with"><button class="btn small" data-do="replace">Replace</button></div>
        <div class="ved-cues">${list.map((q, i) => `<div class="ved-cue ${ed.cueSel === i ? "sel" : ""}" data-cue="${i}"><div class="ved-cue-t"><button type="button" data-do="cue-go" data-i="${i}">${tm(q.start_ms)}</button><span><button type="button" data-do="cue-split" data-i="${i}">Split</button><button type="button" data-do="cue-merge" data-i="${i}" ${i >= list.length - 1 ? "disabled" : ""}>Join next</button><button type="button" data-do="cue-del" data-i="${i}" aria-label="Delete line ${i + 1}">${ic("trash", 13)}</button></span></div>
          <textarea rows="${Math.max(1, Math.ceil(q.text.length / 34))}" data-cue-text="${i}" maxlength="300" aria-label="Line ${i + 1}">${esc(q.text)}</textarea></div>`).join("") || `<p class="ved-p">No lines yet.</p>`}</div>
        <div class="ved-row"><button class="btn small" data-do="cue-add">Add a line here</button><button class="btn small ghost" data-do="cue-reset" ${own ? "" : "disabled"}>Use the spoken words</button></div>
        ${head("Headline")}
        ${toggleRow("show_headline", "Show the headline")}
        <input data-path="@headline" maxlength="80" value="${esc(ed.doc.headline)}" placeholder="One line at the top of the clip" aria-label="Headline">
        ${choice("captions.headline_position", [["top", "Top"], ["center", "Middle"], ["bottom", "Bottom"]])}
        ${slider("captions.headline_size", "Size", 0.6, 1.6, 0.05, pct)}
        ${head("Translate")}
        <label class="ved-f"><span>Captions in</span><select data-path="captions.translate_to"><option value="">The spoken language</option>${LANGS.map(([id, name]) => `<option value="${id}" ${c.translate_to === id ? "selected" : ""}>${name}</option>`).join("")}</select></label>
        <p class="ved-p">Translated when you export. It needs an AI key.</p>
        ${head("Download")}
        <div class="ved-row"><a class="btn small" href="${API}/clips/${esc(ed.clip.id)}/captions?fmt=srt" download>SRT file</a><a class="btn small" href="${API}/clips/${esc(ed.clip.id)}/captions?fmt=vtt" download>VTT file</a></div>
        <p class="ved-p">Save first to include your latest edits.</p>`;
    },
    text() {
      const i = ed.sel?.kind === "texts" ? ed.sel.i : -1;
      const t = st().texts[i];
      return `${head("Your own text")}
        <p class="ved-p">Add a line, then drag it to its place on the video.</p>
        <button class="btn small" data-do="text-add" ${st().texts.length >= 20 ? "disabled" : ""}>Add text here</button>
        ${st().texts.length ? `<div class="ved-list">${st().texts.map((x, n) => `<button type="button" data-pick="texts" data-i="${n}" aria-pressed="${n === i}"><b>${esc(x.text || "Empty text")}</b><span>${tm(x.start_ms)} to ${tm(x.end_ms)}</span></button>`).join("")}</div>` : ""}
        ${t ? `${head("Edit this text")}
          <textarea rows="2" maxlength="200" data-path="texts.${i}.text" aria-label="Text">${esc(t.text)}</textarea>
          ${slider(`texts.${i}.size`, "Size", 0.4, 3, 0.05, pct)}
          ${swatches(`texts.${i}.color`, t.color, "Text colour")}
          ${toggleRow(`texts.${i}.box`, "Dark box behind it")}
          ${choice(`texts.${i}.animation`, [["none", "Still"], ["fade", "Fade"], ["pop", "Pop"]])}
          <div class="ved-row"><button class="btn small ghost" data-do="del">${ic("trash", 13)}Delete</button><button class="btn small ghost" data-do="text-all">Show all the time</button></div>` : ""}`;
    },
    motion() {
      const i = ed.sel?.kind === "motion" ? ed.sel.i : -1;
      const list = st().motion;
      const m = list[i];
      const k = m && KINDS[m.kind];
      const full = list.length >= MAX_MOTION ? "disabled" : "";
      return `${head("Moving graphics")}
        <p class="ved-p">Pick one. It starts where the video stands now.</p>
        <div class="ved-kinds" role="group" aria-label="Add a moving graphic">${Object.entries(KINDS).map(([id, x]) => `<button type="button" data-do="motion-add" data-kind="${id}" ${full}><svg viewBox="0 0 48 40" aria-hidden="true">${x.pic}</svg>${x.name}</button>`).join("")}</div>
        <button class="btn small" data-do="motion-auto" ${ed.words && !full ? "" : "disabled"}>Add graphics for me</button>
        <div class="ved-get-at">${engineCard()}</div>
        ${list.length ? `<div class="ved-list">${list.map((x, n) => `<button type="button" data-pick="motion" data-i="${n}" aria-pressed="${n === i}"><b>${esc(x.text || "Empty")}</b><span>${tm(x.start_ms)} to ${tm(x.end_ms)}</span></button>`).join("")}</div>` : ""}
        ${m ? `${head(k.name)}
          <textarea rows="2" maxlength="200" data-path="motion.${i}.text" aria-label="${m.kind === "follow" ? "Your name" : "Text"}">${esc(m.text)}</textarea>
          ${k.second ? `<label class="ved-f"><span>${k.second}</span><textarea rows="${m.kind === "list" ? 4 : 1}" maxlength="400" data-path="motion.${i}.detail">${esc(m.detail)}</textarea></label>` : ""}
          ${swatches(`motion.${i}.color`, m.color, "Colour")}
          ${slider(`motion.${i}.y`, "Lower on the video", 0.05, 0.95, 0.01, pct)}
          <div class="ved-row"><button class="btn small" data-do="motion-play">Play it</button><button class="btn small ghost" data-do="del">${ic("trash", 13)}Delete</button></div>` : ""}`;
    },
    zoom() {
      const i = ed.sel?.kind === "zooms" ? ed.sel.i : -1;
      const z = st().zooms[i];
      return `${head("Zoom in on a moment")}
        <p class="ved-p">A small move closer keeps people watching.</p>
        <div class="ved-row"><button class="btn small" data-do="zoom-add">Add zoom here</button><button class="btn small" data-do="zoom-auto" ${ed.words?.length ? "" : "disabled"}>Add zooms for me</button></div>
        ${st().zooms.length ? `<div class="ved-list">${st().zooms.map((x, n) => `<button type="button" data-pick="zooms" data-i="${n}" aria-pressed="${n === i}"><b>${x.style === "slow" ? "Slow" : "Quick"} zoom, ${pct(x.scale)}</b><span>${tm(x.start_ms)} to ${tm(x.end_ms)}</span></button>`).join("")}</div>
          <button class="btn small ghost" data-do="zoom-clear">Remove all zooms</button>` : ""}
        ${z ? `${head("Edit this zoom")}${choice(`zooms.${i}.style`, [["snap", "Quick"], ["slow", "Slow"]])}${slider(`zooms.${i}.scale`, "How close", 1.05, 2, 0.05, pct)}
          <div class="ved-row"><button class="btn small ghost" data-do="del">${ic("trash", 13)}Delete</button></div>` : ""}`;
    },
    frame() {
      const fit = st().crop.mode === "fit";
      return `${head("Shape")}
        <div class="ved-shapes" role="group" aria-label="Shape">${(caps()?.ratios || ["9:16", "16:9", "1:1", "4:5"]).map((r) => { const [a, b] = r.split(":").map(Number); const k = 26 / Math.max(a, b); return `<button type="button" data-set="ratio" data-val='"${esc(r)}"' aria-pressed="${st().ratio === r}"><i style="width:${a * k}px;height:${b * k}px"></i>${esc(r)}</button>`; }).join("")}</div>
        ${head("Picture")}
        <div class="ved-seg" role="group"><button type="button" data-set="crop.mode" data-val='"fill"' aria-pressed="${!fit}">Fill the frame</button><button type="button" data-set="crop.mode" data-val='"fit"' aria-pressed="${fit}">Show all of it</button></div>
        ${fit ? "" : `<p class="ved-p">Drag the video to choose what stays in the frame.</p>${slider("crop.zoom", "Closer", 1, 3, 0.05, pct)}
        <div class="ved-row"><button class="btn small ghost" data-do="centre">Back to the middle</button></div>`}
        ${toggleRow("effects.mirror", "Mirror", "Swap left and right")}`;
    },
    colour() {
      const poster = `${API}/clips/${esc(ed.clip.id)}/poster?w=160`;
      return `${head("Look")}
        <div class="ved-looks" role="group" aria-label="Look">${LOOKS.map(([id, name]) => `<button type="button" data-set="effects.look" data-val='"${id}"' aria-pressed="${st().effects.look === id}"><img src="${poster}" alt="" style="filter:url(#vl-${id})">${name}</button>`).join("")}</div>
        ${head("Adjust")}
        ${slider("effects.brightness", "Brightness", -0.3, 0.3, 0.01, signed)}
        ${slider("effects.contrast", "Contrast", 0.6, 1.6, 0.01, pct)}
        ${slider("effects.saturation", "Colour strength", 0, 2, 0.02, pct)}
        <button class="btn small ghost" data-do="colour-reset">Reset colour</button>
        ${toggleRow("effects.vignette", "Dark edges")}
        ${slider("effects.sharpen", "Sharpen", 0, 1, 0.05, pct, "Shows in the export, not here.")}
        ${toggleRow("effects.upscale", "Clean up a small video", "Sharpens a low quality video when it is made bigger")}
        ${head("Fade")}
        ${slider("effects.fade_in", "Fade in", 0, 2, 0.1, inS)}
        ${slider("effects.fade_out", "Fade out", 0, 2, 0.1, inS)}`;
    },
    sound() {
      const a = st().audio;
      const name = a.music_asset ? a.music_asset.split(/[\\/]/).pop() : "";
      return `${head("Voice")}
        ${toggleRow("audio.denoise", "Remove background noise", "Fans, hiss and hum")}
        ${toggleRow("audio.normalize", "Even loudness", "The same volume from start to end")}
        ${a.normalize ? slider("audio.target_lufs", "Loudness", -24, -8, 1, loud, "−14 suits TikTok, Reels and Shorts.") : ""}
        ${slider("audio.original_gain_db", "Voice volume", -24, 24, 1, db)}
        ${toggleRow("audio.deess", "Soften sharp “s” sounds")}
        ${slider("audio.highpass_hz", "Cut low rumble", 0, 400, 10, hz)}
        ${head("Music")}
        ${name ? `<div class="ved-file"><b>${esc(name)}</b><button class="btn small ghost" data-do="music-clear">Remove</button></div>${slider("audio.music_gain_db", "Music volume", -40, 0, 1, db)}${toggleRow("audio.duck", "Lower the music when someone speaks", "Shows in the export, not here")}` : `<button class="btn small" data-do="music">${ic("upload", 13)}Add music</button>`}
        <input type="file" accept="audio/*" data-music hidden>
        ${head("Voice-over")}
        ${toggleRow("audio.dub", "Read the captions aloud", "A computer voice replaces the speaker. Works well with Translate.")}
        <p class="ved-p">Noise, loudness and voice-over are added when you export.</p>`;
    },
    speed() {
      return `${head("Speed")}
        ${choice("effects.speed", [0.5, 0.75, 1, 1.25, 1.5, 2].map((s) => [s, `${s}×`]))}
        <p class="ved-p">The voice keeps its normal pitch. Captions follow.</p>
        ${head("Cutaways")}
        ${toggleRow("effects.broll", "Show other parts of the video", "The sound stays on this clip. Shows in the export, not here.")}
        ${st().effects.broll ? `${slider("effects.broll_every_s", "Every", 3, 30, 1, inS)}${slider("effects.broll_len_s", "For", 0.8, 5, 0.1, inS)}` : ""}
        ${otherClips(ed.clip.id).length ? `${head("More clips")}<p class="ved-p">Give your other clips the same captions, colour, sound, shape and speed. Their cuts and texts stay as they are.</p><button class="btn small" data-do="style-all">Use this style on ${otherClips(ed.clip.id).length} other clip${otherClips(ed.clip.id).length === 1 ? "" : "s"}</button>` : ""}`;
    },
  };

  const swatches = (path, hex, label) => `<div class="ved-sw" role="group" aria-label="${label}">${SWATCHES.map((c) => `<button type="button" data-colour="${path}" data-hex="${c}" aria-label="${c}" aria-pressed="${hex.toUpperCase() === c}" style="background:${c}"></button>`).join("")}<label class="ved-any" title="Any colour"><input type="color" data-colour-any="${path}" value="${hex.toLowerCase()}" aria-label="${label}, any colour"></label></div>`;

  function wordsHtml() {
    const w = ed.words;
    let html = "<p>";
    let count = 0;
    w.forEach((x, i) => {
      const gap = i ? x.start_ms - w[i - 1].end_ms : 0;
      if (i && ((/[.?!]$/.test(w[i - 1].text) && count > 14) || gap > 1500)) { html += "</p><p>"; count = 0; }
      if (gap >= 350) html += `<button type="button" tabindex="-1" class="gap ${isCut(w[i - 1].end_ms + 90, x.start_ms - 90) ? "cut" : ""}" data-gapcut="${i}" title="Pause. Click to cut or bring back">${secs(gap)}</button> `;
      html += `<span data-w="${i}" class="${isCut(x.start_ms, x.end_ms) ? "cut" : ""}${x.filler ? " um" : ""}">${esc(x.text)} </span>`;
      count += 1;
    });
    return `${html}</p>`;
  }

  function paintWords(ms) {
    if (ed.tab !== "script" || !ed.words?.length) return;
    let i = ed.words.findIndex((w) => ms < w.end_ms);
    if (i < 0) i = ed.words.length - 1;
    if (i === ed.wordNow && el(".ved-words .on")) return;
    ed.wordNow = i;
    el(".ved-words .on")?.classList.remove("on");
    const node = el(`[data-w="${i}"]`);
    node?.classList.add("on");
    if (node && !el("video").paused) {
      const box = el(".ved-pane");
      const r = node.getBoundingClientRect();
      const b = box.getBoundingClientRect();
      if (r.bottom > b.bottom - 30 || r.top < b.top) box.scrollTop += r.top - b.top - b.height / 3;
    }
  }

  function renderPane() {
    const pane = el(".ved-pane");
    const top = ed.paneTab === ed.tab ? pane.scrollTop : 0;
    const f = document.activeElement;
    const back = f && pane.contains(f) ? ["tog", "set", "do", "gap", "path"].map((k) => (f.dataset[k] ? `[data-${k}="${CSS.escape(f.dataset[k])}"]${f.dataset.val ? `[data-val='${f.dataset.val}']` : ""}` : "")).find(Boolean) : "";
    pane.innerHTML = PANES[ed.tab]();
    pane.scrollTop = top;
    ed.paneTab = ed.tab;
    pane.setAttribute("aria-labelledby", `vt-${ed.tab}`);
    if (back) pane.querySelector(back)?.focus({ preventScroll: true });
    all("[data-tab]").forEach((b) => { b.setAttribute("aria-selected", String(b.dataset.tab === ed.tab)); b.tabIndex = b.dataset.tab === ed.tab ? 0 : -1; });
    ed.wordNow = -1;
    paintWords(now());
  }

  function showTab(id) {
    ed.tab = id;
    if (id === "motion" && !ed.engine?.ready) checkEngine();
    renderPane();
    paintStage();
  }

  // ---- timeline ----------------------------------------------------------------
  function renderTimeline() {
    const p = (ms) => `${((ms / dur()) * 100).toFixed(3)}%`;
    const wide = (a, b) => `left:${p(a)};width:${(((b - a) / dur()) * 100).toFixed(3)}%`;
    const [a, b] = trim();
    const every = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600].find((s) => (dur() / 1000 / s) <= 12 * ed.scale) || 1200;
    let ticks = "";
    for (let s = 0; s * 1000 < dur(); s += every) ticks += `<span style="left:${p(s * 1000)}">${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}</span>`;
    const block = (kind, x, i, label) => `<div class="bl ${ed.sel?.kind === kind && ed.sel.i === i ? "sel" : ""}" data-bl="${kind}" data-i="${i}" style="${wide(x.start_ms, x.end_ms)}" title="${esc(label)}"><i data-edge="start_ms"></i><span>${esc(label)}</span><i data-edge="end_ms"></i></div>`;
    const track = el(".ved-track");
    track.style.width = `${ed.scale * 100}%`;
    const px = track.clientWidth;
    track.innerHTML = `<div class="ln ruler">${ticks}</div>
      <div class="ln wave"><canvas></canvas>${st().cuts.map(([x, y]) => `<i class="cut" style="${wide(x, y)}"></i>`).join("")}
        <i class="off" style="${wide(0, a)}"></i><i class="off" style="${wide(b, dur())}"></i>
        <button class="tr in" data-trim="0" style="left:${p(a)}" aria-label="Clip start"></button><button class="tr out" data-trim="1" style="left:${p(b)}" aria-label="Clip end"></button></div>
      <div class="ln caps">${cues().slice(0, 600).map((c, i) => `<div class="cu ${ed.cueSel === i ? "sel" : ""}" data-cu="${i}" style="${wide(c.start_ms, c.end_ms)}" title="${esc(c.text)}">${((c.end_ms - c.start_ms) / dur()) * px > 44 ? esc(c.text) : ""}</div>`).join("")}</div>
      <div class="ln texts">${st().texts.map((t, i) => block("texts", t, i, t.text || "Text")).join("")}</div>
      <div class="ln motions">${st().motion.map((m, i) => block("motion", m, i, m.text || KINDS[m.kind].name)).join("")}</div>
      <div class="ln zooms">${st().zooms.map((z, i) => block("zooms", z, i, z.style === "slow" ? "Slow" : "Quick")).join("")}</div>
      <i class="ved-head" style="left:${p(now())}"></i>`;
    drawWave();
  }

  function drawWave() {
    const cv = el(".ved-track canvas");
    const env = ed?.wave;
    if (!cv || !env?.values?.length) return;
    const w = Math.min(8000, cv.parentElement.clientWidth);
    const h = cv.parentElement.clientHeight;
    const dpr = w > 4000 ? 1 : window.devicePixelRatio || 1;
    cv.width = w * dpr;
    cv.height = h * dpr;
    const g = cv.getContext("2d");
    g.scale(dpr, dpr);
    g.fillStyle = "#8D9096";
    const from = env.start_ms ? ed.clip.start_ms - env.start_ms : ed.clip.start_ms;
    const vals = env.values;
    let lo = Infinity;
    let hi = -Infinity;
    const bars = Math.floor(w / 3);
    const each = [];
    for (let i = 0; i < bars; i += 1) {
      const x = Math.floor((from + (i / bars) * dur()) / env.hop_ms);
      const y = Math.max(x + 1, Math.ceil((from + ((i + 1) / bars) * dur()) / env.hop_ms));
      let top = -Infinity;
      for (let k = x; k < y; k += 1) if (vals[k] !== undefined) top = Math.max(top, vals[k]);
      each.push(top);
      if (top > -Infinity) { lo = Math.min(lo, top); hi = Math.max(hi, top); }
    }
    each.forEach((v, i) => { const n = v === -Infinity ? 0 : (v - lo) / Math.max(1, hi - lo); const bh = Math.max(1.5, n * h * 0.82); g.fillRect(i * 3, (h - bh) / 2, 2, bh); });
  }

  function setScale(k) {
    const box = el(".ved-scroll");
    const mid = now() / dur();
    ed.scale = clamp(k, 1, Math.max(1, Math.min(40, dur() / 4000)));
    renderTimeline();
    box.scrollLeft = mid * box.scrollWidth - box.clientWidth / 2;
  }

  // ---- drags -------------------------------------------------------------------
  /** Follow the pointer until it is released, then remember one undo step. */
  function drag(ev, move, done = () => {}) {
    ev.preventDefault();
    const mine = ed;
    ed.dragging = true;
    const go = (e) => { if (ed === mine) move(e.clientX - ev.clientX, e.clientY - ev.clientY, e); };
    const end = () => {
      window.removeEventListener("pointermove", go);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      if (ed !== mine) return;
      ed.dragging = false;
      done();
      commit();
      paint();
    };
    window.addEventListener("pointermove", go);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  }

  function onDown(ev) {
    if (ev.button) return;
    const t = ev.target;
    const word = t.closest("[data-w]");
    if (word) { dragWords(ev, Number(word.dataset.w)); return; }
    const track = t.closest(".ved-track");
    if (track) { downOnTimeline(ev, t, track); return; }
    const text = t.closest("[data-text]");
    if (text) {
      const i = Number(text.dataset.text);
      ed.sel = { kind: "texts", i };
      if (ed.tab !== "text") showTab("text"); else renderPane();
      renderTimeline();
      const { x, y } = st().texts[i];
      const box = el(".ved-frame").getBoundingClientRect();
      drag(ev, (dx, dy) => {
        const near = (v) => (Math.abs(v - 0.5) < 0.015 ? 0.5 : clamp(v, 0.02, 0.98));
        const layer = st().texts[i];
        layer.x = Number(near(x + dx / box.width).toFixed(4));
        layer.y = Number(near(y + dy / box.height).toFixed(4));
        changed();
      });
      return;
    }
    const graphic = t.closest("[data-mg]");
    if (graphic) {
      const i = Number(graphic.dataset.mg);
      ed.sel = { kind: "motion", i };
      if (ed.tab !== "motion") showTab("motion"); else renderPane();
      renderTimeline();
      const y = st().motion[i].y;
      const high = el(".ved-frame").clientHeight;
      drag(ev, (dx, dy) => { st().motion[i].y = Number(clamp(y + dy / high, 0.05, 0.95).toFixed(3)); paint(); paintTop(); }, () => { renderPane(); changed(); });
      return;
    }
    if (t.closest(".ved-frame") && !t.closest(".ved-wait")) {
      const box = cropBox();
      if (ed.tab !== "frame" || box.fit) { ev.preventDefault(); toggle(); return; }
      const k = box.w / ed.frameW;
      const flip = st().effects.mirror ? -1 : 1;
      drag(ev, (dx, dy) => {
        const x = clamp(box.x - dx * k * flip, 0, box.W - box.w);
        const y = clamp(box.y - dy * k, 0, box.H - box.h);
        st().crop.focus_x = Number(((x + box.w / 2) / box.W).toFixed(4));
        st().crop.focus_y = Number(((y + box.h / 2) / box.H).toFixed(4));
        changed();
      });
    }
  }

  function dragWords(ev, from) {
    const on = !isCut(ed.words[from].start_ms, ed.words[from].end_ms);
    let to = from;
    const paintRange = () => all("[data-w]").forEach((n) => { const i = Number(n.dataset.w); n.classList.toggle(on ? "will" : "back", i >= Math.min(from, to) && i <= Math.max(from, to)); });
    paintRange();
    drag(ev, (dx, dy, e) => {
      const hit = document.elementFromPoint(e.clientX, e.clientY)?.closest?.("[data-w]");
      if (hit && Number(hit.dataset.w) !== to) { to = Number(hit.dataset.w); paintRange(); }
    }, () => {
      ed.wordAt = to;
      setCuts(cutWords(Math.min(from, to), Math.max(from, to), on));
      renderPane();
    });
    ed.dragging = false;
  }

  function downOnTimeline(ev, t, track) {
    const width = track.getBoundingClientRect().width;
    const left = track.getBoundingClientRect().left;
    const ms = (px) => (px / width) * dur();
    const edge = t.closest("[data-trim]");
    if (edge) {
      const i = Number(edge.dataset.trim);
      const start = trim();
      drag(ev, (dx) => {
        const next = [...start];
        next[i] = Math.round(i ? clamp(start[1] + ms(dx), start[0] + 500, dur()) : clamp(start[0] + ms(dx), 0, start[1] - 500));
        st().trim = next;
        renderTimeline();
        seek(i ? next[1] - 40 : next[0]);
        changed();
      });
      return;
    }
    const bl = t.closest("[data-bl]");
    if (bl) {
      const kind = bl.dataset.bl;
      const i = Number(bl.dataset.i);
      const side = t.dataset.edge;
      const was = { ...st()[kind][i] };
      ed.sel = { kind, i };
      showTab({ texts: "text", zooms: "zoom", motion: "motion" }[kind]);
      const least = kind === "motion" ? 1000 : 300;
      renderTimeline();
      drag(ev, (dx) => {
        const x = st()[kind][i];
        const by = ms(dx);
        if (side === "start_ms") x.start_ms = Math.round(clamp(was.start_ms + by, 0, was.end_ms - least));
        else if (side === "end_ms") x.end_ms = Math.round(clamp(was.end_ms + by, was.start_ms + least, dur()));
        else { const len = was.end_ms - was.start_ms; x.start_ms = Math.round(clamp(was.start_ms + by, 0, dur() - len)); x.end_ms = x.start_ms + len; }
        renderTimeline();
        changed();
      }, renderPane);
      return;
    }
    const cu = t.closest("[data-cu]");
    if (cu) { pickCue(Number(cu.dataset.cu)); if (ed.tab !== "captions") showTab("captions"); else renderPane(); el(".ved-cue.sel")?.scrollIntoView({ block: "center" }); ev.preventDefault(); return; }
    seek(ms(ev.clientX - left));
    drag(ev, (dx, dy, e) => seek(ms(e.clientX - left)));
  }

  // ---- actions -----------------------------------------------------------------
  function pickCue(i) {
    ed.cueSel = i;
    const c = cues()[i];
    if (c) seek(c.start_ms + 20);
    all(".ved-cue").forEach((n) => n.classList.toggle("sel", Number(n.dataset.cue) === i));
    all(".cu").forEach((n) => n.classList.toggle("sel", Number(n.dataset.cu) === i));
  }

  /** A free stretch of the timeline that starts at the playhead. */
  const here = (len) => { const s = Math.round(clamp(now(), 0, Math.max(0, dur() - 600))); return { start_ms: s, end_ms: Math.round(Math.min(dur(), s + len)) }; };

  function autoZooms() {
    const w = ed.words.filter((x) => !isCut(x.start_ms, x.end_ms));
    const out = [];
    let free = trim()[0] + 1200;
    w.forEach((x, i) => {
      const fresh = !i || /[.?!]$/.test(w[i - 1].text) || x.start_ms - w[i - 1].end_ms > 350;
      if (!fresh || x.start_ms < free || out.length >= 40) return;
      let j = i;
      while (j + 1 < w.length && w[j + 1].end_ms - x.start_ms < 2800 && !/[.?!]$/.test(w[j].text)) j += 1;
      const end = Math.min(trim()[1], w[j].end_ms + 60);
      if (end - x.start_ms < 600) return;
      out.push({ start_ms: x.start_ms, end_ms: Math.round(end), scale: out.length % 3 === 2 ? 1.3 : 1.18, style: out.length % 3 === 1 ? "slow" : "snap" });
      free = end + 2600;
    });
    return out;
  }

  const DO = {
    close: () => close(),
    "ask-stay": () => el(".ved-ask")?.remove(),
    "ask-drop": () => close(true),
    "ask-save": async () => { if (await save(true)) close(true); else el(".ved-ask")?.remove(); },
    leave: (n, ev) => { ev.preventDefault(); if (dirty()) askSave(); else { close(true); location.hash = "#/brand"; } },
    save: () => save(),
    export: async () => {
      if (st().motion.length && !ed.engine?.ready) {
        const got = await checkEngine();
        if (!ed) return;
        if (got && !got.ready) { showTab("motion"); el(".ved-get")?.scrollIntoView({ block: "center" }); toast(got.running ? "The download for moving graphics is still running. Export when it is done." : { code: "motion_not_ready" }, !got.running); return; }
      }
      if (await save(true)) openExport([ed.clip.id]);
    },
    undo, redo, play: toggle,
    start: () => seek(trim()[0]),
    reload: () => { const w = el(".ved-wait"); w.className = "ved-wait"; w.innerHTML = '<span class="spinner"></span>Getting the clip ready'; el("video").src = `${API}/clips/${ed.clip.id}/preview?again=${Date.now()}`; },
    keys: () => {
      if (el(".ved-ask")) return;
      const rows = [["Space", "Play or pause"], ["Left, Right", "One frame. With Shift, one second"], ["I, O", "Start or end the clip here"], ["X", "Mark a part, press again to cut it"], ["Delete", "Remove the chosen text, graphic or zoom"], [`${UNDO}, ${REDO}`, "Undo, redo"], [SAVE, "Save"]];
      const box = document.createElement("div");
      box.className = "ved-ask";
      box.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts"><h2>Keyboard shortcuts</h2><dl class="ved-keys">${rows.map(([k, v]) => `<dt>${k.split(", ").map((x) => `<kbd>${x}</kbd>`).join(" ")}</dt><dd>${v}</dd>`).join("")}</dl><div class="foot"><button class="btn primary" data-do="ask-stay">Close</button></div></div>`;
      el(".ved").appendChild(box);
      box.querySelector(".primary").focus();
    },
    "trim-in": () => act((s) => { const [, b] = trim(); s.trim = [Math.round(Math.min(now(), b - 500)), b]; }),
    "trim-out": () => act((s) => { const [a] = trim(); s.trim = [a, Math.round(Math.max(now(), a + 500))]; }),
    mark: () => {
      if (ed.mark === null) { ed.mark = now(); paintTop(); return; }
      const [a, b] = [Math.min(ed.mark, now()), Math.max(ed.mark, now())];
      ed.mark = null;
      if (b - a < 100) toast("Move to where the cut should end, then press it again.");
      else setCuts(addCut(st().cuts, a, b), `Cut ${secs(b - a)}.`);
      paintTop();
    },
    "zoom-in": () => setScale(ed.scale * 1.6),
    "zoom-out": () => setScale(ed.scale / 1.6),
    pauses: () => { const found = pauses(ed.gap); setCuts(found.reduce((c, [a, b]) => addCut(c, a, b), st().cuts), `Removed ${found.length} pause${found.length === 1 ? "" : "s"}.`); },
    fillers: () => { let cuts = st().cuts; const keep = st().cuts; ed.words.forEach((w, i) => { if (w.filler) { ed.doc.state.cuts = cuts; cuts = cutWords(i, i, true); } }); ed.doc.state.cuts = keep; setCuts(cuts, "Removed the filler words."); },
    uncut: () => act((s) => { s.cuts = []; }),
    "cue-go": (n) => pickCue(Number(n.dataset.i)),
    "cue-split": (n) => {
      const i = Number(n.dataset.i);
      const c = cues()[i];
      const t = now();
      const mid = t > c.start_ms + 100 && t < c.end_ms - 100 ? t : (c.start_ms + c.end_ms) / 2;
      const w = c.text.trim().split(/\s+/);
      if (w.length < 2) { toast("This line has one word, so it cannot be split."); return; }
      const k = clamp(Math.round((w.length * (mid - c.start_ms)) / (c.end_ms - c.start_ms)), 1, w.length - 1);
      act(() => editCues((l) => l.splice(i, 1, { start_ms: c.start_ms, end_ms: Math.round(mid), text: w.slice(0, k).join(" ") }, { start_ms: Math.round(mid), end_ms: c.end_ms, text: w.slice(k).join(" ") })));
    },
    "cue-merge": (n) => { const i = Number(n.dataset.i); act(() => editCues((l) => { const [a, b] = [l[i], l[i + 1]]; l.splice(i, 2, { start_ms: a.start_ms, end_ms: Math.max(a.end_ms, b.end_ms), text: `${a.text.trim()} ${b.text.trim()}` }); })); },
    "cue-del": (n) => act(() => { editCues((l) => l.splice(Number(n.dataset.i), 1)); ed.cueSel = -1; }),
    "cue-add": () => { const c = { ...here(1500), text: "New line" }; act(() => editCues((l) => { l.push(c); l.sort((a, b) => a.start_ms - b.start_ms); ed.cueSel = l.indexOf(c); })); const box = el(".ved-cue.sel textarea"); box?.focus(); box?.select(); },
    "cue-reset": () => { act((s) => { s.caption_cues = null; }); toast("The captions follow the spoken words again."); },
    replace: () => {
      const need = ed.find.trim();
      if (!need) { el('[data-find="find"]').focus(); return; }
      const re = new RegExp(need.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
      let n = 0;
      cues().forEach((c) => { n += (c.text.match(re) || []).length; });
      if (!n) { toast(`“${need}” is not in the captions.`); return; }
      act(() => editCues((l) => l.forEach((c) => { c.text = c.text.replace(re, () => ed.swap); })));
      toast(`Replaced ${n} time${n === 1 ? "" : "s"}.`);
    },
    "text-add": () => { act((s) => { s.texts.push({ text: "Your text", ...here(3000), x: 0.5, y: 0.3, size: 1, color: "#FFFFFF", box: false, animation: "pop" }); ed.sel = { kind: "texts", i: s.texts.length - 1 }; }); const box = el('textarea[data-path^="texts."]'); box?.focus(); box?.select(); },
    "text-all": () => act((s) => { const t = s.texts[ed.sel.i]; [t.start_ms, t.end_ms] = [0, Math.round(dur())]; }),
    "zoom-add": () => { if (st().zooms.length >= 40) { toast("A clip can have 40 zooms."); return; } act((s) => { s.zooms.push({ ...here(1800), scale: 1.25, style: "snap" }); ed.sel = { kind: "zooms", i: s.zooms.length - 1 }; }); },
    "zoom-auto": () => { const z = autoZooms(); if (!z.length) { toast("This clip is too short for zooms."); return; } act((s) => { s.zooms = z; ed.sel = null; }); toast(`Added ${z.length} zoom${z.length === 1 ? "" : "s"}. Press Undo to take them out.`); },
    "zoom-clear": () => act((s) => { s.zooms = []; ed.sel = null; }),
    "motion-add": (n) => {
      const kind = n.dataset.kind;
      const more = kind === "title" && ed.doc.headline ? { text: ed.doc.headline.slice(0, 200) } : kind === "follow" && handle() ? { text: handle() } : kind === "quote" && sentenceHere() ? { text: sentenceHere().slice(0, 200) } : {};
      const m = newMotion(kind, now(), more);
      if (m.end_ms - m.start_ms < 1000) { toast("This clip is too short for a moving graphic."); return; }
      act((s) => { s.motion.push(m); ed.sel = { kind: "motion", i: s.motion.length - 1 }; });
      seek(m.start_ms + KINDS[kind].in * (st().effects.speed || 1));
      const box = el('textarea[data-path^="motion."]');
      box?.focus();
      box?.select();
    },
    "motion-auto": () => {
      const found = autoMotion().slice(0, MAX_MOTION - st().motion.length);
      if (!found.length) { toast("No numbers or headline to work with here. Pick a graphic above instead."); return; }
      act((s) => { s.motion.push(...found); ed.sel = { kind: "motion", i: s.motion.length - found.length }; });
      seek(found[0].start_ms + KINDS[found[0].kind].in);
      toast(`Added ${found.length} graphic${found.length === 1 ? "" : "s"}. Press Undo to take ${found.length === 1 ? "it" : "them"} out.`);
    },
    "motion-play": () => { const v = el("video"); if (!ed.ready || !ed.sel) return; v.currentTime = st().motion[ed.sel.i].start_ms / 1000 + 0.001; v.play().catch(() => {}); },
    "motion-get": () => checkEngine(true),
    del: () => { if (ed.sel) act((s) => { s[ed.sel.kind].splice(ed.sel.i, 1); ed.sel = null; }); },
    centre: () => act((s) => { s.crop.focus_x = 0.5; s.crop.focus_y = 0.5; }),
    "colour-reset": () => act((s) => { Object.assign(s.effects, { look: "none", brightness: 0, contrast: 1, saturation: 1 }); }),
    music: () => el("[data-music]").click(),
    "music-clear": () => act((s) => { s.audio.music_asset = null; }),
    "style-all": async (n) => {
      const others = otherClips(ed.clip.id);
      if (!(await confirmAction(`Give ${others.length} other clip${others.length === 1 ? "" : "s"} this style? Their own captions style, colour, sound, shape and speed are replaced.`))) return;
      if (!ed || !(await save(true))) return;
      n.disabled = true;
      const s = sendable();
      let done = 0;
      try {
        for (const c of others) {
          const old = c.state || {};
          const body = { ...old, ratio: s.ratio, show_headline: s.show_headline, crop: { ...(old.crop || {}), mode: s.crop.mode, zoom: s.crop.zoom }, captions: { ...s.captions, keywords: old.captions?.keywords || [] }, audio: s.audio, effects: s.effects };
          onSaved(await api(`/clips/${c.id}`, { method: "PATCH", body: { state: body } }));
          done += 1;
        }
        toast(`${done} clip${done === 1 ? " has" : "s have"} the new style.`);
      } catch (err) { toast(err, true); }
      if (ed) { ed.touched = true; renderPane(); }
    },
  };

  // ---- events ------------------------------------------------------------------
  function wire() {
    const opt = { signal: ed.off.signal };
    const root = el(".ved");
    root.addEventListener("pointerdown", onDown, opt);
    root.addEventListener("click", (ev) => {
      const n = ev.target.closest("button, a");
      if (!n || n.disabled) return;
      const d = n.dataset;
      if (d.do) { DO[d.do]?.(n, ev); return; }
      if (d.tab) { showTab(d.tab); return; }
      if (d.tog) { act(() => set(d.tog, !get(d.tog))); return; }
      if (d.set === "captions.template") { act((s) => { s.captions.template = JSON.parse(d.val); s.captions.highlight = OWN_HIGHLIGHT[s.captions.template] || DEFAULTS.captions.highlight; }); return; }
      if (d.set) { act(() => set(d.set, JSON.parse(d.val))); return; }
      if (d.gap) { ed.gap = Number(d.gap); renderPane(); return; }
      if (d.colour) { act(() => set(d.colour, d.colour.startsWith("captions") ? hexToAss(d.hex) : d.hex)); return; }
      if (d.pick) { ed.sel = { kind: d.pick, i: Number(d.i) }; const it = st()[d.pick][ed.sel.i]; seek(it.start_ms + (d.pick === "motion" ? Math.min(KINDS[it.kind].in * (st().effects.speed || 1), it.end_ms - it.start_ms - 20) : 300)); renderPane(); renderTimeline(); paint(); return; }
      if (d.gapcut) { const i = Number(d.gapcut); const [a, b] = [ed.words[i - 1].end_ms + 90, ed.words[i].start_ms - 90]; setCuts(isCut(a, b) ? dropCut(st().cuts, ed.words[i - 1].end_ms, ed.words[i].start_ms) : addCut(st().cuts, a, b)); }
    }, opt);
    root.addEventListener("input", (ev) => {
      const n = ev.target;
      const d = n.dataset;
      if (d.path) {
        let v = n.value;
        if ("num" in d) v = Number(v);
        else if ("list" in d) v = v.split(",").map((x) => x.trim()).filter(Boolean);
        else if (d.path === "captions.font") v = v || null;
        set(d.path, v);
        const named = /^(texts|motion)\.(\d+)\.text$/.exec(d.path);
        if (named) el(`[data-pick="${named[1]}"][data-i="${named[2]}"] b`).textContent = v || "Empty text";
        if ("num" in d) n.closest(".ved-sl").querySelector("output").textContent = FORMATS[Number(d.show)](v);
      } else if (d.cueText !== undefined) {
        const i = Number(d.cueText);
        editCues((l) => { l[i].text = n.value; });
        ed.cueSel = i;
        changed();
      } else if (d.find) ed[d.find] = n.value;
      else if (d.colourAny) set(d.colourAny, d.colourAny.startsWith("captions") ? hexToAss(n.value) : n.value.toUpperCase());
    }, opt);
    root.addEventListener("change", (ev) => {
      if (ev.target.matches("[data-music]")) { addMusic(ev.target); return; }
      commit();
      if (ev.target.dataset.cueText !== undefined || /^(texts|motion)\./.test(ev.target.dataset.path || "") || ev.target.dataset.path?.startsWith("zooms.")) renderTimeline();
      if (ev.target.dataset.colourAny) renderPane();
    }, opt);
    root.addEventListener("focusin", (ev) => { if (ev.target.dataset.cueText !== undefined) pickCue(Number(ev.target.dataset.cueText)); }, opt);
    el(".ved-scroll").addEventListener("wheel", (ev) => { if (ev.ctrlKey) { ev.preventDefault(); setScale(ed.scale * (ev.deltaY < 0 ? 1.25 : 0.8)); } }, { ...opt, passive: false });
    document.addEventListener("keydown", onKey, { ...opt, capture: true });
    window.addEventListener("beforeunload", (ev) => { if (dirty()) ev.preventDefault(); }, opt);
    ed.watch = new ResizeObserver(() => { if (ed) { sizeFrame(); ed.capKey = ed.textKey = ed.motionKey = ""; paint(); drawWave(); } });
    ed.watch.observe(el(".ved-fit"));
  }

  async function addMusic(input) {
    const file = input.files?.[0];
    if (!file) return;
    const mine = ed;
    const form = new FormData();
    form.append("file", file, file.name);
    toast(`Adding ${file.name}…`);
    try {
      const res = await api("/assets", { method: "POST", form });
      if (ed !== mine) return;
      act((s) => { s.audio.music_asset = res.path; });
      toast("Music added. Press play to hear it.");
    } catch (err) { toast(err, true); }
  }

  function onKey(ev) {
    if (!ed || document.querySelector("#modal-root")?.children.length) return;
    const typing = ev.target.matches?.("textarea, select, input:not([type=range]):not([type=color])");
    const ctrl = ev.ctrlKey || ev.metaKey;
    const key = ev.key.toLowerCase();
    const run = (fn) => { ev.preventDefault(); ev.stopPropagation(); fn(); };
    if (ctrl && key === "s") { run(() => save()); return; }
    if (ev.key === "Escape") { run(() => { if (el(".ved-ask")) el(".ved-ask").remove(); else if (typing) ev.target.blur(); else if (ed.mark !== null) { ed.mark = null; paintTop(); } else if (ed.sel) { ed.sel = null; renderPane(); renderTimeline(); paint(); } else close(); }); return; }
    if (typing || el(".ved-ask")) return;
    if (ctrl && (key === "y" || (key === "z" && ev.shiftKey))) { run(redo); return; }
    if (ctrl && key === "z") { run(undo); return; }
    if (ctrl || ev.altKey) return;
    const words = ev.target.matches?.(".ved-words");
    if (words && ["ArrowLeft", "ArrowRight", "Enter"].includes(ev.key)) { run(() => wordKey(ev.key)); return; }
    const tab = ev.target.matches?.("[data-tab]");
    if (tab && /^Arrow/.test(ev.key)) { run(() => { const i = TABS.findIndex(([id]) => id === ed.tab); showTab(TABS[(i + (/Down|Right/.test(ev.key) ? 1 : TABS.length - 1)) % TABS.length][0]); el(`[data-tab="${ed.tab}"]`).focus(); }); return; }
    if (ev.target.matches?.("[type=range]") && /^(Arrow|Home|End|Page)/.test(ev.key)) return;
    const by = (ev.shiftKey ? 1000 : 1000 / FPS);
    if (ev.key === " ") { if (ev.target.matches?.("button, a, .switch") && !ev.target.closest(".ved-play")) return; run(toggle); }
    else if (ev.key === "ArrowLeft") run(() => seek(now() - by));
    else if (ev.key === "ArrowRight") run(() => seek(now() + by));
    else if (ev.key === "Home") run(() => seek(trim()[0]));
    else if (ev.key === "End") run(() => seek(trim()[1] - 40));
    else if (key === "i") run(DO["trim-in"]);
    else if (key === "o") run(DO["trim-out"]);
    else if (key === "x") run(DO.mark);
    else if (ev.key === "Delete" || ev.key === "Backspace") run(DO.del);
  }

  function wordKey(key) {
    if (key === "Enter") { const w = ed.words[ed.wordAt]; setCuts(cutWords(ed.wordAt, ed.wordAt, !isCut(w.start_ms, w.end_ms))); }
    else ed.wordAt = clamp(ed.wordAt + (key === "ArrowRight" ? 1 : -1), 0, ed.words.length - 1);
    seek(ed.words[ed.wordAt].start_ms + 10);
    el(".ved-words").focus({ preventScroll: true });
    all("[data-w]").forEach((n) => n.classList.toggle("cur", Number(n.dataset.w) === ed.wordAt));
    el(`[data-w="${ed.wordAt}"]`)?.scrollIntoView({ block: "nearest" });
  }

  return { open, close, isOpen: () => Boolean(ed) };
}
