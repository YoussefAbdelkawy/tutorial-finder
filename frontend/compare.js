// Compare two results side by side: a "Compare" toggle on each card, a bar with two chosen, and a dialog.
// Only what the result already carries is shown; anything missing says "Not listed" instead of a guess.
const COMPARE_MAX = 2;
let picked = []; // the chosen results, oldest first
const compareBar = document.getElementById("compare-bar");
const compareText = document.getElementById("compare-text");
const compareOpen = document.getElementById("compare-open");
const compareDialog = document.getElementById("compare");
const compareBody = document.getElementById("compare-body");
const NOT_LISTED = "Not listed";

// The toggle at the bottom of a card.
function compareButton(result) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "clear compare-pick";
  b.dataset.id = result.video_id;
  b.textContent = "Compare";
  b.setAttribute("aria-pressed", String(picked.some((p) => p.video_id === result.video_id)));
  b.addEventListener("click", () => {
    if (picked.some((p) => p.video_id === result.video_id)) picked = picked.filter((p) => p.video_id !== result.video_id);
    else picked = [...picked, result].slice(-COMPARE_MAX); // a third pick replaces the oldest
    syncCompare();
  });
  return b;
}

function syncCompare() {
  document.querySelectorAll(".compare-pick").forEach((b) => {
    b.setAttribute("aria-pressed", String(picked.some((p) => p.video_id === b.dataset.id)));
  });
  compareBar.hidden = picked.length < COMPARE_MAX;
  compareText.textContent = picked.length < COMPARE_MAX ? "" : `Compare ${picked.length} results`;
  compareOpen.textContent = compareText.textContent;
}

function lengthOf(r) {
  if (r.is_playlist) return r.item_count ? `${r.item_count} videos` : NOT_LISTED;
  if (isVideo(r)) return duration(r.duration_s) || NOT_LISTED;
  return kindOf(r) === "book" && r.info?.pages ? `${r.info.pages} pages` : NOT_LISTED;
}

function levelOf(r) {
  if (!LEVELS.includes(r.level)) return NOT_LISTED;
  const name = r.level[0].toUpperCase() + r.level.slice(1);
  return r.level_basis === "guessed" ? `${name} (guess)` : name;
}

// Quote or complaint: the text, then who said it and where.
function said(q) {
  const wrap = document.createElement("span");
  const text = document.createElement("q");
  text.textContent = q.text.replace(/^…/, "");
  const from = document.createElement("small");
  from.textContent = ` ${q.author ? `${q.author} on ` : ""}${q.site}`;
  wrap.append(text, from);
  return wrap;
}

// One row per question, one cell per result.
const COMPARE_ROWS = [
  ["Type", (r) => KINDS[kindOf(r)]?.[0] || "Link"],
  ["Recommended by", (r) => r.recommenders ? r.why : NOT_LISTED],
  ["Best thing said", (r) => ((r.quotes || [])[0] ? said(r.quotes[0]) : NOT_LISTED)],
  ["Level", levelOf],
  ["Length", lengthOf],
  // No result carries a price. YouTube is free to watch; for everything else the page doesn't say.
  ["Cost", (r) => (isVideo(r) ? "Free on YouTube" : NOT_LISTED)],
  ["Main complaint", (r) => {
    const worst = (r.warnings || [])[0] || (r.problems || [])[0];
    return worst ? said(worst) : "None found";
  }],
];

function showCompare() {
  const table = document.createElement("table");
  table.className = "compare-table";
  const head = table.createTHead().insertRow();
  head.insertCell().className = "visually-hidden";
  for (const r of picked) {
    const th = document.createElement("th");
    th.scope = "col";
    const a = document.createElement("a");
    a.href = safeHref(r.url);
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = r.title || host(r.url);
    th.append(a);
    head.append(th);
  }
  const body = table.createTBody();
  for (const [label, get] of COMPARE_ROWS) {
    const row = body.insertRow();
    const th = document.createElement("th");
    th.scope = "row";
    th.textContent = label;
    row.append(th);
    for (const r of picked) {
      const td = row.insertCell();
      td.dataset.for = r.title || host(r.url); // names the result when the columns stack on a phone
      td.append(get(r));
    }
  }
  compareBody.replaceChildren(table);
  compareDialog.showModal(); // the browser traps focus inside and closes it on Escape
}

compareOpen.addEventListener("click", showCompare);
document.getElementById("compare-close").addEventListener("click", () => compareDialog.close());
compareDialog.addEventListener("click", (event) => { if (event.target === compareDialog) compareDialog.close(); }); // the dim area
compareDialog.addEventListener("close", () => compareOpen.focus());
document.getElementById("compare-clear").addEventListener("click", () => {
  picked = [];
  syncCompare();
  document.querySelector(".compare-pick")?.focus();
});
