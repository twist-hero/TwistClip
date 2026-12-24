/* The page after signing in to YouTube or TikTok: close it, or open TwistClip when the browser keeps it open. */
(() => {
  const back = document.getElementById("back");
  const leave = (event) => {
    event.preventDefault();
    window.close();
    setTimeout(() => {
      if (back.href) location.href = back.href;
      else document.getElementById("says").textContent = "You can close this tab now and go back to TwistClip.";
    }, 300);
  };
  back.addEventListener("click", leave);
  back.addEventListener("keydown", (event) => { if (!back.href && (event.key === "Enter" || event.key === " ")) leave(event); });
})();
