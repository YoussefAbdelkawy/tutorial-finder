// Asking the server and drawing results as they stream in.
let searches = 0; // a newer search makes an older one still streaming stop drawing

async function search(query, push = true) {
  const mine = ++searches;
  // Opening a link (or going back) restores its tab and level; a new search starts on All.
  const asked = push ? new URLSearchParams() : new URLSearchParams(location.search);
  document.body.classList.add("searched");
  button.disabled = true;
  list.setAttribute("aria-busy", "true");
  list.replaceChildren(...skeletons());
  note.hidden = true;
  empty.hidden = true;
  panel.hidden = true;
  current = [];
  setStatus("");
  const slow = setTimeout(() => showProgress([]), SLOW_MS);
  try {
    // The answer comes as one JSON page per line: first what the quick sources found, then the full list.
    let shown = false;
    for await (const page of pagesOf(`/api/search/stream?q=${encodeURIComponent(query)}`)) {
      if (mine !== searches) return;
      clearTimeout(slow);
      if (push && !shown) history.pushState({ q: query }, "", `?q=${encodeURIComponent(query)}`);
      document.title = `${query} - Tutorial Finder`;
      const fixed = page.query_fixed && page.query_fixed !== query.trim().toLowerCase() ? ` for "${page.query_fixed}"` : "";
      fixedNote = fixed;
      current = page.results;
      if (!shown) { // a filter picked on the first results stays on when the full list arrives
        pathOn = asked.get("path") === "1";
        level = LEVELS.includes(asked.get("level")) ? asked.get("level") : "";
        kind = TABS.some(([value]) => value === asked.get("type")) ? asked.get("type") : "";
        videoBox.querySelectorAll("input").forEach((box) => { box.checked = false; });
      }
      // Filters and their level counts appear once, from the full list, so the numbers never jump.
      if (page.final === false) panel.hidden = true;
      else showFilters(current);
      render();
      empty.hidden = page.final === false || page.results.length > 0;
      if (page.final === false) {
        setStatus("");
        showProgress(page.results);
        list.append(...skeletons().slice(0, 2)); // more is coming: grey rows at the end say so
      } else {
        showProgress(null);
        list.removeAttribute("aria-busy");
        if (!pathShown) setStatus(page.results.length ? `${counted(page.results)}${fixed}, best match first.` : `Nothing found${fixed}.`);
        showNote(page.sources);
      }
      shown = true;
    }
    if (!shown) throw new Error("The server sent no results.");
  } catch (error) {
    if (mine !== searches) return;
    clearTimeout(slow);
    showProgress(null);
    if (!current.length) list.replaceChildren(); // keep the first results if only the full list failed
    const offline = error instanceof TypeError; // fetch throws TypeError when the server can't be reached
    setStatus(offline
      ? "Can't reach the Tutorial Finder server. Check your internet connection, or that the server is running, then search again."
      : error.plain ? error.message : `Search failed. ${error.message} Search again in a minute.`);
    status.classList.add("error");
  } finally {
    if (mine === searches) {
      button.disabled = false;
      list.removeAttribute("aria-busy");
    }
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const query = input.value.trim();
  if (query.length < 2) {
    hint.textContent = "Type at least 2 characters, for example \"git rebase\".";
    hint.classList.add("error");
    input.focus();
    return;
  }
  hint.textContent = HINT;
  hint.classList.remove("error");
  input.blur(); // closes the phone keyboard so the results are visible
  remember(query);
  search(query);
});

