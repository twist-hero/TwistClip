// After an update: a small message that says so, and the Updates tab in Settings.

const day = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
const moment = (t) => new Date(t).toLocaleString("en-GB", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });

export function createNews({ api, esc, ic }) {
  const list = (points) => `<ul>${points.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>`;

  /** Stays until it is closed, so an update is never missed. */
  async function tell() {
    const news = await api("/news").catch(() => null);
    if (!news?.updated || document.getElementById("news")) return;
    const points = news.fresh.flatMap((u) => u.points);
    const more = points.length - 4;
    const node = document.createElement("section");
    node.id = "news";
    node.className = "news";
    node.setAttribute("aria-labelledby", "news-t");
    node.innerHTML = `<button class="nt-x" type="button" data-news aria-label="Close message">${ic("close", 16)}</button>
      <h2 id="news-t">TwistClip was updated</h2>
      <p>You now have version ${esc(news.version)}.${points.length ? "" : " This update has small fixes."}</p>
      ${points.length ? list(points.slice(0, 4)) : ""}
      <div class="news-acts"><button class="fv-make" type="button" data-news>OK</button><a class="fv-btn" href="#/settings/updates" data-news>${more > 0 ? `See ${more} more` : "All updates"}</a></div>`;
    node.addEventListener("click", (e) => {
      if (!e.target.closest("[data-news]")) return;
      node.remove();
      api("/news/seen", { method: "POST" }).catch(() => {});
    });
    // First among the messages, so later ones never cover it.
    document.getElementById("toasts").prepend(node);
  }

  async function render(box) {
    const news = await api("/news");
    box.innerHTML = `
      <header class="pj-head"><div><h1>Version ${esc(news.version)}</h1><p class="pg-lead">${news.installed_at ? `Installed on ${moment(news.installed_at)}. ` : ""}TwistClip looks for a new version each time you open it, and installs it by itself.</p>${news.build ? `<p class="news-build">Build ${esc(news.build)}</p>` : ""}</div></header>
      ${news.updates.map((u) => `<section class="news-log"><h2>${esc(u.title)}</h2><p>Version ${esc(u.version)}, ${day(u.date)}</p>${list(u.points)}</section>`).join("")}`;
  }

  return { tell, render };
}
