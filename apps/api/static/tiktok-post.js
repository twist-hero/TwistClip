/** Posting to TikTok: to the person's inbox, or straight to their profile.
 *
 * For the profile, TikTok sets rules for this screen: show the account, let the
 * person choose who can see the video with nothing chosen for them, keep every
 * switch off at first, and ask about paid content.
 * https://developers.tiktok.com/doc/content-sharing-guidelines
 */
const WAY = "twistclip.tiktok.way";
const MUSIC = `<a href="https://www.tiktok.com/legal/page/global/music-usage-confirmation/en" target="_blank" rel="noopener">Music Usage Confirmation</a>`;
const BRANDED = `<a href="https://www.tiktok.com/legal/page/global/bc-policy/en" target="_blank" rel="noopener">Branded Content Policy</a>`;
const CAPTION = 2200;

export function createTikTokPost({ api, esc }) {
  let may = null; // what TikTok allows for this account right now
  let trouble = "";
  let turn = 0;

  const at = (id) => document.getElementById(id);
  const on = (id) => Boolean(at(id)?.checked);
  const way = () => document.querySelector("input[name=tt-way]:checked")?.value || "inbox";

  function card(account) {
    let last = "inbox";
    try { last = localStorage.getItem(WAY) === "profile" ? "profile" : "inbox"; } catch { /* private window */ }
    const choice = (id, name, says) => `<label class="tt-way"><input type="radio" name="tt-way" value="${id}"${last === id ? " checked" : ""}><span><b>${name}</b>${says}</span></label>`;
    return `<div class="tt-card">
      <div class="hint"><b>${esc(account.name || "TikTok")}</b> on TikTok. The video goes there without the TwistClip logo, because TikTok does not allow it. Your own logo or name stays.</div>
      ${account.profile ? `<div class="tt-ways" role="radiogroup" aria-label="Where the video goes">
        ${choice("inbox", "My TikTok inbox", "You add the text and press Post in the TikTok app.")}
        ${choice("profile", "Straight to my profile", "TwistClip posts it for you.")}</div>` : ""}
      <div id="tt-body"></div></div>`;
  }

  const inbox = (account) => `<div class="hint">The video goes to your TikTok inbox right away, whatever time you choose here. Open TikTok on your phone, tap the message, paste your text and press Post.</div>
    <button type="button" class="btn ghost" data-action="copy-post-text" style="margin-top:8px">Copy the text</button>
    ${account.profile ? "" : `<div class="hint" style="margin-top:8px">Rather have it posted for you? <a href="#/social" data-action="close-modal">Turn on posting to your profile</a>.</div>`}`;

  const tick = (id, name, says = "", off = "") => `<label class="tt-tick${off ? " off" : ""}"><input type="checkbox" id="${id}"${off ? " disabled" : ""}><span>${name}${off || says ? `<small>${off || says}</small>` : ""}</span></label>`;

  function profile(url) {
    const closed = "Turned off in your TikTok settings.";
    return `<div class="tt-who">Posting to <b>${esc(may.name)}</b>${may.username ? ` <span>@${esc(may.username)}</span>` : ""}</div>
      ${url ? `<video id="tt-video" class="tt-video" src="${esc(url)}" controls playsinline preload="metadata"></video>` : ""}
      <label class="field"><span>Who can see this video</span><select id="tt-privacy"><option value="">Choose one</option>${may.privacy.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>
      <div class="hint">If TikTok has not approved the app yet, only <b>Only me</b> works, and your TikTok account must be set to private.</div>
      <fieldset class="tt-set"><legend>Let people</legend>
        ${tick("tt-comment", "Comment", "", may.comment ? "" : closed)}${tick("tt-duet", "Duet", "", may.duet ? "" : closed)}${tick("tt-stitch", "Stitch", "", may.stitch ? "" : closed)}</fieldset>
      <fieldset class="tt-set"><legend>About the video</legend>
        ${tick("tt-ai", "Made with AI", "TikTok labels it as AI-generated.")}
        ${tick("tt-promo", "Promotes a brand, product or service", "Turn this on if the video promotes yourself or a business.")}
        <div id="tt-brands" class="tt-brands" hidden>
          ${tick("tt-own", "Your brand", "You are promoting yourself or your own business.")}
          ${tick("tt-paid", "Branded content", "You are promoting another brand or a third party.")}
          <div class="hint" id="tt-label" role="status"></div></div></fieldset>
      <div class="hint">The text below becomes the caption. After you press Post, it can take a few minutes to show on your profile.</div>
      <div class="hint tt-agree" id="tt-agree"></div>`;
  }

  /** Fill the card for the way that is chosen. */
  async function open(account, clipId) {
    const body = at("tt-body");
    if (!body) return;
    const mine = ++turn;
    may = null; trouble = "";
    if (!account.profile || way() === "inbox") { body.innerHTML = inbox(account); refresh(); return; }
    body.innerHTML = `<div class="hint">Asking TikTok what this account can do...</div>`;
    refresh();
    try {
      const [got, files] = await Promise.all([api("/direct/tiktok/creator"), api(`/clips/${clipId}/renders`).catch(() => ({}))]);
      if (mine !== turn || !body.isConnected) return;
      may = got;
      body.innerHTML = profile((files.items || []).find((r) => r.url)?.url || "");
      at("tt-video")?.addEventListener("loadedmetadata", refresh);
    } catch (err) {
      if (mine !== turn || !body.isConnected) return;
      trouble = err.message || "TikTok did not answer.";
      body.innerHTML = `<div class="hint tt-bad">${esc(trouble)}</div>`;
    }
    refresh();
  }

  /** What still stops the post, in a sentence. Empty when nothing does. */
  function problem() {
    if (!at("tt-body") || way() !== "profile") return "";
    if (trouble) return trouble;
    if (!may) return "Wait until TikTok has answered.";
    const type = at("pub-type")?.value;
    const date = at("pub-date")?.value;
    if (type === "draft") return "For a draft, choose My TikTok inbox.";
    if (type === "schedule" && date && new Date(date).getTime() > Date.now() + 60000) return "TikTok cannot wait for a time when a video goes straight to your profile. Choose Now.";
    const long = at("tt-video")?.duration;
    if (may.max_seconds && long > may.max_seconds + 0.5) return `This video is too long. TikTok lets this account post up to ${may.max_seconds} seconds.`;
    if ((at("pub-text")?.value || "").trim().length > CAPTION) return "The text is too long. TikTok allows 2,200 characters.";
    if (on("tt-promo") && !on("tt-own") && !on("tt-paid")) return "You need to indicate if your content promotes yourself, a third party, or both.";
    if (!at("tt-privacy")?.value) return "Choose who can see this video.";
    return "";
  }

  /** Keep the parts that depend on each other right, and the Post button with them. */
  function refresh() {
    const promo = on("tt-promo"), paid = promo && on("tt-paid");
    const brands = at("tt-brands"), privacy = at("tt-privacy"), agree = at("tt-agree");
    if (brands) brands.hidden = !promo;
    const label = at("tt-label");
    if (label) label.textContent = paid ? "Your video will be labeled as 'Paid partnership'." : on("tt-own") ? "Your video will be labeled as 'Promotional content'." : "";
    const alone = privacy?.querySelector("option[value=SELF_ONLY]");
    if (alone) {
      alone.disabled = paid; // TikTok does not allow branded content nobody can see
      alone.textContent = paid ? "Only me. Branded content visibility cannot be set to private." : "Only me";
      if (paid && privacy.value === "SELF_ONLY") privacy.value = "";
    }
    if (agree) agree.innerHTML = `By posting, you agree to TikTok's ${paid ? `${BRANDED} and ` : ""}${MUSIC}.`;
    const why = problem();
    const button = document.querySelector("[data-action=do-publish]");
    if (button) { button.disabled = Boolean(why); button.title = why; }
    const say = at("pub-why");
    if (say) say.textContent = why;
  }

  function collect() {
    if (way() !== "profile") return { mode: "inbox" };
    const promo = on("tt-promo");
    return {
      mode: "profile", privacy: at("tt-privacy")?.value || "",
      comment: on("tt-comment"), duet: on("tt-duet"), stitch: on("tt-stitch"),
      own_brand: promo && on("tt-own"), paid: promo && on("tt-paid"), ai: on("tt-ai"),
    };
  }

  function remember() {
    if (!document.querySelector("input[name=tt-way]")) return;
    try { localStorage.setItem(WAY, way()); } catch { /* private window */ }
  }

  return { card, open, problem, refresh, collect, remember };
}
