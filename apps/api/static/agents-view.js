// Connect an AI assistant (MCP) or a script (the local API).

const ASK = [
  "Make three clips from C:\\Videos\\talk.mp4",
  "Which of my clips scored highest, and why?",
  "Export every clip in my newest project at 1080p",
];
const DOES = {
  twistclip_status: "See if TwistClip is ready", list_projects: "List your projects", get_project: "Read one project", create_project: "Start a new video",
  delete_project: "Delete a project", patch_project: "Rename a project or change its settings", reanalyse: "Look for clips again", list_clips: "List the clips in a project",
  get_clip: "Read one clip", update_clip: "Edit a clip", render_project: "Export every clip", render_clip: "Export one clip",
  auto_edit: "Clean up a full video", package_project: "Pack the exports in a zip", faceless_options: "See the voices and looks for faceless videos",
  create_faceless_video: "Write and make a faceless video", list_faceless_videos: "List your faceless videos", get_faceless_video: "See how a faceless video is going",
  get_job: "See how a job is going", cancel_job: "Stop a job",
};

export function createAgents({ state, view, api, API, esc, ic }) {
  function snippets(info) {
    const [py, script, engine] = [info.command, info.args[0], info.engine];
    const stdio = JSON.stringify({ mcpServers: { twistclip: { command: py, args: [script], env: { TWISTCLIP_URL: engine } } } }, null, 2);
    return [
      { name: "Claude Code", how: "Run this once in a terminal.", code: `claude mcp add twistclip -- "${py}" "${script}"` },
      { name: "Claude Desktop", how: "Add this to claude_desktop_config.json, then restart Claude.", code: stdio },
      { name: "Cursor", how: "Add this to .cursor/mcp.json in your project.", code: stdio },
      { name: "Codex", how: "Add this to the file ~/.codex/config.toml.", code: `[mcp_servers.twistclip]\ncommand = ${JSON.stringify(py)}\nargs = [${JSON.stringify(script)}]` },
      { name: "OpenCode", how: "Add this to opencode.json.", code: JSON.stringify({ $schema: "https://opencode.ai/config.json", mcp: { twistclip: { type: "local", command: [py, script], enabled: true, environment: { TWISTCLIP_URL: engine } } } }, null, 2) },
      { name: "Freebuff", how: "Add this to .agents/mcp.json, or paste it under Settings, MCP, Add server.", code: stdio },
      { name: "Something else", how: "For any assistant that asks for the address of an MCP server.", code: info.http_url },
    ];
  }

  function load() {
    state.mcpSnippets = [];
    const box = document.getElementById("mcp-clients");
    if (box) box.innerHTML = `<div class="ag-wait" role="status"><span class="sr">Reading the connection details</span></div>`;
    api("/mcp").then((info) => { state.mcpSnippets = snippets(info); paintClients(); paintTools(info.tools); }).catch(failed);
  }

  function paintClients() {
    const box = document.getElementById("mcp-clients");
    const list = state.mcpSnippets || [];
    if (!box || !list.length) return;
    const at = Math.min(Math.max(0, Number(state.mcpClientIdx) || 0), list.length - 1);
    const refocus = box.contains(document.activeElement);
    box.innerHTML = `
      <div class="ag-who" role="group" aria-label="Your assistant">${list.map((c, i) => `<button type="button" class="fv-pick" aria-pressed="${i === at}" data-action="mcp-tab" data-idx="${i}">${esc(c.name)}</button>`).join("")}</div>
      <p>${esc(list[at].how)}</p>
      <div class="ag-code"><pre tabindex="0">${esc(list[at].code)}</pre><button class="fv-make" type="button" data-action="copy-mcp" data-idx="${at}">${ic("copy", 16)}<span>Copy</span></button></div>`;
    if (refocus) box.querySelector("[aria-pressed=true]").focus();
  }

  function paintTools(tools) {
    const box = document.getElementById("mcp-tools");
    if (box) box.innerHTML = `<ul class="ag-can">${tools.map((t) => `<li>${ic("check", 15)}${esc(DOES[t] || t.replace(/_/g, " "))}</li>`).join("")}</ul>`;
  }

  function failed(err) {
    const box = document.getElementById("mcp-clients");
    if (box) box.innerHTML = `<div class="st-note">${ic("alert", 18)}<p><b>The connection details could not be read.</b> ${esc(err?.message || "TwistClip did not answer.")}</p><button class="fv-btn" type="button" data-action="mcp-reload">Try again</button></div>`;
  }

  function render() {
    api("/docs/url").then((r) => { state.docsUrl = r.url; }).catch(() => {});
    const base = `${location.origin}${API}`;
    state.apiBase = base;
    const example = `# List your projects\ncurl -s ${base}/projects -H "x-twistclip: 1"\n\n# Make clips from a video on this computer\ncurl -s -X POST ${base}/projects \\\n  -H "content-type: application/json" -H "x-twistclip: 1" \\\n  -d '{"title":"My talk","path":"C:/Videos/talk.mp4","options":{"clip_count":3}}'`;
    state.agentExample = `TwistClip local API: ${base}\nHeader for changes: x-twistclip: 1\nFull list of calls: TwistClip, Connect AI agents, Open the API guide\n\n${example}`;
    view().innerHTML = `<div class="pg stg ag">
      <header><h1>Let an AI assistant make clips for you</h1>
        <p class="pg-lead">Connect the assistant you already use, then ask for clips in your own words.</p></header>
      <ul class="ag-ask" aria-label="Things you can ask">${ASK.map((q) => `<li>${esc(q)}</li>`).join("")}</ul>
      <section id="mcp-card"><h2>Connect your assistant</h2><div id="mcp-clients"></div>
        <p class="ag-small">Keep TwistClip open while the assistant works. Your videos stay on this computer. The assistant can read their titles and what is said in them.</p></section>
      <section><h2>What it can do</h2><div id="mcp-tools"></div></section>
      <section><h2>For your own scripts</h2><p>A script can use the same address this page uses.</p>
        <dl class="st-facts">
          <div><dt>Address</dt><dd class="ag-line"><code>${esc(base)}</code><button class="fv-btn" type="button" data-action="copy-api-url"><span>Copy</span></button></dd></div>
          <div><dt>Header to send when you change something</dt><dd class="ag-line"><code>x-twistclip: 1</code><button class="fv-btn" type="button" data-action="copy-header"><span>Copy</span></button></dd></div>
        </dl>
        <details class="fv-more"><summary>See an example</summary><div class="ag-code"><pre tabindex="0">${esc(example)}</pre><button class="fv-btn" type="button" data-action="copy-agent">${ic("copy", 16)}<span>Copy</span></button></div></details>
        <div class="fv-acts st-end"><button class="fv-btn" type="button" data-action="open-docs">Open the API guide</button></div></section>
    </div>`;
    load();
  }

  return { render, load, paintClients };
}
