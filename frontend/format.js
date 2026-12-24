// Small helpers that turn numbers, times and addresses into text, and decide what a result is.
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

