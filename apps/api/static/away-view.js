// "Away from home" on the phone page: Tailscale, the password, the switch and the phones that were added.
import { qrSvg } from "/static/qr.js";

const GET_TAILSCALE = "https://tailscale.com/download/windows";
const MIN = 10;

export function createAway({ api, esc, ic, ago, toast }) {
  let now = null, drawn = "", timer = 0, busy = "", changing = false, tries = 0;

  const box = () => (location.hash.startsWith("#/phone") ? document.getElementById("aw-box") : null);

  const passwordForm = (label) => `<form class="aw-pass" data-aw-form>
      <label class="fv-field" for="aw-pass">Password, at least ${MIN} characters<input id="aw-pass" type="password" autocomplete="new-password" minlength="${MIN}" maxlength="200" required></label>
      <button type="submit" class="fv-btn" ${busy ? "disabled" : ""}>${label}</button></form>`;

  const step = (done, n, title, inner) => `<li class="${done ? "done" : ""}"><span class="aw-n" aria-hidden="true">${done ? ic("check", 16) : n}</span>
      <div><h3>${title}${done ? '<span class="sr"> (done)</span>' : ""}</h3>${inner}</div></li>`;

  function offHtml() {
    const ready = now.tool === "ready";
    const tool = ready ? "" : now.tool === "missing"
      ? `<p>A free app that connects your phone to this computer. Install it, then sign in.</p><div class="fv-acts"><a class="fv-btn" href="${GET_TAILSCALE}" target="_blank" rel="noopener">Get Tailscale</a></div>`
      : `<p>Tailscale is on this computer but not connected. Open it next to the clock and sign in.</p>`;
    const pass = now.has_password && !changing
      ? `<button type="button" class="fv-btn" data-aw="change">Change password</button>`
      : `<p>You type it on your phone. Use one you have nowhere else.</p>${passwordForm("Save password")}`;
    return `<ol class="aw-steps">
      ${step(ready, 1, ready ? "Tailscale is connected" : now.tool === "missing" ? "Install Tailscale on this computer" : "Sign in to Tailscale", tool)}
      ${step(now.has_password, 2, now.has_password ? "Your password is set" : "Choose a password", pass)}
      ${step(false, 3, "Turn it on", `<button type="button" class="fv-make" data-aw="start" ${ready && now.has_password && !busy ? "" : "disabled"}>${busy === "start" ? "Turning on" : "Turn on away access"}</button>`)}
    </ol>`;
  }

  function onHtml() {
    const wide = (inner) => `<div class="ph-card ph-ready"><div>${inner}</div></div>`;
    let main;
    if (now.moved) main = wide(`<h3>Your computer has a new Tailscale name</h3><p>Turn away access on again, then add your phones once more.</p><button type="button" class="fv-make" data-aw="start">Use the new name</button>`);
    else if (now.state === "allow") main = wide(`<h3>Allow it once in Tailscale</h3><p>Tailscale asks you to allow this the first time. Open its page and confirm. This page then goes on by itself.</p><a class="fv-make" href="${esc(now.allow_url)}" target="_blank" rel="noopener">Open Tailscale</a>`);
    else if (now.state === "waiting") main = wide(`<h3>Not connected right now</h3><p>TwistClip keeps trying by itself. Check that this computer is online and Tailscale is signed in.</p>${now.message ? `<p class="ag-small">Tailscale says: ${esc(now.message)}</p>` : ""}`);
    else if (now.state !== "on") main = wide(`<h3>Connecting</h3><p>This can take a minute the first time.</p>`);
    else if (now.link) main = `<div class="ph-card"><div class="ph-qr">${qrSvg(now.link, "Code to scan with the phone you want to add")}</div>
        <div class="ph-how"><h3>Scan this with your iPhone</h3>
        <ol><li>Open Camera and point it at the code.</li><li>Tap the link. TwistClip opens in Safari.</li><li>Type your password.</li></ol>
        <p>Then tap Share and Add Bookmark, so you find it again.</p>
        <p class="ag-small" id="aw-left"></p></div></div>`;
    else main = wide(`<h3>Away access is on</h3><p>${now.phones.length ? "Open this address on a phone you added, from anywhere." : "Add your phone while you are at this computer. After that it works from anywhere."}</p>
        <p class="ph-at">${esc(now.url.replace(/\/$/, ""))}</p><button type="button" class="fv-make" data-aw="link">${now.phones.length ? "Add another phone" : "Add a phone"}</button>`);
    return `${main}<div class="fv-acts ph-off"><button type="button" class="fv-btn" data-aw="stop" ${busy ? "disabled" : ""}>Turn off away access</button>
      ${changing ? "" : '<button type="button" class="fv-btn" data-aw="change">Change password</button>'}</div>
      ${changing ? `<p class="ag-small">Every phone has to sign in again after this.</p>${passwordForm("Save new password")}` : ""}`;
  }

  function phonesHtml() {
    if (!now.phones.length) return "";
    return `<h3>Phones you added</h3><ul class="ph-list">${now.phones.map((p) => `<li>${ic("phone", 20)}<span><b>${esc(p.name)}</b><small>Last used ${esc(ago(p.last_seen * 1000))}</small></span>
      <button type="button" class="fv-btn" data-aw="remove" data-id="${esc(p.id)}" aria-label="Remove ${esc(p.name)}">Remove</button></li>`).join("")}</ul>`;
  }

  function paint() {
    const at = box();
    if (!at || !now) return;
    const { link_seconds, ...rest } = now;
    const key = JSON.stringify([rest, busy, changing]);
    if (key !== drawn) {
      const typed = at.querySelector("#aw-pass")?.value || "";
      const focus = at.contains(document.activeElement) ? document.activeElement.id || document.activeElement.dataset.aw : "";
      drawn = key;
      at.innerHTML = `${now.state === "off" ? offHtml() : onHtml()}${phonesHtml()}
        <div class="ph-safe"><h3>Is it safe?</h3><p>Only a phone you add here gets in, and it needs your password too. Everything is encrypted between the phone and this computer, so Tailscale cannot see your videos. Your keys, settings and accounts stay on the computer. It stays on until you turn it off, and works only while TwistClip is open.</p></div>`;
      const field = at.querySelector("#aw-pass");
      if (field) field.value = typed;
      if (focus) (focus === "aw-pass" ? field : at.querySelector(`[data-aw="${focus}"]`))?.focus();
    }
    const left = document.getElementById("aw-left");
    const min = Math.max(1, Math.ceil(link_seconds / 60));
    if (left) left.textContent = `The code works once, for ${min} more minute${min === 1 ? "" : "s"}.`;
  }

  function take(fresh) {
    if (now && now.state !== "off" && fresh.phones.length > now.phones.length) toast(`${fresh.phones.at(-1).name} is added.`);
    now = fresh;
    paint();
  }

  async function look() {
    clearTimeout(timer);
    if (!box()) return;
    try {
      if (!busy) { const fresh = await api("/away"); if (!busy && box()) take(fresh); }
      tries = 0;
    } catch (err) {
      if (!box()) return;
      if (now && ++tries === 3) toast(err, true);
      if (!now) box().innerHTML = `<div class="st-note">${ic("alert", 18)}<p><b>TwistClip did not answer.</b></p><button type="button" class="fv-btn" data-aw="again">Try again</button></div>`;
    }
    clearTimeout(timer);
    if (now) timer = setTimeout(look, now.state === "off" ? 6000 : 2500);
  }

  async function run(what, call) {
    if (busy) return;
    busy = what;
    paint();
    let ok = false;
    try {
      const fresh = await call();
      busy = "";
      ok = true;
      if (what === "password") { changing = false; toast("Password saved."); const field = document.getElementById("aw-pass"); if (field) field.value = ""; }
      take(fresh);
    } catch (err) {
      toast(err, true);
    }
    busy = "";
    if (box()) paint();
    look();
    return ok;
  }

  function click(e) {
    const button = e.target.closest("[data-aw]");
    if (!button) return;
    const what = button.dataset.aw;
    if (what === "again") return look();
    if (what === "change") { changing = true; paint(); return document.getElementById("aw-pass")?.focus(); }
    if (what === "remove") return run(what, () => api(`/away/devices/${encodeURIComponent(button.dataset.id)}`, { method: "DELETE" }));
    run(what, () => api(`/away/${what}`, { method: "POST" }));
  }

  function submit(e) {
    if (!e.target.matches("[data-aw-form]")) return;
    e.preventDefault();
    const password = document.getElementById("aw-pass").value;
    run("password", () => api("/away/password", { method: "PUT", body: { password } }));
  }

  function start() {
    now = null;
    drawn = "";
    changing = false;
    const at = box();
    at.addEventListener("click", click);
    at.addEventListener("submit", submit);
    look();
  }

  return { start };
}
