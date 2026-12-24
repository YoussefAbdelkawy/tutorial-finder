// One result row: its picture, facts, quotes and the book, course and repo details.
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
  node.querySelector(".title").after(saveButton(result));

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
  // The best quote comes first, ahead of the count line; the complaint stays below it.
  const lead = node.querySelector(".why");
  if (best) (lead ? lead.before(side(best, "pro")) : sides.append(side(best, "pro")));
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
  node.querySelector(".body").append(compareButton(result));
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

