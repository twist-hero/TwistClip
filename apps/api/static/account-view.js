// The free TwistClip account: one tab in Settings, and the letter on the round
// button. Nobody needs an account, so nothing else in the app asks for one.

const SITE = "https://twistclip.site/account";

export function createAccount({ state, api, esc, ic, toast }) {
  let turn = 0;

  const letter = () => {
    const button = document.querySelector(".avatar-btn");
    if (button) button.textContent = ([...(state.me?.account || "T")][0] || "T").toUpperCase();
  };

  /** Keep the name for the round button and the menu. */
  function keep(account) {
    if (state.me) state.me.account = account.name || account.email || "";
    letter();
  }

  const menu = () => `<a href="#/settings/account">${ic("user", 16)}<span class="ac-who">${state.me?.account ? esc(state.me.account) : "Account"}</span></a>`;

  const saved = `<section><h2>What is saved</h2><ul class="ac-list">
      <li>Your name, email address and Google picture, and the days you joined and signed in.</li>
      <li>They are kept in Google Firebase, so the maker of TwistClip can see who uses the app.</li>
      <li>Your videos, projects and keys stay on this computer. An account does not send them anywhere.</li></ul>
      <p>You can delete the account at any time. The <a href="https://twistclip.site/privacy#account" target="_blank" rel="noopener">privacy policy</a> says more.</p></section>`;

  function page({ account, ready }) {
    if (account.email) return `<header class="pj-head"><div><h1>${account.name ? `Hello, ${esc(account.name)}` : "You are signed in"}</h1><p class="pg-lead">You are signed in to TwistClip as ${esc(account.email)}.</p></div></header>
      <div class="fv-acts st-end"><button class="fv-btn" type="button" data-ac="out">Sign out</button><a class="fv-btn" href="${SITE}" target="_blank" rel="noopener">Delete the account</a></div>${saved}`;
    if (!ready) return `<header class="pj-head"><div><h1>Sign-in is not available now</h1><p class="pg-lead">You do not need an account: everything in TwistClip works without one. To make one, check the internet and try again later.</p></div></header>
      <div class="fv-acts st-end"><button class="fv-btn" type="button" data-ac="again">Try again</button></div>`;
    return `<header class="pj-head"><div><h1>Your free account</h1><p class="pg-lead">You do not need one: everything in TwistClip works without it. Joining tells the maker of TwistClip that you use the app.</p></div></header>
      <div class="fv-acts st-end"><button class="fv-make" type="button" data-ac="in">Sign in with Google</button></div>${saved}`;
  }

  async function render(box) {
    turn += 1;
    const found = await api("/account");
    keep(found.account);
    box.innerHTML = `<div class="ac">${page(found)}</div>`;
    box.firstChild.addEventListener("click", (e) => {
      const b = e.target.closest("[data-ac]");
      if (b) ({ in: signIn, out: signOut, again })[b.dataset.ac](b);
    });
  }

  const again = () => repaint();
  async function repaint() {
    const box = document.querySelector("#stab .ac")?.parentElement;
    if (box) await render(box).catch((err) => toast(err.message, true));
  }

  async function signIn(button) {
    button.disabled = true;
    try {
      const { url } = await api("/account/start", { method: "POST" });
      window.open(url, "_blank", "noopener");
      toast("Finish signing in on the page that opened.");
      wait();
    } catch (err) {
      toast(err.message, true);
    }
    button.disabled = false;
  }

  // Signing in happens in another tab, so ask until it is done or this page is left.
  async function wait() {
    const mine = (turn += 1);
    for (let i = 0; i < 300 && mine === turn; i += 1) {
      await new Promise((done) => setTimeout(done, 2000));
      if (mine !== turn || !document.querySelector("#stab .ac")) return;
      const now = await api("/account").catch(() => null);
      if (now?.account.email && mine === turn) { await repaint(); toast("You are signed in."); return; }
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
