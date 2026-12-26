// The AIs for one job, drawing pictures or writing captions: the ones that may
// work, tried from the top, and all the services a person can add. An AI whose
// key was given for something else starts after "Let it draw" or "Let it listen".

import { serviceLogo } from "/static/models-view.js";

const COST = { free: "Free every day", start: "Some free credit", paid: "Paid", test: "For testing" };
const TAG = { paid: "Paid", test: "For testing" };

// Where the two jobs differ. ``test`` shows what an AI sent back.
const KINDS = {
  pictures: {
    path: "/settings/pictures", does: "Draws", let: "Let it draw", can: "can draw now", busy: "Drawing a picture",
    intro: "If one fails or has no free pictures left, the next one draws. Test makes one real picture, and a paid AI charges for it.",
    go: `<a class="fv-btn" href="#/faceless">Make a faceless video</a>`,
    all: "All picture AIs", more: "Add a second one, so a video is still finished when the first one fails.",
    first: "One key draws the pictures, writes the story and speaks the voice. Add Cloudflare too: it is free every day and takes over when your credit is used up.",
    also: "Captions can use it too.",
    test: (esc, m, r) => `<img class="mo-shot" src="${r.picture}" alt="The test picture ${esc(m.name)} drew">`,
  },
  captions: {
    path: "/settings/listeners", does: "Listens", let: "Let it listen", can: "can listen now", busy: "Listening to a sentence",
    intro: "If one is busy or reaches its limit, the next one goes on from that part of the video. Test plays one short sentence.",
    go: `<a class="fv-btn" href="#/">Make clips</a>`,
    all: "All AIs that listen", more: "Add a second one, so a long video still gets captions when the first one reaches its limit.",
    first: "One key writes the captions, draws pictures and speaks the voice. Add Groq too: it is free and takes over when your credit is used up.",
    also: "The AIs that draw can use it too.",
    test: (esc, m, r) => (r.heard ? `<p class="mo-heard">It heard: “${esc(r.heard)}”</p>` : ""),
  },
};

export function createHelpers(name, { api, esc, ic, toast, changed }) {
  const kind = KINDS[name];
  let view = null; // what the server says: the ones that may work, and all services
  let busy = new Set(); // the ones being tested now
  let shown = {}; // id -> what the test sent back
  let said = {}; // id -> the last word under its form
  let more = {}; // the extra Pollinations settings
  let open = ""; // the service whose form is open
  let typed = {}; // what is in the open form, kept while the page is drawn again
  let jump = false;
  let root = null;

  const service = (id) => view.services.find((s) => s.id === id);
  const ids = () => view.items.map((m) => m.id);
  const at = (what, id) => `[data-pi="${what}"][data-id="${id}"]:not(:disabled)`;
  const form = (id) => `form[data-service="${id}"] input`;

  function word(id) {
    const s = said[id];
    if (!s) return "";
    if (s.busy) return `<p class="su-said"><span class="spinner"></span>${esc(s.text)}</p>`;
    return `<p class="su-said ${s.ok ? "ok" : "bad"}">${ic(s.ok ? "check" : "close", 17)}<span>${esc(s.text)}</span></p>`;
  }

  function state(m) {
    if (busy.has(m.id)) return `<span class="mo-is"><span class="spinner"></span>${kind.busy}</span>`;
    if (!m.last) return `<span class="mo-is">Not tested yet</span>`;
    return `<span class="mo-is ${m.last.ok ? "ok" : "bad"}">${ic(m.last.ok ? "check" : "close", 15)}${esc(m.last.text)}</span>`;
  }

  function row(m, i, all) {
    const act = (what, label, icon, off) => `<button type="button" class="mo-ic mo-${what}" data-pi="${what}" data-id="${m.id}" aria-label="${label}: ${esc(m.name)}" title="${label}" ${off ? "disabled" : ""}>${icon}</button>`;
    return `<li><span class="mo-n">${i + 1}</span>${serviceLogo(m.id)}
      <div class="mo-t"><b>${esc(m.name)}</b><span>${esc(m.model)}${TAG[m.cost] ? `<em>${TAG[m.cost]}</em>` : ""}</span></div>
      ${state(m)}
      <div class="mo-do"><button type="button" class="mo-test" data-pi="test" data-id="${m.id}" aria-label="Test ${esc(m.name)}" ${busy.has(m.id) ? "disabled" : ""}>Test</button>
        ${act("up", "Move up", ic("right", 16), i === 0)}${act("down", "Move down", ic("right", 16), i === all.length - 1)}${act("off", "Turn off", ic("close", 16), false)}</div>
      ${shown[m.id] && !busy.has(m.id) ? kind.test(esc, m, shown[m.id]) : ""}</li>`;
  }

  const box = (name, label, hint, secret) => `<label class="su-key"><span class="sr">${label}</span><input type="${secret ? "password" : "text"}" name="${name}" value="${esc(typed[name] || "")}" spellcheck="false" autocomplete="off" placeholder="${hint}">${secret ? `<button type="button" data-pi="show" aria-pressed="false">Show</button>` : ""}</label>`;

  function boxes(s) {
    if (s.id !== "cloudflare") return box("key", `${esc(s.name)} key`, s.set ? "Paste a different key" : "Paste your key", true);
    return `<ol class="mo-how"><li>Open Cloudflare and choose Use REST API.</li><li>Choose Create a Workers AI API Token, then copy the token.</li><li>Copy the account ID from the same page.</li></ol>
      ${box("key", "Cloudflare API token", s.set ? "Paste a different API token" : "Paste the API token", true)}${box("account", "Cloudflare account ID", s.set ? "Paste its account ID" : "Paste the account ID", false)}`;
  }

  /** Pollinations can draw with other models, or from a person's own copy. */
  const extras = () => `<details class="fv-more su-more"><summary>More settings</summary><form data-more autocomplete="off">
      <label>Picture model<input name="pollinations_model" value="${esc(more.pollinations_model || "")}" placeholder="flux" spellcheck="false"></label>
      <label>Address<input name="pollinations_base" value="${esc(more.pollinations_base || "")}" placeholder="https://gen.pollinations.ai" spellcheck="false"><span>Change this only if you run your own copy.</span></label>
      <button class="fv-btn" type="submit">Save these settings</button></form></details>`;

  function serviceRow(s) {
    const on = open === s.id;
    const off = s.set && !s.on;
    const wait = said[s.id]?.busy ? "disabled" : "";
    return `<li><button type="button" class="mo-sv" data-pi="open" data-id="${s.id}" aria-expanded="${on}">${serviceLogo(s.id)}<b>${esc(s.name)}</b><span class="${s.on ? "ok" : ""}">${s.on ? `${ic("check", 15)}${kind.does}` : off ? "Key saved, turned off" : COST[s.cost]}</span>${ic("right", 16)}</button>
      ${on ? `<div class="mo-key"><p>${esc(s.note)}</p>${s.from_env ? `<p>The key comes from a setting on this computer.</p>` : s.set ? `<p>Your key ends in <b>${esc(s.mask.replace(/^[^A-Za-z0-9]+/, ""))}</b>.${s.writes ? " The AI models that write use it too." : ["pollinations", "cloudflare"].includes(s.id) ? ` ${kind.also}` : ""}</p>` : ""}
        ${off ? `<div class="fv-acts"><button type="button" class="fv-make" data-pi="on" data-id="${s.id}">${kind.let}</button></div>` : ""}
        <form data-service="${s.id}" autocomplete="off">${boxes(s)}
          <div class="fv-acts"><button class="${off ? "fv-btn" : "fv-make"}" type="submit" ${wait}>Save and check</button><a class="fv-btn" href="${esc(s.home)}" target="_blank" rel="noopener">${s.id === "cloudflare" ? "Open Cloudflare" : "Get a key"}</a>${s.set && !s.from_env && s.remove ? `<button class="fv-btn" type="button" data-pi="clear" data-id="${s.id}">Remove</button>` : ""}</div></form>
        <div role="status">${word(s.id)}</div>${s.id === "pollinations" && name === "pictures" ? extras() : ""}</div>` : ""}</li>`;
  }

  function paint(focus) {
    if (!root?.isConnected || !view) return;
    // A test can finish while the person is typing, so keep their place.
    const here = root.contains(document.activeElement) ? document.activeElement : null;
    const spot = here?.dataset.pi ? `[data-pi="${here.dataset.pi}"]${here.dataset.id ? `[data-id="${here.dataset.id}"]` : ""}` : here?.name ? `input[name="${here.name}"]` : "";
    const folded = root.querySelector(".su-more")?.open;
    const any = view.items.length > 0;
    const list = `<section class="mo-list"><div class="mo-head"><h2>Tried from the top</h2>${view.items.length > 1 ? `<button type="button" class="fv-btn" data-pi="all" ${busy.size ? "disabled" : ""}>Test all</button>` : ""}</div>
      <p>${kind.intro}</p>
      <ol>${view.items.map(row).join("")}</ol>${kind.go}</section>`;
    const all = `<section class="${any ? "su-side" : "mo-first"}"><h3>${any ? kind.all : "Start with Pollinations"}</h3><p>${any ? kind.more : kind.first}</p>
      <ul class="mo-svs">${view.services.map(serviceRow).join("")}</ul></section>`;
    root.innerHTML = any ? list + all : all;
    const fold = root.querySelector(".su-more");
    if (fold && folded) fold.open = true;
    const target = focus ? [focus, "[data-pi]"].flat().map((s) => root.querySelector(s)).find(Boolean) : spot ? root.querySelector(spot) : null;
    target?.focus();
  }

  async function test(id, one = true) {
    busy.add(id);
    delete shown[id];
    paint();
    try {
      const result = await api(`${kind.path}/test`, { method: "POST", body: { id } });
      view = result;
      if (result.ok) shown[id] = result;
    } catch (err) {
      toast(err.message, true);
    }
    busy.delete(id);
    paint(one ? at("test", id) : "");
  }

  async function testAll() {
    for (const id of ids()) {
      if (!root?.isConnected) return;
      if (ids().includes(id)) await test(id, false);
    }
  }

  async function save(items, focus) {
    try {
      view = await api(kind.path, { method: "PUT", body: { items } });
      paint(focus);
      changed();
      return true;
    } catch (err) {
      toast(err.message, true);
      return false;
    }
  }

  function move(id, by) {
    const items = ids();
    const i = items.indexOf(id);
    [items[i], items[i + by]] = [items[i + by], items[i]];
    return save(items, [at(by < 0 ? "up" : "down", id), at(by < 0 ? "down" : "up", id)]);
  }

  /** The list with this one added, at its usual place: Pollinations first, paid ones after the free ones. */
  function withOne(id) {
    const usual = view.services.map((s) => s.id);
    const items = ids();
    const next = items.findIndex((x) => usual.indexOf(x) > usual.indexOf(id));
    items.splice(next < 0 ? items.length : next, 0, id);
    return items;
  }

  async function turnOn(id) {
    if (await save(withOne(id), at("open", id))) toast(`${service(id).name} ${kind.can}.`);
  }

  function refuse(id, text, name = "key") {
    said[id] = { ok: false, text };
    paint(`form[data-service="${id}"] input[name="${name}"]`);
  }

  /** Check a key, save it, and let that service work. */
  async function connect(id, key, account = "") {
    const s = service(id);
    open = id;
    typed = { key, account };
    if (!key) { refuse(id, "Paste the key first."); return; }
    if (id === "cloudflare" && !account) { refuse(id, "Paste the account ID too.", "account"); return; }
    said[id] = { busy: true, text: `Asking ${s.name} about the key` };
    paint();
    try {
      const result = await api("/settings/keys/test", { method: "POST", body: { name: id, key, account } });
      if (!result.ok) { refuse(id, result.detail); return; }
      await api("/settings/keys", { method: "POST", body: { [s.key]: key, ...(account ? { cloudflare_account: account } : {}) } });
      typed = {};
      delete shown[id];
      view = await api(kind.path);
      if (!ids().includes(id)) view = await api(kind.path, { method: "PUT", body: { items: withOne(id) } });
      said[id] = { ok: true, text: `${result.detail} It ${kind.can}.` };
      changed();
      paint();
    } catch (err) {
      refuse(id, err.message);
    }
  }

  async function clear(id, button) {
    if (button.dataset.sure !== "1") {
      button.dataset.sure = "1";
      button.textContent = "Remove this key?";
      return;
    }
    try {
      await api("/settings/keys/clear", { method: "POST", body: { name: id } });
      delete said[id];
      delete shown[id];
      view = await api(kind.path);
      paint(at("open", id));
      changed();
      toast("The key was removed.");
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function saveMore(fields) {
    try {
      await api("/settings/keys", { method: "POST", body: fields });
      more = fields;
      toast("Saved.");
    } catch (err) {
      toast(err.message, true);
    }
  }

  function click(e) {
    const b = e.target.closest("[data-pi]");
    if (!b) return;
    const id = b.dataset.id;
    ({
      test: () => test(id), all: testAll, up: () => move(id, -1), down: () => move(id, 1), on: () => turnOn(id),
      off: () => save(ids().filter((x) => x !== id), at("open", id)),
      open: () => { open = open === id ? "" : id; typed = {}; paint(open && !service(id).set ? form(id) : at("open", id)); },
      clear: () => clear(id, b),
      show: () => {
        const input = b.parentElement.querySelector("input");
        const on = input.type === "password";
        input.type = on ? "text" : "password";
        b.textContent = on ? "Hide" : "Show";
        b.setAttribute("aria-pressed", String(on));
      },
    })[b.dataset.pi]();
  }

  function submit(e) {
    e.preventDefault();
    const fields = Object.fromEntries([...new FormData(e.target)].map(([name, value]) => [name, String(value).trim()]));
    if ("more" in e.target.dataset) saveMore(fields);
    else connect(e.target.dataset.service, fields.key, fields.account);
  }

  async function render(into) {
    root = into;
    said = {};
    busy = new Set();
    root.addEventListener("click", click);
    root.addEventListener("submit", submit);
    root.addEventListener("input", (e) => { if (e.target.closest("[data-service]")) typed[e.target.name] = e.target.value; });
    try {
      const [found, settings] = await Promise.all([api(kind.path), api("/settings")]);
      view = found;
      more = Object.fromEntries(["pollinations_model", "pollinations_base"].map((k) => [k, settings.keys?.[k]?.value || ""]));
    } catch (err) {
      root.innerHTML = `<p class="su-said bad">${ic("close", 17)}<span>${esc(err.message)}</span></p>`;
      return;
    }
    if (!view.items.length && !open) open = "pollinations";
    paint(jump ? form(open) : "");
    jump = false;
  }

  return { render, connect, show: (id) => { open = id; jump = true; }, close: () => { open = ""; typed = {}; shown = {}; } };
}
