// AI setup: one picture of a finished clip, with a line from each part of it to
// the helper that makes that part. Posting needs no key, so its row opens the
// Social profiles page instead. Any key goes in the box on top; opening a
// helper shows how to get its key, change it or remove it.

import { createModels, serviceLogo } from "/static/models-view.js";
import { createHelpers } from "/static/helpers-view.js";

// In the order their parts sit on the clip, from top to bottom.
const JOBS = [
  { id: "or", title: "Finds the best part and writes the title", part: "the title",
    does: "Reads everything that was said, chooses the parts people will watch, and writes a title and headline for each clip.",
    without: "Without this, built-in rules choose the clips. That works, but the AI understands the story better." },
  { id: "pictures", title: "Draws pictures for faceless videos", part: "faceless pictures",
    does: "Draws the picture behind each scene of a video without a camera.",
    without: "Without this, the Faceless page cannot make videos. Nothing else needs it." },
  { id: "captions", title: "Listens and writes the captions", part: "the captions",
    does: "Turns the voice in your video into words with the exact time of each one. Captions and clips are made from them.",
    without: "Without this, a video needs its own subtitle file (.srt or .vtt)." },
];

// The services behind the helpers. A pasted key goes to the list of the helper named here.
const SERVICES = [
  { id: "openrouter", who: "OpenRouter", starts: ["sk-or-"], at: "or" },
  { id: "claude", who: "Claude", starts: ["sk-ant-"], at: "or" },
  { id: "gemini", who: "Google Gemini", starts: ["AIza"], at: "or" },
  { id: "groq", who: "Groq", starts: ["gsk_"], at: "captions" },
  { id: "nvidia", who: "NVIDIA", starts: ["nvapi-"], at: "or" },
  { id: "mistral", who: "Mistral", starts: [], at: "or" },
  { id: "cohere", who: "Cohere", starts: [], at: "or" },
  { id: "kenari", who: "Kenari", starts: [], at: "or" },
  { id: "pollinations", who: "Pollinations", starts: ["sk_", "pk_"], at: "pictures" },
  { id: "cloudflare", who: "Cloudflare", starts: [], at: "pictures" },
  { id: "openai", who: "OpenAI", starts: ["sk-proj-", "sk-svcacct-"], at: "pictures" },
  { id: "huggingface", who: "Hugging Face", starts: ["hf_"], at: "pictures" },
  { id: "deepgram", who: "Deepgram", starts: [], at: "captions" },
];
const service = (id) => SERVICES.find((w) => w.id === id);
const field = (id) => ({ openrouter: "or_key", huggingface: "hf_key" })[id] || `${id}_key`;

/** Which service a pasted key belongs to, when its first letters give it away. */
export function keyOwner(value) {
  const text = String(value || "").trim();
  let best = null;
  SERVICES.forEach((one) => one.starts.forEach((start) => {
    if (text.startsWith(start) && start.length > (best?.length || 0)) best = { id: one.id, length: start.length };
  }));
  return best ? best.id : null;
}

export function createSetup({ state, api, esc, ic, toast, paintSpeechInstall, startSpeechPoll }) {
  let note = null; // the word under the box on top
  let data = null;
  let install = null;
  let links = {}; // the social accounts, by platform
  const job = (id) => JOBS.find((j) => j.id === id);
  // The lists save by themselves. Only the words above them and the clip change then.
  const own = (id) => ({ api, esc, ic, toast, changed: () => { Promise.all([load(), api("/me")]).then(([, me]) => { state.me = me; repaintTop(id); }).catch(() => {}); } });
  const lists = { or: createModels(own("or")), pictures: createHelpers("pictures", own("pictures")), captions: createHelpers("captions", own("captions")) };
  const local = () => Boolean(data.asr?.faster_whisper || install?.installed);

  function status(j) {
    if (j.id === "pictures") return data.ready?.pictures ? ["ok", "Ready to draw"] : ["", "Needs an AI that draws"];
    if (j.id === "or") return data.ready?.model ? ["ok", "Your AI models are ready"] : ["soft", "Works, better with a key"];
    if (data.ready?.speech) return ["ok", "Ready to listen"];
    return local() ? ["ok", "Works on this computer"] : ["", "Needs an AI that listens"];
  }

  /** Where clips can be posted, and whether anything is connected yet. */
  function posting() {
    const names = [["youtube", "YouTube"], ["tiktok", "TikTok"]].filter(([p]) => links[p]?.connected).map(([, name]) => name);
    return names.length ? ["ok", `${list(names)} connected`] : ["opt", "No account connected yet"];
  }

  function said() {
    if (!note) return `<p class="su-hint">TwistClip sees whose key it is, checks it and saves it in the right place.</p>`;
    return `<p class="su-said ${note.ask ? "" : "bad"}">${note.ask ? "" : ic("close", 17)}<span>${esc(note.text)}</span></p>${note.pick ? `<div class="fv-acts su-pick">${SERVICES.map((w) => `<button type="button" class="fv-btn" data-su="for" data-to="${w.id}">${w.who}</button>`).join("")}</div>` : ""}`;
  }

  /** The speech program that can run here. It listens when no online AI could. */
  const here = () => `<section class="su-side"><h3>${data.ready?.speech ? "This computer can take over" : "Or do it on this computer"}</h3>${local()
    ? `<p>Installed. This computer listens when no AI above can, with no key and no limit. It is slower on long videos.</p>`
    : `<p>Free and private, with no key. It is slower on long videos, and the first video downloads the speech model.</p>
      <div class="keyrow"><button class="fv-btn" type="button" id="speech-install-btn" data-action="speech-install">Install it here</button></div>
      <div id="speech-install-status"></div>`}</section>`;

  // ---- the clip ------------------------------------------------------------

  // Every part takes the state of its helper: full colour, or grey and dotted.
  // A clip is complete without an account, so there only the line is dotted.
  function clip(open) {
    const tone = { ...Object.fromEntries(JOBS.map((j) => [j.id, status(j)[0] || "no"])), post: posting()[0] };
    const part = (id, art) => `<g class="cp ${tone[id]}${open && open !== id ? " off" : ""}" data-su="open" data-to="${id}">${art}</g>`;
    const line = (id, d, y) => `<g class="cp ln ${tone[id]}"><path d="${d}"/><circle cx="268" cy="${y}" r="5"/></g>`;
    return `<svg class="su-clip" viewBox="0 0 276 416" aria-hidden="true">
      <clipPath id="su-cut"><rect width="226" height="416" rx="20"/></clipPath>
      <g clip-path="url(#su-cut)">${part("pictures", `<rect class="c1" width="226" height="416"/><circle class="c2" cx="158" cy="146" r="34"/>
        <path class="c3" d="M0 236L58 160L104 214L150 176L226 246V416H0Z"/><path class="c4" d="M0 286C60 246 150 300 226 258V416H0Z"/>
        <path class="c5" d="M84 416C84 350 90 332 112 332C134 332 142 350 142 416Z"/><circle class="c5" cx="113" cy="312" r="17"/>`)}<rect y="322" width="226" height="94" fill="#08090A"/></g>
      <rect class="su-edge" x="1" y="1" width="224" height="414" rx="19"/>
      ${part("or", `<rect class="bx" x="20" y="26" width="186" height="52" rx="8"/>${tone.or === "ok" ? `<text x="113" y="48">He quit his job</text><text x="113" y="67">for this one idea</text>` : `<text x="113" y="57">Clip 1</text>`}`)}
      ${part("captions", tone.captions === "ok" ? `<rect class="hit" x="14" y="238" width="198" height="44"/><text class="w" x="44" y="269">and</text><text class="w" x="103" y="269">then</text><text class="w" x="172" y="269">it hit</text>` : `<rect class="bx" x="20" y="238" width="186" height="44" rx="8"/><text x="113" y="265">No captions yet</text>`)}
      ${part("post", `<rect class="bx" x="18" y="338" width="190" height="52" rx="12"/><g class="so" transform="translate(15)"><path d="M74 356v12.500a5 5 0 1 1-4-4.900M74 356c.6 3.200 2.800 5.200 6 5.500"/><rect x="100" y="356" width="26" height="18" rx="5"/><path d="M110.500 361.500v7l6-3.500z"/></g>`)}
      ${open ? "" : line("or", "M206 52H262", 52) + line("pictures", "M192 156H262", 156) + line("captions", "M212 260H262", 260) + line("post", "M208 364H262", 364)}
    </svg>`;
  }

  function row(j) {
    const [tone, text] = status(j);
    return `<li><button type="button" class="su-row ${tone}" data-su="open" data-to="${j.id}"><b>${j.title}</b>
      <span class="su-is">${tone === "ok" ? ic("check", 15) : ""}${text}</span>${tone === "" || tone === "soft" ? `<em>${{ or: "Add an AI model", pictures: "Add a picture AI", captions: "Add an AI that listens" }[j.id]}</em>` : ic("right", 18)}</button></li>`;
  }

  function postRow() {
    const [tone, text] = posting();
    return `<li><a class="su-row ${tone}" href="#/social"><b>Posts to TikTok and YouTube</b>
      <span class="su-is">${tone === "ok" ? ic("check", 15) : ""}${text}</span>${tone === "ok" ? ic("right", 18) : "<em>Connect an account</em>"}</a></li>`;
  }

  function panel(j) {
    const [tone, text] = status(j);
    return `<section class="su-one" aria-labelledby="su-t"><button type="button" class="su-back" data-su="open" data-to="">${ic("back", 16)}All helpers</button>
      <h1 id="su-t" tabindex="-1">${j.title}</h1><p class="su-is ${tone}" data-su-is>${tone === "ok" ? ic("check", 15) : ""}${text}</p>
      <p class="su-does">${j.does}${tone === "ok" ? "" : ` ${j.without}`}</p>
      <div class="mo" id="su-list"></div>${j.id === "captions" ? here() : ""}</section>`;
  }

  /** Every AI service, as a short way to its key form. */
  const logos = () => `<div class="su-logos" role="group" aria-label="AI services you can use">${SERVICES
    .map((w) => `<button type="button" data-su="service" data-to="${w.id}" aria-label="${w.who}" title="${w.who}">${serviceLogo(w.id)}</button>`).join("")}</div>`;

  const list = (words) => (words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}` : words[0]);

  function headline() {
    const missing = JOBS.filter((j) => status(j)[0] !== "ok");
    if (!missing.length) return ["Your clip is complete", "Every helper it needs is ready."];
    if (status(job("captions"))[0] !== "ok") return ["Start with the captions", "Without them TwistClip cannot hear what is said in your videos."];
    return [missing.length === 1 ? "Your clip is almost complete" : "Your clip is coming together", `Each helper makes one part of it. Still to add: ${list(missing.map((j) => j.part))}.`];
  }

  function paint(box) {
    const open = job(state.setupOpen);
    const [title, lead] = headline();
    box.innerHTML = `<div class="su">
      ${open ? "" : `<header><h1>${title}</h1><p>${lead}</p></header>
      <form class="su-form su-any" autocomplete="off">
        <div class="su-paste"><label class="su-key"><span class="sr">Any key</span><input type="password" data-main spellcheck="false" autocomplete="off" placeholder="Paste any key here"><button type="button" data-su="show" aria-pressed="false">Show</button></label><button class="fv-make" type="submit">Add key</button></div>
        <div role="status" data-su-said>${said()}</div>${logos()}</form>`}
      <div class="su-board ${open ? "one" : ""}">${clip(open?.id)}${open ? panel(open) : `<ul class="su-jobs">${JOBS.map(row).join("")}${postRow()}</ul>`}</div>
      <footer><div><h2>Your keys stay here</h2><p>They are saved in a file on this computer that only your account can read, and are sent only to the service they belong to.</p><code>${esc(data.data_dir)}${data.data_dir.includes("\\") ? "\\" : "/"}settings.json</code></div>
        <div class="fv-acts"><button type="button" class="fv-btn" data-action="check">Test everything</button><a class="fv-btn" href="#/agents">Connect AI agents</a></div></footer>
    </div>`;
    const into = box.querySelector("#su-list");
    if (into) lists[open.id].render(into);
    const form = box.querySelector(".su-any");
    form?.addEventListener("submit", (e) => { e.preventDefault(); add(form); });
    form?.addEventListener("input", (e) => recognise(e.target.value));
    const root = box.querySelector(".su");
    root.addEventListener("click", (e) => {
      const b = e.target.closest("[data-su]");
      if (!b) return;
      const act = {
        show, for: () => add(form, b.dataset.to),
        service: () => { const to = service(b.dataset.to).at; lists[to].show(b.dataset.to); visit(to); },
        open: () => (b.dataset.to === "post" ? location.assign("#/social") : visit(b.dataset.to)),
      }[b.dataset.su];
      act(b);
    });
    paintSpeechInstall(install || {});
    if (install?.running) startSpeechPoll();
  }

  function repaintTop(id) {
    const line = document.querySelector("#stab [data-su-is]");
    if (!line || state.setupOpen !== id) return;
    const [tone, text] = status(job(id));
    line.className = `su-is ${tone}`;
    line.innerHTML = `${tone === "ok" ? ic("check", 15) : ""}${text}`;
    document.querySelector("#stab .su-clip").outerHTML = clip(id);
    const side = document.querySelector("#stab .su-one > .su-side h3");
    if (side) side.textContent = data.ready?.speech ? "This computer can take over" : "Or do it on this computer";
  }

  // Open one helper beside the clip, or go back to all of them.
  async function visit(id) {
    const from = state.setupOpen;
    if (id === from) return;
    state.setupOpen = id;
    note = null;
    if (id === "captions") install = await api("/speech/install").catch(() => install);
    const box = document.getElementById("stab");
    if (state.setupOpen !== id || !box?.querySelector(".su")) return;
    paint(box);
    (id ? box.querySelector("#su-t") : box.querySelector(`.su-row[data-to="${from}"]`))?.focus({ preventScroll: true });
    box.closest(".pg").scrollIntoView({ block: "start" });
  }

  function show(b) {
    const input = b.parentElement.querySelector("input");
    const on = input.type === "password";
    input.type = on ? "text" : "password";
    b.textContent = on ? "Hide" : "Show";
    b.setAttribute("aria-pressed", String(on));
  }

  function tell(next) {
    note = next;
    document.querySelectorAll("[data-su-said]").forEach((el) => { el.innerHTML = said(); });
  }

  // Say whose key it is while it is typed.
  function recognise(value) {
    const owner = keyOwner(value);
    tell(owner ? { ask: true, text: `This is a key for ${service(owner).who}.${data.keys?.[field(owner)]?.set ? " It will take the place of the one you have." : ""}` } : null);
  }

  // A key for a service in one of the lists goes to that list, which checks and saves it.
  async function give(id, key) {
    const { id: name, at } = service(id);
    state.setupOpen = "";
    await visit(at);
    for (let i = 0; i < 100 && !document.querySelector("#su-list > *"); i += 1) await new Promise((done) => setTimeout(done, 50));
    await lists[at].connect(name, key);
  }

  // The box on top: find out whose key it is, then save it there.
  async function add(form, to) {
    const input = form.querySelector("[data-main]");
    const key = input.value.trim();
    if (!key) { tell({ text: "Paste a key first." }); input.focus(); return; }
    const id = to || keyOwner(key);
    if (id) await give(id, key);
    else tell({ ask: true, pick: true, text: "Which service is this key for?" });
  }

  async function load() {
    [data, install, links] = await Promise.all([api("/settings"), api("/speech/install").catch(() => null), api("/direct/status").catch(() => ({}))]);
    state.homeFaceless = Boolean(data.ready?.pictures);
  }

  async function render(box) {
    await load();
    note = null;
    paint(box);
  }

  // Coming to the page starts at the whole clip, not at the helper opened last.
  // Other pages link straight to the AIs that draw or listen.
  const home = () => { state.setupOpen = /\/ai\/(pictures|captions)$/.exec(location.hash)?.[1] || ""; Object.values(lists).forEach((l) => l.close()); };

  return { render, home };
}
