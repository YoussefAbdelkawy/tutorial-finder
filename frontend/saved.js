// My list: results saved in this browser (no account), the list panel and the "Copy link" button.
// Saved items live in localStorage under "saved"; if storage is blocked they last for this visit only.
const SAVED_KEY = "saved";
const SAVED_MAX = 200;
const copyLink = document.getElementById("copy-link");
const listButton = document.getElementById("my-list");
const listPanel = document.getElementById("mylist");
const listItems = document.getElementById("mylist-items");
const listEmpty = document.getElementById("mylist-empty");
const mineNote = document.getElementById("mine-note");

function readSaved() {
  try {
    const items = JSON.parse(localStorage.getItem(SAVED_KEY));
    return Array.isArray(items) ? items.filter((s) => s && s.id && s.url) : [];
  } catch { return []; }
}
let saved = readSaved();
function writeSaved() {
  try { localStorage.setItem(SAVED_KEY, JSON.stringify(saved)); } catch { /* private mode: kept for this visit */ }
}
const isSaved = (id) => saved.some((s) => s.id === id);

function toggleSaved(result) {
  if (isSaved(result.video_id)) saved = saved.filter((s) => s.id !== result.video_id);
  else {
    const item = { id: result.video_id, title: result.title || host(result.url), url: result.url, type: kindOf(result), savedAt: Date.now() };
    saved = [item, ...saved].slice(0, SAVED_MAX);
  }
  writeSaved();
  showSavedCount();
  return isSaved(result.video_id);
}

// The bookmark on a card: a toggle button with its state in aria-pressed.
function saveButton(result) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "save";
  b.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-bookmark"/></svg>';
  const show = (on) => {
    b.setAttribute("aria-pressed", String(on));
    b.title = on ? "Remove from my list" : "Save to my list";
    b.setAttribute("aria-label", `${b.title}: ${result.title || host(result.url)}`);
  };
  show(isSaved(result.video_id));
  b.addEventListener("click", () => {
    show(toggleSaved(result));
    if (!listPanel.hidden) showList();
  });
  return b;
}

function showSavedCount() {
  listButton.textContent = saved.length ? `My list (${saved.length})` : "My list";
}

function say(text) {
  mineNote.textContent = text;
  clearTimeout(say.timer);
  say.timer = setTimeout(() => { mineNote.textContent = ""; }, 3000);
}

async function copyText(text, done) {
  try {
    await navigator.clipboard.writeText(text);
    say(done);
  } catch {
    say("Couldn't copy here. Select and copy it by hand instead.");
  }
}

// The address bar already holds the search, tab and level (syncUrl), so the link is just that.
copyLink.addEventListener("click", () => copyText(location.href, "Link copied"));
document.getElementById("copy-list").addEventListener("click", () => {
  if (!saved.length) return say("Your list is empty.");
  copyText(saved.map((s) => `${s.title} - ${s.url}`).join("\n"), "List copied");
});

function showList() {
  listEmpty.hidden = saved.length > 0;
  document.getElementById("copy-list").hidden = !saved.length;
  listItems.replaceChildren(...saved.map((s) => {
    const li = document.createElement("li");
    const a = document.createElement("a");
    a.href = safeHref(s.url);
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = s.title;
    const type = document.createElement("span");
    type.className = "mylist-type";
    type.textContent = KINDS[s.type]?.[0] || "Link";
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "clear";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove ${s.title} from my list`);
    remove.addEventListener("click", () => {
      saved = saved.filter((x) => x.id !== s.id);
      writeSaved();
      showSavedCount();
      showList();
    });
    li.append(a, type, remove);
    return li;
  }));
}

function setList(open) {
  listPanel.hidden = !open;
  listButton.setAttribute("aria-expanded", String(open));
  document.body.classList.toggle("listing", open);
  if (open) { saved = readSaved().length ? readSaved() : saved; showList(); }
  else if (current.length) render(); // cards show their saved state again
}
listButton.addEventListener("click", () => setList(listPanel.hidden));
form.addEventListener("submit", () => { if (!listPanel.hidden) setList(false); });

// "Copy link" only makes sense once there is a search in the address.
function syncSaved() {
  copyLink.hidden = !new URLSearchParams(location.search).get("q");
}

showSavedCount();
syncSaved();
if (new URLSearchParams(location.search).get("list") === "1") setList(true);
