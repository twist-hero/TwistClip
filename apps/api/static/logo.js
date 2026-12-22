// The TwistClip mark. Its one move is the twist in the name: the wave turns
// over and the play button turns with it. It twists now and then, on hover, and
// without stopping while TwistClip is working on a video.

const POLL_MS = 5000;
const active = (job) => job && (job.status === "queued" || job.status === "running");

export function createLogo({ api }) {
  const mark = () => document.querySelector(".rail-logo");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let timer = null;

  function show(working) {
    const el = mark();
    if (!el || el.classList.contains("working") === working) return;
    el.classList.toggle("working", working);
    el.setAttribute("aria-label", working ? "TWISTCLIP home. Working on a video" : "TWISTCLIP home");
    el.title = working ? "TwistClip is working on a video" : "";
  }

  // Asks the server only after something was started, and until it is finished.
  async function check() {
    clearTimeout(timer);
    let working = false;
    try {
      const [projects, faceless] = await Promise.all([api("/projects?limit=12"), api("/faceless/videos?limit=6")]);
      working = (projects.items || []).some((p) => (p.jobs || []).some(active))
        || (faceless.items || []).some((v) => active(v.job) || active(v));
    } catch { /* the page says so where it matters */ }
    show(working);
    if (working) timer = setTimeout(check, POLL_MS);
  }

  function started() {
    clearTimeout(timer);
    timer = setTimeout(check, 400);
  }

  // Once per visit: the mark draws itself, twists, and settles into its corner.
  function open() {
    const home = mark();
    if (!home || still.matches || document.hidden) return;
    try {
      if (sessionStorage.getItem("twistclip.opened")) return;
      sessionStorage.setItem("twistclip.opened", "1");
    } catch { return; }
    const box = home.getBoundingClientRect();
    if (!box.width) return;
    const cover = document.createElement("div");
    cover.className = "opening";
    cover.setAttribute("aria-hidden", "true");
    const big = document.createElement("div");
    big.className = "opening-mark";
    big.append(home.querySelector("svg").cloneNode(true));
    cover.append(big);
    document.body.append(cover);
    const size = 132;
    big.style.setProperty("--x", `${box.left + box.width / 2 - innerWidth / 2}px`);
    big.style.setProperty("--y", `${box.top + box.height / 2 - innerHeight / 2}px`);
    big.style.setProperty("--s", String(box.width / size));
    home.classList.add("arriving");
    const done = () => { cover.remove(); home.classList.remove("arriving"); };
    big.addEventListener("animationend", (e) => { if (e.animationName === "op-land") done(); });
    setTimeout(done, 2200); // a page in the background may never finish the animation
  }

  return { check, started, open };
}
