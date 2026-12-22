// AI setup: the four jobs TwistClip can do with help, in plain words. Each job
// says whether it is ready, and opens to three steps: get a key, paste it, check it.

const JOBS = [
  { id: "groq", key: "groq_key", title: "Write down the words", who: "Groq", home: "https://console.groq.com/keys", starts: ["gsk_"], sample: "gsk_…",
    does: "Turns the voice in your video into words with the exact time of each one. Captions and clips are made from them.",
    without: "Without this, a video needs its own subtitle file (.srt or .vtt)." },
  { id: "or", key: "or_key", title: "Pick the best moments", who: "OpenRouter", home: "https://openrouter.ai/keys", starts: ["sk-or-"], sample: "sk-or-…",
    does: "Reads everything that was said, chooses the parts people will watch, and writes a title and headline for each clip.",
    without: "Without this, built-in rules choose the clips. That works, but the AI understands the story better.",
    more: [["or_model", "Model", "Chosen for you", "Leave this empty to use the free models in turn."]] },
  { id: "pollinations", key: "pollinations_key", title: "Make faceless videos", who: "Pollinations", home: "https://enter.pollinations.ai/keys", starts: ["sk_", "pk_"], sample: "sk_…",
    does: "Writes the story, draws the pictures and speaks the voice for videos without a camera.",
    without: "Without this, the Faceless page cannot make videos. Nothing else needs it.",
    more: [["pollinations_model", "Picture model", "flux", ""], ["pollinations_base", "Address", "https://gen.pollinations.ai", "Change this only if you run your own copy."]] },
  { id: "postiz", key: "postiz_key", title: "Post to social media", who: "Postiz", home: "https://app.postiz.com", starts: [], sample: "Your Postiz key",
    does: "Sends finished clips to TikTok, YouTube, Instagram and more, now or at a time you choose.",
    without: "Without this, you download your clips and post them yourself.",
    more: [["postiz_base", "Address", "https://api.postiz.com", "Change this only if you run your own Postiz."], ["postiz_client_id", "Client ID", "pca_…", "Only for signing in with Postiz."],
      ["postiz_client_secret", "Client secret", "pcs_…", ""]] },
];

/** Which service a pasted key belongs to, when its first letters give it away. */
export function keyOwner(value) {
  const text = String(value || "").trim();
  let best = null;
  JOBS.forEach((job) => job.starts.forEach((start) => {
    if (text.startsWith(start) && start.length > (best?.length || 0)) best = { id: job.id, length: start.length };
  }));
  return best ? best.id : null;
}

export function createSetup({ state, api, esc, ic, toast, paintSpeechInstall, startSpeechPoll }) {
  const checks = (state.keyChecks ||= {});
  let data = null;
  let install = null;
  const job = (id) => JOBS.find((j) => j.id === id);
  const saved = (j) => data.keys?.[j.key] || { set: false };
  const local = () => Boolean(data.asr?.faster_whisper || install?.installed);

  function status(j) {
    if (checks[j.id]?.ok === false && saved(j).set) return ["bad", "The key does not work"];
    if (saved(j).set) return ["ok", `Ready with ${j.who}`];
    if (j.id === "groq" && local()) return ["ok", "Ready on this computer"];
    if (j.id === "or") return ["soft", "Works, better with a key"];
    return ["", "Needs a key"];
  }

  function said(id) {
    const c = checks[id];
    if (!c) return "";
    if (c.busy) return `<p class="su-said"><span class="spinner"></span>${esc(c.text || "Checking the key")}</p>`;
    return `<p class="su-said ${c.ok ? "ok" : "bad"}">${ic(c.ok ? "check" : "close", 17)}<span>${esc(c.text)}${c.move ? ` <button type="button" class="su-link" data-su="move" data-to="${c.move}">Put it there for me</button>` : ""}${c.force ? ` <button type="button" class="su-link" data-su="force">Save it anyway</button>` : ""}</span></p>`;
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
    if (j.id === "postiz") {
      return `<section class="su-side"><h3>Your accounts</h3><div id="postiz-accounts-list"></div>
        <div class="fv-acts"><a class="fv-btn" href="https://app.postiz.com" target="_blank" rel="noopener">Add an account in Postiz</a>${data.keys?.postiz_client_id?.set ? `<button class="fv-btn" type="button" data-action="postiz-connect">Sign in with Postiz</button>` : ""}
        ${saved(j).set ? `<button class="fv-btn" type="button" data-su="accounts">Look again</button>` : ""}</div></section>`;
    }
    if (j.id === "pollinations" && saved(j).set) return `<section class="su-side"><h3>All set</h3><p>Give TwistClip a topic and it makes the whole video.</p><a class="fv-btn" href="#/faceless">Make a faceless video</a></section>`;
    return "";
  }

  function panel(j) {
    const [tone, text] = status(j);
    const side = here(j);
    return `<details class="su-job ${tone}" name="setup" data-job="${j.id}" ${state.setupOpen === j.id ? "open" : ""}>
      <summary><i aria-hidden="true">${tone === "ok" ? ic("check", 16) : tone === "bad" ? ic("close", 16) : ""}</i><b>${j.title}</b><span>${text}</span>${ic("right", 18)}</summary>
      <div class="su-body"><p class="su-does">${j.does}${saved(j).set || (j.id === "groq" && local()) ? "" : ` ${j.without}`}</p>
        <div class="su-cols ${side ? "two" : ""}">${keyForm(j)}${side}</div></div>
    </details>`;
  }

  function headline(ready) {
    const words = JOBS[0];
    if (status(words)[0] !== "ok") return "Start with the first one. Without it TwistClip cannot hear what is said in your videos.";
    if (ready === JOBS.length) return "Everything is ready.";
    return "You can already make clips. Each one you add lets TwistClip do more.";
  }

  function paint(box) {
    const ready = JOBS.filter((j) => status(j)[0] === "ok").length;
    box.innerHTML = `<div class="su">
      <header><h1>AI setup</h1><p>${headline(ready)}</p>
        <div class="su-meter" role="img" aria-label="${ready} of ${JOBS.length} ready">${JOBS.map((j) => `<i class="${status(j)[0]}"></i>`).join("")}<span>${ready} of ${JOBS.length} ready</span></div></header>
      <div class="su-jobs">${JOBS.map(panel).join("")}</div>
      <footer><div><h2>Your keys stay here</h2><p>They are saved in a file on this computer that only your Windows account can read, and are sent only to the service they belong to.</p><code>${esc(data.data_dir)}\\settings.json</code></div>
        <div class="fv-acts"><button type="button" class="fv-btn" data-action="check">Test everything</button><a class="fv-btn" href="#/agents">Connect AI agents</a></div></footer>
    </div>`;
    box.querySelectorAll(".su-job").forEach((d) => d.addEventListener("toggle", () => {
      if (d.open) state.setupOpen = d.dataset.job;
      else if (state.setupOpen === d.dataset.job) state.setupOpen = "";
    }));
    box.querySelectorAll(".su-form").forEach((f) => {
      f.addEventListener("submit", (e) => { e.preventDefault(); connect(f.dataset.kind, f); });
      f.addEventListener("input", (e) => { if (e.target.matches("[data-main]")) recognise(f, e.target.value); });
    });
    const root = box.querySelector(".su");
    root.addEventListener("click", (e) => {
      const b = e.target.closest("[data-su]");
      if (!b) return;
      const form = b.closest(".su-form");
      const act = { show, check: () => check(form.dataset.kind), clear: () => clear(form.dataset.kind, b), move: () => move(form, b.dataset.to), force: () => connect(form.dataset.kind, form, true), accounts }[b.dataset.su];
      act(b);
    });
    paintSpeechInstall(install || {});
    if (install?.running) startSpeechPoll();
    accounts();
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

  // A key pasted in the wrong place is the most common slip, so say where it goes.
  function recognise(form, value) {
    const kind = form.dataset.kind;
    const owner = keyOwner(value);
    if (owner && owner !== kind) tell(kind, { ok: false, text: `This is a key from ${job(owner).who}. It belongs under “${job(owner).title}”.`, move: owner });
    else tell(kind, null);
  }

  function move(form, to) {
    const from = form.querySelector("[data-main]");
    const value = from.value.trim();
    from.value = "";
    tell(form.dataset.kind, null);
    state.setupOpen = to;
    const target = document.querySelector(`.su-job[data-job="${to}"]`);
    target.open = true;
    const input = target.querySelector("[data-main]");
    const fold = input.closest("details:not(.su-job)");
    if (fold) fold.open = true;
    input.value = value;
    input.focus();
  }

  async function connect(kind, form, force = false) {
    if (checks[kind]?.busy) return;
    const j = job(kind);
    const key = form.querySelector("[data-main]").value.trim();
    const body = {};
    form.querySelectorAll(".su-more [data-key]").forEach((input) => {
      const value = input.value.trim();
      if (value !== (input.dataset.was || "")) body[input.dataset.key] = value;
    });
    const extra = Object.keys(body).length > 0;
    if (!key && !extra) {
      tell(kind, { ok: false, text: "Paste the key first." });
      form.querySelector("[data-main]").focus();
      return;
    }
    let result = null;
    try {
      if (key && !extra && !force) {
        tell(kind, { busy: true, text: `Asking ${j.who} about the key` });
        result = await api("/settings/keys/test", { method: "POST", body: { name: kind, key } });
        if (!result.ok) { tell(kind, { ok: false, text: result.detail || "The key did not work.", force: true }); return; }
      }
      tell(kind, { busy: true, text: "Saving" });
      if (key) body[j.key] = key;
      await api("/settings/keys", { method: "POST", body });
      if (extra && (key || saved(j).set) && !force) result = await api("/settings/keys/test", { method: "POST", body: { name: kind } });
      checks[kind] = result ? { ok: Boolean(result.ok), text: result.detail || "The key works." } : { ok: true, text: "Saved on this computer." };
      await reload();
      toast(`${j.title}: ${checks[kind].ok ? "ready" : "saved, but the key does not work"}.`, !checks[kind].ok);
    } catch (err) {
      tell(kind, { ok: false, text: err.message });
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

  let asked = 0;
  async function accounts() {
    const box = document.getElementById("postiz-accounts-list");
    if (!box) return;
    if (!state.postizKeySet) { box.innerHTML = `<p>They show up here once your key is saved.</p>`; return; }
    const turn = ++asked;
    box.innerHTML = `<p class="su-said"><span class="spinner"></span>Looking for your accounts</p>`;
    let html;
    try {
      const found = await api("/postiz/integrations");
      const items = found.items || [];
      html = found.error ? `<p class="su-said bad">${esc(found.error)}</p>`
        : items.length ? `<ul class="su-accounts">${items.map((i) => `<li><b>${esc(i.name || i.id)}</b><span>${esc(i.type || "Account")}</span></li>`).join("")}</ul>` : `<p>None yet. Add one in Postiz, then look again.</p>`;
    } catch (err) { html = `<p class="su-said bad">${esc(err.message)}</p>`; }
    if (turn === asked && box.isConnected) box.innerHTML = html;
  }

  async function load() {
    [data, install] = await Promise.all([api("/settings"), api("/speech/install").catch(() => null)]);
    state.postizKeySet = Boolean(data.keys?.postiz_key?.set);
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
    if (state.setupOpen === undefined) state.setupOpen = JOBS.find((j) => status(j)[0] !== "ok")?.id || "";
    paint(box);
  }

  return { render };
}
