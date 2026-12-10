"""Find books, courses, articles and GitHub repos that people link to.

People who answer "what's the best way to learn X?" link more than videos:
a book on Amazon or Goodreads, a course on Coursera or Udemy, a blog post, a
GitHub repo. This module recognises those links in text, Markdown or HTML and
turns each into a stable ID, so the same resource linked from ten threads is
counted as one item with ten recommenders.

    find_resources('Read <a href="https://www.amazon.com/Clean-Code/dp/0132350882">Clean Code</a>')
    -> [Resource(id="book:amazon.com/dp/0132350882", kind="book", url="https://amazon.com/dp/0132350882",
                 title="Clean Code")]

An ID is "<kind>:<host><path>" with the parts that don't change what the link
points to removed (www., tracking parameters, trailing slash, the book's name
in an Amazon link). It fits in the same column as video IDs and can't be
mistaken for one: YouTube IDs never contain ":".

Only link shapes we know are a single book, course, article or repo count.
A link to a site's home page, a search page or a profile says nothing about
which resource to use, so it is ignored. Page menus, headers and footers are
dropped before reading HTML: their links are the site's own navigation.
"""

import html
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

KINDS = ("book", "course", "article", "repo")
MAX_TITLE_CHARS = 200

# GitHub paths that are pages of GitHub itself, not someone's repo.
_GITHUB_RESERVED = frozenset(
    "about apps blog collections contact customer-stories enterprise events explore features issues login "
    "marketplace new notifications orgs pricing pulls readme search security settings site sponsors team "
    "topics trending users join signup codespaces copilot solutions resources".split()
)

_URL_RE = re.compile(r"https?://[^\s\"'<>()\[\]{}|\\^`]+", re.IGNORECASE)
_ANCHOR_RE = re.compile(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a\s*>", re.IGNORECASE | re.S)
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]{1,300})\]\((https?://[^)\s]+)\)")
_CHROME_RE = re.compile(r"<(nav|header|footer|aside)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_ASIN_RE = re.compile(r"/(?:dp|gp/product|gp/aw/d|gp/offer-listing|exec/obidos/asin)/([A-Z0-9]{10})(?:[/?]|$)", re.IGNORECASE)


@dataclass(frozen=True)
class Resource:
    id: str  # "book:amazon.com/dp/0132350882"
    kind: str  # book / course / article / repo
    url: str  # the clean link a user opens
    title: str | None  # the link's text, or a name read from the URL; None when neither says anything


def is_resource_id(item_id: str) -> bool:
    """True for a book, course, article or repo ID; False for a YouTube video or playlist ID."""
    return ":" in item_id


def kind_of(item_id: str) -> str:
    """"video", "playlist", or the resource kind ("book", "course", "article", "repo")."""
    if is_resource_id(item_id):
        return item_id.split(":", 1)[0]
    return "video" if len(item_id) == 11 else "playlist"


def resource_url(item_id: str) -> str:
    """The link to open for a resource ID."""
    return "https://" + item_id.split(":", 1)[1]


def _host(netloc: str) -> str:
    host = netloc.lower().split("@")[-1].split(":")[0]
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host


def _slug_title(slug: str) -> str | None:
    """'Clean-Code-Handbook-Craftsmanship' -> 'Clean Code Handbook Craftsmanship'."""
    words = re.sub(r"[-_+]+", " ", unquote(slug)).strip()
    words = re.sub(r"\s+[0-9a-f]{8,}$", "", words)  # Medium's "-1a2b3c4d5e6f" post suffix
    if not re.search(r"[A-Za-z]{2}", words) or re.fullmatch(r"[\d\s]+", words):
        return None
    return words if any(c.isupper() for c in words) else words[:1].upper() + words[1:]


def _seg(path: str) -> list[str]:
    return [s for s in path.split("/") if s]


def classify(url: str) -> Resource | None:
    """The resource a link points to, or None when it isn't a book, course, article or repo we recognise."""
    try:
        parts = urlsplit(html.unescape(url.strip()).rstrip(".,;:!?)"))
    except ValueError:
        return None
    if parts.scheme not in ("http", "https", ""):
        return None
    host, segs = _host(parts.netloc), _seg(parts.path)
    if "." not in host or re.fullmatch(r"[\d.]+", host):
        return None  # "localhost" or an IP: a link the page's builder left in, not a public resource
    found = (
        _repo(host, segs) or _book(host, segs, parts) or _course(host, segs) or _article(host, segs)
    )
    if found is None:
        return None
    kind, canonical, title = found
    return Resource(id=f"{kind}:{canonical}", kind=kind, url="https://" + canonical, title=title)


def page_as_article(url: str, loose: bool = False) -> Resource | None:
    """A web search result as an article: a single post or guide, not a home page, a section or a shop.

    classify() only knows articles on blog sites; a search result for "how to become a hairdresser"
    is mostly career guides on other sites, which name the post in the address: /how-to-become-a-barber.
    loose: the page was found by searching for the subject itself, so any page below the home page
    counts (/careers/hairdresser.html), not only an address that reads like a post's name.
    """
    found = classify(url)
    if found is not None:
        return found if found.kind == "article" else None  # a book, course or repo is not an article
    try:
        parts = urlsplit(html.unescape(url.strip()))
    except ValueError:
        return None
    host, segs = _host(parts.netloc), _seg(parts.path)
    if parts.scheme not in ("http", "https") or "." not in host or not segs:
        return None
    if host.endswith("wikipedia.org") and segs[0] == "wiki" and len(segs) == 2 and ":" not in segs[1]:
        return Resource(f"article:{host}/wiki/{segs[1]}", "article", f"https://{host}/wiki/{segs[1]}",
                        unquote(segs[1]).replace("_", " "))
    slug = re.sub(r"\.(?:html?|php|aspx?)$", "", segs[-1], flags=re.I)
    if slug.lower() in _ARTICLE_SECTIONS or len(slug) < (4 if loose else 8):
        return None
    if not loose and not re.search(r"[a-z]{2,}[-_][a-z]{2,}", slug, re.I):
        return None
    path = f"{host}/{'/'.join(segs)}"
    return Resource(f"article:{path.lower()}", "article", "https://" + path, _slug_title(slug))


def _repo(host: str, segs: list[str]):
    if host not in ("github.com", "gitlab.com", "codeberg.org") or len(segs) < 2:
        return None
    owner, repo = segs[0], segs[1].removesuffix(".git")
    if owner.lower() in _GITHUB_RESERVED or not re.fullmatch(r"[\w.-]+", owner + repo):
        return None
    if len(segs) > 2 and segs[2] not in ("tree", "blob", "wiki", "#readme", "-"):
        return None  # issues, pull requests, releases... are about the repo, not a recommendation of it
    return "repo", f"{host}/{owner}/{repo}".lower(), f"{owner}/{repo}"


def _book(host: str, segs: list[str], parts):
    if re.fullmatch(r"amazon\.[a-z.]+|amzn\.to", host):
        asin = _ASIN_RE.search(parts.path)
        if not asin:
            return None
        before = parts.path[: asin.start()]
        title = _slug_title(_seg(before)[-1]) if _seg(before) else None
        return "book", f"amazon.com/dp/{asin.group(1).upper()}", title
    # goodreads.com/book/show/123-title, and the same book's other pages: /book/123-title/get_a_copy
    show = segs[:2] == ["book", "show"] and len(segs) == 3
    if host == "goodreads.com" and (show or segs[:1] == ["book"] and len(segs) >= 2 and re.match(r"\d", segs[1])):
        slug = segs[2] if show else segs[1]
        number = re.match(r"\d+", slug)
        if number:
            rest = slug[number.end():].lstrip(".-_")
            return "book", f"goodreads.com/book/show/{number.group(0)}", _slug_title(rest) if rest else None
    if host == "oreilly.com" and segs[:2] == ["library", "view"] and len(segs) >= 4:
        return "book", f"oreilly.com/library/view/{segs[2]}/{segs[3]}".lower(), _slug_title(segs[2])
    if host == "manning.com" and len(segs) == 2 and segs[0] == "books":
        return "book", f"manning.com/books/{segs[1]}".lower(), _slug_title(segs[1])
    if host == "pragprog.com" and len(segs) >= 2 and segs[0] == "titles":
        return "book", f"pragprog.com/titles/{segs[1]}".lower(), None
    if host == "leanpub.com" and len(segs) == 1 and segs[0] not in ("bookstore", "courses", "login"):
        return "book", f"leanpub.com/{segs[0]}".lower(), _slug_title(segs[0])
    if (host == "bookshop.org" or host.endswith(".bookshop.org")) and len(segs) >= 3 and segs[:2] == ["p", "books"]:
        return "book", f"bookshop.org/p/books/{segs[2]}".lower(), _slug_title(segs[2])
    if host == "barnesandnoble.com" and len(segs) >= 3 and segs[0] == "w":
        return "book", f"barnesandnoble.com/w/{segs[1]}/{segs[2]}".lower(), _slug_title(segs[1])
    if host == "halleonard.com" and len(segs) >= 3 and segs[0] == "product" and segs[1].isdigit():
        return "book", f"halleonard.com/product/{segs[1]}", _slug_title(segs[2])
    if host == "openlibrary.org" and len(segs) >= 2 and segs[0] == "works":
        return "book", f"openlibrary.org/works/{segs[1]}", _slug_title(segs[2]) if len(segs) > 2 else None
    if re.fullmatch(r"books\.google\.[a-z.]+", host):
        book_id = parse_qs(parts.query).get("id", [""])[0]
        if re.fullmatch(r"[\w-]{6,20}", book_id):
            return "book", f"books.google.com/books?id={book_id}", None
    return None


# host -> how many path segments name one course, after an optional fixed first segment.
_COURSE_PATHS: dict[str, tuple[tuple[str, ...], int]] = {
    "coursera.org": (("learn", "specializations", "professional-certificates"), 2),
    "udemy.com": (("course",), 2),
    "edx.org": (("course", "learn", "professional-certificate"), 2),
    "codecademy.com": (("learn",), 2),
    "freecodecamp.org": (("learn",), 2),
    "udacity.com": (("course",), 2),
    "pluralsight.com": (("courses",), 2),
    "brilliant.org": (("courses",), 2),
    "futurelearn.com": (("courses",), 2),
    "masterclass.com": (("classes",), 2),
    "skillshare.com": (("classes",), 2),
    "ocw.mit.edu": (("courses",), 2),
    "classcentral.com": (("course",), 2),
    "linkedin.com": (("learning",), 2),
    "domestika.org": (("courses",), 2),
    "proko.com": (("course", "courses"), 2),
    "schoolism.com": (("courses",), 2),
    "nma.art": (("courses",), 2),
    "creatureartteacher.com": (("product",), 2),
    "schoolofmotion.com": (("courses",), 2),
    "truefire.com": (("courses", "c"), 2),
}
# Sites that are one course as a whole, so a link anywhere on them recommends it.
_WHOLE_SITE_COURSES = {
    "theodinproject.com": "The Odin Project",
    "course.fast.ai": "Practical Deep Learning (fast.ai)",
    "justinguitar.com": "Justin Guitar",
    "fullstackopen.com": "Full Stack Open",
    "cs50.harvard.edu": "CS50 (Harvard)",
    "missing.csail.mit.edu": "The Missing Semester (MIT)",
    "learncpp.com": "LearnCpp.com",
    "javascript.info": "The Modern JavaScript Tutorial",
    "drawabox.com": "Drawabox",
    "ctrlpaint.com": "Ctrl+Paint",
    "guitartricks.com": "Guitar Tricks",
    "yousician.com": "Yousician",
    "pianote.com": "Pianote",
    "drumeo.com": "Drumeo",
    "wanikani.com": "WaniKani",
    "bunpro.jp": "Bunpro",
}
# Free books that are a whole website.
_WHOLE_SITE_BOOKS = {
    "automatetheboringstuff.com": "Automate the Boring Stuff with Python",
    "eloquentjavascript.net": "Eloquent JavaScript",
    "learnyousomeerlang.com": "Learn You Some Erlang",
    "craftinginterpreters.com": "Crafting Interpreters",
    "guidetojapanese.org": "Tae Kim's Guide to Learning Japanese",
}


_COURSE_WORDS = frozenset("course courses class classes training trainings program programs programme workshop "
                          "workshops masterclass bootcamp".split())
_COURSE_SCHOOLS = ("skilljar.com", "teachable.com", "thinkific.com", "kajabi.com", "podia.com", "maven.com")


def page_as_course(url: str) -> Resource | None:
    """A web search result as one course on any site: /courses/watercolor-for-beginners, academy.x/p/claude-101.

    classify() knows the big course shops; a plain search for "<subject> course" also finds the course
    pages of schools, companies and creators (Anthropic's own courses, a pastry school's lava cake class).
    The address names one course: a course word, then the course's own name, or a course school's page.
    """
    found = classify(url)
    if found is not None:
        return found if found.kind == "course" else None
    try:
        parts = urlsplit(html.unescape(url.strip()))
    except ValueError:
        return None
    host, segs = _host(parts.netloc), [s.lower() for s in _seg(parts.path)]
    if parts.scheme not in ("http", "https") or "." not in host or not segs:
        return None
    school = any(host.endswith("." + h) for h in _COURSE_SCHOOLS)
    at = next((n for n, s in enumerate(segs[:-1]) if s in _COURSE_WORDS), None)
    if at is None and not school:
        return None
    rest = segs[at + 1:] if at is not None else [s for s in segs if s not in ("p", "courses", "course")]
    if not rest or len(rest) > 2:
        return None
    slug = re.sub(r"\.(?:html?|php|aspx?)$", "", rest[0])
    if slug in _COURSE_LISTS or len(slug) < 4 or not re.search(r"[a-z]{3}", slug):
        return None
    path = f"{host}/{'/'.join(segs[:segs.index(rest[0]) + 1])}"
    return Resource(f"course:{path}", "course", "https://" + path, _slug_title(slug))


_COURSE_LISTS = frozenset("area category categories topic topics browse search free all catalog catalogue online "
                          "list page tag tags".split())


def _course(host: str, segs: list[str]):
    if host == "doc.rust-lang.org":
        return ("book", "doc.rust-lang.org/book", "The Rust Programming Language") if segs[:1] == ["book"] else None
    if host in _WHOLE_SITE_BOOKS:
        return "book", host, _WHOLE_SITE_BOOKS[host]
    if host == "cs50.harvard.edu" and segs:  # one site, many courses: /x, /ai, /sql...
        return "course", f"cs50.harvard.edu/{segs[0]}".lower(), None
    if host in _WHOLE_SITE_COURSES:
        return "course", host, _WHOLE_SITE_COURSES[host]
    if host == "fender.com" and segs[:1] == ["play"]:
        return "course", "fender.com/play", "Fender Play"
    if (host.endswith(".teachable.com") and segs[:1] == ["p"] or host.endswith(".thinkific.com")
            and segs[:1] == ["courses"]) and len(segs) >= 2:  # one creator's course school
        return "course", f"{host}/{segs[0]}/{segs[1]}".lower(), _slug_title(segs[1])
    if host == "khanacademy.org" and len(segs) >= 2 and segs[0] not in ("profile", "login", "signup", "about"):
        return "course", f"khanacademy.org/{segs[0]}/{segs[1]}".lower(), _slug_title(segs[1])
    rule = _COURSE_PATHS.get(host)
    if rule is None:
        return None
    firsts, length = rule
    if segs[:1] == ["en"] and host in ("skillshare.com", "domestika.org"):
        segs = segs[1:]
    if len(segs) < length or segs[0] not in firsts:
        return None
    if segs[1] in ("area", "category", "categories", "topic", "topics", "browse", "search", "free"):
        return None  # a list of courses (domestika.org/courses/area/104-watercolor), not one course
    if host == "edx.org" and segs[0] == "learn" and len(segs) >= 3:
        length = 3  # edx.org/learn/<subject>/<course>
    if host == "ocw.mit.edu" and len(segs) >= 3 and not re.search(r"\d", segs[1]):
        length = 3  # the old ocw.mit.edu/courses/<department>/<course>
    return "course", f"{host}/{'/'.join(segs[:length])}".lower(), _slug_title(segs[length - 1])


_ARTICLE_HOSTS = ("dev.to", "hashnode.dev", "css-tricks.com", "smashingmagazine.com", "realpython.com",
                  "towardsdatascience.com", "betterexplained.com", "lifehacker.com", "wikihow.com")
_ARTICLE_SECTIONS = frozenset("blog blogs post posts article articles news guide guides p tutorial tutorials".split())


def _article(host: str, segs: list[str]):
    if not segs or segs[-1].lower() in _ARTICLE_SECTIONS or "." in segs[-1] and not segs[-1].endswith(".html"):
        return None
    slug = segs[-1].removesuffix(".html")
    if len(slug) < 8 or "-" not in slug and "_" not in slug:
        return None  # a post's address names it in words: "how-to-tune-a-guitar"
    medium = host == "medium.com" or host.endswith(".medium.com")
    substack = host.endswith(".substack.com") and segs[0] == "p"
    known = host in _ARTICLE_HOSTS or any(host.endswith("." + h) for h in ("hashnode.dev",))
    in_section = any(s.lower() in _ARTICLE_SECTIONS for s in segs[:-1])
    if not (medium or substack or known or in_section):
        return None
    if host == "realpython.com" and segs[0] in ("courses", "learning-paths", "quizzes"):
        return None
    path = "/".join(segs)
    if host == "dev.to":
        slug = re.sub(r"-(?=[a-z0-9]{4}$)[a-z]*\d[a-z0-9]*$", "", slug)  # dev.to's "-4k2j" ending
    return "article", f"{host}/{path}".lower(), _slug_title(slug)


def _clean_title(text: str | None) -> str | None:
    if not text:
        return None
    text = re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub(" ", text))).strip(" -|:")
    if len(text) < 3 or text.lower().startswith(("http", "www.")) or text.lower() in ("link", "here", "this"):
        return None
    return text[:MAX_TITLE_CHARS]


def _any_link(url: str, kind: str) -> Resource | None:
    """Any web page as a resource of the given kind: a list of books says every link on it is a book."""
    try:
        parts = urlsplit(html.unescape(url.strip()).rstrip(".,;:!?)"))
    except ValueError:
        return None
    host, segs = _host(parts.netloc), _seg(parts.path)
    if "." not in host or re.fullmatch(r"[\d.]+", host):
        return None  # "localhost" or an IP: a link the page's builder left in, not a public resource
    if parts.scheme not in ("http", "https") or "." not in host or host in ("youtube.com", "youtu.be"):
        return None
    if segs and re.search(r"\.(png|jpe?g|gif|svg|webp)$", segs[-1], re.IGNORECASE):
        return None
    canonical = f"{host}/{'/'.join(segs)}".rstrip("/")
    query = "&".join(q for q in parts.query.split("&") if q and not q.lower().startswith(("utm_", "ref=", "fbclid")))
    if query:  # view.php?id=42: the query is what names the page
        canonical += "?" + query
    return Resource(f"{kind}:{canonical}", kind, "https://" + canonical, _slug_title(segs[-1]) if segs else None)


_SENTENCE_WORDS = re.compile(r"\b(here|this|these|click|check out|read more|my|our)\b", re.IGNORECASE)


def _reads_like_a_sentence(label: str) -> bool:
    """'beginner guide to buying a guitar here' is part of a sentence, not the item's name."""
    lowercase_phrase = label[:1].islower() and len(label.split()) >= 2  # "rustlings" alone is a name
    return lowercase_phrase or bool(_SENTENCE_WORDS.search(label))


def find_resources(text: str | None, *, skip_host: str | None = None, kind: str | None = None) -> list[Resource]:
    """Every book, course, article and repo linked in text, Markdown or HTML, once each, in order.

    skip_host leaves out links to the page's own site (its other posts, its own
    course), which are the site promoting itself, not recommending something.
    kind says what every link is when the page is a list of one kind (a list of
    free books): then any link counts, not only the shapes classify() knows.
    The title is the link's own text when it has some, else a name read from the URL.
    """
    if not text:
        return []
    own_host = _host(urlsplit(skip_host).netloc if "://" in skip_host else skip_host) if skip_host else None
    text = _CHROME_RE.sub(" ", text)
    labels: dict[str, str] = {}  # url -> the words linked
    for href, inner in _ANCHOR_RE.findall(text):
        labels.setdefault(html.unescape(href), inner)
    for inner, href in _MARKDOWN_LINK_RE.findall(text):
        labels.setdefault(href, inner)
    found: dict[str, Resource] = {}
    urls = list(labels) + [html.unescape(u) for u in _URL_RE.findall(text)]
    for url in urls:
        resource = classify(url)
        if kind is not None:
            known = resource
            resource = _any_link(url, kind)
            if known is not None and resource is not None:  # keep the clean ID (no Amazon book name...)
                canonical = known.id.split(":", 1)[1]
                resource = Resource(f"{kind}:{canonical}", kind, known.url, known.title)
        if resource is None or resource.id in found:
            continue
        if own_host and _same_site(_host(urlsplit(url).netloc), own_host):
            continue
        label = _clean_title(labels.get(url))
        title = label if label and not (resource.title and _reads_like_a_sentence(label)) else resource.title or label
        found[resource.id] = Resource(resource.id, resource.kind, resource.url, title)
    return list(found.values())


MAX_RESOURCES_PER_POST = 15  # a page linking 200 things is a directory, not a recommendation of each


@dataclass(frozen=True)
class Link:
    item_id: str  # YouTube video/playlist ID or resource ID
    start_s: int | None  # start time of a video link
    title: str | None  # resources only: the link's words (videos get theirs from YouTube)


def find_links(text: str | None, *, skip_host: str | None = None, kind: str | None = None) -> list[Link]:
    """YouTube videos and playlists first, then books, courses, articles and repos, each once."""
    from app.youtube_links import extract_youtube_links  # here, not at the top: youtube_links imports nothing from us

    links = [Link(i, start, None) for i, start in extract_youtube_links(text)]
    found = find_resources(text, skip_host=skip_host, kind=kind)
    links += [Link(r.id, None, r.title) for r in found[:MAX_RESOURCES_PER_POST]]
    return links


def context_around(markup: str, item_id: str, before: int = 600, after: int = 300) -> str | None:
    """The slice of a page around the first place the item is linked, or None if it isn't found."""
    i = markup.lower().find(needle(item_id).lower()) if is_resource_id(item_id) else markup.find(item_id)
    if i < 0:
        return None
    return markup[max(0, i - before): i + after]


def _same_site(host: str, other: str) -> bool:
    return host == other or host.endswith("." + other) or other.endswith("." + host)


def needle(item_id: str) -> str:
    """A piece of the link that appears in the page, to find the words around it."""
    if not is_resource_id(item_id):
        return item_id
    path = item_id.split(":", 1)[1]
    if path.startswith("amazon.com/dp/"):
        return path.rsplit("/", 1)[1]
    return path.split("/", 1)[1] if "/" in path else path
