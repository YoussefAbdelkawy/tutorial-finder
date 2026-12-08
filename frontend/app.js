// Search page: send the query to /api/search and draw one row per result (video, book, course, article or repo).
const form = document.getElementById("search");
const input = document.getElementById("q");
const button = form.querySelector("button[type=submit]");
const hint = document.getElementById("q-hint");
const status = document.getElementById("status");
const list = document.getElementById("results");
const template = document.getElementById("card");
const note = document.getElementById("note");
const empty = document.getElementById("empty");
const panel = document.getElementById("filters");
const levelBar = document.getElementById("levels");
const levelNote = document.getElementById("level-note");
const kindBar = document.getElementById("kinds");
const videoBox = document.getElementById("video-opts");
const clearButton = document.getElementById("clear");
// What each kind of result is called, singular and plural, in the order the type chips appear.
const KINDS = {
  video: ["Video", "Videos"], playlist: ["Playlist", "Playlists"], course: ["Course", "Courses"],
  book: ["Book", "Books"], article: ["Article", "Articles"], repo: ["GitHub repo", "GitHub repos"],
};
const LEVELS = ["beginner", "intermediate", "advanced"];
let current = [];
let kind = "";
let level = "";
let fixedNote = ""; // e.g. ' for "python decorators"' when we corrected a typo
const SHORT_S = 10 * 60;
const RECENT_MS = 2 * 365.25 * 24 * 3600 * 1000;
// Video filters only judge videos and playlists: books and courses stay in the list.
// Unknown values (no YouTube details yet) don't pass a filter: we can't promise them.
const FILTERS = {
  captions: (r) => r.has_captions === true,
  short: (r) => !r.is_playlist && r.duration_s != null && r.duration_s < SHORT_S,
  recent: (r) => r.published_at != null && Date.now() - new Date(r.published_at).getTime() < RECENT_MS,
};
const SOURCE_NAMES = {
  hackernews: "Hacker News", stackexchange: "Stack Exchange", web: "Web search", websearch: "Web search",
  discourse: "Forums", awesome_lists: "Curated lists", github_lists: "GitHub lists", devto: "DEV", youtube: "YouTube", youtubesearch: "YouTube search",
  videosearch: "Video search",
};
const HINT = hint.textContent;
const SLOW_MS = 400; // only show the loading message if the answer isn't instant
const SKELETONS = 4;

function setStatus(text) {
  status.textContent = text;
  status.classList.remove("error");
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
  if (!result.is_playlist && result.duration_s) parts.push(duration(result.duration_s)); // playlists show a count in the type tag
  if (result.jump_to_s) parts.push(`Starts at ${clock(result.jump_to_s)}`);
  if (result.published_at) parts.push(new Date(result.published_at).getFullYear().toString());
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

// Where a result's picture can come from, best first. YouTube gives videos one; for the rest we
// ask the site that hosts them (GitHub's preview card, the book cover by ISBN) before drawing a cover.
function pictures(result, type) {
  const id = result.video_id || "";
  const found = [];
  if (result.thumbnail_url) found.push(result.thumbnail_url);
  if (type === "video" && /^[\w-]{11}$/.test(id)) found.push(`https://i.ytimg.com/vi/${id}/hqdefault.jpg`);
  let m = id.match(/^repo:github\.com\/([\w.-]+)\/([\w.-]+)$/);
  if (m) found.push(`https://opengraph.githubassets.com/1/${m[1]}/${m[2]}`);
  m = id.match(/^book:amazon\.com\/dp\/([0-9X]{10})$/i); // an ASIN made of digits is the book's ISBN-10
  if (m) found.push(`https://covers.openlibrary.org/b/isbn/${m[1]}-M.jpg?default=false`);
  if (m || /^book:amazon\.com\/dp\/(\w{10})$/i.test(id)) {
    found.push(`https://images-na.ssl-images-amazon.com/images/P/${id.split("/").pop()}.01.L.jpg`);
  }
  m = id.match(/^book:openlibrary\.org\/works\/(OL\w+W)$/);
  if (m) found.push(`https://covers.openlibrary.org/w/olid/${m[1]}-M.jpg?default=false`);
  return found;
}

// Show the first picture that loads. If none does, keep a drawn cover: the site's icon, the
// title and the site name, so no card is left with an empty grey box.
function picture(thumb, result, type) {
  const url = result.url || "";
  const site = host(url);
  const cover = document.createElement("span");
  cover.className = `cover cover-${type}`;
  const icon = document.createElement("img");
  icon.className = "fav";
  icon.alt = "";
  icon.loading = "lazy";
  icon.src = `https://www.google.com/s2/favicons?domain=${encodeURIComponent(site)}&sz=64`;
  icon.addEventListener("error", () => icon.remove());
  const name = document.createElement("span");
  name.className = "cover-title";
  name.textContent = result.title || site;
  const from = document.createElement("span");
  from.className = "cover-host";
  from.textContent = `${KINDS[type]?.[0] || "Link"} on ${site}`;
  cover.append(icon, name, from);
  thumb.append(cover);
  const queue = pictures(result, type);
  const next = () => {
    const src = queue.shift();
    if (!src) return;
    const img = new Image();
    img.alt = "";
    img.decoding = "async";
    img.addEventListener("load", () => {
      if (img.naturalWidth < 10) return next(); // Amazon answers a missing cover with a 1x1 pixel
      img.className = type === "book" ? "pic pic-book" : "pic";
      thumb.classList.add("has-pic");
      thumb.append(img);
    });
    img.addEventListener("error", next);
    img.src = src;
  };
  next();
}

function card(result, position) {
  const node = template.content.firstElementChild.cloneNode(true);
  const url = result.url;
  const type = kindOf(result);
  node.dataset.kind = type;
  const thumb = node.querySelector(".thumb");
  thumb.href = url;
  picture(thumb, result, type);

  node.querySelector(".rank").textContent = String(position);
  node.querySelector(".kind").textContent =
    type === "playlist" && result.item_count ? `Playlist of ${result.item_count}` : (KINDS[type]?.[0] || "Link");
  node.querySelector(".channel").textContent = isVideo(result) ? (result.channel || "YouTube") : host(url);

  const a = node.querySelector(".title a");
  a.href = url;
  a.textContent = result.title || (isVideo(result) ? (result.is_playlist ? "YouTube playlist" : "YouTube video") : host(url));

  const factLine = node.querySelector(".facts");
  for (const text of facts(result)) {
    const span = document.createElement("span");
    span.textContent = text;
    factLine.append(span);
  }
  if (result.level && LEVELS.includes(result.level)) {
    const tag = document.createElement("span");
    tag.className = `tag level-${result.level}`;
    tag.textContent = result.level[0].toUpperCase() + result.level.slice(1);
    factLine.append(tag);
  }
  if (result.has_captions) {
    const cc = document.createElement("span");
    cc.className = "tag";
    cc.textContent = "Captions";
    cc.title = "This video has captions written by a person";
    factLine.append(cc);
  }
  if (!factLine.childElementCount) factLine.remove();

  const why = node.querySelector(".why");
  const mark = document.createElement("mark"); // the highlighter: who vouched for it
  mark.textContent = result.why || "";
  why.append(mark);
  if (!result.recommenders) why.classList.add("weak"); // nobody vouched for it: not shown as praise
  if (!result.why) why.remove();

  const warnings = node.querySelector(".warnings");
  (result.warnings || []).forEach((w) => warnings.append(said(w, "warning")));
  if (!warnings.childElementCount) warnings.remove();
  const quotes = node.querySelector(".quotes");
  (result.quotes || []).slice(0, 2).forEach((q) => quotes.append(said(q, "quote")));
  if (!quotes.childElementCount) quotes.remove();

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
  return node;
}

// Grey placeholder rows while the search runs, so the page doesn't jump when results arrive.
function skeletons() {
  return Array.from({ length: SKELETONS }, () => {
    const li = document.createElement("li");
    li.className = "card skeleton";
    li.setAttribute("aria-hidden", "true");
    li.innerHTML = '<span class="thumb"></span><div class="body"><span class="bar w30"></span><span class="bar w80"></span><span class="bar w60"></span></div>';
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
  if (kind && kindOf(result) !== kind) return false;
  if (level && result.level !== level) return false;
  return !isVideo(result) || on.every((test) => test(result));
}

function render() {
  const on = videoFilters();
  const shown = current.filter((r) => passes(r, on));
  list.replaceChildren(...shown.map((r) => card(r, current.indexOf(r) + 1)));
  clearButton.hidden = !(kind || level || on.length);
  if (current.length) {
    setStatus(shown.length === current.length
      ? `${counted(current)}${fixedNote}, best match first.`
      : `Showing ${shown.length} of ${counted(current)}${fixedNote}.${shown.length ? "" : " Clear a filter to see more."}`);
  }
}

// A row of chips that work like radio buttons. Every option is always there, so the panel
// looks the same for every search; options with nothing behind them are greyed out.
function chips(bar, options, selected, pick) {
  bar.replaceChildren();
  for (const [value, label, count] of options) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.setAttribute("aria-pressed", String(value === selected));
    chip.disabled = value !== "" && count === 0;
    const name = document.createElement("span");
    name.textContent = label;
    const n = document.createElement("span");
    n.className = "count";
    n.textContent = String(count);
    chip.append(name, n);
    chip.addEventListener("click", () => {
      bar.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", String(c === chip)));
      pick(value);
      render();
    });
    bar.append(chip);
  }
}

function showFilters(results) {
  panel.hidden = !results.length;
  if (!results.length) return;
  const byKind = (k) => results.filter((r) => kindOf(r) === k).length;
  chips(kindBar, [["", "All", results.length], ...Object.keys(KINDS).map((k) => [k, KINDS[k][1], byKind(k)])], kind,
    (value) => { kind = value; });
  const byLevel = (l) => results.filter((r) => r.level === l).length;
  chips(levelBar, [["", "Any", results.length], ...LEVELS.map((l) => [l, l[0].toUpperCase() + l.slice(1), byLevel(l)])], level,
    (value) => { level = value; });
  levelNote.hidden = LEVELS.some((l) => byLevel(l) > 0);
  const videos = results.some(isVideo);
  videoBox.disabled = !videos;
  videoBox.classList.toggle("off", !videos);
}

videoBox.addEventListener("change", render);
clearButton.addEventListener("click", () => {
  kind = "";
  level = "";
  videoBox.querySelectorAll("input").forEach((box) => { box.checked = false; });
  showFilters(current);
  render();
  input.focus();
});

// Each line of an NDJSON answer as an object, as soon as it arrives.
async function* pagesOf(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`The server answered ${response.status}.`);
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

let searches = 0; // a newer search makes an older one still streaming stop drawing

async function search(query, push = true) {
  const mine = ++searches;
  document.body.classList.add("searched");
  button.disabled = true;
  list.setAttribute("aria-busy", "true");
  list.replaceChildren(...skeletons());
  note.hidden = true;
  empty.hidden = true;
  panel.hidden = true;
  current = [];
  setStatus("");
  const slow = setTimeout(() => setStatus("Reading Stack Exchange, Hacker News, forums, Reddit threads and curated lists…"), SLOW_MS);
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
        level = "";
        kind = "";
        videoBox.querySelectorAll("input").forEach((box) => { box.checked = false; });
      }
      showFilters(current);
      render();
      empty.hidden = page.final === false || page.results.length > 0;
      if (page.final === false) {
        setStatus(`${counted(page.results)}${fixed} so far. Still reading web pages…`);
      } else {
        list.removeAttribute("aria-busy");
        setStatus(page.results.length ? `${counted(page.results)}${fixed}, best match first.` : `Nothing found${fixed}.`);
        showNote(page.sources);
      }
      shown = true;
    }
    if (!shown) throw new Error("The server sent no results.");
  } catch (error) {
    if (mine !== searches) return;
    clearTimeout(slow);
    if (!current.length) list.replaceChildren(); // keep the first results if only the full list failed
    const offline = error instanceof TypeError; // fetch throws TypeError when the server can't be reached
    setStatus(offline
      ? "Can't reach the Tutorial Finder server. Check your internet connection, or that the server is running, then search again."
      : `Search failed. ${error.message} Search again in a minute.`);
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
  search(query);
});

// The example searches under the box fill it in and run.
document.querySelectorAll(".try").forEach((example) => {
  example.addEventListener("click", () => {
    input.value = example.textContent;
    form.requestSubmit();
  });
});

window.addEventListener("popstate", (event) => {
  const q = event.state?.q || new URLSearchParams(location.search).get("q");
  if (q) { input.value = q; search(q, false); }
});

const start = new URLSearchParams(location.search).get("q");
if (start) { input.value = start; search(start, false); }
