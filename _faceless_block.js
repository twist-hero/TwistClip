// --------------------------------------------------------------------------
// faceless studio: guided video wizard + quick Pollinations image studio
// --------------------------------------------------------------------------

const FACELESS_DEFAULT_PROMPT = "faceless person silhouette, no face, cinematic lighting, high quality";
const FACELESS_DRAFT_KEY = "twistclip.facelessDraft";

const FACELESS_RATIOS = [
  { id: "9:16", label: "9:16 Vertical", w: 1080, h: 1920 },
  { id: "1:1", label: "1:1 Square", w: 1024, h: 1024 },
  { id: "16:9", label: "16:9 Wide", w: 1920, h: 1080 },
];

const FACELESS_IDEAS = [
  { label: "Neon silhouette", prompt: "faceless person silhouette walking through a neon-lit rainy city street at night, cinematic, no face, high quality" },
  { label: "Dark workspace", prompt: "faceless creator seen from behind at a desk with glowing screens in a dark room, moody cinematic lighting, no face" },
  { label: "Hands & laptop", prompt: "close-up of hands typing on a laptop in a dark cafe, warm bokeh lights, faceless, cinematic" },
  { label: "Abstract backdrop", prompt: "abstract dark gradient background with floating golden particles, minimal, premium, vertical video backdrop" },
  { label: "Sunset rooftop", prompt: "person standing on a rooftop at sunset seen from behind, city skyline, cinematic, faceless, no face" },
];

const FACELESS_STEPS_FALLBACK = [
  { id: "topic", label: "Pick a topic" },
  { id: "voice", label: "Voice & language" },
  { id: "soundtrack", label: "Soundtrack" },
  { id: "look", label: "Visual look" },
  { id: "captions", label: "Caption style" },
  { id: "extras", label: "Extras" },
  { id: "schedule", label: "Name & schedule" },
];

const FACELESS_STAGE_LABELS = {
  queued: "Queued",
  script: "Writing the script",
  visuals: "Generating visuals",
  voice: "Making the voiceover",
  scenes: "Animating scenes",
  captions: "Styling captions",
  soundtrack: "Building the soundtrack",
  assemble: "Rendering the final video",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

const FACELESS_CAPTION_PREVIEW = {
  "lime-pop": { fg: "#FFFFFF", hi: "#B6FF3B", bg: "#101214", sample: "LIME POP", upper: true, emph: "last" },
  punch: { fg: "#FFE45C", hi: "#FF3B30", bg: "#171012", sample: "PUNCH IT", upper: true, emph: "last" },
  impact: { fg: "#FFFFFF", hi: "#FFD400", bg: "#101214", sample: "IMPACT NOW", upper: true, emph: "first" },
  neon: { fg: "#00FFCC", hi: "#FF00FF", bg: "#070D11", sample: "NEON GLOW", upper: true, emph: "last" },
  karaoke: { fg: "#FFFFFF", hi: "#FFB300", bg: "#101214", sample: "Karaoke captions fill in", upper: false, emph: "karaoke" },
  clean: { fg: "#FFFFFF", hi: "#FFFFFF", bg: "#101214", sample: "Clean subtitles", upper: false, emph: "none" },
};

function facelessCaptionPreviewHtml(styleId) {
  const cap = FACELESS_CAPTION_PREVIEW[styleId] || FACELESS_CAPTION_PREVIEW["lime-pop"];
  const words = cap.sample.split(" ");
  if (cap.emph === "karaoke") {
    const active = Math.min(1, words.length - 1);
    return words.map((w, i) => `<span class="fl-cap-word${i === active ? " active" : ""}" style="color:${i === active ? cap.hi : cap.fg}">${esc(w)}</span>`).join(" ");
  }
  const hiIdx = cap.emph === "first" ? 0 : cap.emph === "last" ? words.length - 1 : -1;
  return words.map((w, i) => `<span class="fl-cap-word" style="color:${i === hiIdx ? cap.hi : cap.fg}">${esc(w)}</span>`).join(" ");
}

function facelessDefaultSpec() {
  return {
    topic: "",
    scenes: 4,
    target_duration: 30,
    voice: "nova",
    language: "en",
    soundtrack: "oppenheimer",
    soundtrack_file: "",
    soundtrack_name: "",
    look: "comic-stickman",
    caption_style: "lime-pop",
    extras: ["zoom-pan"],
    ratio: "9:16",
    name: "",
    schedule_mode: "draft",
    schedule_at: "",
    integration_ids: [],
  };
}

function facelessSoundKey(spec) {
  return spec?.soundtrack === "custom" ? `custom:${spec.soundtrack_file || ""}` : (spec?.soundtrack || "");
}

function facelessLoadDraft() {
  const def = facelessDefaultSpec();
  try {
    const raw = JSON.parse(localStorage.getItem(FACELESS_DRAFT_KEY) || "null");
    if (!raw || typeof raw !== "object") return def;
    const merged = { ...def, ...raw };
    if (!Array.isArray(merged.extras)) merged.extras = def.extras;
    if (!Array.isArray(merged.integration_ids)) merged.integration_ids = [];
    merged.scenes = Math.max(3, Math.min(6, Number(merged.scenes) || 4));
    merged.target_duration = [30, 60, 120].includes(Number(merged.target_duration)) ? Number(merged.target_duration) : 30;
    return merged;
  } catch {
    return def;
  }
}

function facelessSaveDraft(st) {
  try {
    localStorage.setItem(FACELESS_DRAFT_KEY, JSON.stringify(st.spec || {}));
  } catch {}
}

function facelessState() {
  if (!state.faceless) {
    state.faceless = {
      catalog: null,
      ready: { pollinations_key: false, ffmpeg: true },
      postiz: { available: false, oauth_configured: false },
      tab: "wizard",
      step: 0,
      spec: facelessLoadDraft(),
      integrations: [],
      integrationsLoaded: false,
      integrationsLoading: false,
      integrationsError: "",
      videos: [],
      activeVideoId: null,
      activeJob: null,
      es: null,
      busy: false,
      error: "",
      image: {
        ratio: "9:16",
        prompt: FACELESS_DEFAULT_PROMPT,
        model: "",
        current: null,
        images: [],
        busy: false,
        error: "",
      },
    };
  }
  return state.faceless;
}

function facelessFind(list, id) {
  return (list || []).find((item) => item.id === id) || {};
}

function facelessRatio(id) {
  return FACELESS_RATIOS.find((r) => r.id === id) || FACELESS_RATIOS[0];
}

function facelessImagePreviewHtml(item) {
  if (!item) {
    return `<div class="faceless-empty">${ic("sparkles", 24)}<div><b>No image yet</b><span>Pick a look or write a prompt, then generate your first faceless visual.</span></div></div>`;
  }
  return `
    <div class="faceless-shot"><img src="${esc(item.url)}" alt="${esc(item.prompt || "Generated faceless image")}"></div>
    <div class="faceless-meta">
      <div class="hint" style="min-width:0"><b style="color:var(--fg)">${esc(item.filename)}</b><br>${item.width ? `${esc(item.width)}×${esc(item.height)} · ` : ""}${esc(item.prompt || "Generated visual")}</div>
      <div class="faceless-actions">
        <a class="btn ghost small" href="${esc(item.url)}" target="_blank" rel="noopener">Open</a>
        <a class="btn small" href="${esc(item.url)}" download="${esc(item.filename)}">${ic("download", 13)} Download</a>
      </div>
    </div>`;
}

function facelessGalleryHtml(images, current) {
  if (!images.length) return `<div class="hint" style="padding:6px 0">Generated images will appear here.</div>`;
  return `<div class="faceless-thumbs">${images.map((it) => `
    <button type="button" class="faceless-thumb ${current?.filename === it.filename ? "on" : ""}" data-action="faceless-pick" data-filename="${esc(it.filename)}" title="${esc(it.filename)}">
      <img src="${esc(it.url)}" alt="${esc(it.filename)}" loading="lazy">
    </button>`).join("")}</div>`;
}

function facelessPageActive() {
  return location.hash.replace(/^#\/?/, "").split("/")[0] === "faceless";
}

function facelessJobActive(job) {
  return Boolean(job && ["queued", "running"].includes(job.status || "queued"));
}

function facelessStageLabel(stage, status) {
  if (status && ["done", "failed", "cancelled"].includes(status)) return FACELESS_STAGE_LABELS[status] || status;
  if (stage && FACELESS_STAGE_LABELS[stage]) return FACELESS_STAGE_LABELS[stage];
  if (status === "queued") return "Queued";
  return "Working…";
}

function facelessCanCreate(st) {
  return Boolean((st.spec?.topic || "").trim()) && Boolean(st.ready?.pollinations_key) && st.ready?.ffmpeg !== false && !st.busy && !facelessJobActive(st.activeJob);
}

function facelessScheduleLabel(spec, compact = false) {
  const mode = spec.schedule_mode || "draft";
  if (mode === "now") return "Publish now";
  if (mode === "schedule") {
    const d = new Date(spec.schedule_at || "");
    if (!spec.schedule_at || !Number.isFinite(d.getTime())) return "Scheduled · pick a time";
    return `${compact ? "Scheduled" : "Scheduled for"} ${d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}`;
  }
  return compact ? "Draft" : "Save as draft";
}

function facelessSummaryRow(label, value, step, extra = "") {
  return `<div class="fl-sumrow">
    <span class="fl-sumlabel">${esc(label)}</span>
    <span class="fl-sumval">${esc(value)}${extra ? ` <span class="fl-sumextra">· ${esc(extra)}</span>` : ""}</span>
    <button type="button" class="fl-edit" data-action="faceless-step" data-step="${step}">Edit</button>
  </div>`;
}

function facelessOptionCard(o) {
  const preview = o.image ? `<img class="fl-option-preview" src="${esc(o.image)}" alt="" loading="lazy">` : (o.swatch ? `<span class="fl-swatch" style="background:${esc(o.swatch)}"></span>` : "");
  return `<button type="button" class="fl-option ${o.on ? "on" : ""}" data-action="${esc(o.action)}" ${o.field ? `data-field="${esc(o.field)}"` : ""} data-value="${esc(o.value)}" aria-pressed="${o.on ? "true" : "false"}">
    ${preview}
    <span class="fl-option-body"><b>${esc(o.title)}</b>${o.desc ? `<span>${esc(o.desc)}</span>` : ""}${o.sample || ""}</span>
    <span class="fl-check">${ic("check", 12)}</span>
  </button>`;
}

function facelessCaptionSample(id) {
  const cap = FACELESS_CAPTION_PREVIEW[id] || FACELESS_CAPTION_PREVIEW.clean;
  const parts = cap.sample.split(" ");
  const last = parts.pop();
  const html = id === "clean"
    ? `<span style="color:${cap.fg}">${esc(cap.sample)}</span>`
    : `${parts.map((p) => `<span style="color:${cap.fg}">${esc(p)}</span>`).join(" ")} <span style="color:${cap.hi}">${esc(last)}</span>`;
  return `<span class="fl-cap-sample" style="--fl-cap-bg:${cap.bg}">${html}</span>`;
}

function facelessIntegrationsHtml(st) {
  if (!st.postiz?.available) {
    return `<div class="fl-note">${ic("plug", 15)}<div><b>Postiz is not connected yet</b><div class="hint">Your video is still saved locally. To auto-post, add a Postiz key under <a href="#/social">Social profiles</a>.</div></div></div>`;
  }
  if (st.integrationsLoading || (!st.integrationsLoaded && !st.integrationsError)) {
    return `<div class="fl-note"><span class="spinner"></span><div><b>Loading connected accounts…</b><div class="hint">Checking Postiz for social profiles.</div></div></div>`;
  }
  if (st.integrationsError) return `<div class="alert" style="margin-top:12px">${esc(st.integrationsError)}</div>`;
  const items = st.integrations || [];
  if (!items.length) {
    return `<div class="fl-note">${ic("plug", 15)}<div><b>No social accounts connected in Postiz</b><div class="hint">Connect a channel in Postiz to auto-post. The video is still saved locally.</div></div></div>`;
  }
  const selected = st.spec.integration_ids || [];
  return `<div class="field" style="margin-top:12px"><label>Post to (optional)</label>
    <div class="fl-options tight">${items.slice(0, 10).map((it) => facelessOptionCard({ action: "faceless-toggle-integration", value: it.id, on: selected.includes(it.id), title: it.name || it.id, desc: it.type || "social account" })).join("")}</div>
    <div class="hint" style="margin-top:2px">Leave empty to save locally and post later.</div>
  </div>`;
}

function facelessStepHtml(st, step) {
  const spec = st.spec;
  const cat = st.catalog || {};
  const head = (kicker, title, hint) => `<div class="fl-step-head"><span class="kicker">${esc(kicker)}</span><h2>${esc(title)}</h2><p class="hint" style="margin:0">${esc(hint)}</p></div>`;
  if (step === 0) {
    const ideas = cat.topic_ideas || [];
    const counts = cat.scene_counts || [3, 4, 5, 6];
    const topic = spec.topic || "";
    return `${head("Step 1 of 7", "Pick a topic", "One clear idea is enough. TwistClip writes the hook, story beats and visuals for you.")}
      <div class="field"><label for="fl-topic">Video topic</label>
        <textarea id="fl-topic" rows="3" maxlength="400" placeholder="e.g. Why the ocean is still a mystery" spellcheck="false">${esc(topic)}</textarea>
        <div class="hint" style="display:flex;justify-content:space-between;gap:10px"><span>Be specific — it becomes the script and image prompts.</span><span id="fl-topic-count">${topic.length}/400</span></div>
      </div>
      <div class="field"><label>Quick ideas</label>
        <div class="pchips">${ideas.map((idea, i) => `<button type="button" class="tchip" data-action="faceless-idea-pick" data-index="${i}">${esc(idea)}</button>`).join("")}</div>
      </div>
      <div class="field"><label>How many scenes?</label>
        <div class="seg" style="margin-top:0">${counts.map((n) => `<button type="button" class="segbtn ${Number(spec.scenes) === Number(n) ? "on" : ""}" data-action="faceless-set" data-field="scenes" data-value="${esc(n)}">${esc(n)} scenes</button>`).join("")}</div>
      </div>
      <div class="field"><label>Video length</label>
        <div class="seg" style="margin-top:0">${[30, 60, 120].map((n) => `<button type="button" class="segbtn ${Number(spec.target_duration) === n ? "on" : ""}" data-action="faceless-set" data-field="target_duration" data-value="${esc(n)}">${esc(n >= 120 ? `${n / 60}min` : `${n}s`)}</button>`).join("")}</div>
      </div>`;
  }
  if (step === 1) {
    const voices = cat.voices || [];
    const languages = cat.languages || [];
    return `${head("Step 2 of 7", "Choose voice & language", "The voiceover is generated scene by scene and captions follow its timing.")}
      <div class="fl-options">${voices.map((v) => facelessOptionCard({ action: "faceless-set", field: "voice", value: v.id, on: spec.voice === v.id, title: v.label, desc: v.desc })).join("")}</div>
      <div class="field" style="margin-top:14px"><label for="fl-language">Language</label>
        <select id="fl-language">${languages.map((l) => `<option value="${esc(l.id)}" ${spec.language === l.id ? "selected" : ""}>${esc(l.label)}</option>`).join("")}</select>
      </div>`;
  }
  if (step === 2) {
    const soundtracks = cat.soundtracks || [];
    const soundKey = facelessSoundKey(spec);
    const playing = st.soundPreview?.audio && !st.soundPreview.audio.paused && st.soundPreview.mood === soundKey;
    const hasCustom = Boolean(spec.soundtrack_file);
    return `${head("Step 3 of 7", "Pick a soundtrack", "Use a generated track, or upload your own song. The music is mixed under the voiceover.")}
      <div class="fl-options">${soundtracks.map((s) => facelessOptionCard({ action: "faceless-set", field: "soundtrack", value: s.id, on: spec.soundtrack === s.id, title: s.label, desc: s.desc })).join("")}</div>
      <div class="fl-music-upload">
        <input id="fl-music-file" type="file" accept=".mp3,.wav,.m4a,.aac,.ogg,.flac,audio/mpeg,audio/wav,audio/mp4,audio/aac,audio/ogg,audio/flac" hidden>
        <button type="button" class="btn ghost small" data-action="faceless-music-pick">${ic("audio", 13)} ${hasCustom ? "Replace my music" : "Upload your own music"}</button>
        <span class="hint">MP3, WAV, M4A, AAC, OGG or FLAC. Loops or trims to fit the video.</span>
      </div>
      ${hasCustom ? `<div class="fl-options tight" style="margin-top:10px">${facelessOptionCard({ action: "faceless-set", field: "soundtrack", value: "custom", on: spec.soundtrack === "custom", title: `My music: ${spec.soundtrack_name || "Uploaded track"}`, desc: "Your uploaded song plays under the voiceover" })}</div>` : ""}
      ${spec.soundtrack && spec.soundtrack !== "none" && (spec.soundtrack !== "custom" || hasCustom) ? `<div class="fl-sound-preview">
        <button type="button" class="btn ghost small" data-action="faceless-sound-preview" data-value="${esc(spec.soundtrack)}">${ic("play", 13)} ${playing ? "Stop preview" : "Preview soundtrack"}</button>
        <span class="hint">Hear the music before you generate.</span>
      </div>` : ""}`;
  }
  if (step === 3) {
    const looks = cat.looks || [];
    return `${head("Step 4 of 7", "Visual look", "Every scene image is generated in this style, then animated for the video.")}
      <div class="fl-options">${looks.map((l) => facelessOptionCard({ action: "faceless-set", field: "look", value: l.id, on: spec.look === l.id, title: l.label, desc: l.desc, image: l.preview, swatch: l.tint })).join("")}</div>`;
  }
  if (step === 4) {
    const styles = cat.caption_styles || [];
    return `${head("Step 5 of 7", "Caption style", "Captions are burned in from the voiceover timeline, word-group by word-group.")}
      <div class="fl-options">${styles.map((c) => facelessOptionCard({ action: "faceless-set", field: "caption_style", value: c.id, on: spec.caption_style === c.id, title: c.label, desc: c.desc, sample: facelessCaptionSample(c.id) })).join("")}</div>`;
  }
  if (step === 5) {
    const extrasList = cat.extras || [];
    const ratios = cat.ratios || [];
    return `${head("Step 6 of 7", "Extras & aspect ratio", "Add motion and energy. Combine any extras, or leave them off for a calmer video.")}
      <div class="fl-options">${extrasList.map((x) => facelessOptionCard({ action: "faceless-toggle-extra", value: x.id, on: (spec.extras || []).includes(x.id), title: x.label, desc: x.desc })).join("")}</div>
      <div class="field" style="margin-top:16px"><label>Aspect ratio</label>
        <div class="seg" style="margin-top:0">${ratios.map((r) => `<button type="button" class="segbtn ${spec.ratio === r.id ? "on" : ""}" data-action="faceless-set" data-field="ratio" data-value="${esc(r.id)}">${esc(r.label)}</button>`).join("")}</div>
        <div class="hint" style="margin-top:4px">Rendered at full HD short side (1080).</div>
      </div>`;
  }
  const modes = [
    ["draft", "Save as draft", "Keep the finished MP4 here to download or post later"],
    ["now", "Publish now", "Post through a connected Postiz account when the render ends"],
    ["schedule", "Schedule", "Render now and post automatically at a chosen date and time"],
  ];
  const name = spec.name || "";
  const mode = spec.schedule_mode || "draft";
  return `${head("Step 7 of 7", "Name & schedule", "Name the video, then choose what happens when the render finishes.")}
    <div class="field"><label for="fl-name">Video name</label>
      <input id="fl-name" type="text" maxlength="80" value="${esc(name)}" placeholder="${esc((spec.topic || "").slice(0, 60) || "Auto from topic")}" spellcheck="false">
    </div>
    <div class="field"><label>After rendering</label>
      <div class="fl-modes">${modes.map(([id, title, desc]) => facelessOptionCard({ action: "faceless-set", field: "schedule_mode", value: id, on: mode === id, title, desc })).join("")}</div>
    </div>
    ${mode === "schedule" ? `<div class="field"><label for="fl-schedule-at">Schedule date & time</label>
      <input id="fl-schedule-at" type="datetime-local" value="${esc(spec.schedule_at || "")}">
      <div class="hint" style="margin-top:3px">Local time. The video renders now and posts at this time if a Postiz account is selected.</div></div>` : ""}
    ${mode !== "draft" ? facelessIntegrationsHtml(st) : `<div class="fl-note">${ic("folder", 15)}<div><b>Draft mode</b><div class="hint">The finished MP4 is saved on this computer under renders/faceless so you can download it or post it yourself.</div></div></div>`}
    ${st.error ? `<div class="alert" style="margin-top:12px">${esc(st.error)}</div>` : ""}`;
}

function facelessPreviewHtml(st) {
  const spec = st.spec || facelessDefaultSpec();
  const cat = st.catalog || {};
  const look = facelessFind(cat.looks, spec.look);
  const capStyle = facelessFind(cat.caption_styles, spec.caption_style);
  const voice = facelessFind(cat.voices, spec.voice);
  const lang = facelessFind(cat.languages, spec.language);
  const soundtrack = facelessFind(cat.soundtracks, spec.soundtrack);
  const musicLabel = spec.soundtrack === "custom"
    ? `My music${spec.soundtrack_name ? `: ${spec.soundtrack_name}` : ""}`
    : (soundtrack.label || (spec.soundtrack === "none" ? "No music" : spec.soundtrack));
  const tint = look.tint || "#8E7CFF";
  const cap = FACELESS_CAPTION_PREVIEW[spec.caption_style] || FACELESS_CAPTION_PREVIEW["lime-pop"];
  const lookImg = look.preview || `/static/faceless-looks/${spec.look}.jpg`;
  const topic = (spec.topic || "").trim();
  const ratioClass = spec.ratio === "1:1" ? "r11" : spec.ratio === "16:9" ? "r169" : "r916";
  const extras = (spec.extras || []).map((id) => facelessFind(cat.extras, id).label || id);
  const capHtml = facelessCaptionPreviewHtml(spec.caption_style);
  const capClass = [
    cap.upper ? "upper" : "sentence",
    cap.emph === "karaoke" ? "karaoke" : "",
    spec.caption_style === "clean" ? "clean" : "",
    spec.caption_style === "punch" || spec.caption_style === "impact" ? "big" : "",
    spec.caption_style === "lime-pop" || spec.caption_style === "punch" ? "pop" : "",
    spec.caption_style === "neon" ? "neon" : "",
  ].filter(Boolean).join(" ");
  const summary = [
    facelessSummaryRow("Topic", topic || "Not picked yet", 0),
    facelessSummaryRow("Voice", `${voice.label || spec.voice} · ${lang.label || spec.language}`, 1),
    facelessSummaryRow("Music", musicLabel, 2),
    facelessSummaryRow("Look", look.label || spec.look, 3),
    facelessSummaryRow("Captions", capStyle.label || spec.caption_style, 4),
    facelessSummaryRow("Extras", `${extras.join(", ") || "None"} · ${spec.ratio}`, 5),
    facelessSummaryRow("Name", (spec.name || "").trim() || "Auto from topic", 6, facelessScheduleLabel(spec, true)),
  ].join("");
  const canCreate = facelessCanCreate(st);
  return `
    <div class="rowline"><h3>Live preview</h3><span class="pill">${esc(spec.ratio)}</span></div>
    <div class="fl-frame ${ratioClass}" style="--fl-tint:${esc(tint)}">
      <img class="fl-frame-bg" src="${esc(lookImg)}" alt="${esc(look.label || "Visual look")}" loading="lazy">
      <div class="fl-frame-glow" style="background:radial-gradient(circle at 28% 18%, ${esc(tint)}66, transparent 60%), radial-gradient(circle at 82% 86%, ${esc(tint)}40, transparent 55%)"></div>
      <div class="fl-frame-shade"></div>
      <div class="fl-frame-top"><span class="fl-tag">${esc(look.label || "Visual look")}</span><span class="fl-tag subtle">${esc(Number(spec.scenes) || 4)} scenes</span></div>
      <div class="fl-frame-mid">
        <div class="fl-topic">${esc(topic || "Your topic appears here")}</div>
      </div>
      <div class="fl-frame-caption">
        <div class="fl-cap-preview ${capClass}">${capHtml}</div>
      </div>
      <div class="fl-frame-bottom">
        <span class="fl-tag subtle">${ic("audio", 11)} ${esc(musicLabel)}</span>
        <span class="fl-tag subtle">${ic("bolt", 11)} ${esc(voice.label || "Voice")}</span>
      </div>
    </div>
    <div class="fl-summary">${summary}</div>
    <div class="fl-preview-foot">
      <button type="button" class="btn ${canCreate ? "" : "ghost"}" data-action="faceless-create" ${canCreate ? "" : "disabled"}>${ic("sparkles", 15)} Generate faceless video</button>
      <span class="hint" style="text-align:center">${st.ready?.pollinations_key ? "Script, visuals, voiceover, captions and music in one pass." : "Add a Pollinations key in AI setup to render."}</span>
    </div>`;
}

function facelessStepperHtml(st) {
  const steps = st.catalog?.steps || FACELESS_STEPS_FALLBACK;
  const step = Number(st.step) || 0;
  const topicReady = Boolean((st.spec.topic || "").trim());
  return `<ol class="fl-steps" aria-label="Faceless video steps">${steps.map((s, i) => {
    const done = i < step && (i > 0 || topicReady);
    return `<li><button type="button" class="fl-stepbtn ${i === step ? "on" : ""} ${done ? "done" : ""}" data-action="faceless-step" data-step="${i}" ${i === step ? `aria-current="step"` : ""}>
      <span class="fl-stepnum">${done ? ic("check", 11) : i + 1}</span><span>${esc(s.label)}</span>
    </button></li>`;
  }).join("")}</ol>`;
}

function facelessNavHtml(st) {
  const step = Number(st.step) || 0;
  const hasKey = Boolean(st.ready?.pollinations_key);
  const busy = Boolean(st.busy || facelessJobActive(st.activeJob));
  return `<div class="fl-nav">
    <button type="button" class="btn ghost" data-action="faceless-prev" ${step === 0 ? "disabled" : ""}>${ic("back", 14)} Back</button>
    <span class="hint">Step ${step + 1} of 7</span>
    ${step < 6
      ? `<button type="button" class="btn" data-action="faceless-next">Next ${ic("right", 14)}</button>`
      : `<button type="button" class="btn primary" data-action="faceless-create" ${busy || !hasKey ? "disabled" : ""}>${busy ? `<span class="spinner"></span> Rendering…` : `${ic("sparkles", 15)} Generate faceless video`}</button>`}
  </div>`;
}

function facelessProgressHtml(st) {
  const job = st.activeJob;
  if (!job) return "";
  const pct = Math.max(0, Math.min(100, Math.round((Number(job.progress) || 0) * 100)));
  const status = job.status || "queued";
  if (status === "done") {
    return `<div class="fl-progress-card done"><div class="rowline"><b>Render complete</b><span class="pill ok">100%</span></div><div class="hint">${esc(job.message || "Your faceless video is ready.")}</div></div>`;
  }
  if (status === "failed" || status === "cancelled") {
    return `<div class="fl-progress-card failed"><div class="rowline"><b>${status === "cancelled" ? "Render cancelled" : "Render failed"}</b><span class="pill bad">${status === "cancelled" ? "Cancelled" : "Stopped"}</span></div><div class="hint" style="color:var(--red)">${esc(job.message || "The render did not finish.")}</div></div>`;
  }
  const look = facelessFind(st.catalog?.looks, st.spec.look)?.label || st.spec.look;
  return `<div class="fl-progress-card">
    <div class="rowline"><b>${esc(facelessStageLabel(job.stage, status))}</b><span class="pill warn">${pct}%</span></div>
    <div class="fl-bar"><i id="faceless-progress-bar" style="width:${Math.max(3, pct)}%"></i></div>
    <div class="hint" id="faceless-progress-msg" style="margin-top:7px">${esc(job.message || "Waiting for a worker…")}</div>
    <div class="hint" style="margin-top:3px">${esc(Number(st.spec.scenes) || 4)} scenes · ${esc(look)} · keep this page open while it renders.</div>
  </div>`;
}

function facelessPaintProgress() {
  const st = facelessState();
  const job = st.activeJob;
  if (!job) return;
  const pct = Math.max(0, Math.min(100, Math.round((Number(job.progress) || 0) * 100)));
  const box = document.getElementById("faceless-progress");
  if (box) box.innerHTML = facelessProgressHtml(st);
  document.querySelectorAll(`[data-fl-job-bar="${job.id}"]`).forEach((el) => { el.style.width = `${Math.max(4, pct)}%`; });
  const stageEl = document.getElementById("fl-result-stage");
  if (stageEl) stageEl.textContent = facelessStageLabel(job.stage, job.status);
  const pctEl = document.getElementById("fl-result-pct");
  if (pctEl) pctEl.textContent = `${pct}%`;
  const msgEl = document.getElementById("fl-result-msg");
  if (msgEl) msgEl.textContent = job.message || "Working…";
  const barEl = document.getElementById("fl-result-bar");
  if (barEl) barEl.style.width = `${Math.max(3, pct)}%`;
}

function facelessResultHtml(st) {
  const videos = st.videos || [];
  const v = videos.find((x) => x.id === st.activeVideoId) || videos[0];
  if (!v) {
    return `<div class="rowline"><h3>Your video</h3></div>
      <div class="hint" style="padding:8px 0 2px;line-height:19px">Nothing rendered yet. Answer the seven steps on the left and press Generate to create a real faceless video with voiceover, captions and music.</div>`;
  }
  const result = v.result || {};
  const job = v.job || {};
  const watching = st.activeJob && st.activeJob.id === job.id ? st.activeJob : null;
  const running = (watching && ["queued", "running"].includes(watching.status || "queued"))
    || (!watching && facelessJobActive(job) && ["queued", "running"].includes(v.status || "queued"));
  const failed = !running && (v.status === "failed" || job.status === "failed" || (watching && watching.status === "failed"));
  const title = v.title || result.title || v.topic || "Faceless video";
  if (running) {
    const stage = watching ? watching.stage : job.stage;
    const status = watching ? (watching.status || "queued") : (job.status || "queued");
    const pct = Math.round((Number(watching ? watching.progress : job.progress) || 0) * 100);
    const message = (watching ? watching.message : job.message) || "Waiting for a worker…";
    return `<div class="rowline"><h3>Your video</h3><span class="pill warn">Rendering</span></div>
      <div class="fl-result-active">
        <span class="spinner"></span>
        <div style="flex:1;min-width:0">
          <b id="fl-result-stage">${esc(facelessStageLabel(stage, status))}</b> <span class="hint" id="fl-result-pct">${pct}%</span>
          <div class="hint" id="fl-result-msg" style="margin-top:3px">${esc(message)}</div>
          <div class="fl-bar"><i id="fl-result-bar" style="width:${Math.max(3, pct)}%"></i></div>
        </div>
      </div>
      <div class="hint" style="margin-top:8px">${esc(title)}</div>`;
  }
  if (failed) {
    const err = result.error || job.message || (watching && watching.message) || "The render did not finish.";
    return `<div class="rowline"><h3>Your video</h3><span class="pill bad">Failed</span></div>
      <div class="alert" style="margin-top:8px">${esc(err)}</div>
      <div class="fl-result-actions"><button type="button" class="btn small" data-action="faceless-new">${ic("refresh", 13)} Try again</button></div>`;
  }
  if (!v.present || !v.url) {
    return `<div class="rowline"><h3>Your video</h3><span class="pill warn">Missing file</span></div>
      <div class="hint" style="margin-top:6px">The record exists but the MP4 is no longer on disk. Render it again from the left.</div>
      <div class="fl-result-actions"><button type="button" class="btn small" data-action="faceless-new">${ic("refresh", 13)} Generate another</button></div>`;
  }
  const scenes = Array.isArray(result.scenes) ? result.scenes : [];
  const sched = result.schedule || {};
  const look = result.look?.label || facelessFind(st.catalog?.looks, v.spec?.look)?.label || "";
  const voice = result.voice?.label || facelessFind(st.catalog?.voices, v.spec?.voice)?.label || "";
  const poster = result.poster_url || (scenes[0] && scenes[0].image_url) || "";
  const scheduleText = sched.posted
    ? "Posted through Postiz."
    : sched.error
      ? `Saved locally. Postiz could not post it: ${sched.error}`
      : sched.note || (sched.mode === "draft" ? "Saved as a draft on this computer." : sched.mode === "schedule" && sched.at ? `Scheduled for ${new Date(sched.at).toLocaleString()}.` : "Saved on this computer.");
  return `<div class="rowline"><h3>Your video</h3><span class="pill ok">${sched.posted ? "Posted" : "Ready"}</span></div>
    <video class="fl-video" controls playsinline preload="metadata" ${poster ? `poster="${esc(poster)}"` : ""} src="${esc(v.url)}"></video>
    <div style="margin-top:10px"><b style="font-size:14px;color:var(--fg)">${esc(title)}</b>
      <div class="hint" style="margin-top:3px">${esc(mmss(result.duration_ms || 0))} · ${esc(result.width || 0)}×${esc(result.height || 0)} · ${esc(look)} · ${esc(voice)} · ${esc(mb(v.bytes || result.bytes || 0))}</div>
    </div>
    <div class="fl-result-actions">
      <a class="btn small" href="${esc(v.url)}" download>${ic("download", 13)} Download MP4</a>
      <button type="button" class="btn ghost small" data-action="faceless-regenerate" data-id="${esc(v.id)}">${ic("refresh", 13)} Regenerate</button>
      <button type="button" class="btn ghost small" data-action="faceless-new">${ic("sparkles", 13)} Generate another</button>
    </div>
    <div class="fl-schedule-line">${ic(sched.posted ? "check" : "folder", 13)}<span>${esc(scheduleText)}</span></div>
    ${scenes.length ? `<details class="fl-script"><summary>Script · ${scenes.length} scenes · ${esc(result.script_source === "pollinations" ? "AI written" : "template")}</summary>
      <ol>${scenes.map((s) => `<li><span class="fl-scene-time">${esc(((Number(s.start_ms) || 0) / 1000).toFixed(1))}s</span>${esc(s.narration || "")}</li>`).join("")}</ol>
    </details>` : ""}
    ${Array.isArray(result.captions?.preview) && result.captions.preview.length ? `<div class="hint" style="margin-top:8px">Captions: ${esc(result.captions.style || "")} · ${esc(result.captions.cues || 0)} cues · “${esc(result.captions.preview[0])}”</div>` : ""}`;
}

function facelessVideoRowHtml(v, st) {
  const result = v.result || {};
  const job = v.job || {};
  const watching = st.activeJob && st.activeJob.id === job.id ? st.activeJob : null;
  const status = watching && !["done", "failed", "cancelled"].includes(watching.status || "")
    ? (watching.status || "queued")
    : (v.status || job.status || "queued");
  const running = ["queued", "running"].includes(status);
  const failed = status === "failed";
  const poster = result.poster_url || (Array.isArray(result.scenes) && result.scenes[0] && result.scenes[0].image_url) || "";
  const pct = Math.max(4, Math.round((Number(watching ? watching.progress : job.progress) || 0) * 100));
  const lookLabel = result.look?.label || facelessFind(st.catalog?.looks, v.spec?.look)?.label || "";
  const dur = result.duration_ms ? mmss(result.duration_ms) : "";
  const meta = [running ? "Rendering" : status === "done" ? "Ready" : failed ? "Failed" : "Queued", dur, lookLabel, ago(v.created_at)].filter(Boolean).join(" · ");
  return `<div class="fl-video-row ${v.id === st.activeVideoId ? "on" : ""}">
    <button type="button" class="fl-video-thumb" data-action="faceless-open" data-id="${esc(v.id)}" title="Open video">
      ${poster ? `<img src="${esc(poster)}" alt="" loading="lazy">` : `<span>${ic(running ? "pulse" : "play", 18)}</span>`}
      ${v.present ? `<span class="fl-video-play">${ic("play", 12)}</span>` : ""}
    </button>
    <div class="fl-video-info">
      <div class="fl-video-title">${esc(v.title || v.topic || "Untitled faceless video")}</div>
      <div class="hint" style="margin-top:2px">${esc(meta)}</div>
      ${running && job.id ? `<div class="fl-bar small"><i data-fl-job-bar="${esc(job.id)}" style="width:${pct}%"></i></div>` : ""}
      ${failed ? `<div class="hint" style="color:var(--red);margin-top:2px">${esc(result.error || job.message || "Render failed")}</div>` : ""}
    </div>
    <div class="fl-video-actions">
      ${v.present && v.url ? `<a class="btn small ghost" href="${esc(v.url)}" download title="Download MP4">${ic("download", 13)}</a>` : ""}
      <button type="button" class="btn small ghost" data-action="faceless-delete" data-id="${esc(v.id)}" title="Delete video" ${running ? "disabled" : ""}>${ic("trash", 13)}</button>
    </div>
  </div>`;
}

function facelessVideosHtml(st) {
  const videos = st.videos || [];
  if (!videos.length) return `<div class="fl-video-empty">Rendered faceless videos will appear here — with their script, voice, captions and schedule.</div>`;
  return `<div class="fl-video-list">${videos.map((v) => facelessVideoRowHtml(v, st)).join("")}</div>`;
}

function facelessImageTabHtml(st) {
  const img = st.image;
  const hasKey = Boolean(st.ready?.pollinations_key);
  const ratio = facelessRatio(img.ratio);
  return `<div class="faceless-grid">
    <div class="card">
      <div class="rowline"><h3>Create visual</h3><span class="pill ${hasKey ? "ok" : "warn"}">${hasKey ? "Pollinations ready" : "Key needed"}</span></div>
      <div class="field" style="margin-top:12px">
        <label for="faceless-studio-prompt">Prompt</label>
        <textarea id="faceless-studio-prompt" rows="4" spellcheck="false" placeholder="Describe the faceless scene…">${esc(img.prompt)}</textarea>
      </div>
      <div class="field">
        <label>Quick ideas</label>
        <div class="pchips">${FACELESS_IDEAS.map((idea, i) => `<button type="button" class="tchip" data-action="faceless-idea" data-idea="${i}">${esc(idea.label)}</button>`).join("")}</div>
      </div>
      <div class="field">
        <label>Aspect ratio</label>
        <div class="seg" style="margin-top:0">${FACELESS_RATIOS.map((r) => `<button type="button" class="segbtn ${img.ratio === r.id ? "on" : ""}" data-action="faceless-ratio" data-ratio="${esc(r.id)}">${esc(r.label)}</button>`).join("")}</div>
      </div>
      <div class="grid-2">
        <div class="field"><label for="faceless-studio-model">Model (optional)</label><input id="faceless-studio-model" value="${esc(img.model)}" placeholder="flux" spellcheck="false"></div>
        <div class="field"><label for="faceless-studio-size">Size</label><input id="faceless-studio-size" value="${ratio.w} × ${ratio.h}" disabled></div>
      </div>
      <div class="keyrow" style="margin-top:6px">
        <button class="btn" type="button" data-action="faceless-studio-generate" ${hasKey && !img.busy ? "" : "disabled"}>${ic("sparkles", 15)} Generate image</button>
      </div>
      <div id="faceless-studio-msg" class="hint" style="margin-top:10px">${img.error ? `<span style="color:var(--danger)">${esc(img.error)}</span>` : hasKey ? "Images are saved on this computer." : "Save a Pollinations key first."}</div>
    </div>
    <div>
      <div class="card" id="faceless-studio-preview">${facelessImagePreviewHtml(img.current)}</div>
      <div class="card" style="margin-top:16px">
        <div class="rowline"><h3>Recent images</h3><span class="hint" id="faceless-studio-count">${(img.images || []).length} generated</span></div>
        <div id="faceless-studio-gallery" style="margin-top:10px">${facelessGalleryHtml(img.images || [], img.current)}</div>
      </div>
    </div>
  </div>`;
}

function facelessViewHtml(st) {
  const hasKey = Boolean(st.ready?.pollinations_key);
  const tab = st.tab === "image" ? "image" : "wizard";
  return `<div class="page faceless-page" id="faceless-root">
    <div class="page-head">
      <div>
        <span class="kicker">Faceless studio</span>
        <h1 style="font-size:26px;margin-top:6px">Faceless videos</h1>
        <div class="sub">Answer seven quick questions and TwistClip writes, voices, captions and renders a real faceless video.</div>
      </div>
      <div class="page-actions">
        <button class="btn ghost" type="button" data-action="faceless-reload">${ic("refresh", 15)} Refresh</button>
        <a class="btn ghost" href="#/settings/ai">AI setup</a>
      </div>
    </div>
    ${!hasKey ? `<div class="card alert" style="display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-bottom:16px">
      <div><b>No Pollinations key yet.</b><div class="hint" style="margin-top:4px">Add a key in AI setup to generate faceless videos and images.</div></div>
      <a class="btn" href="#/settings/ai">Open AI setup</a>
    </div>` : ""}
    <div class="tabs2 faceless-tabs" role="tablist" aria-label="Faceless studio mode">
      <button type="button" role="tab" aria-selected="${tab === "wizard"}" class="${tab === "wizard" ? "on" : ""}" data-action="faceless-tab" data-tab="wizard">${ic("wand", 14)} Guided video</button>
      <button type="button" role="tab" aria-selected="${tab === "image"}" class="${tab === "image" ? "on" : ""}" data-action="faceless-tab" data-tab="image">${ic("sparkles", 14)} Quick image</button>
    </div>
    ${tab === "image" ? facelessImageTabHtml(st) : `
      <div class="faceless-wizard">
        <div class="card faceless-flow" id="faceless-flow">
          ${facelessStepperHtml(st)}
          <div class="fl-step" id="faceless-step-body">${facelessStepHtml(st, Number(st.step) || 0)}</div>
          ${facelessNavHtml(st)}
          <div id="faceless-progress">${facelessProgressHtml(st)}</div>
        </div>
        <div class="faceless-side">
          <div class="card" id="faceless-preview">${facelessPreviewHtml(st)}</div>
          <div class="card" id="faceless-result" style="margin-top:16px">${facelessResultHtml(st)}</div>
        </div>
      </div>
      <div class="card" style="margin-top:18px">
        <div class="rowline"><h3>Recent faceless videos</h3><span class="hint">${(st.videos || []).length} saved</span></div>
        <div id="faceless-videos" style="margin-top:10px">${facelessVideosHtml(st)}</div>
      </div>`}
  </div>`;
}

function facelessAttachInputs() {
  const topic = document.getElementById("fl-topic");
  if (topic) {
    topic.addEventListener("input", () => {
      const st = facelessState();
      st.spec.topic = topic.value;
      facelessSaveDraft(st);
      const count = document.getElementById("fl-topic-count");
      if (count) count.textContent = `${topic.value.length}/400`;
      facelessPaintPreview();
    });
  }
  const name = document.getElementById("fl-name");
  if (name) {
    name.addEventListener("input", () => {
      const st = facelessState();
      st.spec.name = name.value;
      facelessSaveDraft(st);
      facelessPaintPreview();
    });
  }
  const at = document.getElementById("fl-schedule-at");
  if (at) {
    at.addEventListener("change", () => {
      const st = facelessState();
      st.spec.schedule_at = at.value;
      facelessSaveDraft(st);
      facelessPaintPreview();
    });
  }
  const lang = document.getElementById("fl-language");
  if (lang) {
    lang.addEventListener("change", () => {
      const st = facelessState();
      st.spec.language = lang.value;
      facelessSaveDraft(st);
      facelessPaintPreview();
    });
  }
  const musicFile = document.getElementById("fl-music-file");
  if (musicFile) {
    musicFile.addEventListener("change", async () => {
      const f = musicFile.files?.[0];
      if (!f) return;
      const st = facelessState();
      if (st.busy) return;
      st.busy = true;
      st.error = "";
      facelessPaintPage();
      toast(`Uploading ${f.name} (${mb(f.size)})…`);
      try {
        const fd = new FormData();
        fd.append("file", f, f.name);
        const res = await api("/faceless/music", { method: "POST", form: fd });
        st.busy = false;
        if (st.soundPreview?.audio) { try { st.soundPreview.audio.pause(); } catch {} st.soundPreview = null; }
        st.spec.soundtrack = "custom";
        st.spec.soundtrack_file = res.filename;
        st.spec.soundtrack_name = res.name || f.name;
        facelessSaveDraft(st);
        toast("Music added.");
      } catch (err) {
        st.busy = false;
        st.error = err.message;
        toast(err.message, true);
      }
      facelessPaintPage();
    });
  }
  const prompt = document.getElementById("faceless-studio-prompt");
  if (prompt) prompt.addEventListener("input", () => { facelessState().image.prompt = prompt.value; });
  const model = document.getElementById("faceless-studio-model");
  if (model) model.addEventListener("input", () => { facelessState().image.model = model.value; });
}

function facelessPaintPreview() {
  const box = document.getElementById("faceless-preview");
  if (!box) return;
  box.innerHTML = facelessPreviewHtml(facelessState());
}

function facelessPaintPage(opts = {}) {
  if (!document.getElementById("view")) return;
  const st = facelessState();
  const main = document.querySelector(".main");
  const keep = main ? main.scrollTop : 0;
  view().innerHTML = facelessViewHtml(st);
  facelessAttachInputs();
  if (opts.scroll === "flow") document.getElementById("faceless-flow")?.scrollIntoView({ behavior: "smooth", block: "start" });
  else if (opts.scroll === "result") document.getElementById("faceless-result")?.scrollIntoView({ behavior: "smooth", block: "center" });
  else if (main) main.scrollTop = keep;
  if (st.tab === "wizard" && Number(st.step) === 6 && (st.spec.schedule_mode || "draft") !== "draft" && st.postiz?.available && !st.integrationsLoaded) {
    facelessLoadIntegrations();
  }
}

async function facelessLoadIntegrations() {
  const st = facelessState();
  if (st.integrationsLoaded || st.integrationsLoading) return;
  st.integrationsLoading = true;
  try {
    const data = await api("/postiz/integrations");
    st.integrations = data.items || [];
    st.integrationsError = data.error || "";
  } catch (err) {
    st.integrationsError = err.message;
  } finally {
    st.integrationsLoading = false;
    st.integrationsLoaded = true;
    if (facelessPageActive()) facelessPaintPage();
  }
}

async function facelessRefreshVideos() {
  const st = facelessState();
  try {
    const data = await api("/faceless/videos?limit=12");
    st.videos = data.items || [];
  } catch (err) {
    st.error = err.message;
  }
}

function facelessWatch(job, videoId) {
  const st = facelessState();
  if (st.es) { try { st.es.close(); } catch {} st.es = null; }
  if (state.es) { try { state.es.close(); } catch {} state.es = null; }
  st.activeVideoId = videoId;
  st.activeJob = {
    id: job.id,
    stage: job.stage || "queued",
    progress: Number(job.progress) || 0,
    message: job.message || "Waiting for a worker…",
    status: job.status || "queued",
  };
  facelessPaintProgress();
  const es = new EventSource(`${API}/jobs/${job.id}/events`);
  st.es = es;
  state.es = es;
  es.addEventListener("progress", (event) => {
    if (st.es !== es) return;
    let d;
    try { d = JSON.parse(event.data); } catch { return; }
    if (st.activeJob && st.activeJob.id === job.id) {
      st.activeJob.stage = d.stage;
      st.activeJob.progress = Number(d.progress) || 0;
      st.activeJob.message = d.message || "";
      if (!["done", "failed", "cancelled"].includes(st.activeJob.status)) st.activeJob.status = "running";
    }
    facelessPaintProgress();
  });
  es.addEventListener("done", async (event) => {
    let d = {};
    try { d = JSON.parse(event.data); } catch {}
    es.close();
    if (st.es === es) st.es = null;
    if (state.es === es) state.es = null;
    if (st.activeJob && st.activeJob.id === job.id) {
      st.activeJob.status = d.status || "done";
      st.activeJob.progress = d.status === "done" ? 1 : (Number(d.progress) || st.activeJob.progress || 0);
      st.activeJob.message = d.message || st.activeJob.message;
      st.activeJob.stage = d.status || "done";
    }
    await facelessRefreshVideos();
    const row = (st.videos || []).find((v) => v.id === videoId);
    if (d.status === "failed") toast(d.message || "The faceless video failed.", true);
    else if (d.status === "cancelled") toast("Render cancelled.");
    else toast("Faceless video ready.");
    if (row && row.result?.error) st.error = row.result.error;
    if (facelessPageActive()) facelessPaintPage();
  });
  es.addEventListener("error", () => {
    if (st.es !== es) return;
    es.close();
    st.es = null;
    if (state.es === es) state.es = null;
  });
}

async function renderFaceless() {
  navTo("faceless");
  const st = facelessState();
  if (!st.catalog) {
    view().innerHTML = `<div class="page"><div class="card hint">Loading Faceless studio…</div></div>`;
  } else {
    facelessPaintPage();
  }
  let cat;
  let vids;
  let s;
  try {
    [cat, vids, s] = await Promise.all([api("/faceless/catalog"), api("/faceless/videos?limit=12"), api("/settings")]);
  } catch (err) {
    st.error = err.message;
    if (facelessPageActive()) {
      facelessPaintPage();
      toast(err.message, true);
    } else {
      view().innerHTML = `<div class="page"><div class="card alert">${esc(err.message)}</div></div>`;
    }
    return;
  }
  if (location.hash.replace(/^#\/?/, "").split("/")[0] !== "faceless") return;
  st.catalog = cat;
  st.ready = cat.ready || { pollinations_key: false, ffmpeg: true };
  st.postiz = cat.postiz || { available: false, oauth_configured: false };
  st.videos = vids.items || [];
  st.error = "";
  const modelDefault = s.keys?.pollinations_model?.value || "flux";
  if (!st.image.model) st.image.model = modelDefault;
  if (st.ready.pollinations_key) {
    try {
      const data = await api("/faceless/images");
      st.image.images = data.items || [];
    } catch {}
    if (st.image.current) {
      const match = (st.image.images || []).find((it) => it.filename === st.image.current.filename);
      if (match) st.image.current = { ...match, ...st.image.current };
    }
    if (!st.image.current && (st.image.images || []).length) st.image.current = st.image.images[0];
  }
  if (location.hash.replace(/^#\/?/, "").split("/")[0] !== "faceless") return;
  st.step = Math.max(0, Math.min(6, Number(st.step) || 0));
  facelessPaintPage();
  const running = (st.videos || []).find((v) => v.job && ["queued", "running"].includes(v.job.status) && ["queued", "running"].includes(v.status));
  if (running) {
    const sameJob = st.activeJob && st.activeJob.id === running.job.id;
    if (!sameJob || !st.es || st.es.readyState === 2) {
      st.activeJob = sameJob ? st.activeJob : null;
      facelessWatch(running.job, running.id);
    }
  }
}

