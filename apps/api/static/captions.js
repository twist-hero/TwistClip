// Draws captions and the logo in HTML the way an export burns them in.
// Shared by the editor and the Make clips screen.

export const EM = 0.895; // libass measures the full line height, CSS measures the em box
export const TEMPLATE_NAMES = {
  "word-cut": "Word cut", karaoke: "Karaoke", marker: "Marker", boxed: "Boxed", simple: "Simple", bold: "Bold", podcast: "Podcast",
  impact: "Impact", neon: "Neon", minimal: "Minimal", "lime-pop": "Lime pop", punch: "Punch",
};
// Text colour, highlight colour, capitals: enough to tell the templates apart.
export const TEMPLATE_LOOK = {
  "word-cut": ["#fff", "#FFD400", 1], karaoke: ["#fff", "#FFD400", 0], marker: ["#fff", "#FFD400", 0], boxed: ["#fff", "#fff", 1], simple: ["#fff", "#fff", 0],
  bold: ["#fff", "#FFD400", 1], podcast: ["#fff", "#fff", 0], impact: ["#fff", "#FFD400", 1], neon: ["#00FFCC", "#FF00FF", 1], minimal: ["#fff", "#fff", 0],
  "lime-pop": ["#fff", "#B6FF3B", 1], punch: ["#FFE45C", "#FF3B30", 1],
};

export const assColour = (v) => {
  const m = /&?H?([0-9A-Fa-f]{6,8})/.exec(String(v || ""));
  if (!m) return "#fff";
  const h = m[1].padStart(8, "0");
  return `rgba(${parseInt(h.slice(6, 8), 16)},${parseInt(h.slice(4, 6), 16)},${parseInt(h.slice(2, 4), 16)},${(1 - parseInt(h.slice(0, 2), 16) / 255).toFixed(3)})`;
};

/** One caption line. `k` is screen pixels per video pixel, `out` the time in the finished video. */
export function assHtml(cue, style, k, out, esc) {
  let colour = assColour(style.primary);
  let clock = cue.start_ms;
  const place = { an: style.alignment };
  let html = "";
  for (const part of cue.text.split(/(\{[^}]*\})/)) {
    if (part.startsWith("{")) {
      const c = /\\1c(&H[0-9A-Fa-f]+)/.exec(part);
      if (c) colour = assColour(c[1]);
      const kf = /\\k[fo]?(\d+)/.exec(part);
      if (kf) { colour = out >= clock ? assColour(style.primary) : assColour(style.secondary); clock += Number(kf[1]) * 10; }
      const an = /\\an(\d)/.exec(part);
      if (an) place.an = Number(an[1]);
      const pos = /\\pos\(([\d.-]+),([\d.-]+)\)/.exec(part);
      if (pos) place.pos = [Number(pos[1]), Number(pos[2])];
      const fs = /\\fs(\d+)/.exec(part);
      if (fs) place.size = Number(fs[1]);
    } else if (part) html += `<span style="color:${colour}">${esc(part).replace(/\\N/g, "<br>").replace(/\\h/g, "&nbsp;")}</span>`;
  }
  const size = (place.size || style.size) * k;
  const edge = style.outline_w * k;
  const css = [`font-family:'${String(style.font).replace(/['";<>]/g, "")}',Arial,sans-serif`, `font-size:${(size * EM).toFixed(2)}px`, `line-height:${size.toFixed(2)}px`, `font-weight:${style.bold ? 700 : 400}`];
  if (style.border_style === 3) html = `<span class="ved-box" style="background:${assColour(style.outline)};padding:${(edge * 0.4).toFixed(1)}px ${Math.max(edge, 1).toFixed(1)}px">${html}</span>`;
  else css.push(`-webkit-text-stroke:${(edge * 2).toFixed(2)}px ${assColour(style.outline)}`);
  if (style.shadow > 0) css.push(`text-shadow:${(style.shadow * k).toFixed(1)}px ${(style.shadow * k).toFixed(1)}px 0 ${assColour(style.back)}`);
  const col = (place.an - 1) % 3;
  const row = Math.floor((place.an - 1) / 3);
  if (place.pos) css.push(`left:${place.pos[0] * k}px;top:${place.pos[1] * k}px;transform:translate(${-50 * col}%,${row === 2 ? 0 : row === 1 ? -50 : -100}%)`);
  else {
    css.push(`left:${style.margin_l * k}px;right:${style.margin_r * k}px;text-align:${["left", "center", "right"][col]}`);
    css.push(row === 0 ? `bottom:${style.margin_v * k}px` : row === 2 ? `top:${style.margin_v * k}px` : "top:50%;transform:translateY(-50%)");
  }
  return `<div class="ved-cap" style="${css.join(";")}">${html}</div>`;
}

/** Your logo or watermark picture, where the export puts it. */
export function placeLogo(img, logo, api) {
  img.hidden = !logo;
  if (!logo) return;
  const [v, h] = logo.position === "center" ? ["", ""] : logo.position.split("-");
  if (img.getAttribute("src") !== api + logo.url) img.src = api + logo.url;
  Object.assign(img.style, {
    width: `${logo.scale * 100}%`, opacity: logo.opacity,
    top: v === "top" ? "4%" : v ? "auto" : "50%", bottom: v === "bottom" ? "6%" : "auto",
    left: h === "left" ? "4%" : h ? "auto" : "50%", right: h === "right" ? "4%" : "auto",
    transform: v ? "" : "translate(-50%,-50%)",
  });
}
