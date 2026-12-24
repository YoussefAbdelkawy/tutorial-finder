// Clicks and key presses on the filters.
videoBox.addEventListener("change", render);
levelPick.addEventListener("change", () => { level = levelPick.value; render(); });
// Clicking anywhere else closes the video options.
document.addEventListener("click", (event) => { if (!videoBox.contains(event.target)) videoBox.open = false; });
document.addEventListener("keydown", (event) => { if (event.key === "Escape" && videoBox.open) { videoBox.open = false; videoBox.querySelector("summary").focus(); } });
clearButton.addEventListener("click", () => {
  kind = "";
  level = "";
  videoBox.querySelectorAll("input").forEach((box) => { box.checked = false; });
  showFilters(current);
  render();
});

// Each line of an NDJSON answer as an object, as soon as it arrives.
async function* pagesOf(url) {
  const response = await fetch(url);
  if (!response.ok) {
    // A busy server explains itself in plain words (too many new searches): show that as it is.
    let detail = "";
    try { detail = (await response.json()).detail; } catch {}
    const error = new Error(typeof detail === "string" && detail ? detail : `The server answered ${response.status}.`);
    error.plain = response.status === 429;
    throw error;
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buffer += value;
    const lines = buffer.split("\n");
    buffer = done ? "" : lines.pop();
    for (const line of lines) {
      if (!line.trim()) continue;
      const page = JSON.parse(line);
      if (page.error) throw new Error("Something went wrong on the server.");
      yield page;
    }
    if (done) return;
  }
}

