// Theme switch, example searches, recent searches, the / shortcut, back button and the first search.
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
