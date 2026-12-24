// Runs on YouTube pages. Finds video links, asks the Tutorial Finder site what it knows about them
// (video ids only, no cookies), and adds one small line under each known video's title.
(function () {
  "use strict";
  var lib = globalThis.TutorialFinder;
  if (!lib) return;

  var CARDS = [
    "ytd-compact-video-renderer", "ytd-rich-item-renderer", "ytd-video-renderer", "ytd-grid-video-renderer",
    "yt-lockup-view-model", "ytd-rich-grid-media",
  ].join(",");
  var TITLES = "#video-title, h3, .yt-lockup-metadata-view-model-wiz__heading-reset";
  var DEBOUNCE_MS = 700;
  var THROTTLE_MS = 1000;

  var known = {}; // id -> entry from the API, kept so a card YouTube redraws gets its line again
  var asked = {}; // ids already asked about in this page session
  var site = lib.DEFAULT_SITE;
  var timer = null;
  var lastScan = 0;
  var blockedUntil = 0;
  var delay = 30000; // first back-off after an error; doubles up to 10 minutes

  function cardsWithIds() {
    var out = [];
    document.querySelectorAll('a[href*="/watch?v="]').forEach(function (a) {
      var id = lib.extractVideoId(a.getAttribute("href"));
      var card = a.closest(CARDS);
      if (id && card) out.push({ id: id, card: card });
    });
    return out;
  }

  function inject(card, id) {
    var entry = known[id];
    if (!entry || card.getAttribute("data-tf-id") === id) return; // never twice
    var text = lib.lineText(entry);
    var warning = lib.warningText(entry);
    if (!text && !warning) return;
    var title = card.querySelector(TITLES);
    if (!title || !title.parentElement) return; // YouTube changed its page: do nothing rather than break it
    var line = document.createElement("div");
    line.className = "tf-line";
    line.setAttribute("role", "group");
    if (text) {
      var ok = document.createElement("span");
      ok.className = "tf-ok";
      ok.setAttribute("aria-hidden", "true");
      ok.textContent = "\u2713";
      line.appendChild(ok);
      line.appendChild(document.createTextNode(text));
    }
    if (warning) {
      var warn = document.createElement("span");
      warn.className = "tf-warn";
      warn.textContent = warning;
      line.appendChild(warn);
    }
    var tip = lib.tooltipText(entry);
    var label = [text, warning, tip].filter(Boolean).join(". ");
    line.setAttribute("aria-label", label);
    if (tip) line.title = tip;
    title.parentElement.insertAdjacentElement("afterend", line);
    card.setAttribute("data-tf-id", id);
  }

  function paint(cards) {
    cards.forEach(function (c) {
      try {
        inject(c.card, c.id);
      } catch (e) {
        /* one odd card must not stop the rest */
      }
    });
  }

  async function ask(batch) {
    try {
      var response = await fetch(lib.apiUrl(site, batch), { credentials: "omit", cache: "default" });
      if (!response.ok) throw new Error("status " + response.status);
      var body = await response.json();
      (body.results || []).forEach(function (entry) {
        if (entry && typeof entry.id === "string") known[entry.id] = entry;
      });
      delay = 30000;
    } catch (e) {
      // 429, offline, site down: say nothing, try these ids again later
      batch.forEach(function (id) { delete asked[id]; });
      blockedUntil = Date.now() + delay;
      delay = Math.min(delay * 2, 600000);
    }
  }

  async function scan() {
    timer = null;
    lastScan = Date.now();
    var cards = cardsWithIds();
    paint(cards);
    if (Date.now() < blockedUntil) return schedule(blockedUntil - Date.now() + 100);
    var batches = lib.nextBatches(cards.map(function (c) { return c.id; }), asked);
    for (var i = 0; i < batches.length; i++) {
      await ask(batches[i]);
      if (Date.now() < blockedUntil) break;
    }
    paint(cardsWithIds());
  }

  function schedule(ms) {
    if (timer) return;
    var wait = ms == null ? Math.max(DEBOUNCE_MS, lastScan + THROTTLE_MS - Date.now()) : ms;
    timer = setTimeout(scan, wait);
  }

  function start() {
    new MutationObserver(function () { schedule(); }).observe(document.body, { childList: true, subtree: true });
    document.addEventListener("yt-navigate-finish", function () { schedule(); });
    schedule(200);
  }

  try {
    chrome.storage.sync.get({ site: lib.DEFAULT_SITE }, function (stored) {
      site = lib.normalizeSite(stored && stored.site) || lib.DEFAULT_SITE;
      start();
    });
  } catch (e) {
    start();
  }
})();
