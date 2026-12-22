// The screen shown while TwistClip works on a video. The strip is the person's
// own video: frames light up from left to right as the work moves along.

const STEPS = {
  analyze: [
    ["import", "Open the video", "Checking the picture and the sound"],
    ["transcribe", "Write down the words", "Listening to every word"],
    ["listen", "Listen to the sound", "Finding the loud and quiet parts"],
    ["faces", "Look at the picture", "Finding who is on screen"],
    ["score", "Pick the best moments", "Comparing hooks, pace and value"],
    ["persist", "Make your clips", "Putting the clips together"],
  ],
  auto_edit: [
    ["import", "Open the video", "Checking the picture and the sound"],
    ["transcribe", "Write down the words", "Listening to every word"],
    ["analyzing", "Edit the video", "Taking out pauses and filler words"],
  ],
  split: [
    ["import", "Open the video", "Checking the picture and the sound"],
    ["split", "Split it into parts", "Marking where each part starts"],
  ],
  publish: [
    ["upload", "Send the video", "Uploading the clip"],
    ["publish", "Make the post", "Creating the post"],
  ],
};
STEPS.batch = STEPS.analyze;

const HEADINGS = {
  analyze: "Finding your best moments", batch: "Finding your best moments", render: "Exporting your clips",
  package: "Packing your files", auto_edit: "Editing your video", split: "Splitting your video", publish: "Posting your clip",
};

const FRAMES = 8;
// Server notes that only make sense to a developer.
const INSIDE_TALK = /stored|envelope|face track|Sampling|model installed|Ranking windows|Resolving|sidecar|audio energy|Measuring|worker/i;

export function createProgress({ state, view, api, esc, mmss, ic, API }) {
  let run = null;

  const steps = () => STEPS[run.kind] || [];

  function open(project, job) {
    close();
    state.job = job;
    run = {
      kind: job.kind, project, job, progress: Number(job.progress) || 0, stage: job.stage || "queued", message: job.message || "",
      status: "running", started: job.started_at || job.created_at || Date.now(), at: -1, times: {}, lastMove: Date.now(), timer: null,
    };
    const list = steps();
    const src = project.source;
    view().innerHTML = `
      <div class="page work">
        <header class="work-head">
          <div>
            <h1 id="work-title">${esc(HEADINGS[job.kind] || "Working on it")}</h1>
            <p>${esc(project.title || "Untitled")}${src ? `, ${mmss(src.duration_ms)} long` : ""}</p>
          </div>
          <button class="btn" data-action="cancel-job">Stop</button>
        </header>
        <div class="reel" id="work-reel" style="--p:0">
          <div class="reel-frames">${frames()}</div>
          <i class="reel-head" aria-hidden="true"></i>
        </div>
        <div class="work-now">
          <strong id="work-pct" class="work-pct">0%</strong>
          <div class="work-say" aria-live="polite"><b id="work-step">Getting ready</b><span id="work-msg"></span></div>
          <span id="work-time" class="work-time"></span>
        </div>
        ${list.length ? `<ol class="work-steps">${list.map(([id, name]) => `<li data-step="${id}"><span class="wk-dot">${ic("check", 12)}</span><span>${esc(name)}</span><time></time></li>`).join("")}</ol>` : ""}
        <p class="work-note">You can leave this page. TwistClip keeps working, and the project shows when it is done.</p>
      </div>`;
    view().querySelectorAll(".reel img").forEach(loadFrame);
    run.timer = setInterval(tick, 1000);
    paint();
  }

  function frames() {
    const clips = (run.project.clips || []).slice(0, FRAMES);
    // An export is about the clips, so it shows them. Everything else shows the video.
    if (["render", "package", "publish"].includes(run.kind) && clips.length) {
      return clips.map((c) => `<span class="reel-f"><img alt="" data-src="${API}/clips/${esc(c.id)}/poster"></span>`).join("");
    }
    return Array.from({ length: FRAMES }, (_, i) => `<span class="reel-f"><img alt="" data-src="${API}/projects/${esc(run.project.id)}/frames/${i}"></span>`).join("");
  }

  // A linked video has no frames until it is downloaded, so ask again later.
  function loadFrame(img) {
    const mine = run;
    let tries = 0;
    const go = () => {
      if (run !== mine || !img.isConnected) return;
      // No file yet, so there is nothing to ask for.
      if (!run.project.source && run.at < 1) { setTimeout(go, 700); return; }
      img.src = `${img.dataset.src}?t=${tries}`;
    };
    img.addEventListener("load", () => img.classList.add("in"));
    img.addEventListener("error", () => { tries += 1; if (tries < 60) setTimeout(go, Math.min(8000, 1500 + tries * 500)); });
    go();
  }

  function tick() {
    if (!run || !document.getElementById("work-reel")) { close(); return; }
    paintTime();
    // Nothing moved for a while: show that the work is alive.
    document.getElementById("work-reel").classList.toggle("waiting", Date.now() - run.lastMove > 2500);
  }

  function paintTime() {
    const node = document.getElementById("work-time");
    if (!node) return;
    const past = Math.max(0, Date.now() - run.started);
    let text = `${mmss(past)} so far`;
    // Only an export moves evenly enough to guess the end.
    if (run.kind === "render" && run.progress > 0.12 && past > 5000) {
      const left = (past / run.progress) * (1 - run.progress);
      text = left < 8000 ? "Almost done" : `About ${left > 90000 ? `${Math.round(left / 60000)} minutes` : `${Math.round(left / 5000) * 5} seconds`} left`;
    }
    node.textContent = text;
  }

  function sayNow(list) {
    const now = list[run.at];
    let msg = run.message;
    const words = /(\d+) words/.exec(msg);
    if (words) msg = `${words[1]} words found`;
    else if (!msg || INSIDE_TALK.test(msg)) msg = now ? now[2] : "";
    if (run.stage === "queued") return ["Getting ready", "Waiting for its turn"];
    if (run.status === "done" || run.stage === "done") return ["Done", ""];
    return [now ? now[1] : msg || "Working", now ? msg : ""];
  }

  function paint() {
    const reel = document.getElementById("work-reel");
    if (!run || !reel) return;
    const list = steps();
    const found = list.findIndex(([id]) => id === run.stage);
    if (found > run.at) {
      run.at = found;
      run.times[list[found][0]] = Date.now();
    }
    const over = run.status === "done" || run.stage === "done";
    if (over) run.at = list.length;
    reel.style.setProperty("--p", String(run.progress));
    const cells = [...reel.querySelectorAll(".reel-f")];
    cells.forEach((cell, i) => cell.classList.toggle("lit", run.progress >= (i + 0.6) / cells.length || over));
    document.getElementById("work-pct").textContent = `${Math.round(run.progress * 100)}%`;
    const [title, msg] = sayNow(list);
    document.getElementById("work-step").textContent = title;
    document.getElementById("work-msg").textContent = msg;
    document.querySelectorAll(".work-steps li").forEach((li, i) => {
      li.className = i < run.at ? "done" : i === run.at ? "now" : "";
      if (i === run.at) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
      const from = run.times[list[i][0]];
      const to = run.times[list[i + 1]?.[0]];
      const secs = from && to ? (to - from) / 1000 : 0;
      li.querySelector("time").textContent = i < run.at && secs >= 1 ? `${Math.round(secs)} s` : "";
    });
    paintTime();
  }

  function update(progress, message, stage, status) {
    if (!run) return;
    const next = Math.max(0, Math.min(1, Number(progress) || 0));
    if (next > run.progress + 0.001) run.lastMove = Date.now();
    run.progress = next;
    if (message) run.message = message;
    if (stage && stage !== "keep-alive") run.stage = stage;
    if (status) run.status = status;
    paint();
  }

  function close() {
    if (run?.timer) clearInterval(run.timer);
    run = null;
  }

  return { open, update, close };
}
