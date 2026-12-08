// Search page: send the query to /api/search and draw one row per result (video, book, course, article or repo).
const form = document.getElementById("search");
const input = document.getElementById("q");
const button = form.querySelector("button");
const hint = document.getElementById("q-hint");
const status = document.getElementById("status");
const list = document.getElementById("results");
const template = document.getElementById("card");
const note = document.getElementById("note");
const empty = document.getElementById("empty");
const levelBar = document.getElementById("levels");
const kindBar = document.getElementById("kinds");
// What each kind of result is called, singular and plural, in the order the type chips appear.
const KINDS = {
  video: ["Video", "Videos"], playlist: ["Playlist", "Playlists"], course: ["Course", "Courses"],
  book: ["Book", "Books"], article: ["Article", "Articles"], repo: ["GitHub repo", "GitHub repos"],
};
let kind = "";
const LEVELS = ["beginner", "intermediate", "advanced"];
// Levels only make sense for some topics ("learn guitar" yes, "fix a merge conflict" no),
// so the chips appear only when enough results have a clear level.
const MIN_CLEAR = 3;
const MIN_CLEAR_SHARE = 0.4;
let current = [];
let level = "";
let fixedNote = ""; // e.g. ' for "python decorators"' when we corrected a typo
const filterBox = document.getElementById("filters");
const SHORT_S = 10 * 60;
const RECENT_MS = 2 * 365.25 * 24 * 3600 * 1000;
// Unknown values (no YouTube details yet) don't pass a filter: we can't promise them.
const FILTERS = {
  captions: (r) => r.has_captions === true,
  short: (r) => !r.is_playlist && r.duration_s != null && r.duration_s < SHORT_S,
  recent: (r) => r.published_at != null && Date.now() - new Date(r.published_at).getTime() < RECENT_MS,
};
const SOURCE_NAMES = {
  hackernews: "Hacker News", stackexchange: "Stack Exchange", web: "Web search", websearch: "Web search",
  discourse: "Forums", awesome_lists: "Curated lists", devto: "DEV", youtube: "YouTube", youtubesearch: "YouTube search",
  videosearch: "Video search",
};
const HINT = hint.textContent;
const SLOW_MS = 400; // only show the spinner if the answer isn't instant

function setStatus(text, busy = false) {
  status.replaceChildren();
  status.classList.remove("error");
  if (busy) {
    const spin = document.createElement("span");
    spin.className = "spinner";
    spin.setAttribute("aria-hidden", "true");
    status.append(spin);
  }
  status.append(document.createTextNode(text));
}

function kindOf(result) {
  return result.kind || (result.is_playlist ? "playlist" : "video");
}

function isVideo(result) {
  return ["video", "playlist"].includes(kindOf(result));
}

// "3 results", or "3 videos" when every result is a video.
function counted(results) {
  const n = results.length;
  const allVideos = results.every((r) => kindOf(r) === "video");
  return `${n} ${allVideos ? (n === 1 ? "video" : "videos") : (n === 1 ? "result" : "results")}`;
}

function host(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

function link(result) {
  return result.url; // already includes the start time when we know it
}

function duration(seconds) {
  if (!seconds) return "";
  const h = Math.floor(seconds / 3600), m = Math.round((seconds % 3600) / 60);
  if (h) return m ? `${h} h ${m} min` : `${h} h`;
  return m ? `${m} min` : `${seconds} s`;
}

function clock(seconds) {
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = seconds % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(s).padStart(2, "0")}`;
}

// 1234 -> "1.2K views", 1900000 -> "1.9M views"
function views(count, noun = "view") {
  const short = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(count);
  return `${short} ${noun}${count === 1 ? "" : "s"}`;
}

function facts(result) {
  const parts = [];
  if (result.view_count != null) parts.push(views(result.view_count));
  if (result.like_count != null) parts.push(views(result.like_count, "like"));
  if (result.comment_count != null) parts.push(views(result.comment_count, "comment"));
  if (!result.is_playlist && result.duration_s) parts.push(duration(result.duration_s)); // playlists show a count badge instead
  if (result.jump_to_s) parts.push(`Starts at ${clock(result.jump_to_s)}`);
  if (result.published_at) parts.push(new Date(result.published_at).getFullYear().toString());
  if (result.level && result.level !== "unclear") parts.push(result.level[0].toUpperCase() + result.level.slice(1));
  return parts;
}

function said(item, cls) {
  const li = document.createElement("li");
  li.className = cls;
  const q = document.createElement("q");
  q.textContent = item.text;
  const from = document.createElement("a");
  from.href = item.url;
  from.target = "_blank";
  from.rel = "noopener";
  from.textContent = item.site;
  li.append(q, " ", document.createTextNode(cls === "warning" ? "Warning on " : "On "), from);
  return li;
}

function card(result) {
  const node = template.content.firstElementChild.cloneNode(true);
  const url = link(result);
  node.querySelector(".thumb").href = url;
  const img = node.querySelector("img");
  const type = kindOf(result);
  if (result.thumbnail_url) img.src = result.thumbnail_url;
  else img.remove();
  if (!isVideo(result)) {
    node.classList.add("resource");
    const label = document.createElement("span"); // no picture: the thumbnail space says what it is
    label.className = "thumb-kind";
    label.textContent = KINDS[type]?.[0] || "Link";
    node.querySelector(".thumb").append(label);
  }
  const a = node.querySelector(".title a");
  a.href = url;
  a.textContent = result.title || (isVideo(result) ? (result.is_playlist ? "YouTube playlist" : "YouTube video") : host(url));
  if (type !== "video") {
    const tag = document.createElement("span");
    tag.className = "kind";
    tag.textContent = type === "playlist" && result.item_count ? `Playlist, ${result.item_count} videos` : (KINDS[type]?.[0] || type);
    a.after(tag);
  }
  node.querySelector(".channel").textContent = isVideo(result) ? (result.channel || "") : host(url);
  const factLine = node.querySelector(".facts");
  for (const text of facts(result)) {
    const span = document.createElement("span");
    span.textContent = text;
    factLine.append(span);
  }
  if (result.has_captions) {
    const cc = document.createElement("span");
    cc.className = "badge";
    cc.textContent = "Captions";
    cc.title = "This video has captions";
    factLine.append(cc);
  }
  if (!factLine.childElementCount) factLine.remove();
  const summary = node.querySelector(".summary");
  const bullets = summary.querySelector("ul");
  for (const point of result.summary || []) {
    const li = document.createElement("li");
    if (point.at != null && type === "video") {
      const jump = document.createElement("a"); // a chapter: open the video at that minute
      jump.href = `https://youtu.be/${result.video_id}?t=${point.at}`;
      jump.target = "_blank";
      jump.rel = "noopener";
      jump.textContent = clock(point.at);
      li.append(jump, " ");
    }
    li.append(point.text);
    bullets.append(li);
  }
  if (!bullets.childElementCount) summary.remove();
  const warnings = node.querySelector(".warnings");
  (result.warnings || []).forEach((w) => warnings.append(said(w, "warning")));
  if (!warnings.childElementCount) warnings.remove();
  const quotes = node.querySelector(".quotes");
  (result.quotes || []).slice(0, 2).forEach((q) => quotes.append(said(q, "quote")));
  if (!quotes.childElementCount) quotes.remove();
  // Everything else people said, complaints included, one click away.
  const more = result.more_quotes || [];
  if (more.length) {
    const box = document.createElement("details");
    box.className = "more";
    const label = document.createElement("summary");
    const against = more.filter((q) => q.tone === "against").length;
    label.textContent = `More of what people said (${more.length}${against ? `, ${against} critical` : ""})`;
    const ul = document.createElement("ul");
    ul.className = "quotes";
    more.forEach((q) => ul.append(said(q, q.tone === "against" ? "warning" : "quote")));
    box.append(label, ul);
    node.querySelector(".body").append(box);
  }
  const why = node.querySelector(".why");
  why.textContent = result.why;
  if (!result.recommenders) why.classList.add("weak"); // only warnings: not shown as praise
  return node;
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

function render() {
  const on = [...filterBox.querySelectorAll("input:checked")].map((box) => FILTERS[box.name]);
  const shown = current.filter((r) => (!level || r.level === level) && (!kind || kindOf(r) === kind) && on.every((test) => test(r)));
  list.replaceChildren(...shown.map(card));
  if (current.length) {
    setStatus(shown.length === current.length
      ? `${counted(current)}${fixedNote}, best match first.`
      : `Showing ${shown.length} of ${counted(current)}.${shown.length ? "" : " Turn off a filter to see more."}`);
  }
}

// One chip per kind of result, only when the list mixes kinds (videos and books, say).
function showKinds(results) {
  const present = Object.keys(KINDS).filter((k) => results.some((r) => kindOf(r) === k));
  kindBar.hidden = present.length < 2;
  kindBar.replaceChildren();
  if (kindBar.hidden) return;
  const options = [["", `All (${results.length})`],
    ...present.map((k) => [k, `${KINDS[k][1]} (${results.filter((r) => kindOf(r) === k).length})`])];
  for (const [value, label] of options) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = label;
    chip.dataset.kind = value;
    chip.setAttribute("aria-pressed", String(value === ""));
    chip.addEventListener("click", () => {
      kindBar.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", String(c === chip)));
      kind = value;
      render();
    });
    kindBar.append(chip);
  }
}

filterBox.addEventListener("change", render);

function showLevels(results) {
  const clear = results.filter((r) => LEVELS.includes(r.level));
  const present = LEVELS.filter((l) => clear.some((r) => r.level === l));
  const useful = clear.length >= MIN_CLEAR && clear.length / results.length >= MIN_CLEAR_SHARE && present.length >= 1;
  levelBar.hidden = !useful;
  levelBar.replaceChildren();
  if (!useful) return;
  const options = [["", `All (${results.length})`], ...present.map((l) => [l, `${l[0].toUpperCase()}${l.slice(1)} (${clear.filter((r) => r.level === l).length})`])];
  for (const [value, label] of options) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = label;
    chip.dataset.level = value;
    chip.setAttribute("aria-pressed", String(value === ""));
    chip.addEventListener("click", () => {
      levelBar.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", String(c === chip)));
      level = value;
      render();
    });
    levelBar.append(chip);
  }
}

async function search(query, push = true) {
  button.disabled = true;
  list.replaceChildren();
  note.hidden = true;
  empty.hidden = true;
  levelBar.hidden = true;
  kindBar.hidden = true;
  filterBox.hidden = true;
  current = [];
  const slow = setTimeout(() => setStatus("Asking Stack Exchange, Hacker News, forums, Reddit threads and curated lists. This can take 20 seconds.", true), SLOW_MS);
  try {
    const response = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
    if (!response.ok) throw new Error(`The server answered ${response.status}.`);
    const page = await response.json();
    clearTimeout(slow);
    if (push) history.pushState({ q: query }, "", `?q=${encodeURIComponent(query)}`);
    document.title = `${query} - Tutorial Finder`;
    const fixed = page.query_fixed && page.query_fixed !== query.trim().toLowerCase() ? ` for "${page.query_fixed}"` : "";
    setStatus(page.results.length ? `${counted(page.results)}${fixed}, best match first.` : `Nothing found${fixed}.`);
    showNote(page.sources);
    empty.hidden = page.results.length > 0;
    current = page.results;
    level = "";
    kind = "";
    fixedNote = fixed;
    showKinds(current);
    showLevels(current);
    filterBox.hidden = !current.length;
    render();
  } catch (error) {
    clearTimeout(slow);
    const offline = error instanceof TypeError; // fetch throws TypeError when the server can't be reached
    setStatus(offline
      ? "Can't reach the Tutorial Finder server. Check your internet connection, or that the server is running, then search again."
      : `Search failed. ${error.message} Search again in a minute.`);
    status.classList.add("error");
  } finally {
    button.disabled = false;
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
  search(query);
});

window.addEventListener("popstate", (event) => {
  const q = event.state?.q || new URLSearchParams(location.search).get("q");
  if (q) { input.value = q; search(q, false); }
});

const start = new URLSearchParams(location.search).get("q");
if (start) { input.value = start; search(start, false); }
