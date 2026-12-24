// The logic that needs no browser: finding video ids, batching them, and writing the line.
// content.js uses it in the page; the tests run it in Node.
(function (root) {
  "use strict";

  var ID = /^[A-Za-z0-9_-]{11}$/;
  var MAX_BATCH = 30; // what /api/why accepts at once
  var DEFAULT_SITE = "https://tutorial-finder-black.vercel.app";
  var QUOTE_CHARS = 160;

  // The video id in a YouTube link: /watch?v=ID only. Shorts, playlists, channels and others give null.
  function extractVideoId(href) {
    if (typeof href !== "string" || !href) return null;
    var url;
    try {
      url = new URL(href, "https://www.youtube.com");
    } catch (e) {
      return null;
    }
    if (url.protocol !== "https:" || url.hostname !== "www.youtube.com" || url.pathname !== "/watch") return null;
    var id = url.searchParams.get("v");
    return id && ID.test(id) ? id : null;
  }

  // Unique ids from a list of links, in order.
  function extractVideoIds(hrefs) {
    var seen = {};
    var out = [];
    (hrefs || []).forEach(function (href) {
      var id = extractVideoId(href);
      if (id && !seen[id]) {
        seen[id] = true;
        out.push(id);
      }
    });
    return out;
  }

  // Ids not asked yet, cut into groups of at most 30. Marks them asked in `asked` (an object used as a set).
  function nextBatches(ids, asked, max) {
    max = max || MAX_BATCH;
    var fresh = [];
    (ids || []).forEach(function (id) {
      if (ID.test(id) && !asked[id] && fresh.indexOf(id) === -1) fresh.push(id);
    });
    var batches = [];
    for (var i = 0; i < fresh.length; i += max) batches.push(fresh.slice(i, i + max));
    fresh.forEach(function (id) { asked[id] = true; });
    return batches;
  }

  // The site address from the options page: https only, no path. Anything else gives null.
  function normalizeSite(value) {
    var url;
    try {
      url = new URL(String(value || "").trim());
    } catch (e) {
      return null;
    }
    if (url.protocol !== "https:" || !url.hostname || url.username || url.password) return null;
    return url.origin;
  }

  function apiUrl(site, ids) {
    return site + "/api/why?ids=" + ids.map(encodeURIComponent).join(",");
  }

  function plural(n, one, many) {
    return n + " " + (n === 1 ? one : many);
  }

  // "Recommended by 3 people on 2 sites", or null when nobody recommended it.
  function lineText(entry) {
    var people = entry && entry.recommenders;
    if (!people || people < 1) return null;
    var text = "Recommended by " + plural(people, "person", "people");
    if (entry.sites > 0) text += " on " + plural(entry.sites, "site", "sites");
    return text;
  }

  function clip(text) {
    text = String(text || "").replace(/\s+/g, " ").trim();
    return text.length <= QUOTE_CHARS ? text : text.slice(0, QUOTE_CHARS).replace(/\s+\S*$/, "") + "...";
  }

  // "Warning: ..." only when the API sent a real warning with text.
  function warningText(entry) {
    var warning = entry && entry.warning;
    var said = warning && clip(warning.text);
    return said ? "Warning: " + said : null;
  }

  // The tooltip: the best quote and who said it.
  function tooltipText(entry) {
    var quote = entry && entry.best_quote;
    var said = quote && clip(quote.text);
    if (!said) return null;
    var who = quote.author || quote.site;
    return '"' + said + '"' + (who ? " - " + who : "");
  }

  var lib = {
    DEFAULT_SITE: DEFAULT_SITE,
    MAX_BATCH: MAX_BATCH,
    extractVideoId: extractVideoId,
    extractVideoIds: extractVideoIds,
    nextBatches: nextBatches,
    normalizeSite: normalizeSite,
    apiUrl: apiUrl,
    lineText: lineText,
    warningText: warningText,
    tooltipText: tooltipText,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = lib;
  else root.TutorialFinder = lib;
})(typeof globalThis !== "undefined" ? globalThis : this);
