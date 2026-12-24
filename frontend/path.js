// Learning path: the current results put in an order to follow, from a first step to an advanced one.
// buildPath is a plain function on the result list (no page needed), so backend/tests/test_path.py can run it.
const PATH_QUICK_S = 60 * 60; // "short enough to start with": about an hour
const PATH_MIN_STEPS = 3; // fewer than this is not a path, so the normal list stays
const PATH_MAX_STEPS = 6;

function pathEvidence(r) {
  const level = ["beginner", "intermediate", "advanced"].includes(r.level) ? `${r.level}, ` : "";
  const n = r.recommenders || 0;
  return `${level}${n ? `recommended by ${n} ${n === 1 ? "person" : "people"}` : "matches your search"}`;
}

// Results come best first. Anything with a real warning is left out, and no result is used twice.
function buildPath(results) {
  const ok = results.filter((r) => !(r.warnings || []).length);
  const used = new Set();
  const take = (test) => {
    const found = ok.find((r) => !used.has(r.video_id) && test(r));
    if (found) used.add(found.video_id);
    return found;
  };
  const quick = (r) => (isVideo(r) && !r.is_playlist && r.duration_s > 0 && r.duration_s <= PATH_QUICK_S) || kindOf(r) === "article";
  const long = (r) => isVideo(r) && (r.is_playlist || r.duration_s > PATH_QUICK_S);
  const plan = [
    ["Start here", () => take((r) => r.level === "beginner" && quick(r)) || take((r) => r.level === "beginner")],
    ["Then a course", () => take((r) => kindOf(r) === "course")],
    ["Then go deeper", () => take((r) => kindOf(r) === "book") || take(long)],
    ["Next, a step up", () => take((r) => r.level === "intermediate")],
    ["Finally, advanced", () => take((r) => r.level === "advanced")],
  ];
  const steps = [];
  for (const [lead, pick] of plan) {
    const result = pick();
    if (result) steps.push({ result, why: `${lead}: ${pathEvidence(result)}` });
  }
  return steps.slice(0, PATH_MAX_STEPS);
}

// Each step: its number, why it is there, then the usual card (so it can be saved or compared).
function pathSteps(steps) {
  return steps.map(({ result, why }, i) => {
    const li = document.createElement("li");
    li.className = "step";
    const head = document.createElement("p");
    head.className = "step-why";
    const n = document.createElement("span");
    n.className = "step-n";
    n.innerHTML = `<span class="visually-hidden">Step </span>${i + 1}`;
    head.append(n, why);
    const inner = document.createElement("ul");
    inner.className = "step-card";
    inner.append(card(result));
    li.append(head, inner);
    return li;
  });
}

// The toggle sits with the filters; the address keeps ?path=1 (see syncUrl).
const inPage = typeof document !== "undefined"; // false when a test loads this file to run buildPath alone
const pathButton = inPage ? document.getElementById("path-toggle") : null;
const pathNote = inPage ? document.getElementById("path-note") : null;
if (pathButton) {
  pathButton.addEventListener("click", () => {
    pathOn = !pathOn;
    pathButton.setAttribute("aria-pressed", String(pathOn));
    render();
  });
}
