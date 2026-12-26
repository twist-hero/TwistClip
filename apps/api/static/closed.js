// Quit on the page, and the screen that says TwistClip is closed.

const EVERY = 4000; // how often the page looks whether TwistClip is still there
const AGAIN = 1200; // a missed answer is checked again soon: only two in a row count

// The same mark as at the top left, standing still.
const MARK = `<span class="closed-mark"><svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="28" fill="#0A0A0A"/>
  <path d="M25 23 43 32 25 41Z" fill="#fff" stroke="#fff" stroke-width="3" stroke-linejoin="round"/>
  <path d="M2 41C22 58 40 6 62 23" fill="none" stroke="#fff" stroke-width="4"/></svg></span>`;

/** A phone has its own address, and the computer stays the place where TwistClip is closed. */
export const onThisComputer = () => /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);

/** Asks the open view the way the browser does before it leaves a page. */
export function unsaved() {
  const ask = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(ask);
  const brand = document.getElementById("b-save");
  return ask.defaultPrevented || Boolean(brand && !brand.disabled);
}

export function createClosed({ api, confirmAction, toast }) {
  let run = null; // which start of TwistClip this page belongs to
  let missed = 0;
  let timer = null;
  let looking = false;
  let quitting = false;
  let title = "";

  const screen = () => document.getElementById("closed");

  function show(head, lines) {
    let node = screen();
    if (!node) {
      title = document.title;
      node = document.createElement("div");
      node.id = "closed";
      node.className = "closed";
      node.setAttribute("role", "alert");
      document.querySelectorAll("video,audio").forEach((m) => m.pause());
      for (const other of document.body.children) other.inert = true;
      document.body.appendChild(node);
    }
    document.title = head;
    node.innerHTML = `${MARK}<h1>${head}</h1>${lines.map((l) => `<p>${l}</p>`).join("")}`;
  }

  function hide() {
    if (!screen()) return;
    screen().remove();
    for (const other of document.body.children) other.inert = false;
    document.title = title;
  }

  function closed() {
    if (unsaved()) {
      show("TwistClip is closed", ["Your last changes are not saved yet. Keep this tab, open TwistClip again, and save them."]);
      return;
    }
    show("TwistClip is closed", ["You can close this tab. Your projects are saved.", "Open TwistClip again and this page comes back by itself."]);
    // Browsers allow this only for a tab that was opened for TwistClip and never went anywhere else.
    window.close();
  }

  function answered(now) {
    missed = 0;
    if (quitting) return; // it still answers while it is closing
    const back = Boolean(screen());
    const fresh = run !== null && run !== now;
    run = now;
    // Started again: load the page anew, it may be a new version. Unsaved changes come first.
    if (fresh && !unsaved()) { location.reload(); return; }
    if (back) { hide(); if (fresh) toast("TwistClip is open again. Save your changes now."); }
  }

  async function look() {
    if (looking) return;
    looking = true;
    clearTimeout(timer);
    let gone = false;
    try {
      const res = await fetch("/api/v1/running", { cache: "no-store", signal: AbortSignal.timeout(10000) });
      const now = (await res.json().catch(() => null))?.run;
      if (now) answered(now);
    } catch (e) {
      gone = e.name === "TypeError"; // nobody is there. A busy computer that answers late is not closed.
    }
    looking = false;
    if (gone && (run !== null || quitting)) {
      missed += 1;
      quitting = quitting && missed < 2;
      if (missed === 2) closed();
    }
    timer = setTimeout(look, gone && missed < 2 ? AGAIN : quitting ? 500 : EVERY);
  }

  async function quit() {
    const sure = await confirmAction("Anything it is still making will stop. Your projects are saved.", { title: "Quit TwistClip?", yes: "Quit" });
    if (!sure) return;
    if (unsaved() && !(await confirmAction("Your last changes are not saved yet. They are lost when you quit.", { title: "Quit without saving?", yes: "Quit" }))) return;
    try {
      await api("/quit", { method: "POST" });
    } catch (err) {
      toast(err, true);
      return;
    }
    quitting = true;
    show("Closing TwistClip", ["This takes a moment."]);
    setTimeout(() => {
      if (!quitting) return;
      quitting = false;
      hide();
      toast("TwistClip did not close. Close its small window instead.", true);
    }, 20000);
    clearTimeout(timer);
    timer = setTimeout(look, 500);
  }

  function watch() {
    if (!onThisComputer()) return;
    document.querySelector(".rail-quit").hidden = false;
    look();
    document.addEventListener("visibilitychange", () => { if (!document.hidden) look(); });
  }

  return { watch, quit };
}
