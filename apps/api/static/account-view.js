// The free TwistClip account: one tab in Settings, and the picture or letter on
// the round button. Nobody needs an account, so nothing else in the app asks for one.

const SITE = "https://twistclip.site/account";
const WAIT_MS = 30 * 60 * 1000; // as long as account.py takes the answer

const first = (name) => ([...name][0] || "T").toUpperCase();

export function createAccount({ state, api, esc, ic, toast }) {
  /** The person's picture. Somebody who joined with an email has none, so they get their letter. */
  const face = (name, picture) => picture ? `<img src="${esc(picture)}" alt="">` : esc(first(name));

  const letter = () => {
    const button = document.querySelector(".avatar-btn");
    if (button) button.innerHTML = face(state.me?.account || "T", state.me?.account_picture);
  };

  /** Keep the name and picture for the round button and the menu. */
  function keep({ account, picture }) {
    if (state.me) Object.assign(state.me, { account: account.name || account.email || "", account_picture: picture });
    letter();
  }

  const menu = () => `<a href="#/settings/account">${ic("user", 16)}<span class="ac-who">${state.me?.account ? esc(state.me.account) : "Account"}</span></a>`;

  /** The page on the website is open and nobody has signed in there yet: { url, until }. */
  let open = null;

  const rows = (list) => `<dl class="ac-rows">${list.map(([name, text]) => `<div><dt>${name}</dt><dd>${text}</dd></div>`).join("")}</dl>`;
  const ONLINE = ["Saved online", `Your name and email address, your picture if you use Google, and the days you joined and signed in. They are kept in Google Firebase, so the maker of TwistClip can see who uses the app. The <a href="https://twistclip.site/privacy#account" target="_blank" rel="noopener">privacy policy</a> says more.`];
  const HERE = ["Stays on this computer", "Your videos, projects and keys. An account does not send them anywhere."];
  const CHOICE = ["Your choice", "Everything in TwistClip also works without an account."];

  const LOGO = `<svg class="ac-twist" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="28" fill="#fff"/><path class="lg-play" d="M25 23L43 32L25 41Z" fill="#0A0A0A" stroke="#0A0A0A" stroke-width="3" stroke-linejoin="round"/><path class="lg-wave" d="M2 41C22 58 40 6 62 23" fill="none" stroke="#0A0A0A" stroke-width="4"/></svg>`;

  const top = (picture, title, text) => `<header class="ac-top">${picture}<div><h1>${title}</h1><p class="pg-lead">${text}</p></div></header>`;

  function page({ account, picture, ready }) {
    if (account.email) return `${top(`<span class="ac-face" aria-hidden="true">${face(account.name || account.email, picture)}</span>`, account.name ? esc(account.name) : "You are signed in", esc(account.email))}
      <div class="fv-acts st-end"><a class="fv-btn" href="${SITE}" target="_blank" rel="noopener">Manage or delete the account</a><button class="fv-btn" type="button" data-ac="out">Sign out</button></div>
      ${rows([ONLINE, HERE])}`;
    if (open) return `<div role="status">${top(LOGO, "Finish signing in", "Sign in on the page that opened in your browser. This page changes by itself when you are done.")}</div>
      <div class="fv-acts st-end"><a class="fv-btn" href="${esc(open.url)}" target="_blank" rel="noopener">Open the page again</a><button class="fv-btn" type="button" data-ac="stop">Cancel</button></div>`;
    if (!ready) return `${top("", "Sign-in is not available now", "You do not need an account: everything in TwistClip works without one. To make one, check the internet and try again later.")}
      <div class="fv-acts st-end"><button class="fv-btn" type="button" data-ac="again">Try again</button></div>`;
    return `${top("", "Sign in to TwistClip", "Use Google, or your email and a password. An account is free.")}
      <div class="fv-acts st-end"><button class="fv-make ac-in" type="button" data-ac="in">Sign in or create an account</button></div>
      ${rows([ONLINE, HERE, CHOICE])}`;
  }

  async function render(box) {
    const found = await api("/account");
    if (found.account.email) open = null;
    keep(found);
    box.innerHTML = `<div class="ac">${page(found)}</div>`;
    box.firstChild.addEventListener("click", (e) => {
      const b = e.target.closest("[data-ac]");
      if (b) ({ in: signIn, out: signOut, stop, again: repaint })[b.dataset.ac](b);
    });
  }

  async function repaint() {
    const box = document.querySelector("#stab .ac")?.parentElement;
    if (box) await render(box).catch((err) => toast(err.message, true));
  }

  function stop() {
    open = null;
    return repaint();
  }

  async function signIn(button) {
    button.disabled = true;
    try {
      const { url } = await api("/account/start", { method: "POST" });
      open = { url, until: Date.now() + WAIT_MS };
      window.open(url, "_blank", "noopener");
      await repaint();
      wait(open);
    } catch (err) {
      toast(err.message, true);
      button.disabled = false;
    }
  }

  // Signing in happens in the browser, so ask until it is done, stopped or too old. It goes on while another page is open.
  async function wait(mine) {
    while (open === mine) {
      await new Promise((done) => setTimeout(done, 2000));
      if (open !== mine) return;
      if (Date.now() > mine.until) { stop(); return; }
      const now = await api("/account").catch(() => null);
      if (open !== mine || !now?.account.email) continue;
      open = null;
      keep(now);
      await repaint();
      toast("You are signed in.");
    }
  }

  async function signOut(button) {
    button.disabled = true;
    try {
      await api("/account/sign-out", { method: "POST" });
      await repaint();
      toast("You are signed out on this computer.");
    } catch (err) {
      toast(err.message, true);
      button.disabled = false;
    }
  }

  return { render, menu, letter };
}
