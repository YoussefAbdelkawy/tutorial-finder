import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# Runs frontend/path.js's buildPath on a list of results, with format.js's helpers around it.
RUNNER = """
const vm = require("vm"), fs = require("fs");
const ctx = vm.createContext({});
for (const f of ["format.js", "path.js"]) vm.runInContext(fs.readFileSync(process.argv[1] + "/" + f, "utf8"), ctx);
const results = JSON.parse(process.argv[2]);
console.log(JSON.stringify(vm.runInContext("buildPath", ctx)(results).map((s) => [s.result.video_id, s.why])));
"""


def r(id, kind="video", level="unclear", **kw):
    return {"video_id": id, "kind": kind, "level": level, "recommenders": 3, "warnings": [], **kw}


def path(results):
    out = subprocess.run(["node", "-e", RUNNER, str(FRONTEND), json.dumps(results)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def ids(results):
    return [i for i, _ in path(results)]


def test_every_level_gives_start_course_book_then_up():
    results = [r("adv", level="advanced"), r("vid", level="beginner", duration_s=1200), r("mid", "article", "intermediate"),
               r("course", "course"), r("book", "book"), r("long", level="beginner", duration_s=9000)]
    assert ids(results) == ["vid", "course", "book", "mid", "adv"]
    assert path(results)[0][1] == "Start here: beginner, recommended by 3 people"


def test_start_prefers_a_short_beginner_item_over_a_better_ranked_long_one():
    results = [r("long", level="beginner", duration_s=9000), r("short", level="beginner", duration_s=900), r("x", "course")]
    assert ids(results)[:2] == ["short", "x"]
    assert ids([r("long", level="beginner", duration_s=9000), r("x", "course"), r("y", "book")]) == ["long", "x", "y"]


def test_a_warned_item_is_skipped_and_nothing_repeats():
    results = [r("bad", level="beginner", duration_s=600, warnings=[{"text": "broken"}]), r("ok", level="beginner", duration_s=900),
               r("c", "course", "beginner"), r("b", "book", "intermediate")]
    assert ids(results) == ["ok", "c", "b"]  # the book fills the book step, so it isn't used again as the intermediate step


def test_only_beginner_items_make_a_short_path_the_page_will_not_show():
    results = [r("a", level="beginner", duration_s=600), r("b", level="beginner", duration_s=700)]
    assert len(path(results)) == 1  # fewer than 3 steps: the page falls back to the normal list
    assert path([]) == []
