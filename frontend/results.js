// The list under the search box: headings, notes, tabs, filters and drawing the whole list.
function heading(text) {
  const h = document.createElement("h3");
  h.textContent = text;
  return h;
}

// Grey placeholder rows while the search runs, so the page doesn't jump when results arrive.
function skeletons() {
  return Array.from({ length: SKELETONS }, () => {
    const li = document.createElement("li");
    li.className = "card skeleton";
    li.setAttribute("aria-hidden", "true");
    li.innerHTML = '<span class="thumb"></span><div class="body"><span class="bar w80"></span><span class="bar w30"></span><span class="bar w60"></span></div>';
    return li;
  });
}

// Sources that failed this time (not ones that are simply switched off), in plain words.
function failedSources(sources) {
  const failed = (sources || []).filter((s) => s.skipped && !s.skipped.startsWith("not configured") && !s.skipped.startsWith("no YouTube key"));
  return failed.map((s) => SOURCE_NAMES[s.name] || s.name);
}

function showNote(sources) {
  const failed = failedSources(sources);
  note.hidden = !failed.length;
  if (!failed.length) return;
  const youtube = failed.includes("YouTube");
  const others = failed.filter((n) => n !== "YouTube");
  const parts = [];
  if (others.length) parts.push(`${others.join(", ")} didn't answer this time, so there may be fewer results.`);
  if (youtube) parts.push("Video titles and lengths couldn't be loaded from YouTube.");
  note.textContent = `${parts.join(" ")} Search again in a minute to retry.`;
}

function videoFilters() {
  return [...videoBox.querySelectorAll("input:checked")].map((box) => FILTERS[box.name]);
}

function passes(result, on) {
  if (kind && tabOf(kindOf(result)) !== kind) return false;
  if (level && result.level !== level) return false;
  return !isVideo(result) || on.every((test) => test(result));
}

// The open tab and level go in the address, so a shared or reloaded link opens the same view.
function syncUrl() {
  const q = new URLSearchParams(location.search).get("q");
  if (!q) return;
  const params = new URLSearchParams({ q });
  if (kind) params.set("type", kind);
  if (level) params.set("level", level);
  if (pathOn) params.set("path", "1");
  const next = `?${params}`;
  if (next !== location.search) history.replaceState(history.state, "", next);
}

function render() {
  syncUrl();
  syncSaved();
  const on = videoFilters();
  const shown = current.filter((r) => passes(r, on));
  const steps = pathOn ? buildPath(current) : [];
  pathShown = steps.length >= PATH_MIN_STEPS;
  pathNote.hidden = !(pathOn && current.length && !pathShown);
  list.replaceChildren(...(pathShown ? pathSteps(steps) : shown.map(card)));
  clearButton.hidden = !(kind || level || on.length);
  videoCount.hidden = !on.length;
  videoCount.textContent = String(on.length);
  if (current.length) {
    setStatus(pathShown ? `Learning path: ${steps.length} steps from ${counted(current)}${fixedNote}.` : shown.length === current.length
      ? `${counted(current)}${fixedNote}, best match first`
      : `Showing ${shown.length} of ${counted(current)}${fixedNote}.${shown.length ? "" : " Clear a filter to see more."}`);
  }
}

// The type tabs. All five are always there, so the bar looks the same for every search;
// a type with no results is greyed out instead of disappearing.
function showTabs(results) {
  kindBar.replaceChildren();
  const count = (k) => results.filter((r) => tabOf(kindOf(r)) === k).length;
  for (const [value, label] of [["", "All"], ...TABS]) {
    const n = value ? count(value) : results.length;
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "tab";
    tab.setAttribute("aria-pressed", String(value === kind));
    tab.disabled = value !== "" && n === 0;
    const name = document.createElement("span");
    name.textContent = label;
    const num = document.createElement("span");
    num.className = "count";
    num.textContent = String(n);
    tab.append(name, num);
    tab.addEventListener("click", () => {
      kindBar.querySelectorAll(".tab").forEach((t) => t.setAttribute("aria-pressed", String(t === tab)));
      kind = value;
      render();
    });
    kindBar.append(tab);
  }
}

function showFilters(results) {
  panel.hidden = !results.length;
  if (!results.length) { levelNote.hidden = true; return; }
  showTabs(results);
  const byLevel = (l) => results.filter((r) => r.level === l).length;
  for (const option of levelPick.options) {
    if (!option.value) continue;
    const n = byLevel(option.value);
    option.textContent = `${option.value[0].toUpperCase()}${option.value.slice(1)} (${n})`;
    option.disabled = n === 0 && option.value !== level;
  }
  levelPick.value = level;
  pathButton.setAttribute("aria-pressed", String(pathOn));
  levelNote.hidden = LEVELS.some((l) => byLevel(l) > 0);
  const videos = results.some(isVideo);
  videoBox.querySelector("fieldset").disabled = !videos;
  videoBox.classList.toggle("off", !videos);
}

