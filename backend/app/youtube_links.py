"""Find YouTube video and playlist IDs inside text or HTML.

Every source (Hacker News, Stack Exchange, forums, articles) hands us raw text,
so these functions turn that text into a clean list of IDs.

A video ID is always 11 characters. A playlist ID (a whole course, e.g.
"PL4cUxeGkcC9goXbgTDQ0n_4TBzOO0ocPR") is longer, so is_playlist() can tell them
apart by length alone and both fit in the same video_id column.
"""

import html
import re

# A video ID is always 11 characters from this alphabet.
_ID = r"(?P<id>[A-Za-z0-9_-]{11})"

# The link shapes people paste. Each one ends right where the ID starts.
_PATTERNS = [
    r"youtube(?:-nocookie)?\.com/watch\?(?:[^\s\"'<>#]*?&)?v=",  # watch?v=ID, also when v= isn't first
    r"youtube(?:-nocookie)?\.com/(?:embed|shorts|live|v)/",  # /embed/ID, /shorts/ID, /live/ID, /v/ID
    r"youtu\.be/",  # short links
]

# After the ID there must be a character that can't be part of an ID,
# so "abcdefghijkXYZ" (14 characters) isn't cut down to a fake 11-character ID.
_LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.|m\.|music\.)?(?:" + "|".join(_PATTERNS) + r")" + _ID + r"(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)

# A playlist link: youtube.com/playlist?list=ID (or the old view_play_list).
# watch?v=VIDEO&list=... is a video inside a playlist and is caught as a video above.
_PLAYLIST_RE = re.compile(
    r"(?:https?://)?(?:www\.|m\.|music\.)?youtube\.com/(?:playlist|view_play_list)\?(?:[^\s\"'<>#]*?&)?list="
    r"(?P<pid>[A-Za-z0-9_-]{12,64})(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)

# A start time such as t=90, t=90s, t=1m30s or start=90.
_TIME_RE = re.compile(r"[?&#](?:t|start)=(?:(?P<h>\d+)h)?(?:(?P<m>\d+)m)?(?:(?P<s>\d+)s?)?", re.IGNORECASE)


def extract_video_ids(text: str | None) -> list[str]:
    """Return the unique video IDs in `text`, in the order they first appear."""
    return [video_id for video_id, _ in extract_video_links(text)]


def extract_video_links(text: str | None) -> list[tuple[str, int | None]]:
    """Return (video_id, start_seconds) pairs, one per unique video.

    start_seconds is None when the link has no time. When the same video is
    linked twice, the first link wins.
    """
    if not text:
        return []
    # HTML writes & as &amp; inside links, so decode entities first.
    text = html.unescape(text)

    found: dict[str, int | None] = {}
    for match in _LINK_RE.finditer(text):
        video_id = match.group("id")
        if video_id in found:
            continue
        found[video_id] = _start_seconds(text, match.end())
    return list(found.items())


def _start_seconds(text: str, link_end: int) -> int | None:
    """Read a start time from the rest of the link, if it has one."""
    rest = re.match(r"[^\s\"'<>]*", text[link_end:]).group(0)
    time = _TIME_RE.search(rest)
    if not time or not any(time.group(g) for g in ("h", "m", "s")):
        return None
    hours, minutes, seconds = (int(time.group(g) or 0) for g in ("h", "m", "s"))
    return hours * 3600 + minutes * 60 + seconds


def is_playlist(youtube_id: str) -> bool:
    """True for a playlist ID, False for an 11-character video ID or a book/course/repo ID (app/resources.py)."""
    return len(youtube_id) != 11 and ":" not in youtube_id


def extract_youtube_links(text: str | None) -> list[tuple[str, int | None]]:
    """Like extract_video_links(), but playlists count too, in the order they appear.

    Playlists have no start time, so theirs is always None.
    """
    if not text:
        return []
    text = html.unescape(text)
    found: dict[str, tuple[int, int | None]] = {}  # id -> (position, start)
    for match in _LINK_RE.finditer(text):
        found.setdefault(match.group("id"), (match.start(), _start_seconds(text, match.end())))
    for match in _PLAYLIST_RE.finditer(text):
        found.setdefault(match.group("pid"), (match.start(), None))
    return [(youtube_id, start) for youtube_id, (_, start) in sorted(found.items(), key=lambda kv: kv[1][0])]


def watch_url(youtube_id: str) -> str:
    """The link a user opens: the playlist page for a playlist, youtu.be for a video."""
    if is_playlist(youtube_id):
        return f"https://www.youtube.com/playlist?list={youtube_id}"
    return f"https://youtu.be/{youtube_id}"
