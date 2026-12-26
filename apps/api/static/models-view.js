// The AI models that write: a list tried from the top, and the services they
// come from. When one model is busy or fails, the next one takes the work.

/** The service's own logo on a small tile. Its name always stands next to it or in the button. */
export const serviceLogo = (id) => `<img class="ai-logo ai-${id}" src="/static/ai-logos/${id}.svg" alt="" width="40" height="40">`;

export function createModels({ api, esc, ic, toast, changed }) {
  let view = null; // what the server says: the list and the services
  let busy = new Set(); // models being tested now
  let names = {}; // service id -> names its key can use
  let from = ""; // the service picked in "Add a model"
  let kind = "free";
  let said = {}; // the last word under a form, by "add" or service id
  let open = ""; // the service whose key form is open
  let jump = false; // go to that form as soon as the list is there
  let root = null;

  const service = (id) => view.services.find((s) => s.id === id);
  const withKey = () => view.services.filter((s) => s.set);

  function word(at) {
    const s = said[at];
    if (!s) return "";
    if (s.busy) return `<p class="su-said"><span class="spinner"></span>${esc(s.text)}</p>`;
    return `<p class="su-said ${s.ok ? "ok" : "bad"}">${ic(s.ok ? "check" : "close", 17)}<span>${esc(s.text)}</span></p>`;
  }

  function state(m) {
    if (busy.has(m.id)) return `<span class="mo-is"><span class="spinner"></span>Testing</span>`;
    if (!m.ready) return `<span class="mo-is">Needs a ${esc(m.who)} key</span>`;
    if (!m.last) return `<span class="mo-is">Not tested yet</span>`;
    return `<span class="mo-is ${m.last.ok ? "ok" : "bad"}">${ic(m.last.ok ? "check" : "close", 15)}${esc(m.last.text)}</span>`;
  }

  function row(m, i, all) {
    const name = m.auto ? "Any other free model" : m.model;
    const act = (what, label, icon, off) => `<button type="button" class="mo-ic mo-${what}" data-mo="${what}" data-id="${esc(m.id)}" aria-label="${label} ${esc(name)}" title="${label}" ${off ? "disabled" : ""}>${icon}</button>`;
    return `<li class="${m.ready ? "" : "off"}"><span class="mo-n">${i + 1}</span>${serviceLogo(m.service)}
      <div class="mo-t"><b>${esc(name)}</b><span>${esc(m.who)}${m.auto ? ", picked by TwistClip" : ""}${m.paid ? `<em>Paid</em>` : ""}</span></div>
      ${state(m)}
      <div class="mo-do"><button type="button" class="mo-test" data-mo="test" data-id="${esc(m.id)}" aria-label="Test ${esc(name)}" ${m.ready && !busy.has(m.id) ? "" : "disabled"}>Test</button>
        ${act("up", "Move up", ic("right", 16), i === 0)}${act("down", "Move down", ic("right", 16), i === all.length - 1)}${act("drop", "Remove", ic("close", 16), all.length === 1)}</div></li>`;
  }

  function addForm() {
    const mine = withKey();
    if (!mine.length) return "";
    if (!mine.some((s) => s.id === from)) from = mine[0].id;
    const list = names[from] || [];
    const both = list.some((n) => n.paid) && list.some((n) => !n.paid);
    const shown = both ? list.filter((n) => n.paid === (kind === "paid")) : list;
    return `<section class="su-side"><h3>Add a model</h3><p>TwistClip tests it first. If it answers, it goes to the top of the list.</p>
      <form class="mo-add" autocomplete="off">
        <label class="mo-from"><span class="sr">Service</span>${serviceLogo(from)}<select data-mo-from>${mine.map((s) => `<option value="${s.id}" ${s.id === from ? "selected" : ""}>${esc(s.name)}</option>`).join("")}</select></label>
        <label class="mo-name"><span class="sr">Model name</span><input type="text" list="mo-names" spellcheck="false" placeholder="${esc(shown[0]?.model || "Model name")}"></label>
        <datalist id="mo-names">${shown.map((n) => `<option value="${esc(n.model)}">`).join("")}</datalist>
        <button class="fv-make" type="submit" ${said.add?.busy ? "disabled" : ""}>Add and test</button>
      </form>
      ${both ? `<div class="mo-kind" role="group" aria-label="Which names to show">${[["free", "Free models"], ["paid", "Paid models"]].map(([id, label]) => `<button type="button" data-mo="kind" data-id="${id}" aria-pressed="${kind === id}">${label}</button>`).join("")}<span>${kind === "paid" ? "You pay the service for each use." : "Free models are often busy, so keep two or three."}</span></div>` : ""}
      <div role="status">${word("add")}</div></section>`;
  }

  function serviceRow(s) {
    const on = open === s.id;
    return `<li><button type="button" class="mo-sv" data-mo="open" data-id="${s.id}" aria-expanded="${on}">${serviceLogo(s.id)}<b>${esc(s.name)}</b><span class="${s.set ? "ok" : ""}">${s.set ? `${ic("check", 15)}Key saved` : s.cost === "paid" ? "Paid" : "Free to start"}</span>${ic("right", 16)}</button>
      ${on ? `<div class="mo-key"><p>${esc(s.note)}</p>${s.from_env ? `<p>The key comes from a setting on this computer.</p>` : ""}
        ${s.set && !s.from_env ? `<p>Your key ends in <b>${esc(s.mask.replace(/^[^A-Za-z0-9]+/, ""))}</b>.</p>` : ""}
        <form data-service="${s.id}" autocomplete="off"><label class="su-key"><span class="sr">${esc(s.name)} key</span><input type="password" spellcheck="false" autocomplete="off" placeholder="${s.set ? "Paste a different key" : "Paste your key"}"><button type="button" data-mo="show" aria-pressed="false">Show</button></label>
          <div class="fv-acts"><button class="fv-make" type="submit" ${said[s.id]?.busy ? "disabled" : ""}>Save and check</button><a class="fv-btn" href="${esc(s.home)}" target="_blank" rel="noopener">Get a key</a>${s.set && !s.from_env ? `<button class="fv-btn" type="button" data-mo="clear" data-id="${s.id}">Remove</button>` : ""}</div></form>
        <div role="status">${word(s.id)}</div></div>` : ""}</li>`;
  }

  function paint(focus) {
    if (!root?.isConnected || !view) return;
    // A test can finish while the person is typing, so keep their words and their place.
    const typed = root.querySelector(".mo-name input")?.value || "";
    const key = root.querySelector(".mo-key input")?.value || "";
    const keyFor = root.querySelector(".mo-key form")?.dataset.service;
    const here = root.contains(document.activeElement) ? document.activeElement : null;
    const spot = here && (here.matches(".mo-name input") ? ".mo-name input" : here.matches(".mo-key input") ? ".mo-key input"
      : here.dataset.mo ? `[data-mo="${here.dataset.mo}"]${here.dataset.id ? `[data-id="${CSS.escape(here.dataset.id)}"]` : ""}` : "");
    const any = view.items.some((m) => m.ready);
    const list = `<section class="mo-list"><div class="mo-head"><h2>Tried from the top</h2>${any ? `<button type="button" class="fv-btn" data-mo="all" ${busy.size ? "disabled" : ""}>Test all</button>` : ""}</div>
      <p>If a model is busy or fails, the next one takes over. If none answers, TwistClip uses its own rules.</p>
      <ol>${view.items.map(row).join("")}</ol>
      ${view.own ? `<button type="button" class="su-link" data-mo="reset">Go back to the automatic list</button>` : ""}</section>${addForm()}`;
    const keys = `<section class="${any ? "su-side" : "mo-first"}"><h3>${any ? "Your services" : "Start with one key"}</h3><p>${any ? "A second service keeps TwistClip going when the first one is busy." : "OpenRouter is the easiest: one free key gives you many models."}</p>
      <ul class="mo-svs">${view.services.map(serviceRow).join("")}</ul></section>`;
    root.innerHTML = any ? list + keys : keys;
    const input = root.querySelector(".mo-name input");
    if (input) input.value = typed;
    const box = root.querySelector(".mo-key input");
    if (box && keyFor === open && !said[open]?.ok) box.value = key;
    if (!focus && spot) root.querySelector(spot)?.focus();
    if (focus) [focus, "[data-mo]"].flat().map((s) => root.querySelector(s)).find(Boolean)?.focus();
  }

  const at = (what, id) => `[data-mo="${what}"][data-id="${CSS.escape(id)}"]:not(:disabled)`;

  async function test(id, one = true) {
    busy.add(id);
    paint();
    let result;
    try {
      result = await api("/settings/models/test", { method: "POST", body: { id } });
      view = result;
    } catch (err) {
      toast(err.message, true);
    }
    busy.delete(id);
    paint(one ? at("test", id) : "");
    return result;
  }

  // One at a time: free models refuse several questions at once.
  async function testAll() {
    for (const m of view.items.filter((x) => x.ready)) {
      if (!root?.isConnected) return;
      await test(m.id, false);
    }
  }

  async function save(ids, focus) {
    try {
      view = await api("/settings/models", { method: "PUT", body: { items: ids } });
      paint(focus);
      changed();
    } catch (err) {
      toast(err.message, true);
    }
  }

  function move(id, by) {
    const ids = view.items.map((m) => m.id);
    const i = ids.indexOf(id);
    [ids[i], ids[i + by]] = [ids[i + by], ids[i]];
    return save(ids, [at(by < 0 ? "up" : "down", id), at(by < 0 ? "down" : "up", id)]);
  }

  async function load(id) {
    if (!id || names[id]) return;
    names[id] = [];
    try {
      names[id] = (await api(`/settings/models/names?service=${encodeURIComponent(id)}`)).names;
    } catch {
      delete names[id];
    }
    paint();
  }

  async function add(id, model, spot) {
    said[spot] = { busy: true, text: `Asking ${model}` };
    paint();
    try {
      const result = await api("/settings/models/test", { method: "POST", body: { id: `${id}:${model}`, add: true } });
      view = result;
      said[spot] = { ok: result.ok, text: result.ok ? `${model} works. It is now first in the list.` : `${model} was not added. ${result.detail}` };
      if (result.ok) {
        const input = root?.querySelector(".mo-name input");
        if (input && spot === "add") input.value = "";
        changed();
      }
    } catch (err) {
      said[spot] = { ok: false, text: err.message };
    }
    paint();
  }

  /** Check a key, save it, and put the service's best model on the list. */
  async function connect(id, key) {
    const s = service(id);
    open = id;
    if (!key) { said[id] = { ok: false, text: "Paste the key first." }; paint(`form[data-service="${id}"] input`); return; }
    said[id] = { busy: true, text: `Asking ${s.name} about the key` };
    paint();
    try {
      const result = await api("/settings/keys/test", { method: "POST", body: { name: id, key } });
      if (!result.ok) { said[id] = { ok: false, text: result.detail }; paint(`form[data-service="${id}"] input`); return; }
      await api("/settings/keys", { method: "POST", body: { [s.key]: key } });
      said[id] = { ok: true, text: result.detail };
      delete names[id];
      from = id;
      view = await api("/settings/models");
      changed();
      paint();
      // OpenRouter's free models are on the automatic list already.
      if (id !== "openrouter" && !view.items.some((m) => m.service === id)) {
        await load(id);
        if (names[id]?.length) await add(id, names[id][0].model, id);
      } else load(id);
    } catch (err) {
      said[id] = { ok: false, text: err.message };
      paint();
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
      delete names[id];
      view = await api("/settings/models");
      paint(at("open", id));
      changed();
      toast(id === "groq" ? "The Groq key was removed. The captions used it too." : "The key was removed.");
    } catch (err) {
      toast(err.message, true);
    }
  }

  function click(e) {
    const b = e.target.closest("[data-mo]");
    if (!b) return;
    const id = b.dataset.id;
    ({
      test: () => test(id), all: testAll, up: () => move(id, -1), down: () => move(id, 1), reset: () => save([]),
      drop: () => save(view.items.map((m) => m.id).filter((x) => x !== id)),
      kind: () => { kind = id; paint(at("kind", id)); },
      open: () => { open = open === id ? "" : id; paint(open ? `form[data-service="${id}"] input` : at("open", id)); },
      clear: () => clear(id, b),
      show: () => {
        const input = b.parentElement.querySelector("input");
        const on = input.type === "password";
        input.type = on ? "text" : "password";
        b.textContent = on ? "Hide" : "Show";
        b.setAttribute("aria-pressed", String(on));
      },
    })[b.dataset.mo]();
  }

  function submit(e) {
    e.preventDefault();
    const id = e.target.dataset.service;
    if (id) { connect(id, e.target.querySelector("input").value.trim()); return; }
    const model = e.target.querySelector("input").value.trim() || names[from]?.find((n) => n.paid === (kind === "paid"))?.model || names[from]?.[0]?.model;
    if (!model) { said.add = { ok: false, text: "Type a model name first." }; paint(".mo-name input"); return; }
    add(from, model, "add");
  }

  async function render(box) {
    root = box;
    said = {};
    names = {};
    busy = new Set();
    root.addEventListener("click", click);
    root.addEventListener("submit", submit);
    root.addEventListener("change", (e) => { if (e.target.matches("[data-mo-from]")) { from = e.target.value; delete said.add; paint("[data-mo-from]"); load(from); } });
    try {
      view = await api("/settings/models");
    } catch (err) {
      root.innerHTML = `<p class="su-said bad">${ic("close", 17)}<span>${esc(err.message)}</span></p>`;
      return;
    }
    paint(jump ? `form[data-service="${open}"] input` : "");
    jump = false;
    load(from);
  }

  return { render, connect, show: (id) => { open = id; jump = true; }, close: () => { open = ""; } };
}
