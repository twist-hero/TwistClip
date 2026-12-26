// "Use on your phone": the switch, the code to scan, and the phones that are connected.
// On the phone itself this file also hides what only works on the PC.
import { createAway } from "/static/away-view.js";
import { qrSvg } from "/static/qr.js";

const POST = { method: "POST" };
// These pages change keys, accounts or the PC itself. The server refuses them for a phone too.
const PC_PAGES = new Set(["settings", "logs", "health", "agents", "social", "brand", "phone"]);

export function createPhone({ state, view, api, esc, ic, ago, toast }) {
  const away = createAway({ api, esc, ic, ago, toast });
  let now = null, drawn = "", timer = 0, busy = false, tries = 0;

  const open = () => location.hash.startsWith("#/phone") && document.getElementById("ph");
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const minutes = (seconds) => plural(Math.max(1, Math.ceil(seconds / 60)), "more minute");
  const spaced = (code) => `${code.slice(0, 4)} ${code.slice(4)}`;

  // ---- on the PC -------------------------------------------------------------

  function offHtml() {
    if (!now.address) {
      return `<div class="st-note">${ic("alert", 18)}<p><b>This computer is not on a home network.</b> Connect it to your Wi-Fi or router, then try again.</p>
        <button type="button" class="fv-btn" data-ph="again">Try again</button></div>`;
    }
    return `<div class="ph-start"><button type="button" class="fv-make" data-ph="start" ${busy ? "disabled" : ""}>${ic("phone", 18)}${busy ? "Turning on" : "Turn on phone access"}</button>
        <p class="ag-small">Your computer may ask about your network the first time. Choose Allow. In Windows, tick the kind of network you use at home.</p></div>
      <section><h3>What you can do from your phone</h3>
        <ul class="ag-can">${["Send a video from your Photos", "Paste a link and make clips", "Change captions and cuts", "Watch and save finished videos"].map((t) => `<li>${ic("check", 15)}${t}</li>`).join("")}</ul>
        <p class="ag-small">Keys, settings and posting stay on the computer.</p></section>`;
  }

  function scanHtml() {
    const link = `${now.url}#pair=${now.code}`;
    return `<div class="ph-card">
      <div class="ph-qr">${qrSvg(link, "Code to scan with your phone")}</div>
      <div class="ph-how">
        <h3>Scan this with your iPhone</h3>
        <ol><li>Connect your iPhone to the same Wi-Fi as this computer.</li><li>Open Camera and point it at the code.</li><li>Tap the link. TwistClip opens in Safari.</li></ol>
        <dl class="ph-type"><div><dt>Or type this in Safari</dt><dd>${esc(now.url.replace(/\/$/, ""))}</dd></div><div><dt>Then type this code</dt><dd>${esc(spaced(now.code))}</dd></div></dl>
        <p class="ag-small" id="ph-left"></p>
      </div></div>`;
  }

  function onHtml() {
    const many = now.addresses.length > 1;
    return `${now.moved ? `<div class="st-note">${ic("alert", 18)}<p><b>Your computer has a new network address.</b> Turn phone access on again, then scan the new code.</p>
        <button type="button" class="fv-btn" data-ph="start">Use the new address</button></div>` : now.code ? scanHtml() : `<div class="ph-card ph-ready"><div>
        <h3>Phone access is on</h3><p>${now.phones.length ? "Open TwistClip on a connected phone at this address, or connect another one." : "Make a code to connect your phone."}</p>
        <p class="ph-at">${esc(now.url.replace(/\/$/, ""))}</p>
        <button type="button" class="fv-make" data-ph="code">${now.phones.length ? "Connect another phone" : "Show a new code"}</button></div></div>`}
      <div class="fv-acts ph-off"><button type="button" class="fv-btn" data-ph="stop" ${busy ? "disabled" : ""}>Turn off phone access</button></div>
      <details class="fv-more"><summary>The page does not open on my phone</summary><ul class="ph-help">
        <li>Check that both are on the same Wi-Fi. A guest network does not work, and a VPN on the phone can block it.</li>
        <li>On a Mac, open System Settings, Network, Firewall, and allow Python. In Windows, search for “Allow an app through Windows Firewall”. Find Python and tick Private. If Windows calls your home network Public, tick Public too.</li>
        ${many ? `<li>This computer has more than one address. Try another one:<span class="ph-other">${now.addresses.filter((a) => a !== now.address).map((a) => `<button type="button" class="fv-btn" data-ph="start" data-address="${esc(a)}">${esc(a)}</button>`).join("")}</span></li>` : ""}
      </ul></details>`;
  }

  function phonesHtml() {
    if (!now.phones.length) return "";
    return `<section><h3>Connected phones</h3><ul class="ph-list">${now.phones.map((p) => `<li>${ic("phone", 20)}<span><b>${esc(p.name)}</b><small>Last used ${esc(ago(p.last_seen * 1000))}</small></span>
      <button type="button" class="fv-btn" data-ph="remove" data-id="${esc(p.id)}" aria-label="Remove ${esc(p.name)}">Remove</button></li>`).join("")}</ul></section>`;
  }

  function paint() {
    const box = document.getElementById("ph-box");
    if (!box || !now) return;
    const { code_seconds, ...rest } = now;
    const key = JSON.stringify([rest, busy]);
    if (key !== drawn) {
      const helpOpen = box.querySelector("details")?.open;
      const held = box.contains(document.activeElement) ? document.activeElement.dataset.ph : "";
      drawn = key;
      box.innerHTML = `${now.on ? onHtml() : offHtml()}${phonesHtml()}
        <section class="ph-safe"><h3>Is it safe?</h3><p>Only a phone that used your code gets in, and it stays inside your home network. The connection is not encrypted, so use this at home, not on Wi-Fi in a café or hotel. It turns off when TwistClip closes.</p></section>`;
      if (helpOpen && box.querySelector("details")) box.querySelector("details").open = true;
      if (held) (box.querySelector(`[data-ph="${held}"]`) || box.querySelector("[data-ph]"))?.focus();
    }
    const left = document.getElementById("ph-left");
    if (left) left.textContent = `The code works once, for ${minutes(code_seconds)}.`;
  }

  function take(fresh) {
    if (now?.on && fresh.phones.length > now.phones.length) toast(`${fresh.phones.at(-1).name} is connected.`);
    now = fresh;
    paint();
  }

  async function look() {
    clearTimeout(timer);
    if (!open()) return;
    try {
      if (!busy) { const fresh = await api("/phone"); if (!busy && open()) take(fresh); }
      tries = 0;
    } catch (err) {
      if (!open()) return;
      // A single missed answer is not worth a message.
      if (!now || ++tries === 3) toast(err, true);
      if (!now) document.getElementById("ph-box").innerHTML = `<div class="st-note">${ic("alert", 18)}<p><b>TwistClip did not answer.</b></p><button type="button" class="fv-btn" data-ph="again">Try again</button></div>`;
    }
    clearTimeout(timer);
    if (now?.on) timer = setTimeout(look, 2500);
  }

  async function act(button) {
    if (busy) return;
    const what = button.dataset.ph;
    if (what === "again") return look();
    busy = true;
    if (what === "start" || what === "stop") paint();
    try {
      const fresh = what === "remove" ? await api(`/phone/devices/${encodeURIComponent(button.dataset.id)}`, { method: "DELETE" })
        : await api(`/phone/${what}`, { ...POST, body: { address: button.dataset.address || "" } });
      busy = false;
      take(fresh);
    } catch (err) {
      toast(err, true);
    }
    busy = false;
    paint();
    look();
  }

  function render() {
    drawn = "";
    now = null;
    view().innerHTML = `<div class="pg stg" id="ph"><header><h1>Use TwistClip on your phone</h1>
      <p class="pg-lead">Open it in Safari on your iPhone. Your computer does the work, so it has to be on with TwistClip open.</p></header>
      <section class="ph-part"><h2>At home</h2><p class="pg-lead">On the same Wi-Fi as this computer. There is nothing to install.</p>
        <div id="ph-box"><div class="ag-wait" role="status"><span class="sr">Reading phone access</span></div></div></section>
      <section class="ph-part"><h2>Away from home</h2><p class="pg-lead">From anywhere, also on mobile data.</p>
        <div id="aw-box"><div class="ag-wait" role="status"><span class="sr">Reading away access</span></div></div></section></div>`;
    document.getElementById("ph").addEventListener("click", (e) => {
      const button = e.target.closest("[data-ph]");
      if (button) act(button);
    });
    look();
    away.start();
  }

  // ---- on the phone ----------------------------------------------------------

  const here = () => Boolean(state.me?.phone);

  function settle() {
    if (!here()) return;
    document.documentElement.classList.add("on-phone");
    document.querySelector("#pill-engine span").textContent = "On your computer";
    // Finished videos belong within reach of a thumb.
    document.querySelector(".rail-nav").append(document.querySelector(".quick [data-nav=library]"));
    document.addEventListener("click", (e) => {
      if (e.target.closest("a[download]")) toast("When the download ends, open it from Safari's downloads, tap Share, then Save Video to keep it in Photos.");
    });
  }

  /** Draws a short note instead of a page that only works on the computer. */
  function blocks(page) {
    if (!here() || !PC_PAGES.has(page)) return false;
    view().innerHTML = `<div class="pg"><div class="pg-empty"><h2>This part is on your computer</h2>
      <p>Keys, settings, brand style and posting stay on the computer. Open TwistClip there to use them.</p><a class="fv-make" href="#/home">Back to Home</a></div></div>`;
    return true;
  }

  return { render, settle, blocks, here };
}
