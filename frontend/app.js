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
const levelPick = document.getElementById("level");
const levelNote = document.getElementById("level-note");
const kindBar = document.getElementById("kinds");
const videoBox = document.getElementById("video-opts");
const videoCount = document.getElementById("video-count");
const clearButton = document.getElementById("clear");
// What each kind of result is called, singular and plural.
const KINDS = {
  video: ["Video", "Videos"], playlist: ["Playlist", "Playlists"], course: ["Course", "Courses"],
  book: ["Book", "Books"], article: ["Article", "Articles"], repo: ["GitHub repo", "GitHub repos"],
};
// The type tabs, always the same five, in this order. Playlists count as videos.
const TABS = [["video", "Videos"], ["book", "Books"], ["course", "Courses"], ["article", "Articles"], ["repo", "Repos"]];
const tabOf = (type) => (type === "playlist" ? "video" : type);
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

// The big "still searching" box: what is on screen already and what is still being looked for.
// The bar fills over about EXPECTED_S seconds and stops at 90% until the full list arrives.
const progress = document.getElementById("progress");
const EXPECTED_S = 14;
const STILL = { book: "books", course: "courses", article: "articles", repo: "GitHub repos" };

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
  if (result.comment_count != null) parts.push(views(result.comment_count, "comment"));
  if (!result.is_playlist && result.duration_s) parts.push(duration(result.duration_s)); // playlists show a count in the type tag
  if (result.jump_to_s) parts.push(`Starts at ${clock(result.jump_to_s)}`);
  if (result.published_at) parts.push(new Date(result.published_at).getFullYear().toString());
  return parts;
}

// Links come from other people's comments and pages: only ever open web addresses, never javascript: or data:.
function safeHref(url) {
  try {
    const parsed = new URL(url, location.href);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : "#";
  } catch {
    return "#";
  }
}

function source(item) {
  const from = document.createElement("a");
  from.href = safeHref(item.url);
  from.target = "_blank";
  from.rel = "noopener";
  from.textContent = item.site;
  return from;
}

// One thing someone said, with where they said it.
function said(item, cls) {
  const li = document.createElement("li");
  li.className = cls;
  const q = document.createElement("q");
  q.textContent = item.text;
  li.append(q, " ", source(item));
  return li;
}

// One side of what people said, on the card: a mark, the comment cut to two lines, where it was said.
function side(item, cls) {
  const p = document.createElement("p");
  p.className = `side ${cls}`;
  const mark = document.createElement("span");
  mark.className = "side-mark";
  const viewer = item.site === "YouTube comments"; // a web page recommends; a viewer likes or dislikes
  mark.textContent = cls.startsWith("pro") ? (viewer ? "Liked" : "Recommended") : cls.includes("serious") ? "Warning" : "Disliked";
  const q = document.createElement("q");
  q.textContent = item.text.replace(/^…/, "");
  p.append(mark, q, source(item));
  // Cut to two lines; a tap (or Enter) opens the whole comment and closes it again.
  q.tabIndex = 0;
  q.setAttribute("role", "button");
  q.setAttribute("aria-expanded", "false");
  q.title = "Show the whole comment";
  const toggle = () => {
    const open = p.classList.toggle("open");
    q.setAttribute("aria-expanded", String(open));
    q.title = open ? "Show less" : "Show the whole comment";
  };
  q.addEventListener("click", toggle);
  q.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
  return p;
}

// The comments under Details: all of them, or only the helpful or the critical ones.
function commentList(comments) {
  const wrap = document.createElement("div");
  wrap.className = "comments";
  const good = comments.filter((q) => q.tone !== "against").length;
  const bad = comments.length - good;
  const bar = document.createElement("div");
  bar.className = "comment-filter";
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", "Show comments");
  const ul = document.createElement("ul");
  ul.className = "said";
  comments.forEach((q) => {
    const li = said(q, q.tone === "against" ? "said-con" : "said-pro");
    li.dataset.tone = q.tone === "against" ? "con" : "pro";
    ul.append(li);
  });
  const options = [["all", `All ${comments.length}`], ["pro", `Helpful ${good}`], ["con", `Critical ${bad}`]];
  for (const [tone, label] of options) {
    if ((tone === "pro" && !good) || (tone === "con" && !bad)) continue;
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.setAttribute("aria-pressed", String(tone === "all"));
    b.addEventListener("click", () => {
      bar.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      ul.querySelectorAll("li").forEach((li) => { li.hidden = tone !== "all" && li.dataset.tone !== tone; });
    });
    bar.append(b);
  }
  wrap.append(...(bar.childElementCount > 2 ? [bar] : []), ul);
  return wrap;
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
  cover.className = "cover";
  const icon = document.createElement("img");
  icon.className = "fav";
  icon.alt = "";
  icon.loading = "lazy";
  icon.src = `https://www.google.com/s2/favicons?domain=${encodeURIComponent(site)}&sz=64`;
  icon.addEventListener("error", () => icon.remove());
  const from = document.createElement("span");
  from.className = "cover-host";
  from.textContent = site;
  cover.append(icon, from);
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

function card(result) {
  const node = template.content.firstElementChild.cloneNode(true);
  const url = safeHref(result.url);
  const type = kindOf(result);
  node.dataset.kind = type;
  const thumb = node.querySelector(".thumb");
  thumb.href = url;
  picture(thumb, result, type);
  if (type === "playlist" && result.item_count) {
    const count = document.createElement("span"); // a playlist says how many videos it holds, on the picture
    count.className = "thumb-count";
    count.textContent = `${result.item_count} videos`;
    thumb.append(count);
  } else if (type === "video" && result.duration_s) {
    const length = document.createElement("span");
    length.className = "thumb-count";
    length.textContent = clock(result.duration_s);
    thumb.append(length);
  }

  const a = node.querySelector(".title a");
  a.href = url;
  a.textContent = result.title || (isVideo(result) ? (result.is_playlist ? "YouTube playlist" : "YouTube video") : host(url));

  // One quiet line: where it's from, what it is, then the facts.
  const meta = node.querySelector(".meta");
  const info = type === "book" ? result.info || {} : {};
  const bits = isVideo(result) ? [result.channel || "YouTube", KINDS[type]?.[0] || "Link"]
    : type === "book" && result.channel ? [`by ${result.channel}`, "Book", host(url)]
    : [host(url), KINDS[type]?.[0] || "Link"];
  if (info.pages) bits.push(`${info.pages} pages`);
  // Length sits on the picture and the comment count is in the line below, so they aren't repeated here.
  const skip = new Set([type === "video" ? duration(result.duration_s) : null,
    result.comment_count != null ? views(result.comment_count, "comment") : null]);
  for (const text of facts(result)) if (!skip.has(text)) bits.push(text);
  const levelName = LEVELS.includes(result.level) ? result.level[0].toUpperCase() + result.level.slice(1) : "";
  const guessed = result.level_basis === "guessed";
  const levelAt = levelName ? bits.push(guessed ? `${levelName} (guess)` : levelName) - 1 : -1;
  if (result.has_captions) bits.push("Captions");
  bits.forEach((text, i) => {
    const span = document.createElement("span");
    span.textContent = text;
    if (i === 0) span.className = "from";
    if (i === levelAt && result.level_reason) { // hover says why it has this level
      span.className = "level";
      span.title = result.level_reason;
    }
    meta.append(span);
  });

  if (type === "book") bookLines(node, result, info, levelName);

  const why = node.querySelector(".why");
  why.querySelector("span").textContent = result.why || "";
  if (!result.recommenders) { // nobody vouched for it: no check mark, not shown as praise
    why.classList.add("weak");
    why.querySelector("svg").remove();
  }
  // A book with ratings or reader counts already says how it's received: "nobody recommended it" is noise.
  const readerData = type === "book" && (info.ratings || info.readers || info.want);
  // The comment bar below says the same as a why made only of YouTube comments, so it isn't said twice.
  const onlyComments = (result.sites || []).every((s) => s === "YouTube comments");
  const hasBalance = isVideo(result) && result.viewers?.read && (result.viewers.for || result.viewers.against);
  if (!result.why || (!result.recommenders && readerData) || (hasBalance && onlyComments)) why.remove();

  balance(node.querySelector(".why") || node.querySelector(".meta"), result);

  // One line for each side: the best thing people said, and the worst (a serious warning first).
  // Each is cut to two lines; the full comments wait under Details.
  const [best, ...rest] = result.quotes || [];
  const worst = (result.warnings || [])[0] || (result.problems || [])[0];
  const sides = node.querySelector(".sides");
  if (best) sides.append(side(best, "pro"));
  if (worst) sides.append(side(worst, (result.warnings || []).length ? "con serious" : "con"));
  if (!sides.childElementCount) sides.remove();

  const body = node.querySelector(".more > .more-body");
  if (levelName && result.level_reason) { // why the level, also for phones where hover doesn't work
    const reason = document.createElement("p");
    reason.className = "level-reason";
    reason.textContent = result.level_reason;
    body.append(heading(guessed ? `Why it's probably ${result.level}` : `Why it's ${result.level}`), reason);
  }
  const bullets = document.createElement("ul");
  bullets.className = "points";
  for (const point of info.about?.length ? [] : result.summary || []) { // a book's blurb is already on the card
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
  // Say what the bullets are: the video's own chapters, or what you'll learn or see in it.
  const chapters = (result.summary || []).some((p) => p.at != null) && type === "video";
  const covers = chapters ? "Chapters you can jump to" : type === "video" ? "What you'll learn in this video" : "What it covers";
  if (bullets.childElementCount) body.append(heading(covers), bullets);
  // Every comment in one list, good and bad marked, with buttons to show only one side.
  const key = (q) => `${q.url}\n${q.text}`;
  const seen = new Set();
  const comments = [
    ...(result.warnings || []).map((q) => ({ ...q, tone: "against" })),
    ...(result.problems || []).map((q) => ({ ...q, tone: "against" })),
    ...rest.map((q) => ({ ...q, tone: "for" })),
    ...(result.more_quotes || []),
  ].filter((q) => !seen.has(key(q)) && seen.add(key(q)));
  const problems = comments.filter((q) => q.tone === "against");
  const talk = node.querySelector(".comments-more");
  if (comments.length) {
    const good = comments.length - problems.length;
    const bits = [`See all ${comments.length} comment${comments.length === 1 ? "" : "s"}`];
    if (good) bits.push(`${good} helpful`);
    if (problems.length) bits.push(`${problems.length} critical`);
    talk.querySelector("summary").textContent = bits.join(" · ");
    talk.querySelector(".more-body").append(commentList(comments));
  } else talk.remove();
  const more = node.querySelector(".more");
  if (!body.childElementCount) more.remove();
  else {
    // Name what's inside: "What you'll learn, 2 problems and 3 more comments".
    const parts = [];
    if (bullets.childElementCount) parts.push("What you'll learn");
    if (!parts.length) { // only the level's reason inside: the summary already says what it is
      parts.push(`Why it's ${guessed ? "probably " : ""}${result.level}`);
      body.querySelector("h3")?.remove();
    }
    const label = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : parts[0];
    more.querySelector("summary").textContent = label[0].toUpperCase() + label.slice(1);
  }
  return node;
}

// Good against bad among the YouTube comments we read: a two-colour bar, the counts, and what
// the unhappy viewers said most (the first complaint), so the bad side is never hidden.
function balance(after, result) {
  const v = result.viewers;
  if (!isVideo(result) || !v || !v.read || !(v.for || v.against)) return;
  const box = document.createElement("div");
  box.className = "balance";
  const bar = document.createElement("span");
  bar.className = "balance-bar";
  bar.setAttribute("aria-hidden", "true");
  const good = Math.round((100 * v.for) / (v.for + v.against));
  bar.style.setProperty("--good", `${good}%`);
  const text = document.createElement("span");
  text.className = "balance-text";
  const up = document.createElement("b");
  up.className = "up";
  up.textContent = `${v.for} helped`;
  const down = document.createElement("b");
  down.className = v.against ? "down" : "none";
  down.textContent = `${v.against} had problems`;
  text.append(up, " · ", down, ` · of ${v.read} comments read`);
  box.append(bar, text);
  after.after(box);
}

// A book's card: what readers think (rating, how many rated it, a plain verdict), who it suits,
// and the start of its blurb. Shown on the card itself, not under Details.
function bookLines(node, result, info, levelName) {
  const anchor = node.querySelector(".meta");
  const lines = [];
  const rating = document.createElement("p");
  rating.className = "rating";
  if (info.rating != null && info.ratings) {
    const stars = document.createElement("span");
    stars.className = "stars";
    stars.setAttribute("aria-hidden", "true");
    stars.style.setProperty("--score", String(info.rating));
    const n = new Intl.NumberFormat("en").format(info.ratings);
    // Pieces, not one sentence: on a phone the line wraps between them, never mid-phrase.
    const word = document.createElement("strong");
    word.textContent = info.verdict;
    const numbers = document.createElement("span");
    numbers.textContent = `${info.rating.toFixed(1)} from ${n} rating${info.ratings === 1 ? "" : "s"} on ${info.rated_on}`;
    rating.append(stars, word, numbers);
    lines.push(rating);
  } else if (result.info) {
    rating.textContent = "No reader ratings yet";
    lines.push(rating);
  }
  // How many readers marked it read: a sign of how many people use it, even when few rated it.
  if (info.readers || info.want) {
    const n = (x) => new Intl.NumberFormat("en").format(x);
    const said = [info.readers ? `${n(info.readers)} ${info.readers === 1 ? "person has" : "people have"} read it` : "",
                  info.want ? `${n(info.want)} want to read it` : ""].filter(Boolean).join(", ");
    const count = document.createElement("span");
    count.className = "readers";
    const rated = info.rating != null && info.ratings;
    if (!rated) rating.textContent = ""; // "read by 1,200 people" says more than "no ratings yet"
    count.textContent = `${said} on Open Library`;
    if (!lines.includes(rating)) lines.push(rating);
    rating.append(count);
  }
  const who = { beginner: "beginners", intermediate: "people who know the basics", advanced: "experienced people" }[result.level];
  const topics = (info.categories || []).slice(0, 2).join(", ");
  const fit = [who ? `Good for ${who}` : "", topics ? `Topic: ${topics}` : ""].filter(Boolean);
  if (fit.length) {
    const line = document.createElement("p");
    line.className = "fit";
    line.textContent = fit.join(" · ");
    lines.push(line);
  }
  if (info.about?.length) {
    const about = document.createElement("p");
    about.className = "blurb";
    about.textContent = info.about.join(" ");
    lines.push(about);
  }
  anchor.after(...lines);
}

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
  const next = `?${params}`;
  if (next !== location.search) history.replaceState(history.state, "", next);
}

function render() {
  syncUrl();
  const on = videoFilters();
  const shown = current.filter((r) => passes(r, on));
  list.replaceChildren(...shown.map(card));
  clearButton.hidden = !(kind || level || on.length);
  videoCount.hidden = !on.length;
  videoCount.textContent = String(on.length);
  if (current.length) {
    setStatus(shown.length === current.length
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
  levelNote.hidden = LEVELS.some((l) => byLevel(l) > 0);
  const videos = results.some(isVideo);
  videoBox.querySelector("fieldset").disabled = !videos;
  videoBox.classList.toggle("off", !videos);
}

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
        setStatus(page.results.length ? `${counted(page.results)}${fixed}, best match first.` : `Nothing found${fixed}.`);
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

// Light or dark: follows the computer until the person picks one, then remembers it.
const themeButton = document.getElementById("theme");
const darkNow = () => (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
function showTheme() {
  const dark = darkNow();
  themeButton.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
  themeButton.querySelector("use").setAttribute("href", dark ? "#i-sun" : "#i-moon");
}
themeButton.addEventListener("click", () => {
  const next = darkNow() ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch { /* private mode: just this visit */ }
  showTheme();
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", showTheme);
showTheme();

// The example searches under the box fill it in and run.
function runOnClick(example) {
  example.addEventListener("click", () => {
    input.value = example.textContent;
    form.requestSubmit();
  });
}
document.querySelectorAll(".try").forEach(runOnClick);

// The person's last few searches, on this browser only, under the examples on the start page.
const RECENT_KEY = "recent";
const RECENT_MAX = 4;
function recentSearches() {
  try { return JSON.parse(localStorage.getItem(RECENT_KEY)) || []; } catch { return []; }
}
function remember(query) {
  const q = query.trim();
  const list = [q, ...recentSearches().filter((r) => r.toLowerCase() !== q.toLowerCase())].slice(0, RECENT_MAX);
  try { localStorage.setItem(RECENT_KEY, JSON.stringify(list)); } catch { /* private mode */ }
  showRecent();
}
function showRecent() {
  const box = document.getElementById("recent");
  const list = recentSearches();
  box.hidden = !list.length;
  const label = document.createElement("span");
  label.className = "recent-label";
  label.textContent = "Recent:";
  box.replaceChildren(label, ...list.map((q) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "try";
    b.textContent = q;
    runOnClick(b);
    return b;
  }));
}
showRecent();

// "/" jumps to the search box from anywhere on the page (unless typing in a field already).
document.addEventListener("keydown", (event) => {
  if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.closest?.("input, textarea, select, [contenteditable]")) return;
  event.preventDefault();
  input.focus();
  input.select();
});

window.addEventListener("popstate", (event) => {
  const q = event.state?.q || new URLSearchParams(location.search).get("q");
  if (q) { input.value = q; search(q, false); }
});

const start = new URLSearchParams(location.search).get("q");
if (start) { input.value = start; search(start, false); }
