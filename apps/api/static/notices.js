// Messages: one place that turns any failure into plain words, and draws it.
// A message says what happened, then what to do. The technical text is never
// the first thing a person reads, but it stays one click away.

const escHtml = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const AI_SETUP = { label: "Open AI setup", href: "#/settings/ai" };
const SETTINGS = { label: "Open Settings", href: "#/settings" };
const LOGS = { label: "Open the log", href: "#/logs" };

// code: [title, what to do (empty = use the server's own sentence), action]
const KNOWN = {
  offline: ["TwistClip is not answering", "The app may have been closed. Start it again, then try once more. Keep this page open so you lose nothing."],
  internal: ["That did not finish", "Try again. If it happens again, the log shows why.", LOGS],
  invalid_request: ["Something on this page was not filled in right", "Check the values and try again."],
  source_missing: ["The video file is gone", "It was moved or deleted from this computer. Add the video again."],
  source_required: ["No video yet", "Add a video file or paste a link first."],
  source_empty: ["That file is empty", "Choose another file. The copy may have stopped half way."],
  source_too_short: ["The video is too short", ""],
  source_too_large: ["The video is too big", ""],
  source_too_small: ["The picture is too small", ""],
  source_no_duration: ["This video could not be read", "The file looks damaged. Save it again as MP4 and add it again."],
  no_video_stream: ["There is no picture in that file", "It may be sound only. Choose a video file such as MP4 or MOV."],
  probe_failed: ["This file could not be opened", "Choose a video file such as MP4, MOV or MKV."],
  media_failed: ["The video could not be processed", "Try again. If it fails again, save the video as MP4 and add it again.", LOGS],
  media_timeout: ["This took too long", "Close other heavy apps, or use a shorter video, then try again."],
  render_failed: ["The export did not finish", "Try again, or pick a smaller size.", LOGS],
  ffmpeg_missing: ["The video engine is missing", "Close TwistClip and start it again. It installs the engine when it starts."],
  ffprobe_missing: ["The video engine is missing", "Close TwistClip and start it again. It installs the engine when it starts."],
  binary_missing: ["The video engine is missing", "Close TwistClip and start it again. It installs the engine when it starts."],
  ytdlp_missing: ["The link downloader is missing", "Close TwistClip and start it again, or upload the video file."],
  download_failed: ["The video could not be downloaded", "Check that the link opens in your browser and is not private. You can also download it yourself and upload the file."],
  download_empty: ["The download came back empty", "The site may block downloads. Save the video yourself and upload the file."],
  download_timeout: ["The download took too long", "Check your internet, then try again."],
  media_blocked: ["That site refused the download", "Save the video yourself and upload the file."],
  url_host: ["That link cannot be used", ""],
  url_scheme: ["That link cannot be used", "A link starts with https://"],
  insufficient_storage: ["Your disk is almost full", "Free some space on this computer, then try again.", { label: "Clean up", href: "#/settings" }],
  no_clips: ["There are no clips to export", "Find clips in this video first."],
  no_render: ["Export the clip first", "Only an exported clip can be posted."],
  nothing_to_package: ["Export the clips first", "Then you can put them in one zip or join them."],
  nothing_to_join: ["Export the clips first", "Then you can join them into one video."],
  nothing_left: ["Almost everything is cut", "Bring some words back in Script, then try again."],
  empty_keep: ["Nothing was left after removing the pauses", "Turn off “remove pauses” and try again."],
  not_enough_speech: ["Not enough talking in this video", ""],
  not_media: ["That is not a video or sound file", "Choose a file such as MP4, MOV or MP3."],
  motion_not_ready: ["Moving graphics need one download", "In the editor, open Motion and press Get moving graphics. Then export again."],
  motion_failed: ["A moving graphic could not be drawn", "Try the export again. If it happens again, remove the graphic you added last.", LOGS],
  motion_install_failed: ["The download did not finish", ""],
  captions_unavailable: ["Captions could not be made", "This clip has no words. Check that the video has clear speech."],
  preview_failed: ["The preview could not be made", "You can still export this clip."],
  project_busy: ["Still working on this project", "Wait until it is done, then try again."],
  network_error: ["No connection", "Check your internet, then try again."],
  bad_key: ["That key was not accepted", "Copy the key again and save it in AI setup.", AI_SETUP],
  llm_no_key: ["No AI model is ready", "Add a free one and try again.", AI_SETUP],
  llm_not_configured: ["No AI model is ready", "Add a free one and try again.", AI_SETUP],
  llm_all_failed: ["No AI model answered", "", AI_SETUP],
  translate_no_key: ["Translating needs an AI model", "Add a free one and try again.", AI_SETUP],
  translate_failed: ["The translation did not work", "The free AI may be busy. Wait a minute and try again."],
  ideas_bad_answer: ["The AI gave an answer we could not use", "Press Write new ones again."],
  post_text_bad_answer: ["The AI gave an answer we could not use", "Press Write again."],
  no_pollinations_key: ["No Pollinations key is saved", "This computer needs it for the voice.", AI_SETUP],
  no_picture_key: ["No AI can draw pictures yet", "Add one in AI setup. Start with Pollinations.", AI_SETUP],
  picture_key: ["The key did not work for pictures", "", AI_SETUP],
  picture_credit: ["The picture AI has nothing left to draw with", "Add a second one, and it takes over.", AI_SETUP],
  picture_busy: ["The picture AI is busy", "Wait a minute, then try again."],
  picture_refused: ["The AI did not want to draw this", "Describe the picture in other words."],
  picture_failed: ["No picture AI could draw this", "", AI_SETUP],
  pollinations_rate_limited: ["Too many pictures at once", "Wait a minute, then try again."],
  no_account_connected: ["Posting is not set up", "Connect YouTube or TikTok first.", { label: "Connect an account", href: "#/social" }],
  dub_unavailable: ["The voice of this computer is not available", ""],
};

const TECHNICAL = /Traceback|validation error|pydantic|[A-Z][A-Za-z]+(Error|Exception)\b|errno|exit(ed)? (code|with)|https?:\/\/errors\.|\bNoneType\b|^\d{3} /i;

/** Any error, server answer or plain sentence, as { title, help, action, detail }. */
export function explain(input) {
  if (typeof input === "string") {
    if (!TECHNICAL.test(input)) return { title: input, help: "", action: null, detail: "" };
    input = { code: "internal", message: input };
  }
  const code = String(input?.code || "");
  const message = String(input?.message || "").trim();
  const technical = TECHNICAL.test(message);
  const known = KNOWN[code];
  const extra = typeof input?.detail === "string" ? input.detail : "";
  if (known) {
    const help = known[1] || (technical ? "" : message);
    // Keep the server's sentence when it says more than ours does.
    const detail = extra || (message && message !== help ? message : "");
    return { title: known[0], help, action: known[2] || null, detail };
  }
  if (!message || technical) return { title: KNOWN.internal[0], help: KNOWN.internal[1], action: LOGS, detail: extra || message };
  // "Export the clips first, then package them." reads best as it is.
  return { title: message, help: "", action: null, detail: extra };
}

const ICON = {
  bad: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.2M12 16.2v.1"/></svg>',
  ok: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8.2 12.3 2.6 2.6 5-5.4"/></svg>',
  busy: '<span class="spinner"></span>',
  close: '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>',
};

const detailBlock = (text) => (text ? `<details class="nt-more"><summary>Show details</summary><pre>${escHtml(String(text).slice(0, 4000))}</pre></details>` : "");
const actionLink = (a) => (a ? `<a class="nt-act" href="${escHtml(a.href)}">${escHtml(a.label)}</a>` : "");

export function toast(input, bad = false) {
  const root = document.getElementById("toasts");
  if (!root) return;
  const said = bad ? explain(input) : { title: String(input?.message || input || ""), help: "", action: null, detail: "" };
  if (!said.title) return;
  const key = `${bad ? "bad" : "ok"}|${said.title}|${said.help}`;
  // The same message twice is one message, not a pile.
  for (const old of root.children) if (old.dataset.key === key) old.remove();
  // It worked, so the app is answering again.
  if (!bad) for (const old of [...root.children]) if (old.dataset.key.startsWith(`bad|${KNOWN.offline[0]}`)) old.remove();
  while (root.children.length >= 4) root.firstElementChild.remove();
  const busy = !bad && /…$/.test(said.title);
  const node = document.createElement("div");
  node.className = `notice ${bad ? "bad" : busy ? "busy" : "ok"}`;
  node.dataset.key = key;
  if (bad) node.setAttribute("role", "alert");
  node.innerHTML = `<span class="nt-ic">${bad ? ICON.bad : busy ? ICON.busy : ICON.ok}</span>
    <div class="nt-body"><b>${escHtml(said.title)}</b>${said.help ? `<p>${escHtml(said.help)}</p>` : ""}${actionLink(said.action)}${bad ? detailBlock(said.detail) : ""}</div>
    <button class="nt-x" type="button" aria-label="Close message">${ICON.close}</button>`;
  root.appendChild(node);
  const close = () => {
    node.classList.add("gone");
    setTimeout(() => node.remove(), 180);
  };
  node.querySelector(".nt-x").addEventListener("click", close);
  node.querySelector(".nt-act")?.addEventListener("click", close);
  // The clock stops while someone is reading.
  let timer = null;
  const wait = () => { clearTimeout(timer); timer = setTimeout(close, bad ? 10000 : 3800); };
  node.addEventListener("mouseenter", () => clearTimeout(timer));
  node.addEventListener("mouseleave", wait);
  node.addEventListener("focusin", () => clearTimeout(timer));
  node.addEventListener("focusout", wait);
  wait();
}

/** The same message as a card inside a page. `buttons` is ready-made HTML. */
export function errorCard(input, buttons = "") {
  const said = explain(input);
  return `<section class="errcard" role="alert">
    <span class="nt-ic">${ICON.bad}</span>
    <div class="nt-body"><b>${escHtml(said.title)}</b>${said.help ? `<p>${escHtml(said.help)}</p>` : ""}
      <div class="errcard-acts">${buttons}${actionLink(said.action)}</div>${detailBlock(said.detail)}</div>
  </section>`;
}
