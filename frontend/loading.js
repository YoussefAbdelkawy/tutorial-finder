// The loading bar and the status line under the search box.
function showProgress(results) {
  const bar = progress.querySelector(".progress-bar span");
  if (results === null) { // done
    progress.hidden = true;
    bar.style.transition = "none";
    bar.style.width = "0";
    return;
  }
  const first = progress.hidden;
  progress.hidden = false;
  const have = new Set(results.map((r) => tabOf(kindOf(r))));
  const missing = Object.entries(STILL).filter(([k]) => k !== "repo" && !have.has(k)).map(([, name]) => name);
  progress.querySelector(".progress-title").textContent = results.length
    ? `Showing the first ${counted(results)}. Still searching…`
    : "Searching…";
  const looking = [...missing, "what people say in YouTube comments", "the best order for everything"];
  progress.querySelector(".progress-text").textContent =
    `Still looking for ${looking.slice(0, -1).join(", ")} and ${looking.at(-1)}. ` +
    "The list below will grow and may reorder. This usually takes 10 to 20 seconds.";
  if (first) {
    bar.style.transition = "none";
    bar.style.width = "4%";
    requestAnimationFrame(() => requestAnimationFrame(() => {
      bar.style.transition = `width ${EXPECTED_S}s cubic-bezier(.2,.6,.4,1)`;
      bar.style.width = "90%";
    }));
  }
}

function setStatus(text) {
  status.textContent = text;
  status.classList.remove("error");
}

