"""Tell when a recommendation comes from the video's own maker.

A page, post or comment that links a video made by the same person or brand
is promotion, not a recommendation, whoever it is: a brand's site linking its
channels, a blogger embedding their own video, a forum user posting their own
upload. Any one of these signals says so:

- the site's name matches the channel's name (kevinstratvert.com, "Kevin Stratvert");
- the page names its owner, and that owner is the channel: its author or site
  name (<meta name="author">, og:site_name, JSON-LD author/publisher, the
  byline or rel="author" link of a blog post), or a link
  to the channel among the site's own social links (header, footer, menus,
  JSON-LD "sameAs", "subscribe" links);
- the person who posted it has the channel's name;
- the channel's full name is in the site's footer or copyright line ("© Cameron
  McKenzie"): the site is the channel owner's own, even on pages with no byline;
- the channel's own description names the site (theserverside.com) or the
  company that published the page ("TechTarget"), so the page is the
  channel's own even when its byline is hidden.

Names match when they are the same once spaces and case are dropped, or one is
most of the other, or the channel name starts with a made-up brand name
(howcast.com owns "HowcastSportsFitness"). One shared English word doesn't
count: python.org doesn't own "Python Simplified".
"""

import html
import json
import re

from app.spelling import english_words

BRAND_MIN_CHARS = 5  # shorter names are too likely to start a channel name by chance

# Parts of a host name that say nothing about who owns it.
_GENERIC_HOST_PARTS = frozenset(
    "www m en blog blogs docs help support learn app apps shop store forum forums news com org net edu gov co io "
    "uk us ca au de fr in ai dev tv me info".split()
)
# Big platforms: their name on a page (og:site_name "Medium") says who hosts it, not who wrote it.
_PLATFORMS = frozenset("medium reddit youtube dev devcommunity substack wordpress blogger quora github wix "
                       "hashnode linkedin facebook twitter x instagram tiktok pinterest".split())

_YOUTUBE_PATH_RESERVED = frozenset("watch embed shorts live playlist results feed channel c user v redirect "
                                   "about t premium kids music gaming account".split())
_CHANNEL_LINK_RE = re.compile(
    r"youtube\.com/(?:(channel)/(UC[\w-]{22})|@([\w.-]{3,})|(?:c|user)/([\w.-]{3,})|([A-Za-z0-9]{3,})(?=[/?\"'#\s]|$))",
    re.IGNORECASE,
)
_CHROME_RE = re.compile(r"<(nav|header|footer|aside)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.S)
_ANCHOR_RE = re.compile(r"<a\b([^>]*)>(.*?)</a\s*>", re.IGNORECASE | re.S)
_FOLLOW_RE = re.compile(r"\b(subscribe|follow (us|me)|my (youtube )?channel|our (youtube )?channel)\b", re.IGNORECASE)
_META_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r"""([\w:-]+)\s*=\s*["']([^"']*)["']""")
_LD_RE = re.compile(r"<script\b[^>]*application/ld\+json[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.S)
_OWNER_META = {"author", "og:site_name", "article:author", "twitter:creator", "application-name", "parsely-author",
               "sailthru.author", "dc.creator", "byl", "cxenseparse:author", "article:author_name"}
_AUTHOR_LINK_RE = re.compile(r"""<a\b[^>]*\brel=["'][^"']*\bauthor\b[^"']*["'][^>]*>(.*?)</a\s*>""", re.IGNORECASE | re.S)
# "independently owned & operated by <a href=youtube.com/@cameronmcnz>": the site says the channel runs it.
# Read from the raw page, scripts included (one site puts it in a banner script).
_RUN_BY_CHANNEL_RE = re.compile(
    r"\b(?:owned|operated|run|created|founded|maintained|made|built|written|hosted)\s+by\b.{0,120}?"
    r"youtube\.com/(@[\w.-]{3,}|channel/UC[\w-]{22})",
    re.IGNORECASE | re.S,
)
_FOOTER_RE = re.compile(r"<footer\b[^>]*>(.*?)</footer\s*>", re.IGNORECASE | re.S)
_COPYRIGHT_RE = re.compile(r"""<[^>]+class=["'][^"']*\bcopyright\b[^"']*["'][^>]*>(.*?)</""", re.IGNORECASE | re.S)
FOOTER_PREFIX = "text:"  # an owners entry holding footer text, matched by the channel's full name
FOOTER_CHARS = 120
MIN_FOOTER_NAME = 8  # a channel name this long (squashed) found in a footer is the site's owner
_BYLINE_RE = re.compile(r"""<[^>]+class=["'][^"']*\b(?:byline|author-name|author__name|post-author)\b[^"']*["'][^>]*>(.*?)</""",
                        re.IGNORECASE | re.S)


def _squash(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def is_own_site(site: str | None, channel: str | None) -> bool:
    """True when the site's name and the channel's name match (kevinstratvert.com and "Kevin Stratvert")."""
    owner = _squash(channel)
    if len(owner) < 4 or not site:
        return False
    for part in site.lower().split("."):
        part = part.replace("-", "")
        if len(part) < 4 or part in _GENERIC_HOST_PARTS:
            continue
        if _names_match(part, owner):
            return True
    return False


def _names_match(name: str, owner: str) -> bool:
    """name and owner are already squashed (lowercase letters and digits only)."""
    if len(name) < 4 or len(owner) < 4:
        return False
    # most of the channel name ("mdecks" in "mDecks Music"), not one shared word ("python" in "Python Simplified")
    if (name in owner and len(name) >= len(owner) / 2) or (len(owner) >= 6 and owner in name):
        return True
    return len(name) >= BRAND_MIN_CHARS and owner.startswith(name) and name not in english_words()


def is_same_owner(owner: str | None, channel: str | None, channel_id: str | None = None) -> bool:
    """True when a page owner (a name, an @handle or a channel ID from page_owners) is the video's channel."""
    if not owner:
        return False
    if owner.startswith(FOOTER_PREFIX):  # "© 2024 Cameron McKenzie. All rights reserved."
        name = _squash(channel)
        return len(name) >= MIN_FOOTER_NAME and name in _squash(owner[len(FOOTER_PREFIX):])
    if owner.startswith("UC") and len(owner) == 24:
        return bool(channel_id) and owner == channel_id
    name = _squash(owner)
    return name not in _PLATFORMS and _names_match(name, _squash(channel))


def page_owners(markup: str | None) -> list[str]:
    """Who a web page belongs to: names and YouTube channels it says are its own (read before scripts are removed)."""
    if not markup:
        return []
    owners: list[str] = []
    for tag in _META_RE.findall(markup):
        attrs = {k.lower(): v for k, v in _ATTR_RE.findall(tag)}
        if (attrs.get("name") or attrs.get("property") or "").lower() in _OWNER_META and attrs.get("content"):
            owners.append(re.sub(r"^\s*by\s+", "", html.unescape(attrs["content"]), flags=re.IGNORECASE).lstrip("@"))
    for inner in _AUTHOR_LINK_RE.findall(markup)[:3] + _BYLINE_RE.findall(markup)[:3]:  # "By Cameron McKenzie"
        name = re.sub(r"^\s*by\s+", "", html.unescape(re.sub(r"<[^>]+>", " ", inner)), flags=re.IGNORECASE)
        name = re.sub(r"\s+", " ", name).strip()
        if 3 <= len(name) <= 60:
            owners.append(name)
    for block in _LD_RE.findall(markup):
        owners += _ld_owners(block)
    for handle in _RUN_BY_CHANNEL_RE.findall(html.unescape(markup))[:2]:
        owners.append(handle.removeprefix("channel/"))  # "@cameronmcnz" or "UC..."
    for inner in _FOOTER_RE.findall(markup)[-1:] + _COPYRIGHT_RE.findall(markup)[:1]:
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        for start in range(0, min(len(text), FOOTER_CHARS * 3), FOOTER_CHARS - 20):  # overlapping, so no name is cut
            owners.append(FOOTER_PREFIX + text[start:start + FOOTER_CHARS])
    chrome = " ".join(m.group(0) for m in _CHROME_RE.finditer(markup))
    owners += _channels(chrome)
    for attrs, inner in _ANCHOR_RE.findall(markup):
        if "youtube.com" in attrs.lower() and (_FOLLOW_RE.search(inner) or _FOLLOW_RE.search(attrs)):
            owners += _channels(attrs)
    return list(dict.fromkeys(o.strip()[:128] for o in owners if o and o.strip()))[:20]


def _channels(text: str) -> list[str]:
    found = []
    for match in _CHANNEL_LINK_RE.finditer(html.unescape(text)):
        channel_id, handle, legacy, vanity = match.group(2), match.group(3), match.group(4), match.group(5)
        if vanity and vanity.lower() in _YOUTUBE_PATH_RESERVED:
            continue
        found.append(channel_id or handle or legacy or vanity)
    return found


def _ld_owners(block: str) -> list[str]:
    try:
        data = json.loads(html.unescape(block))
    except ValueError:
        return []
    found: list[str] = []

    def walk(node, depth=0):
        if depth > 4:
            return
        if isinstance(node, list):
            for item in node[:20]:
                walk(item, depth + 1)
        elif isinstance(node, dict):
            for key in ("author", "publisher", "creator"):
                value = node.get(key)
                if isinstance(value, str):
                    found.append(value)
                elif isinstance(value, (dict, list)):
                    for item in value if isinstance(value, list) else [value]:
                        if isinstance(item, dict) and isinstance(item.get("name"), str):
                            found.append(item["name"])
                        if isinstance(item, dict):
                            found.extend(_channels(" ".join(_strings(item.get("sameAs")))))
            if node.get("@type") in ("Organization", "Person", "WebSite"):
                if isinstance(node.get("name"), str):
                    found.append(node["name"])
                found.extend(_channels(" ".join(_strings(node.get("sameAs")))))
            if "@graph" in node:
                walk(node["@graph"], depth + 1)

    walk(data)
    return found


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


def named_in_about(site: str | None, owners, about: str | None) -> bool:
    """True when the channel's description names the site or the page's owner.

    Platforms (medium.com, "Reddit") don't count: a channel linking its Medium profile doesn't own
    every Medium post. Plain English words ("Python") don't count as owner names either.
    """
    if not about:
        return False
    host = (site or "").lower().removeprefix("www.")
    if host and host.split(".")[0] not in _PLATFORMS and "." in host:
        if re.search(rf"(?<![\w.-]){re.escape(host)}(?![\w-])", about):
            return True
    words = about.split()
    for owner in owners or ():
        if owner.startswith("@") and owner.lower() in words[:1]:  # about starts with the channel's own @handle
            return True
        if owner.startswith(FOOTER_PREFIX) or owner.startswith("@"):
            continue
        name = re.sub(r"\s+", " ", owner).strip().lower()
        squashed = _squash(name)
        if (len(squashed) >= BRAND_MIN_CHARS and squashed not in _PLATFORMS and squashed not in english_words()
                and not (name.startswith("uc") and len(name) == 24)
                and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", about)):
            return True
    return False


def is_self_promotion(site: str | None, author: str | None, owners, channel: str | None,
                      channel_id: str | None = None, about: str | None = None) -> bool:
    """True when whoever posted the link is the video's own channel (see the module notes).

    about: the channel's handle and description, lowercase (app/channel_about.py).
    """
    if not channel and not channel_id:
        return False
    if is_own_site(site, channel) or named_in_about(site, owners, about):
        return True
    if author and author.lower() != (site or "").lower() and is_same_owner(author, channel, channel_id):
        return True
    return any(is_same_owner(o, channel, channel_id) for o in owners or ())
