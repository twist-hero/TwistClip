// The TwistClip mark. Its one move is the twist in the name: the wave turns
// over and the play button turns with it. It twists now and then, on hover, and
// without stopping while TwistClip is working on a video.

const POLL_MS = 5000;
const active = (job) => job && (job.status === "queued" || job.status === "running");

export function createLogo({ api }) {
  const mark = () => document.querySelector(".rail-logo");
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

  return { check, started };
}
