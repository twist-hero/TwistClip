// The quick tour, the setup guide and the first-run key question.
// The tour walks through the real pages and lights up the part it talks about.

const STEPS = [
  { at: "home", art: "logo", title: "Welcome to TwistClip", body: "It turns long videos into short clips with captions, on your own computer. This tour takes about a minute." },
  { at: "home", on: [".hm-box"], title: "Start with a video", body: "Paste a link, or upload a file. You can also drop a video anywhere on this page. Choose Clean up one video if you only want the pauses taken out." },
  { at: "home", art: "shapes", title: "See it before you make it", body: "Next you choose the shape, length, number of clips and captions. A preview shows how big the video will look on a phone, with your captions and logo on it." },
  { at: "projects", on: [".hm-grid", ".pg-empty"], title: "Your clips are kept here", body: "Open a project to play each clip, see its score, and save it. Press Edit to cut words, move captions, and add moving graphics or music." },
  { at: "brand", on: [".br-phone", "#b-prev"], title: "Make it yours", body: "Set your caption colours, watermark, logo, intro and outro once. The phone shows every change straight away, and all new exports use it." },
  { at: "faceless", on: [".fv-topic", ".fv-steps"], title: "Videos without a camera", body: "Give a topic, pick a voice, music and a look, and TwistClip writes and makes the video. This part needs an AI that draws. Start with Pollinations." },
  { at: "settings/ai", on: [".su-any", ".su-board"], title: "Add your free keys", body: "Paste any key here. TwistClip sees whose it is, checks it and saves it. The clip below shows what each helper makes, and you can open a helper to find out how to get its key." },
  { at: "home", on: [".rail-help"], title: "That is all you need", body: "This button opens the setup guide whenever you get stuck, and you can take the tour again from there. Now add your first video." },
];

export function createGuide({ state, api, esc, ic, toast, drawer, closeModal }) {
  let at = -1;
  let from = "";
  let spot = null;
  let ticker = null;

  // ---- tour ----------------------------------------------------------------

  const layer = () => document.getElementById("tour");
  const art = (kind) => kind === "logo" ? `<div class="tr-art">${document.querySelector(".rail-logo svg")?.outerHTML || ""}</div>`
    : kind === "shapes" ? `<div class="tr-art tr-shapes" aria-hidden="true">${[["9:16", 45, 80], ["1:1", 64, 64], ["16:9", 96, 54]].map(([r, w, h]) => `<span><i style="width:${w}px;height:${h}px"><em></em></i>${r}</span>`).join("")}</div>` : "";

  function start(force = false) {
    if (!force && localStorage.getItem("twistclip.tourDone") === "1") return;
    if (at >= 0) return;
    if (state.keysModalOpen) closeModal();
    from = location.hash;
    at = 0;
    document.body.insertAdjacentHTML("beforeend", `<div id="tour" class="tr"><div class="tr-spot"></div><section class="tr-card" role="dialog" aria-modal="true" aria-labelledby="tr-title" tabindex="-1"></section></div>`);
    document.getElementById("app").inert = true;
    layer().addEventListener("click", (e) => {
      const act = e.target.closest("[data-tour]")?.dataset.tour;
      if (act === "next") move(1);
      if (act === "back") move(-1);
      if (act === "skip") finish(from);
      if (act === "done") finish("#/home");
    });
    document.addEventListener("keydown", keys, true);
    window.addEventListener("resize", place);
    ticker = setInterval(place, 300);
    document.addEventListener("scroll", place, true);
    show();
  }

  function keys(e) {
    if (at < 0) return;
    if (e.key === "Escape") finish(from);
    else if (e.key === "ArrowRight" && at < STEPS.length - 1) move(1);
    else if (e.key === "ArrowLeft") move(-1);
    else if (e.key === "Tab") {
      const all = [...layer().querySelectorAll("button")];
      const i = all.indexOf(document.activeElement);
      all[(i + (e.shiftKey ? all.length - 1 : 1) + (i < 0 && e.shiftKey ? 1 : 0)) % all.length]?.focus();
    } else return;
    e.preventDefault();
    e.stopPropagation();
  }

  function move(by) {
    at = Math.max(0, Math.min(STEPS.length - 1, at + by));
    show();
  }

  async function show() {
    const mine = at;
    const s = STEPS[at];
    const last = at === STEPS.length - 1;
    const card = layer().querySelector(".tr-card");
    card.innerHTML = `${art(s.art)}<h2 id="tr-title">${s.title}</h2><p>${s.body}</p>
      <div class="tr-bar" role="img" aria-label="Step ${at + 1} of ${STEPS.length}">${STEPS.map((_, i) => `<i class="${i <= at ? "on" : ""}"></i>`).join("")}</div>
      <div class="tr-acts">${last ? "" : `<button type="button" class="tr-skip" data-tour="skip">${at ? "End the tour" : "Skip"}</button>`}
        ${at ? `<button type="button" class="fv-btn" data-tour="back">Back</button>` : ""}
        <button type="button" class="fv-make" data-tour="${last ? "done" : "next"}">${last ? "Add a video" : at ? "Next" : "Show me around"}</button></div>`;
    card.querySelector(".fv-make").focus({ preventScroll: true });
    spot = null;
    place();
    if ((location.hash || "#/home") !== `#/${s.at}`) location.hash = `#/${s.at}`;
    if (!s.on) return;
    // The page may still be loading what this step points at.
    for (let i = 0; i < 40 && mine === at && layer(); i++) {
      const found = target();
      if (found) {
        spot = found;
        found.scrollIntoView({ block: found.offsetHeight > innerHeight * 0.6 ? "start" : "center" });
        place();
        return;
      }
      await new Promise((r) => setTimeout(r, 100));
    }
  }

  const target = () => (STEPS[at]?.on || []).map((q) => document.querySelector(q)).find((n) => n && n.getBoundingClientRect().height > 10);

  function place() {
    const root = layer();
    if (!root) return;
    // A page can draw itself again while the tour points at it.
    if (spot && !spot.isConnected) spot = target() || spot;
    const hole = root.querySelector(".tr-spot");
    const card = root.querySelector(".tr-card");
    const [W, H] = [innerWidth, innerHeight];
    const r = spot?.isConnected ? spot.getBoundingClientRect() : null;
    root.classList.toggle("plain", !r);
    if (!r) { card.style.cssText = ""; hole.style.cssText = ""; return; }
    const box = { l: Math.max(6, r.left - 8), t: Math.max(6, r.top - 8), r: Math.min(W - 6, r.right + 8), b: Math.min(H - 6, r.bottom + 8) };
    hole.style.cssText = `left:${box.l}px;top:${box.t}px;width:${Math.max(0, box.r - box.l)}px;height:${Math.max(0, box.b - box.t)}px`;
    const [w, h, gap] = [card.offsetWidth, card.offsetHeight, 18];
    const mid = (a, b, size, max) => Math.max(12, Math.min(max - size - 12, (a + b - size) / 2));
    let x = mid(box.l, box.r, w, W);
    let y;
    if (box.b + gap + h < H) y = box.b + gap;
    else if (box.t - gap - h > 0) y = box.t - gap - h;
    else {
      y = mid(box.t, box.b, h, H);
      if (box.r + gap + w < W) x = box.r + gap;
      else if (box.l - gap - w > 0) x = box.l - gap - w;
      else y = H - h - 16; // Nothing beside it fits, so sit at the bottom of the screen.
    }
    card.style.cssText = `left:${x}px;top:${y}px;transform:none`;
  }

  function finish(to) {
    localStorage.setItem("twistclip.tourDone", "1");
    at = -1;
    spot = null;
    layer()?.remove();
    document.getElementById("app").inert = false;
    document.removeEventListener("keydown", keys, true);
    window.removeEventListener("resize", place);
    clearInterval(ticker);
    document.removeEventListener("scroll", place, true);
    if (location.hash !== to) location.hash = to || "#/home";
  }

  // ---- first run -----------------------------------------------------------

  function askForKeys() {
    const keys = state.me?.features?.keys || {};
    if (keys.speech && keys.model) return false;
    if (localStorage.getItem("twistclip.keysModalDismissed") === "1" || at >= 0) return false;
    const root = document.getElementById("modal-root");
    if (!root || root.innerHTML.trim()) return false;
    const local = state.me?.features?.asr?.faster_whisper;
    state.keysModalOpen = true;
    root.innerHTML = `<div class="modal-back"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="km-t">
      <h2 id="km-t">Two free keys make better clips</h2>
      <p class="sub">${keys.speech || local ? "TwistClip can already make clips. With these it chooses better moments." : "TwistClip needs the first one to hear what is said in your videos."} It takes about two minutes.</p>
      <ul class="gd-keys">
        <li class="${keys.speech ? "ok" : ""}"><i>${keys.speech ? ic("check", 14) : ""}</i><span><b>An AI that listens</b> turns speech into words${local && !keys.speech ? ", faster than this computer can" : ""}. Groq is free.</span></li>
        <li class="${keys.model ? "ok" : ""}"><i>${keys.model ? ic("check", 14) : ""}</i><span><b>AI models</b> pick the best moments and write your post texts.</span></li>
      </ul>
      <div class="foot"><button class="btn ghost" data-action="keys-not-now">Not now</button><button class="btn" data-action="keys-tour">Show me around first</button><button class="btn primary" data-action="keys-open-settings">Add the keys</button></div>
    </div></div>`;
    root.querySelector(".btn.primary").focus();
    return true;
  }

  // ---- setup guide ---------------------------------------------------------

  async function help() {
    let me = state.me;
    try { me = await api("/me"); state.me = me; } catch { /* the guide still helps without the ticks */ }
    api("/docs/url").then((r) => { state.docsUrl = r.url; }).catch(() => {});
    const keys = me?.features?.keys || {};
    const local = me?.features?.asr?.faster_whisper;
    const step = (ok, title, body, link, label) => `<li class="${ok ? "ok" : ""}"><div><b>${title}</b><p>${body}</p>${link ? `<a href="${link}" data-action="close-drawer">${label}</a>` : ""}</div></li>`;
    const ask = (q, a) => `<details><summary>${q}</summary><p>${a}</p></details>`;
    drawer(`<div class="gd">
      <header><h2 id="gd-t">How to set up and use TwistClip</h2><button type="button" class="gd-x" data-action="close-drawer" aria-label="Close the guide">${ic("close", 18)}</button></header>
      <button class="fv-make" type="button" data-action="tour-open">${ic("play", 16)}Take the quick tour</button>
      <h3>Set it up once</h3>
      <ol class="gd-steps">
        ${step(keys.speech || local, "Let it hear your videos", keys.speech ? "Done. An AI writes down the words." : local ? "Done. Speech is read on this computer. An online AI is faster." : "Add an AI that listens, or install speech on this computer.", "#/settings/ai/captions", "Open AI setup")}
        ${step(keys.model, "Let it choose the best moments", keys.model ? "Done. Your AI models are ready." : "Add a free AI model. Without it TwistClip still finds clips, with simpler rules.", "#/settings/ai", "Open AI setup")}
        ${step(false, "Choose your look", "Set your caption colours, watermark, logo, intro and outro. The phone beside them shows the result.", "#/brand", "Open Brand style")}
      </ol>
      <h3>Make your first clips</h3>
      <ol class="gd-steps">
        ${step(false, "Add a video", "On Home, paste a link or upload a file, then press Make clips.")}
        ${step(false, "Choose how it should look", "Pick the shape, length and captions. The preview shows the size on a phone before anything is made.")}
        ${step(false, "Edit, then export", "Open a clip and press Edit to cut words, move captions, or add moving graphics and music. Press Export to save the video.")}
      </ol>
      <h3>If something is not right</h3>
      <div class="gd-ask">
        ${ask("It cannot hear my video", "Open AI setup and choose Listens and writes the captions. Add a Groq key, or press Install it here to use this computer.")}
        ${ask("A key is refused", "Copy the whole key again and paste it in the box at the top of AI setup. TwistClip finds out which helper it belongs to.")}
        ${ask("A video stopped halfway", "Open the project and press Try again. The Health page says what went wrong.")}
        ${ask("How do I make a faceless video?", "Open AI setup and add an AI that draws pictures, such as Pollinations. Then open Faceless videos in the left bar and answer the questions.")}
        ${ask("How do I post to TikTok or YouTube?", "Open Social profiles from the Asset library and connect YouTube or TikTok. The page shows each step. Every finished video then has a Post button.")}
        ${ask("How do I get updates?", "Close the TwistClip window and open TwistClip again. It looks for a new version and installs it. Your projects and keys are kept. Open Settings, then Updates, to see your version and what changed.")}
        ${ask("Where are my videos?", "In the Asset library. Open Settings, then Your computer, to see the folder on this computer.")}
      </div>
      <nav class="gd-links"><a href="#/health" data-action="close-drawer">Health check</a><a href="#/settings" data-action="close-drawer">Settings</a><a href="#/agents" data-action="close-drawer">Connect AI agents</a></nav>
    </div>`, "gd-t");
  }

  async function details() {
    const NAMES = { ffmpeg: "ffmpeg version", ffmpeg_path: "ffmpeg file", ffprobe_path: "ffprobe file", libx264: "H.264 encoder", ass: "Caption drawing", loudnorm: "Sound levelling", hardware: "Graphics card encoders", ytdlp: "Link downloader", ytdlp_available: "Downloads from links", asr: "Speech", data_dir: "Data folder", workspace: "Workspace", plan: "Plan" };
    const say = (v) => v === true ? "Yes" : v === false ? "No" : Array.isArray(v) ? v.join(", ") || "None" : v && typeof v === "object" ? Object.entries(v).map(([k, x]) => `${k.replace(/_/g, " ")}: ${say(x)}`).join("; ") : String(v ?? "Not found");
    try {
      const data = await api("/diagnostics");
      drawer(`<div class="gd"><header><h2 id="gd-t">Technical details</h2><button type="button" class="gd-x" data-action="close-drawer" aria-label="Close">${ic("close", 18)}</button></header>
        <p>Send these to whoever is helping you.</p>
        <dl class="gd-kv">${Object.entries(data).map(([k, v]) => `<div><dt>${esc(NAMES[k] || k)}</dt><dd>${esc(say(v))}</dd></div>`).join("")}</dl></div>`, "gd-t");
    } catch (err) { toast(err, true); }
  }

  return { start, askForKeys, help, details, touring: () => at >= 0 };
}
