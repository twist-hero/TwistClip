// Sends a long video in small pieces, so a lost connection costs one piece and not the whole video.
const API = "/api/v1/uploads/parts";
const PAUSES = [1000, 3000, 8000, 15000, 30000, 30000, 30000];
const wait = (ms) => new Promise((done) => setTimeout(done, ms));

async function put(url, piece) {
  let res;
  try {
    res = await fetch(url, { method: "PUT", body: piece, headers: { "x-twistclip": "1", "content-type": "application/octet-stream" } });
  } catch {
    return { again: true, message: "The connection was lost. Send the video again when you are back online." };
  }
  if (res.ok) return { ok: true };
  const said = await res.json().catch(() => ({}));
  // 5xx also comes from the service in between while the PC is out of reach.
  const again = res.status >= 500 || ["piece_busy", "piece_short"].includes(said.code);
  return { again, code: said.code, message: said.message || "Your computer did not answer. Try again." };
}

/** Returns the same answer as POST /uploads. `onPart(done)` gets a number from 0 to 1. */
export async function sendVideo(api, file, onPart = () => {}) {
  const up = await api("/uploads/parts", { method: "POST", body: { name: file.name, size: file.size } });
  try {
    for (let n = 0; n < up.pieces; n++) {
      const piece = file.slice(n * up.piece_bytes, (n + 1) * up.piece_bytes, "application/octet-stream");
      for (let tries = 0; ; tries++) {
        const sent = await put(`${API}/${up.id}/${n}`, piece);
        if (sent.ok) break;
        if (!sent.again || tries >= PAUSES.length) {
          const err = new Error(sent.message);
          err.code = sent.code;
          throw err;
        }
        await wait(PAUSES[tries]);
      }
      onPart((n + 1) / up.pieces);
    }
    return await api(`/uploads/parts/${up.id}/finish`, { method: "POST" });
  } catch (err) {
    api(`/uploads/parts/${up.id}`, { method: "DELETE" }).catch(() => {});
    throw err;
  }
}
