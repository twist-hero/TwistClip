// What the Faceless page looks like. The choices, saving and rendering live in
// app.js; everything here turns that state into the page.

export const IMAGE_RATIOS = [
  { id: "9:16", label: "Tall", w: 1080, h: 1920 },
  { id: "1:1", label: "Square", w: 1024, h: 1024 },
  { id: "16:9", label: "Wide", w: 1920, h: 1080 },
];

export const IMAGE_IDEAS = [
  { label: "Neon silhouette", prompt: "faceless person silhouette walking through a neon-lit rainy city street at night, cinematic, no face, high quality" },
  { label: "Dark workspace", prompt: "faceless creator seen from behind at a desk with glowing screens in a dark room, moody cinematic lighting, no face" },
  { label: "Hands and laptop", prompt: "close-up of hands typing on a laptop in a dark cafe, warm bokeh lights, faceless, cinematic" },
  { label: "Abstract backdrop", prompt: "abstract dark gradient background with floating golden particles, minimal, premium, vertical video backdrop" },
  { label: "Sunset rooftop", prompt: "person standing on a rooftop at sunset seen from behind, city skyline, cinematic, faceless, no face" },
];

const STEPS = ["Topic", "Voice", "Music", "Look", "Captions", "Motion", "Finish"];
const STAGES = [
  ["script", "Writing the story"], ["visuals", "Drawing the scenes"], ["voice", "Recording the voice"], ["scenes", "Moving the pictures"],
  ["captions", "Adding captions"], ["soundtrack", "Making the music"], ["assemble", "Putting it all together"],
];
const ENDS = { queued: "Waiting to start", done: "Finished", failed: "Stopped", cancelled: "Cancelled" };
const SHAPES = { "9:16": ["Tall", "TikTok, Reels and Shorts"], "1:1": ["Square", "Instagram and Facebook feeds"], "16:9": ["Wide", "YouTube and websites"] };

// Letter colour, colour of the word being said, and the class that shapes it.
const CAPTIONS = {
  "lime-pop": ["#fff", "#B6FF3B", ""], punch: ["#FFE45C", "#FF3B30", "big"], impact: ["#fff", "#FFD400", "huge"], neon: ["#00FFCC", "#FF00FF", "glow"],
  karaoke: ["#fff", "#FFB300", "fill"], clean: ["#fff", "#fff", "small"],
};
// How each voice sounds, as a line: height is depth, waves are pitch.
const VOICES = { nova: [9, 5], alloy: [7, 4], echo: [9, 3], onyx: [13, 2], fable: [12, 5], shimmer: [6, 9] };

export const jobActive = (job) => Boolean(job && ["queued", "running"].includes(job.status || "queued"));

export function createFacelessView({ state, esc, ic, mmss, mb, ago }) {
  const pc = () => (state.me?.phone ? "your computer" : "this computer");
  const find = (list, id) => (list || []).find((item) => item.id === id) || {};
  let ticker = null;

  const stageLabel = (stage, status) => ENDS[status === "running" ? "" : status] || (STAGES.find(([id]) => id === stage) || [])[1] || ENDS[stage] || "Working";
  const canDraw = (st) => Boolean(st.ready?.pictures?.length);
  /** Who draws and speaks, so nobody is surprised by whose account is used. */
  function helpers(st) {
    const [first, second] = st.ready.pictures;
    return `${first} draws the pictures${second ? `, and ${second} takes over if it cannot` : ""}. ${{ windows: "Windows", mac: "Your Mac" }[st.ready.voice] || "Pollinations"} speaks the voice.`;
  }
  const canCreate = (st) => Boolean((st.spec?.topic || "").trim()) && canDraw(st) && st.ready?.ffmpeg !== false && !st.busy && !jobActive(st.activeJob);
  const soundKey = (spec) => (spec?.soundtrack === "custom" ? `custom:${spec.soundtrack_file || ""}` : spec?.soundtrack || "");
  const lookImage = (st) => find(st.catalog?.looks, st.spec.look).preview || `/static/faceless-looks/${st.spec.look}.jpg`;
  const musicName = (st) => (st.spec.soundtrack === "custom" ? st.spec.soundtrack_name || "My music" : find(st.catalog?.soundtracks, st.spec.soundtrack).label || "No music");
  const lengthSays = (s) => (s >= 60 ? `${s / 60} minute${s > 60 ? "s" : ""}` : `${s} seconds`);

  // What was chosen in each step, shown on the step bar.
  function choices(st) {
    const { spec, catalog: cat } = st;
    const extras = (spec.extras || []).map((id) => find(cat?.extras, id).label).filter(Boolean);
    return [
      (spec.topic || "").trim() || "Nothing yet",
      `${find(cat?.voices, spec.voice).label || spec.voice}, ${find(cat?.languages, spec.language).label || spec.language}`,
      musicName(st),
      find(cat?.looks, spec.look).label || spec.look,
      find(cat?.caption_styles, spec.caption_style).label || spec.caption_style,
      `${(SHAPES[spec.ratio] || SHAPES["9:16"])[0]}, ${extras.length ? extras.join(", ").toLowerCase() : "still pictures"}`,
      { draft: "Save here", now: "Post when ready", schedule: "Post later" }[spec.schedule_mode] || "Save here",
    ];
  }

  function stepBar(st) {
    const at = Number(st.step) || 0;
    const topic = Boolean((st.spec.topic || "").trim());
    const said = choices(st);
    return `<nav aria-label="Steps"><ol class="fv-steps">${STEPS.map((name, i) => `<li class="${i < at && (i > 0 || topic) ? "done" : ""}">
      <button type="button" data-action="faceless-step" data-step="${i}" ${i === at ? `aria-current="step"` : ""}><b>${name}</b><span data-fv-said="${i}">${esc(said[i])}</span></button></li>`).join("")}</ol></nav>`;
  }

  // ---- the seven steps -----------------------------------------------------

  const set = (field, value, on, body, cls = "") => `<button type="button" class="fv-pick ${cls}" data-action="faceless-set" data-field="${field}" data-value="${esc(value)}" aria-pressed="${Boolean(on)}">${body}</button>`;
  const head = (title, text) => `<h2 tabindex="-1">${title}</h2><p class="fv-lead">${text}</p>`;

  // ---- ideas for a topic ---------------------------------------------------

  const PAGE = 6;
  const same = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();
  const orders = {};

  function shuffle(list) {
    const out = [...list];
    for (let i = out.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [out[i], out[j]] = [out[j], out[i]];
    }
    return out;
  }

  /** The ready ideas of a kind, in an order that stays the same until the page is opened again. */
  function order(st, kind) {
    const kinds = st.catalog?.idea_kinds || [];
    if (!kinds.length) return [];
    // A mix takes one of each kind in turn, so a page never shows only one sort.
    orders[kind] ||= kind === "mix"
      ? kinds[0].ideas.flatMap((_, i) => shuffle(kinds.map((k) => order(st, k.id)[i]).filter(Boolean)))
      : shuffle(find(kinds, kind).ideas || []);
    return orders[kind];
  }

  /** What is on the screen: ideas from the AI, or the next few from the list that were not made yet. */
  function ideas(st) {
    const kind = st.ideaKind || "mix";
    if (st.ideasNew?.kind === kind) return st.ideasNew.items;
    const made = (st.videos || []).map((v) => v.spec?.topic || "");
    const left = order(st, kind).filter((idea) => !made.some((m) => same(m, idea)));
    const from = left.length ? ((st.ideaPage || 0) * PAGE) % left.length : 0;
    return [...left.slice(from), ...left.slice(0, from)].slice(0, PAGE);
  }

  /** The words the person typed. A picked idea is not their own subject, but the one it was written about still is. */
  function ownTopic(st) {
    const topic = (st.spec.topic || "").trim();
    if ((st.ideasNew?.items || []).some((idea) => same(idea, topic))) return st.ideasNew.about;
    const ready = (st.catalog?.idea_kinds || []).flatMap((k) => k.ideas);
    return [...ready, st.ideaPicked || ""].some((idea) => same(idea, topic)) ? "" : topic;
  }

  function ideasHtml(st) {
    const kind = st.ideaKind || "mix";
    const kinds = [{ id: "mix", label: "All" }, ...(st.catalog?.idea_kinds || [])];
    const own = ownTopic(st);
    return `<h3 id="fv-need-t">Need an idea?</h3>
      <div class="fv-kinds" role="group" aria-label="Kind of idea">${kinds.map((k) => `<button type="button" data-action="faceless-idea-kind" data-value="${esc(k.id)}" aria-pressed="${k.id === kind}">${esc(k.label)}</button>`).join("")}</div>
      <div class="fv-ideas" aria-live="polite" aria-busy="${Boolean(st.ideasBusy)}">${ideas(st).map((idea) => `<button type="button" data-action="faceless-idea-pick" data-value="${esc(idea)}" aria-pressed="${same(idea, st.spec.topic || "")}">${esc(idea)}</button>`).join("")}</div>
      <div class="fv-more-ideas"><button type="button" class="fv-btn" data-action="faceless-idea-more">${ic("refresh", 16)}Other ideas</button>
        <button type="button" class="fv-btn" data-action="faceless-idea-write" ${st.ideasBusy ? "disabled" : ""}>${ic("sparkles", 16)}${st.ideasBusy ? "Thinking of ideas" : "Write new ones with AI"}</button>
        <p id="fv-need-own">${ownSays(own)}</p></div>`;
  }

  const ownSays = (own) => own ? `The AI uses your words: ${esc(own.length > 60 ? `${own.slice(0, 60).trim()}...` : own)}` : "Type a subject above and the AI writes ideas about it.";

  function topicStep(st) {
    const { spec, catalog: cat } = st;
    const topic = spec.topic || "";
    return `${head("What is the video about?", "One clear idea is enough. It becomes the story, the pictures and the title.")}
      <label class="sr" for="fl-topic">Video topic</label>
      <textarea id="fl-topic" class="fv-topic" rows="3" maxlength="400" placeholder="Why the ocean is still a mystery">${esc(topic)}</textarea>
      <div class="fv-count" id="fl-topic-count">${topic.length}/400</div>
      <section id="fv-need" class="fv-need" aria-labelledby="fv-need-t">${ideasHtml(st)}</section>
      <div class="fv-pair">
        <div><h3>Length</h3><div class="fv-row">${[30, 60, 120].map((n) => set("target_duration", n, Number(spec.target_duration) === n, n >= 60 ? `${n / 60} min` : `${n} sec`)).join("")}</div></div>
        <div><h3>Scenes</h3><div class="fv-row">${(cat?.scene_counts || [3, 4, 5, 6]).map((n) => set("scenes", n, Number(spec.scenes) === Number(n), esc(n))).join("")}</div></div>
      </div>`;
  }

  function voiceLine(id) {
    const [tall, waves] = VOICES[id] || [8, 4];
    const points = Array.from({ length: 61 }, (_, i) => `${i * 2},${(16 + Math.sin((i / 60) * Math.PI * 2 * waves) * tall * Math.sin((i / 60) * Math.PI)).toFixed(1)}`);
    return `<svg viewBox="0 0 120 32" aria-hidden="true"><polyline points="${points.join(" ")}"/></svg>`;
  }

  function voiceStep(st) {
    const { spec, catalog: cat } = st;
    return `${head("Who tells the story?", "The voice reads every scene, and the captions follow it word by word.")}
      <div class="fv-voices">${(cat?.voices || []).map((v) => set("voice", v.id, spec.voice === v.id, `${voiceLine(v.id)}<b>${esc(v.label)}</b><span>${esc(v.desc)}</span>`)).join("")}</div>
      <label class="fv-field" for="fl-language"><h3>Language</h3>
        <select id="fl-language">${(cat?.languages || []).map((l) => `<option value="${esc(l.id)}" ${spec.language === l.id ? "selected" : ""}>${esc(l.label)}</option>`).join("")}</select></label>`;
  }

  function track(st, id, name, says) {
    const key = id === "custom" ? soundKey({ soundtrack: "custom", soundtrack_file: st.spec.soundtrack_file }) : id;
    const playing = Boolean(st.soundPreview?.audio && !st.soundPreview.audio.paused && st.soundPreview.mood === key);
    const play = id === "none" ? `<span class="fv-play" aria-hidden="true"></span>`
      : `<button type="button" class="fv-play ${playing ? "on" : ""}" data-action="faceless-sound-preview" data-value="${esc(id)}" aria-label="${playing ? "Stop" : "Play"} ${esc(name)}">${playing ? "<i></i><i></i><i></i>" : ic("play", 15)}</button>`;
    return `<li>${play}${set("soundtrack", id, st.spec.soundtrack === id, `<b>${esc(name)}</b><span>${esc(says)}</span>`)}</li>`;
  }

  function musicStep(st) {
    const groups = new Map();
    (st.catalog?.soundtracks || []).filter((s) => s.id !== "none").forEach((s) => {
      const [group, ...rest] = s.desc.split(" · ");
      groups.set(group, [...(groups.get(group) || []), { ...s, says: (rest.join(", ") || s.desc).replace(/^./, (c) => c.toUpperCase()) }]);
    });
    return `${head("Pick the music", "Press play to listen. TwistClip plays its own tune in the mood of each title and keeps it quiet under the voice.")}
      <ul class="fv-tracks">${track(st, "none", "No music", "Only the voice")}
        ${st.spec.soundtrack_file ? track(st, "custom", st.spec.soundtrack_name || "My music", "Your own file") : ""}</ul>
      <div class="fv-own"><input id="fl-music-file" type="file" accept=".mp3,.wav,.m4a,.aac,.ogg,.flac,audio/*" hidden>
        <button type="button" class="fv-btn" data-action="faceless-music-pick">${ic("upload", 16)}${st.spec.soundtrack_file ? "Use a different file" : "Use my own music"}</button>
        <span>MP3, WAV, M4A, AAC, OGG or FLAC</span></div>
      <div class="fv-moods">${[...groups].map(([name, list]) => `<section><h3>${esc(name)}</h3><ul class="fv-tracks">${list.map((s) => track(st, s.id, s.label, s.says)).join("")}</ul></section>`).join("")}</div>`;
  }

  function lookStep(st) {
    return `${head("How should it look?", "Every scene is drawn in this style.")}
      <div class="fv-looks">${(st.catalog?.looks || []).map((l) => set("look", l.id, st.spec.look === l.id, `<img src="${esc(l.preview)}" alt="" loading="lazy"><b>${esc(l.label)}</b><span>${esc(l.desc)}</span>`)).join("")}</div>`;
  }

  // One caption, with the word being said in its own colour.
  function captionHtml(style, words, now) {
    const [ink, hot, cls] = CAPTIONS[style] || CAPTIONS["lime-pop"];
    return `<span class="fv-cap ${cls}">${words.map((w, i) => `<span style="color:${i === now || (style === "karaoke" && i < now) ? hot : ink}">${esc(w)}</span>`).join(" ")}</span>`;
  }
  function wordsAtOnce(st) {
    const template = find(st.catalog?.caption_styles, st.spec.caption_style).template;
    return Math.max(1, Math.min(6, find(state.caps?.caption_templates, template).words || 3));
  }

  function captionStep(st) {
    const sample = { impact: ["Look"], clean: ["Easy", "to", "read"], karaoke: ["Sing", "it", "with", "me"] };
    return `${head("How should the captions look?", "They are part of the picture, so they show up everywhere you post.")}
      <div class="fv-caps">${(st.catalog?.caption_styles || []).map((c) => set("caption_style", c.id, st.spec.caption_style === c.id,
        `<span class="fv-capbox"><img src="${esc(lookImage(st))}" alt="">${c.id === "none" ? "" : captionHtml(c.id, sample[c.id] || ["Watch", "this"], 1 - (c.id === "impact"))}</span><b>${esc(c.label)}</b><span>${esc(c.desc)}</span>`)).join("")}</div>`;
  }

  function motionStep(st) {
    const { spec, catalog: cat } = st;
    const says = { "zoom-pan": "A slow move into every scene", "animated-scenes": "The picture floats and breathes", "shake-glitch": "Short shakes and colour glitches" };
    return `${head("Bring the pictures to life", "Choose as many as you like, or none for a calm video.")}
      <div class="fv-moves">${(cat?.extras || []).map((x) => `<button type="button" class="fv-pick" data-action="faceless-toggle-extra" data-value="${esc(x.id)}" aria-pressed="${(spec.extras || []).includes(x.id)}">
        <span class="fv-demo ${esc(x.id)}"><img src="${esc(lookImage(st))}" alt=""></span><b>${esc(x.label.replace("&", "and"))}</b><span>${esc(says[x.id] || x.desc)}</span></button>`).join("")}</div>
      <h3>Shape</h3>
      <div class="fv-shapes">${(cat?.ratios || []).map((r) => {
        const [name, where] = SHAPES[r.id] || [r.label, ""];
        return set("ratio", r.id, spec.ratio === r.id, `<i style="aspect-ratio:${r.w}/${r.h}"></i><span class="fv-shape"><b>${name}</b><span>${where}</span><span>${r.w} by ${r.h}</span></span>`);
      }).join("")}</div>`;
  }

  function accounts(st) {
    if (!st.social?.available) return `<p class="fv-note">No account is connected yet. Without one the video is saved here and you can post it yourself. <a href="#/social">Connect YouTube or TikTok</a></p>`;
    if (st.integrationsLoading || (!st.integrationsLoaded && !st.integrationsError)) return `<p class="fv-note"><span class="spinner"></span>Looking for your accounts</p>`;
    if (st.integrationsError) return `<p class="fv-note bad">${esc(st.integrationsError)}</p>`;
    if (!st.integrations?.length) return `<p class="fv-note">No accounts yet. <a href="#/social">Connect one</a>, then come back.</p>`;
    const on = st.spec.integration_ids || [];
    return `<h3>Post to</h3><div class="fv-list">${st.integrations.slice(0, 10).map((it) => `<button type="button" class="fv-pick" data-action="faceless-toggle-integration" data-value="${esc(it.id)}" aria-pressed="${on.includes(it.id)}"><b>${esc(it.name || it.id)}</b><span>${esc(it.type || "Social account")}</span></button>`).join("")}</div>
      <p class="fv-note">Choose none to only save it here.${st.integrations.some((i) => i.direct && i.type === "tiktok") ? " A TikTok video goes to your TikTok inbox as soon as it is made, and you press Post there." : ""}</p>`;
  }

  function finishStep(st) {
    const { spec } = st;
    const mode = spec.schedule_mode || "draft";
    const modes = [["draft", "Save it here", "Watch it first, then download or post it"], ["now", "Post it when it is ready", "Goes to your accounts by itself"], ["schedule", "Post it later", "Made now, posted at the time you choose"]];
    return `${head("Name it and finish", "Leave the name empty and TwistClip will make one from the topic.")}
      <label class="fv-field" for="fl-name"><h3>Name</h3>
        <input id="fl-name" type="text" maxlength="80" value="${esc(spec.name || "")}" placeholder="${esc((spec.topic || "").slice(0, 60) || "Made from the topic")}"></label>
      ${state.me?.phone ? `<p class="fv-note">The video is saved on your computer. You can watch it and save it from here.</p>` : `<h3>When the video is ready</h3>
      <div class="fv-list">${modes.map(([id, name, says]) => set("schedule_mode", id, mode === id, `<b>${name}</b><span>${says}</span>`)).join("")}</div>
      ${mode === "schedule" ? `<label class="fv-field" for="fl-schedule-at"><h3>Date and time</h3><input id="fl-schedule-at" type="datetime-local" value="${esc(spec.schedule_at || "")}"></label>` : ""}
      ${mode === "draft" ? "" : accounts(st)}`}`;
  }

  const stepHtml = (st, i) => [topicStep, voiceStep, musicStep, lookStep, captionStep, motionStep, finishStep][i](st);

  // ---- the live preview ----------------------------------------------------

  function planSays(st) {
    const { spec } = st;
    const n = Number(spec.scenes) || 4;
    const total = Number(spec.target_duration) || 30;
    return `${lengthSays(total)}, ${n} scenes of about ${Math.round(total / n)} seconds each`;
  }

  function makeButton(st) {
    if (!canDraw(st)) {
      return `<a class="fv-make" href="#/settings/ai/pictures">Add an AI that draws</a><p>You can choose everything now. The pictures need an AI with your own key. Start with Pollinations.</p>`;
    }
    const busy = st.busy || jobActive(st.activeJob);
    const topic = (st.spec.topic || "").trim();
    return `<button type="button" class="fv-make" data-action="faceless-create" ${canCreate(st) ? "" : "disabled"}>${busy ? "Making your video" : "Make the video"}</button>
      <p>${st.ready.ffmpeg === false ? "ffmpeg is missing on this computer, so videos cannot be made yet." : busy ? "" : topic ? esc(helpers(st)) : "Write a topic to start."}</p>`;
  }

  function previewHtml(st) {
    const { spec } = st;
    const n = Number(spec.scenes) || 4;
    const shape = { "1:1": "1/1", "16:9": "16/9" }[spec.ratio] || "9/16";
    return `
      <figure class="fv-phone" style="aspect-ratio:${shape}" data-shape="${esc(spec.ratio)}" aria-label="A preview of your choices">
        <span class="fv-scene ${(spec.extras || []).map(esc).join(" ")}" id="fv-scene"><img src="${esc(lookImage(st))}" alt=""></span>
        <span class="fv-bars" aria-hidden="true">${"<i><b></b></i>".repeat(n)}</span>
        <span class="fv-live" id="fv-live" aria-hidden="true"></span>
      </figure>
      <div class="fv-plan" id="fv-plan"><p>${planSays(st)}</p>${makeButton(st)}</div>`;
  }

  // Plays the preview: words appear at speaking speed and the scene changes.
  function play(getState) {
    clearInterval(ticker);
    let at = 0;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const draw = () => {
      const box = document.getElementById("fv-live");
      if (!box) { clearInterval(ticker); return; }
      const st = getState();
      const words = ((st.spec.topic || "").trim() || "Your story is written read aloud and captioned like this").split(/\s+/).slice(0, 24);
      const size = wordsAtOnce(st);
      const now = at % words.length;
      const from = Math.floor(now / size) * size;
      box.innerHTML = st.spec.caption_style === "none" ? "" : captionHtml(st.spec.caption_style, words.slice(from, from + size), now - from);
      const bars = [...document.querySelectorAll(".fv-bars b")];
      const pos = (at % (bars.length * 7)) / 7;
      bars.forEach((b, i) => { b.style.width = `${Math.max(0, Math.min(1, pos + 1 / 7 - i)) * 100}%`; });
      document.getElementById("fv-scene").dataset.n = String(Math.floor(pos) % 4);
      at += 1;
    };
    draw();
    if (!still) ticker = setInterval(draw, 360);
  }

  // Typing changes only the words that depend on it, so nothing flickers.
  function touch(st) {
    const plan = document.getElementById("fv-plan");
    if (plan) plan.innerHTML = `<p>${planSays(st)}</p>${makeButton(st)}`;
    const own = document.getElementById("fv-need-own");
    if (own) own.innerHTML = ownSays(ownTopic(st));
    choices(st).forEach((said, i) => {
      const el = document.querySelector(`[data-fv-said="${i}"]`);
      if (el) el.textContent = said;
    });
  }

  // ---- making it, and what came out ----------------------------------------

  function progressHtml(st) {
    const job = st.activeJob;
    if (!job || job.status === "done") return "";
    const pct = Math.max(0, Math.min(100, Math.round((Number(job.progress) || 0) * 100)));
    if (job.status === "failed" || job.status === "cancelled") {
      return `<div class="fv-work bad" role="alert"><b>${job.status === "failed" ? "The video could not be made" : "The video was cancelled"}</b><p>${esc(job.message || "It stopped before it was finished.")}</p></div>`;
    }
    const at = STAGES.findIndex(([id]) => id === job.stage);
    return `<div class="fv-work" role="status">
      <strong>${pct}%</strong>
      <div><b>${esc(stageLabel(job.stage, job.status))}</b><p id="faceless-progress-msg">${esc(job.message || "Waiting to start")}</p></div>
      <ol>${STAGES.map(([, name], i) => `<li class="${i < at ? "done" : i === at ? "now" : ""}"><span class="sr">${name}</span></li>`).join("")}</ol>
      <p class="fv-stay">You can use the rest of TwistClip while this runs.</p>
    </div>`;
  }

  function videoJob(v, st) {
    const job = v.job || {};
    const watching = st.activeJob && st.activeJob.id === job.id ? st.activeJob : null;
    const running = watching ? jobActive(watching) : jobActive(job) && jobActive(v);
    return { job: watching || job, running, failed: !running && (v.status === "failed" || job.status === "failed" || watching?.status === "failed") };
  }

  function resultHtml(st) {
    const videos = st.videos || [];
    const v = videos.find((x) => x.id === st.activeVideoId) || videos[0];
    if (!v) return "";
    const { job, running, failed } = videoJob(v, st);
    if (running) return "";
    const result = v.result || {};
    const title = v.title || result.title || v.topic || "Faceless video";
    const again = `<button type="button" class="fv-btn" data-action="faceless-new">Start a new one</button>`;
    if (failed) {
      return `<div class="fv-work bad"><b>${esc(title)} was not finished</b><p>${esc(result.error || job.message || "It stopped before it was finished.")}</p>
        <div class="fv-acts"><button type="button" class="fv-btn" data-action="faceless-regenerate" data-id="${esc(v.id)}">Try again</button>${again}</div></div>`;
    }
    if (!v.present || !v.url) return `<div class="fv-work bad"><b>The file of ${esc(title)} is gone</b><p>It was deleted from this computer. You can make it again.</p><div class="fv-acts"><button type="button" class="fv-btn" data-action="faceless-regenerate" data-id="${esc(v.id)}">Make it again</button>${again}</div></div>`;
    const scenes = Array.isArray(result.scenes) ? result.scenes : [];
    const sched = result.schedule || {};
    const poster = result.poster_url || scenes[0]?.image_url || "";
    const fact = (name, value) => (value ? `<div><dt>${name}</dt><dd>${esc(value)}</dd></div>` : "");
    const where = sched.posted ? sched.note || "Posted."
      : sched.error ? `Saved here, but not posted: ${sched.error}`
      : sched.note || (sched.mode === "schedule" && sched.at ? `Will be posted on ${new Date(sched.at).toLocaleString()}.` : `Saved on ${pc()}.`);
    return `<div class="fv-out">
      <video controls playsinline preload="metadata" ${poster ? `poster="${esc(poster)}"` : ""} src="${esc(v.url)}"></video>
      <div>
        <h2>${esc(title)}</h2>
        <p class="fv-lead">${esc(where)}</p>
        <dl>${fact("Length", mmss(result.duration_ms || 0))}${fact("Size", `${result.width || 0} by ${result.height || 0}`)}${fact("File", mb(v.bytes || result.bytes || 0))}
          ${fact("Look", result.look?.label || find(st.catalog?.looks, v.spec?.look).label)}${fact("Voice", result.voice?.label || find(st.catalog?.voices, v.spec?.voice).label)}</dl>
        <div class="fv-acts"><a class="fv-make" href="${esc(v.url)}" download>Download</a>
          <button type="button" class="fv-btn" data-action="faceless-regenerate" data-id="${esc(v.id)}">Make it again</button>${again}</div>
        ${scenes.length ? `<details class="fv-script"><summary>Read the story, ${scenes.length} scenes</summary><ol>${scenes.map((s) => `<li>${s.image_url ? `<img src="${esc(s.image_url)}" alt="" loading="lazy">` : ""}<span><time>${mmss(Number(s.start_ms) || 0)}</time>${esc(s.narration || "")}</span></li>`).join("")}</ol></details>` : ""}
      </div></div>`;
  }

  function videosHtml(st) {
    const videos = st.videos || [];
    return videos.map((v) => {
      const result = v.result || {};
      const { job, running, failed } = videoJob(v, st);
      const poster = result.poster_url || result.scenes?.[0]?.image_url || "";
      const pct = Math.max(4, Math.round((Number(job.progress) || 0) * 100));
      const title = v.title || v.topic || "Faceless video";
      const says = running ? "Being made" : failed ? "Not finished" : !v.present ? "File is gone" : mmss(result.duration_ms || 0);
      return `<li class="${v.id === st.activeVideoId ? "on" : ""}">
        <button type="button" class="fv-poster" data-action="faceless-open" data-id="${esc(v.id)}" aria-label="Open ${esc(title)}">
          ${poster ? `<img src="${esc(poster)}" alt="" loading="lazy">` : ic(running ? "pulse" : "play", 22)}
          ${running ? `<span class="hm-bar"><span data-fl-job-bar="${esc(job.id)}" style="width:${pct}%"></span></span>` : ""}</button>
        <b>${esc(title)}</b>
        <span class="fv-vmeta ${failed ? "bad" : ""}">${says}, ${esc(ago(v.created_at))}</span>
        <span class="fv-vacts">${v.present && v.url ? `<a href="${esc(v.url)}" download aria-label="Download ${esc(title)}">${ic("download", 16)}</a>` : ""}
          <button type="button" data-action="faceless-delete" data-id="${esc(v.id)}" aria-label="Delete ${esc(title)}" ${running ? "disabled" : ""}>${ic("trash", 16)}</button></span></li>`;
    }).join("");
  }

  // ---- a single picture ----------------------------------------------------

  function imagePreviewHtml(item) {
    if (!item) return `<div class="fv-blank">${ic("sparkles", 26)}<b>Your picture shows up here</b></div>`;
    return `<img src="${esc(item.url)}" alt="${esc(item.prompt || "The picture you made")}">
      <div class="fv-acts"><a class="fv-btn" href="${esc(item.url)}" download="${esc(item.filename)}">${ic("download", 16)}Download</a>
        <a class="fv-btn" href="${esc(item.url)}" target="_blank" rel="noopener">Open full size</a>
        ${item.width ? `<span>${esc(item.width)} by ${esc(item.height)}</span>` : ""}</div>`;
  }
  function galleryHtml(images, current) {
    return images.map((it) => `<button type="button" class="faceless-thumb ${current?.filename === it.filename ? "on" : ""}" data-action="faceless-pick" data-filename="${esc(it.filename)}" aria-label="Show ${esc(it.prompt || it.filename)}"><img src="${esc(it.url)}" alt="" loading="lazy"></button>`).join("");
  }

  function imageTab(st) {
    const img = st.image;
    const key = canDraw(st);
    return `<div class="fv-image">
      <div>
        <h2>Describe the picture</h2>
        <label class="sr" for="faceless-studio-prompt">Picture description</label>
        <textarea id="faceless-studio-prompt" class="fv-topic" rows="4">${esc(img.prompt)}</textarea>
        <h3>Need an idea?</h3>
        <div class="fv-ideas">${IMAGE_IDEAS.map((idea, i) => `<button type="button" data-action="faceless-idea" data-idea="${i}">${esc(idea.label)}</button>`).join("")}</div>
        <h3>Shape</h3>
        <div class="fv-row">${IMAGE_RATIOS.map((r) => `<button type="button" class="fv-pick" data-action="faceless-ratio" data-ratio="${r.id}" aria-pressed="${img.ratio === r.id}">${r.label}</button>`).join("")}</div>
        ${st.ready?.pictures?.includes("Pollinations") ? `<details class="fv-more"><summary>Pollinations model</summary><label class="sr" for="faceless-studio-model">Picture model</label>
          <input id="faceless-studio-model" value="${esc(img.model)}" placeholder="flux" spellcheck="false"></details>` : ""}
        ${key ? `<button class="fv-make" type="button" data-action="faceless-studio-generate" ${img.busy ? "disabled" : ""}>Make the picture</button>` : `<a class="fv-make" href="#/settings/ai/pictures">Add an AI that draws</a>`}
        <p id="faceless-studio-msg" class="fv-note ${img.error ? "bad" : ""}" role="status">${img.error ? esc(img.error) : key ? `Pictures are saved on ${pc()}.` : "This needs an AI with your own key. Start with Pollinations."}</p>
      </div>
      <div>
        <div class="fv-shot" id="faceless-studio-preview">${imagePreviewHtml(img.current)}</div>
        <div class="fv-thumbs" id="faceless-studio-gallery">${galleryHtml(img.images || [], img.current)}</div>
      </div>
    </div>`;
  }

  function viewHtml(st) {
    const image = st.tab === "image";
    const at = Math.max(0, Math.min(6, Number(st.step) || 0));
    const busy = Boolean(st.busy || jobActive(st.activeJob));
    const result = image ? "" : resultHtml(st);
    const videos = st.videos || [];
    return `<div class="fv" id="faceless-root">
      <header class="fv-top">
        <h1>Make a video without a camera</h1>
        <div class="hm-modes" role="group" aria-label="What to make">
          <button type="button" data-action="faceless-tab" data-tab="wizard" aria-pressed="${!image}">A whole video</button>
          <button type="button" data-action="faceless-tab" data-tab="image" aria-pressed="${image}">One picture</button>
        </div>
      </header>
      ${image ? imageTab(st) : `
      <div id="faceless-progress">${progressHtml(st)}</div>
      ${st.error ? `<div class="fv-work bad" role="alert"><p>${esc(st.error)}</p></div>` : ""}
      <div class="fv-flow" id="faceless-flow">
        ${stepBar(st)}
        <div class="fv-step" id="faceless-step-body">${stepHtml(st, at)}</div>
        <aside class="fv-side" id="faceless-preview">${previewHtml(st)}</aside>
        <div class="fv-nav">
          <button type="button" class="fv-btn" data-action="faceless-prev" ${at === 0 ? "disabled" : ""}>Back</button>
          ${at < 6 ? `<button type="button" class="fv-make" data-action="faceless-next">Next: ${STEPS[at + 1].toLowerCase()}</button>`
            : canDraw(st) ? `<button type="button" class="fv-make" data-action="faceless-create" ${busy ? "disabled" : ""}>${busy ? "Making your video" : "Make the video"}</button>` : ""}
        </div>
      </div>
      <section id="faceless-result" class="fv-result" ${result ? "" : "hidden"}>${result}</section>
      ${videos.length ? `<section class="fv-mine"><h2>Your faceless videos</h2><ul id="faceless-videos">${videosHtml(st)}</ul></section>` : ""}`}
    </div>`;
  }

  return { viewHtml, ideas, ideasHtml, ownTopic, previewHtml, progressHtml, imagePreviewHtml, galleryHtml, stageLabel, canCreate, soundKey, play, touch };
}
