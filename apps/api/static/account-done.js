/* The page the website sends a person back to after signing in. The name, the
   email and the address of the picture are behind the # of the address: they are taken out of it at once and
   given to TwistClip on this computer. */
(async () => {
  const given = new URLSearchParams(location.hash.slice(1));
  history.replaceState(null, "", location.pathname);
  const say = (state, title, text) => {
    document.body.dataset.state = state;
    document.querySelector("h1").textContent = title;
    document.getElementById("says").textContent = text;
    document.title = `${title} - TwistClip`;
  };
  try {
    const reply = await fetch("/callback/account/", {
      method: "POST",
      headers: { "content-type": "application/json", "x-twistclip": "1" },
      body: JSON.stringify({ state: given.get("state") || "", name: given.get("name") || "", email: given.get("email") || "", picture: given.get("picture") || "" }),
    });
    const doc = await reply.json();
    if (reply.ok) say("done", doc.name ? `Welcome, ${doc.name}` : "You are signed in", `TwistClip on this computer is signed in as ${doc.email}.`);
    else say("bad", "You are not signed in", doc.message || "Go back to TwistClip and sign in again.");
  } catch {
    say("bad", "You are not signed in", "TwistClip did not answer. Open it and sign in again.");
  }
})();
