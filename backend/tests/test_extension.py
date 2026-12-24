import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

EXTENSION = Path(__file__).resolve().parents[2] / "extension"
ID_A, ID_B = "aaaaaaaaaaa", "bbbbbbbbbbb"


def manifest():
    return json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8"))


def test_manifest_is_v3_with_only_the_two_hosts():
    m = manifest()
    assert m["manifest_version"] == 3
    assert re.fullmatch(r"\d+\.\d+\.\d+", m["version"])
    assert m["permissions"] == ["storage"]
    assert m["host_permissions"] == ["https://www.youtube.com/*", "https://tutorial-finder-black.vercel.app/*"]
    assert "optional_host_permissions" not in m and "externally_connectable" not in m
    assert "background" not in m  # nothing runs outside the YouTube page


def test_manifest_loads_no_remote_code_and_every_file_exists():
    m = manifest()
    files = [f for c in m["content_scripts"] for f in c["js"] + c["css"]] + [m["options_ui"]["page"]]
    for f in files:
        assert not f.startswith(("http:", "https:", "//")) and (EXTENSION / f).is_file(), f
    assert all(c["matches"] == ["https://www.youtube.com/*"] for c in m["content_scripts"])
    assert m["content_security_policy"]["extension_pages"] == "script-src 'self'; object-src 'self'"
    for page in EXTENSION.glob("*.html"):
        scripts = re.findall(r"<script\b([^>]*)>", page.read_text(encoding="utf-8"))
        assert scripts and all('src="' in s and "http" not in s for s in scripts), page.name  # no inline or remote scripts


def test_code_sends_no_cookies_and_nothing_but_ids():
    code = (EXTENSION / "content.js").read_text(encoding="utf-8")
    assert 'credentials: "omit"' in code
    assert "innerHTML" not in code and "eval(" not in code and "XMLHttpRequest" not in code
    assert code.count("fetch(") == 1


pytestmark_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

RUNNER = """
const lib = require(process.argv[1] + "/lib.js");
const [fn, ...args] = JSON.parse(process.argv[2]);
console.log(JSON.stringify(lib[fn](...args)));
"""


def call(fn, *args):
    out = subprocess.run(["node", "-e", RUNNER, str(EXTENSION), json.dumps([fn, *args])],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytestmark_node
@pytest.mark.parametrize("href,expected", [
    (f"/watch?v={ID_A}", ID_A),
    (f"https://www.youtube.com/watch?v={ID_A}&t=90s&list=PL1", ID_A),
    (f"/watch?list=PL1&v={ID_B}", ID_B),
    (f"/shorts/{ID_A}", None),
    (f"/watch?v={ID_A}x", None),
    ("/watch?v=short", None),
    ("/watch", None),
    ("/playlist?list=PLabc", None),
    ("/@channel", None),
    (f"https://evil.example/watch?v={ID_A}", None),
    (f"http://www.youtube.com/watch?v={ID_A}", None),
    (f"https://music.youtube.com/watch?v={ID_A}", None),
    ("", None),
    (None, None),
])
def test_extract_video_id(href, expected):
    assert call("extractVideoId", href) == expected


@pytestmark_node
def test_extract_video_ids_dedupes_and_skips_shorts():
    hrefs = [f"/watch?v={ID_A}", f"/shorts/{ID_B}", f"/watch?v={ID_A}&t=5", f"/watch?v={ID_B}"]
    assert call("extractVideoIds", hrefs) == [ID_A, ID_B]


@pytestmark_node
def test_batches_hold_at_most_30_and_each_id_is_asked_once():
    runner = """
    const lib = require(process.argv[1] + "/lib.js");
    const ids = Array.from({length: 65}, (_, i) => String(i).padStart(11, "0")); ids.push(ids[0], "bad");
    const asked = {};
    const first = lib.nextBatches(ids, asked);
    const second = lib.nextBatches(ids, asked);
    console.log(JSON.stringify({sizes: first.map(b => b.length), second: second.length, total: Object.keys(asked).length}));
    """
    out = subprocess.run(["node", "-e", runner, str(EXTENSION)], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == {"sizes": [30, 30, 5], "second": 0, "total": 65}


@pytestmark_node
@pytest.mark.parametrize("entry,expected", [
    ({"recommenders": 3, "sites": 2}, "Recommended by 3 people on 2 sites"),
    ({"recommenders": 1, "sites": 1}, "Recommended by 1 person on 1 site"),
    ({"recommenders": 4, "sites": 0}, "Recommended by 4 people"),
    ({"recommenders": 0, "sites": 2}, None),
    ({}, None),
])
def test_line_text(entry, expected):
    assert call("lineText", entry) == expected


@pytestmark_node
def test_warning_and_tooltip_text():
    assert call("warningText", {"warning": None}) is None
    assert call("warningText", {"warning": {"text": "  "}}) is None
    assert call("warningText", {"warning": {"text": "Outdated   for v3"}}) == "Warning: Outdated for v3"
    long = call("warningText", {"warning": {"text": "word " * 100}})
    assert long.endswith("...") and len(long) < 180
    assert call("tooltipText", {"best_quote": {"text": "Made git click", "author": "hal"}}) == '"Made git click" - hal'
    assert call("tooltipText", {"best_quote": {"text": "Good", "author": None, "site": "reddit.com"}}) == '"Good" - reddit.com'
    assert call("tooltipText", {"best_quote": None}) is None


@pytestmark_node
@pytest.mark.parametrize("value,expected", [
    ("https://example.com", "https://example.com"),
    ("  https://example.com/some/path?x=1  ", "https://example.com"),
    ("https://localhost:8443", "https://localhost:8443"),
    ("http://example.com", None),
    ("javascript:alert(1)", None),
    ("https://user:pw@example.com", None),
    ("example.com", None),
    ("", None),
])
def test_normalize_site_accepts_only_https(value, expected):
    assert call("normalizeSite", value) == expected


@pytestmark_node
def test_api_url_lists_the_ids():
    assert call("apiUrl", "https://x.test", [ID_A, ID_B]) == f"https://x.test/api/why?ids={ID_A},{ID_B}"
