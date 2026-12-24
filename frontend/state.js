// Page state: the elements we draw into, the filter choices, and the constants the other files share.
// The files below are plain scripts loaded in order (see index.html), so they share one scope.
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
let pathOn = false; // the learning path view (?path=1)
let pathShown = false; // the list on screen is a path, not the ranked list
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

