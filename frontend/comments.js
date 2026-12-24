// Who recommended a result: the quotes, the vote counts and the comment list on a card.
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
  p.append(mark, q);
  const from = document.createElement("span"); // who said it, then where
  from.className = "side-from";
  if (item.author) from.append(`${item.author} on `);
  from.append(source(item));
  p.append(from);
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

