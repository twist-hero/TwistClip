// AI setup: one picture of a finished clip, with a line from each part of it to
// the helper that makes that part. Posting needs no key, so its row opens the
// Social profiles page instead. Any key goes in the box on top; opening a
// helper shows how to get its key, change it or remove it.

import { createModels, serviceLogo } from "/static/models-view.js";

// In the order their parts sit on the clip, from top to bottom.
const JOBS = [
  { id: "or", key: "or_key", title: "Finds the best part and writes the title", part: "the title", who: "OpenRouter", home: "https://openrouter.ai/keys", starts: ["sk-or-"], sample: "sk-or-…",
    does: "Reads everything that was said, chooses the parts people will watch, and writes a title and headline for each clip.",
    without: "Without this, built-in rules choose the clips. That works, but the AI understands the story better." },
  { id: "pollinations", key: "pollinations_key", title: "Draws pictures for faceless videos", part: "faceless pictures", who: "Pollinations", home: "https://enter.pollinations.ai/keys", starts: ["sk_", "pk_"], sample: "sk_…",
    does: "Writes the story, draws the pictures and speaks the voice for videos without a camera.",
    without: "Without this, the Faceless page cannot make videos. Nothing else needs it.",
    more: [["pollinations_model", "Picture model", "flux", ""], ["pollinations_base", "Address", "https://gen.pollinations.ai", "Change this only if you run your own copy."]] },
  { id: "groq", key: "groq_key", title: "Listens and writes the captions", part: "the captions", who: "Groq", home: "https://console.groq.com/keys", starts: ["gsk_"], sample: "gsk_…",
    does: "Turns the voice in your video into words with the exact time of each one. Captions and clips are made from them.",
    without: "Without this, a video needs its own subtitle file (.srt or .vtt)." },
];

// More services that can write. They live in the panel of the first helper.
const WRITERS = [
  { id: "claude", who: "Claude", starts: ["sk-ant-"] },
  { id: "gemini", who: "Google Gemini", starts: ["AIza"] },
  { id: "nvidia", who: "NVIDIA", starts: ["nvapi-"] },
  { id: "mistral", who: "Mistral", starts: [] },
  { id: "cohere", who: "Cohere", starts: [] },
  { id: "kenari", who: "Kenari", starts: [] },
];
const writer = (id) => WRITERS.find((w) => w.id === id);

/** Which service a pasted key belongs to, when its first letters give it away. */
export function keyOwner(value) {
  const text = String(value || "").trim();
  let best = null;
  [...JOBS, ...WRITERS].forEach((job) => job.starts.forEach((start) => {
    if (text.startsWith(start) && start.length > (best?.length || 0)) best = { id: job.id, length: start.length };
  }));
  return best ? best.id : null;
}

export function createSetup({ state, api, esc, ic, toast, paintSpeechInstall, startSpeechPoll }) {
  const checks = (state.keyChecks ||= {});
  let data = null;
  let install = null;
  let links = {}; // the social accounts, by platform
  let lit = ""; // the part that lights up because its key was just added
  const job = (id) => JOBS.find((j) => j.id === id);
  const who = (id) => (job(id) || writer(id)).who;
  const models = createModels({ api, esc, ic, toast, changed: () => { load().then(repaintTop).catch(() => {}); } });
  const saved = (j) => data.keys?.[j.key] || { set: false };
  const local = () => Boolean(data.asr?.faster_whisper || install?.installed);

  function status(j) {
    if (checks[j.id]?.ok === false && saved(j).set) return ["bad", "The key does not work"];
    if (saved(j).set) return ["ok", `${j.who} ${checks[j.id]?.ok ? "works" : "is ready"}`];
    if (j.id === "groq" && local()) return ["ok", "Works on this computer"];
    if (j.id === "or" && data.ready?.model) return ["ok", "Your AI models are ready"];
    if (j.id === "or") return ["soft", "Works, better with a key"];
    return ["", "Needs a key"];
  }

  /** Where clips can be posted, and whether anything is connected yet. */
  function posting() {
    const names = [["youtube", "YouTube"], ["tiktok", "TikTok"]].filter(([p]) => links[p]?.connected).map(([, name]) => name);
    return names.length ? ["ok", `${list(names)} connected`] : ["opt", "No account connected yet"];
  }

  function said(id) {
    const c = checks[id];
    if (!c) return id === "any" ? `<p class="su-hint">TwistClip sees whose key it is, checks it and saves it in the right place.</p>` : "";
    if (c.busy) return `<p class="su-said"><span class="spinner"></span>${esc(c.text || "Checking the key")}</p>`;
    const link = (act, to, label) => ` <button type="button" class="su-link" data-su="${act}" data-to="${to}">${label}</button>`;
    return `<p class="su-said ${c.ask ? "" : c.ok ? "ok" : "bad"}">${c.ask ? "" : ic(c.ok ? "check" : "close", 17)}<span>${esc(c.text)}${c.move ? link("move", c.move, "Put it there for me") : ""}${c.force ? link("force", c.force, "Save it anyway") : ""}</span></p>${c.pick ? `<div class="fv-acts su-pick">${[...JOBS, ...WRITERS].map((j) => `<button type="button" class="fv-btn" data-su="for" data-to="${j.id}">${j.who}</button>`).join("")}</div>` : ""}`;
  }

  function keyForm(j) {
    const own = saved(j);
    const first = !own.set;
    return `<form class="su-form" data-kind="${j.id}" autocomplete="off">
      ${first ? `<ol class="su-steps">
        <li><b>Get your key</b><p>Sign in at ${j.who} and copy a new key.</p><a class="fv-btn" href="${j.home}" target="_blank" rel="noopener">Open ${j.who}</a></li>
        <li><b>Paste it here</b>${keyInput(j)}</li>
        <li><b>Try it out</b><p>TwistClip asks ${j.who} if the key works, then saves it.</p><button class="fv-make" type="submit">Save and check</button><div role="status" data-su-said="${j.id}">${said(j.id)}</div></li>
      </ol>` : `<div class="su-has"><p>Your key is saved${own.mask ? ` and ends in <b>${esc(String(own.mask).replace(/^[^A-Za-z0-9]+/, ""))}</b>` : ""}.${own.from_env ? ` It comes from the ${esc(own.env)} setting in Windows.` : ""}</p>
        <div class="fv-acts"><button class="fv-btn" type="button" data-su="check">Check it again</button>${own.from_env ? "" : `<button class="fv-btn" type="button" data-su="clear">Remove</button>`}</div>
        <div role="status" data-su-said="${j.id}">${said(j.id)}</div>
        <details class="fv-more"><summary>Use a different key</summary>${keyInput(j)}<button class="fv-make" type="submit">Save and check</button></details></div>`}
      ${j.more ? `<details class="fv-more su-more"><summary>More settings</summary>${j.more.map(([key, name, hint, note]) => {
        const v = data.keys?.[key] || {};
        const secret = key.endsWith("secret");
        return `<label>${name}<input type="${secret ? "password" : "text"}" data-key="${key}" data-was="${esc(v.value || "")}" value="${esc(v.value || "")}" placeholder="${esc(secret && v.set ? `Saved, ends in ${v.mask}` : hint)}" spellcheck="false">${note ? `<span>${note}</span>` : ""}</label>`;
      }).join("")}<button class="fv-btn" type="submit">Save these settings</button></details>` : ""}
    </form>`;
  }

  function keyInput(j) {
    return `<label class="su-key"><span class="sr">${j.who} key</span><input type="password" data-key="${j.key}" data-main spellcheck="false" autocomplete="off" placeholder="${j.sample}"><button type="button" data-su="show" aria-pressed="false">Show</button></label>`;
  }

  function here(j) {
    if (j.id === "groq") {
      return `<section class="su-side"><h3>Or do it on this computer</h3>${local()
        ? `<p>Installed. TwistClip listens with this computer, with no key and no limit. It is slower than Groq on long videos.</p>`
        : `<p>Free and private, with no key. It is slower than Groq on long videos, and the first video downloads the speech model.</p>
          <div class="keyrow"><button class="fv-btn" type="button" id="speech-install-btn" data-action="speech-install">Install it here</button></div>
          <div id="speech-install-status"></div>`}</section>`;
    }
    if (j.id === "pollinations" && saved(j).set) return `<section class="su-side"><h3>All set</h3><p>Give TwistClip a topic and it makes the whole video.</p><a class="fv-btn" href="#/faceless">Make a faceless video</a></section>`;
    return "";
  }

  // ---- the clip ------------------------------------------------------------

  // Every part takes the state of its helper: full colour, or grey and dotted.
  // A clip is complete without an account, so there only the line is dotted.
  function clip(open) {
    const tone = { ...Object.fromEntries(JOBS.map((j) => [j.id, status(j)[0] || "no"])), post: posting()[0] };
    const part = (id, art) => `<g class="cp ${tone[id]}${lit === id ? " lit" : ""}${open && open !== id ? " off" : ""}" data-su="open" data-to="${id}">${art}</g>`;
    const line = (id, d, y) => `<g class="cp ln ${tone[id]}"><path d="${d}"/><circle cx="268" cy="${y}" r="5"/></g>`;
    return `<svg class="su-clip" viewBox="0 0 276 416" aria-hidden="true">
      <clipPath id="su-cut"><rect width="226" height="416" rx="20"/></clipPath>
      <g clip-path="url(#su-cut)">${part("pollinations", `<rect class="c1" width="226" height="416"/><circle class="c2" cx="158" cy="146" r="34"/>
        <path class="c3" d="M0 236L58 160L104 214L150 176L226 246V416H0Z"/><path class="c4" d="M0 286C60 246 150 300 226 258V416H0Z"/>
        <path class="c5" d="M84 416C84 350 90 332 112 332C134 332 142 350 142 416Z"/><circle class="c5" cx="113" cy="312" r="17"/>`)}<rect y="322" width="226" height="94" fill="#08090A"/></g>
      <rect class="su-edge" x="1" y="1" width="224" height="414" rx="19"/>
      ${part("or", `<rect class="bx" x="20" y="26" width="186" height="52" rx="8"/>${tone.or === "ok" ? `<text x="113" y="48">He quit his job</text><text x="113" y="67">for this one idea</text>` : `<text x="113" y="57">Clip 1</text>`}`)}
      ${part("groq", tone.groq === "ok" ? `<rect class="hit" x="14" y="238" width="198" height="44"/><text class="w" x="44" y="269">and</text><text class="w" x="103" y="269">then</text><text class="w" x="172" y="269">it hit</text>` : `<rect class="bx" x="20" y="238" width="186" height="44" rx="8"/><text x="113" y="265">No captions yet</text>`)}
      ${part("post", `<rect class="bx" x="18" y="338" width="190" height="52" rx="12"/><g class="so" transform="translate(15)"><path d="M74 356v12.500a5 5 0 1 1-4-4.900M74 356c.6 3.200 2.800 5.200 6 5.500"/><rect x="100" y="356" width="26" height="18" rx="5"/><path d="M110.500 361.500v7l6-3.500z"/></g>`)}
      ${open ? "" : line("or", "M206 52H262", 52) + line("pollinations", "M192 156H262", 156) + line("groq", "M212 260H262", 260) + line("post", "M208 364H262", 364)}
    </svg>`;
  }

  function row(j) {
    const [tone, text] = status(j);
    return `<li><button type="button" class="su-row ${tone}" data-su="open" data-to="${j.id}"><b>${j.title}</b>
      <span class="su-is">${tone === "ok" ? ic("check", 15) : tone === "bad" ? ic("close", 15) : ""}${text}</span>${tone === "" || tone === "soft" ? `<em>${j.id === "or" ? "Add an AI model" : `Get a ${j.who} key`}</em>` : ic("right", 18)}</button></li>`;
  }

  function postRow() {
    const [tone, text] = posting();
    return `<li><a class="su-row ${tone}" href="#/social"><b>Posts to TikTok and YouTube</b>
      <span class="su-is">${tone === "ok" ? ic("check", 15) : ""}${text}</span>${tone === "ok" ? ic("right", 18) : "<em>Connect an account</em>"}</a></li>`;
  }

  function panel(j) {
    const [tone, text] = status(j);
    const writes = j.id === "or";
    return `<section class="su-one" aria-labelledby="su-t"><button type="button" class="su-back" data-su="open" data-to="">${ic("back", 16)}All helpers</button>
      <h1 id="su-t" tabindex="-1">${j.title}</h1><p class="su-is ${tone}" data-su-is>${tone === "ok" ? ic("check", 15) : tone === "bad" ? ic("close", 15) : ""}${text}</p>
      <p class="su-does">${j.does}${(writes && data.ready?.model) || saved(j).set || (j.id === "groq" && local()) ? "" : ` ${j.without}`}</p>
      ${writes ? `<div class="mo" id="su-models"></div>` : `${keyForm(j)}${here(j)}`}</section>`;
  }

  /** Every AI that can write, as a short way to its key form. */
  const logos = () => `<div class="su-logos" role="group" aria-label="AI services you can use">${[{ id: "openrouter", who: "OpenRouter" }, ...WRITERS.slice(0, 2), { id: "groq", who: "Groq" }, ...WRITERS.slice(2)]
    .map((w) => `<button type="button" data-su="service" data-to="${w.id}" aria-label="${w.who}" title="${w.who}">${serviceLogo(w.id)}</button>`).join("")}</div>`;

  const list = (words) => (words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}` : words[0]);

  function headline() {
    const broken = JOBS.filter((j) => status(j)[0] === "bad");
    const missing = JOBS.filter((j) => status(j)[0] !== "ok");
    if (broken.length) return ["A key stopped working", `Look at ${list(broken.map((j) => j.who))} below to fix it.`];
    if (!missing.length) return ["Your clip is complete", "Every helper it needs is ready."];
    if (status(job("groq"))[0] !== "ok") return ["Start with the captions", "Without them TwistClip cannot hear what is said in your videos."];
    return [missing.length === 1 ? "Your clip is almost complete" : "Your clip is coming together", `Each helper makes one part of it. Still to add: ${list(missing.map((j) => j.part))}.`];
  }

  function paint(box) {
    const open = job(state.setupOpen);
    const [title, lead] = headline();
    box.innerHTML = `<div class="su">
      ${open ? "" : `<header><h1>${title}</h1><p>${lead}</p></header>
      <form class="su-form su-any" data-kind="any" autocomplete="off">
        <div class="su-paste"><label class="su-key"><span class="sr">Any key</span><input type="password" data-main spellcheck="false" autocomplete="off" placeholder="Paste any key here"><button type="button" data-su="show" aria-pressed="false">Show</button></label><button class="fv-make" type="submit">Add key</button></div>
        <div role="status" data-su-said="any">${said("any")}</div>${logos()}</form>`}
      <div class="su-board ${open ? "one" : ""}">${clip(open?.id)}${open ? panel(open) : `<ul class="su-jobs">${JOBS.map(row).join("")}${postRow()}</ul>`}</div>
      <footer><div><h2>Your keys stay here</h2><p>They are saved in a file on this computer that only your Windows account can read, and are sent only to the service they belong to.</p><code>${esc(data.data_dir)}\\settings.json</code></div>
        <div class="fv-acts"><button type="button" class="fv-btn" data-action="check">Test everything</button><a class="fv-btn" href="#/agents">Connect AI agents</a></div></footer>
    </div>`;
    lit = "";
    const list = box.querySelector("#su-models");
    if (list) models.render(list);
    box.querySelectorAll(".su-form").forEach((f) => {
      f.addEventListener("submit", (e) => { e.preventDefault(); if (f.dataset.kind === "any") add(f); else connect(f.dataset.kind, f); });
      f.addEventListener("input", (e) => { if (e.target.matches("[data-main]")) recognise(f, e.target.value); });
    });
    const root = box.querySelector(".su");
    root.addEventListener("click", (e) => {
      const b = e.target.closest("[data-su]");
      if (!b) return;
      const form = b.closest(".su-form");
      const own = form?.dataset.kind;
      const act = { show, service: () => { models.show(b.dataset.to); visit("or"); }, open: () => (b.dataset.to === "post" ? location.assign("#/social") : visit(b.dataset.to)), check: () => check(own), clear: () => clear(own, b), move: () => move(form, b.dataset.to), for: () => add(form, b.dataset.to),
        force: () => (own === "any" ? add(form, b.dataset.to, true) : connect(own, form, true)) }[b.dataset.su];
      act(b);
    });
    paintSpeechInstall(install || {});
    if (install?.running) startSpeechPoll();
  }

  // The models list saves by itself. Only the words above it and the clip change then.
  function repaintTop() {
    const line = document.querySelector("#stab [data-su-is]");
    if (!line || state.setupOpen !== "or") return;
    const [tone, text] = status(job("or"));
    line.className = `su-is ${tone}`;
    line.innerHTML = `${tone === "ok" ? ic("check", 15) : ""}${text}`;
    document.querySelector("#stab .su-clip").outerHTML = clip("or");
  }

  // Open one helper beside the clip, or go back to all of them.
  async function visit(id) {
    const from = state.setupOpen;
    if (id === from) return;
    state.setupOpen = id;
    delete checks.any;
    if (id === "groq") install = await api("/speech/install").catch(() => install);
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

  function tell(kind, check) {
    if (check) checks[kind] = check; else delete checks[kind];
    document.querySelectorAll(`[data-su-said="${kind}"]`).forEach((el) => { el.innerHTML = said(kind); });
    document.querySelectorAll(`.su-form[data-kind="${kind}"] button`).forEach((b) => { b.disabled = Boolean(check?.busy); });
  }

  // Say whose key it is while it is typed. In a helper's own form, a key that
  // belongs to another helper is the most common slip.
  function recognise(form, value) {
    const kind = form.dataset.kind;
    if (checks[kind]?.busy) return;
    const owner = keyOwner(value);
    if (kind === "any") tell(kind, owner ? { ask: true, text: `This is a key for ${who(owner)}.${job(owner) && saved(job(owner)).set ? " It will take the place of the one you have." : ""}` } : null);
    else if (owner && owner !== kind) tell(kind, { ok: false, text: `This is a key for ${who(owner)}, not ${job(kind).who}.`, move: owner });
    else tell(kind, null);
  }

  async function move(form, to) {
    const value = form.querySelector("[data-main]").value.trim();
    tell(form.dataset.kind, null);
    if (to === "or" || writer(to)) { await give(to, value); return; }
    await visit(to);
    const input = document.querySelector(`.su-form[data-kind="${to}"] [data-main]`);
    if (!input) return;
    const fold = input.closest("details");
    if (fold) fold.open = true;
    input.value = value;
    input.focus();
  }

  // A key for a service that writes goes to the models list, which checks and saves it.
  async function give(id, key) {
    state.setupOpen = "";
    await visit("or");
    for (let i = 0; i < 100 && !document.querySelector("#su-models > *"); i += 1) await new Promise((done) => setTimeout(done, 50));
    await models.connect(id === "or" ? "openrouter" : id, key);
  }

  // The box on top: find out whose key it is, then save it there.
  async function add(form, to, force = false) {
    if (checks.any?.busy) return;
    const input = form.querySelector("[data-main]");
    const key = input.value.trim();
    if (!key) { tell("any", { ok: false, text: "Paste a key first." }); input.focus(); return; }
    const kind = to || keyOwner(key);
    if (!kind) { tell("any", { ask: true, pick: true, text: "Which helper is this key for?" }); return; }
    if (kind === "or" || writer(kind)) { await give(kind, key); return; }
    await store(kind, key, {}, force, "any");
  }

  async function connect(kind, form, force = false) {
    if (checks[kind]?.busy) return;
    const key = form.querySelector("[data-main]").value.trim();
    const body = {};
    form.querySelectorAll(".su-more [data-key]").forEach((input) => {
      const value = input.value.trim();
      if (value !== (input.dataset.was || "")) body[input.dataset.key] = value;
    });
    if (!key && !Object.keys(body).length) {
      tell(kind, { ok: false, text: "Paste the key first." });
      form.querySelector("[data-main]").focus();
      return;
    }
    await store(kind, key, body, force, kind);
  }

  // Check a key, then save it. ``at`` is the form that shows how it goes.
  async function store(kind, key, body, force, at) {
    const j = job(kind);
    const extra = Object.keys(body).length > 0;
    let result = null;
    try {
      if (key && !extra && !force) {
        tell(at, { busy: true, text: `Asking ${j.who} about the key` });
        result = await api("/settings/keys/test", { method: "POST", body: { name: kind, key } });
        if (!result.ok) { tell(at, { ok: false, text: result.detail || "The key did not work.", force: kind }); return; }
      }
      tell(at, { busy: true, text: "Saving" });
      if (key) body[j.key] = key;
      await api("/settings/keys", { method: "POST", body });
      if (extra && (key || saved(j).set) && !force) result = await api("/settings/keys/test", { method: "POST", body: { name: kind } });
      checks[kind] = result ? { ok: Boolean(result.ok), text: result.detail || "The key works." } : { ok: true, text: "Saved on this computer." };
      const good = checks[kind].ok;
      if (at === "any") checks.any = { ok: good, text: checks[kind].text };
      if (key && good) lit = kind;
      await reload();
      toast(good ? `${j.who} is ready.` : `${j.who} was saved, but the key does not work.`, !good);
    } catch (err) {
      tell(at, { ok: false, text: err.message });
    }
  }

  async function check(kind) {
    if (checks[kind]?.busy) return;
    tell(kind, { busy: true });
    try {
      const result = await api("/settings/keys/test", { method: "POST", body: { name: kind } });
      checks[kind] = { ok: Boolean(result.ok), text: result.detail || (result.ok ? "The key works." : "The key did not work.") };
    } catch (err) {
      checks[kind] = { ok: false, text: err.message };
    }
    const box = document.getElementById("stab");
    if (box?.querySelector(".su")) paint(box);
  }

  async function clear(kind, button) {
    if (button.dataset.sure !== "1") {
      button.dataset.sure = "1";
      button.textContent = "Remove this key?";
      return;
    }
    try {
      await api("/settings/keys/clear", { method: "POST", body: { name: kind } });
      delete checks[kind];
      await reload();
      toast("The key was removed.");
    } catch (err) {
      tell(kind, { ok: false, text: err.message });
    }
  }

  async function load() {
    [data, install, links] = await Promise.all([api("/settings"), api("/speech/install").catch(() => null), api("/direct/status").catch(() => ({}))]);
    state.homeFaceless = Boolean(data.keys?.pollinations_key?.set);
  }

  async function reload() {
    state.me = await api("/me");
    await load();
    const box = document.getElementById("stab");
    if (box?.querySelector(".su")) paint(box);
  }

  async function render(box) {
    await load();
    delete checks.any;
    paint(box);
  }

  // Coming to the page starts at the whole clip, not at the helper opened last.
  const home = () => { state.setupOpen = ""; models.close(); };

  return { render, home };
}
