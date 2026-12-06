"""Compare our top 5 with YouTube's top 5 for 50 queries across many topics.

    python -m app.benchmark                      # all 50, our saved results reused when fresh
    python -m app.benchmark --fresh              # search every source again
    python -m app.benchmark --out report.html    # where to write the side-by-side page

For each query it records:
  - our top 5 and YouTube's top 5 (YouTube search API, cached for 24 hours,
    100 of the daily 10,000 quota units per query, so 50 queries cost 5,000);
  - "on topic": how many of each top 5 the local relevance model scores at
    ON_TOPIC or above for the query (a rough, free check: it reads titles only);
  - how many people recommended our top 5, which YouTube can't show.

It prints a summary per topic and writes an HTML page with both lists side by
side, so a person can judge the rest. Never prints keys.
"""

import argparse
import asyncio
import html
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.cache import cached_fetch
from app.config import get_settings
from app.db import SessionLocal
from app.main import preload
from app.pipeline.results import find_videos
from app.relevance import score_relevance
from app.youtube_meta import API

TOP = 5
ON_TOPIC = 0.5
YOUTUBE_TTL_S = 24 * 3600

# 50 queries, 5 per topic: how-tos, "learn X" and "best/top X" recommendations.
QUERIES: dict[str, list[str]] = {
    "programming": ["how to make a full stack site", "learn rust ownership", "python async await explained",
                    "git rebase vs merge", "system design interview basics"],
    "anime": ["top ten isekai anime with female mc's", "best anime for beginners", "how anime is animated",
              "attack on titan ending explained", "how to draw anime eyes"],
    "books": ["best fantasy books of all time", "how to read more books", "book recommendations like dune",
              "how to write a novel", "classic literature for beginners"],
    "golf": ["golf swing basics for beginners", "how to fix a slice in golf", "putting tips golf",
             "how to chip in golf", "golf rules explained"],
    "cooking": ["how to make sourdough bread", "knife skills basics", "how to cook steak perfectly",
                "easy meal prep for the week", "how to make ramen from scratch"],
    "music": ["beginner guitar chords", "music theory for beginners", "how to sing better",
              "piano for adults learning", "how to mix vocals"],
    "fitness": ["beginner strength training program", "how to do a pull up", "proper squat form",
                "running for beginners", "yoga for flexibility"],
    "languages": ["learn japanese for beginners", "spanish grammar explained", "how to learn a language fast",
                  "korean alphabet hangul", "french pronunciation tips"],
    "science and maths": ["linear algebra course", "quantum physics explained simply", "calculus for beginners",
                          "how vaccines work", "organic chemistry basics"],
    "hobbies": ["chess openings for beginners", "how to start woodworking", "photography composition tips",
                "how to solve a rubik's cube", "watercolor painting for beginners"],
}


@dataclass
class Row:
    topic: str
    query: str
    seconds: float = 0.0
    ours: list[dict] = field(default_factory=list)  # {"title", "url", "why", "relevance", "recommenders"}
    youtube: list[dict] = field(default_factory=list)  # {"title", "url", "channel", "relevance"}
    ours_count: int = 0
    timings: dict[str, float] = field(default_factory=dict)  # seconds per step of our search
    error: str = ""

    def on_topic(self, side: str) -> int:
        return sum(1 for v in getattr(self, side) if v["relevance"] >= ON_TOPIC)


async def youtube_top(session, client: httpx.AsyncClient, api_key: str, query: str) -> list[dict]:
    """YouTube's own top results for the query (videos only), cached so re-runs cost no quota."""
    params = {"part": "snippet", "type": "video", "maxResults": TOP, "q": query}

    async def call():
        response = await client.get(f"{API}/search", params=params, headers={"X-Goog-Api-Key": api_key}, timeout=15)
        response.raise_for_status()
        return response.json()

    data = await cached_fetch(session, "youtube:search", params, call, ttl_seconds=YOUTUBE_TTL_S)
    return [
        {"title": html.unescape(item["snippet"]["title"]), "channel": item["snippet"].get("channelTitle", ""),
         "url": f"https://youtu.be/{item['id']['videoId']}"}
        for item in data.get("items", []) if item.get("id", {}).get("videoId")
    ][:TOP]


async def run(queries: dict[str, list[str]], fresh: bool) -> list[Row]:
    settings = get_settings()
    rows: list[Row] = []
    async with httpx.AsyncClient(follow_redirects=True) as client:
        for topic, items in queries.items():
            for query in items:
                row = Row(topic, query)
                start = time.perf_counter()
                with SessionLocal() as session:
                    try:
                        page = await find_videos(session, query, client=client, settings=settings, use_cache=not fresh)
                        row.ours_count = len(page.results)
                        row.timings = page.timings
                        row.ours = [{"title": r["title"] or r["video_id"], "url": r["url"], "why": r["why"],
                                     "recommenders": r["recommenders"]} for r in page.results[:TOP]]
                    except Exception as error:  # noqa: BLE001 - one broken query must not stop the report
                        row.error = f"ours: {type(error).__name__}"
                    row.seconds = time.perf_counter() - start
                    if settings.youtube_api_key:
                        try:
                            row.youtube = await youtube_top(session, client, settings.youtube_api_key, query)
                        except httpx.HTTPError as error:
                            row.error += f" youtube: {type(error).__name__}"
                for side in (row.ours, row.youtube):
                    for item, score in zip(side, score_relevance(query, [v["title"] for v in side])):
                        item["relevance"] = round(score, 3)
                rows.append(row)
                print(f"{topic:<18} {query[:42]:<42} ours {row.on_topic('ours')}/{len(row.ours)} on topic, "
                      f"youtube {row.on_topic('youtube')}/{len(row.youtube)}  {row.seconds:.1f}s {row.error}")
    return rows


def summary(rows: list[Row]) -> list[str]:
    lines = [f"{'topic':<18} {'ours on topic':>14} {'youtube on topic':>17} {'ours empty':>11}"]
    for topic in dict.fromkeys(r.topic for r in rows):
        group = [r for r in rows if r.topic == topic]
        ours = sum(r.on_topic("ours") for r in group)
        yt = sum(r.on_topic("youtube") for r in group)
        n = TOP * len(group)
        empty = sum(1 for r in group if not r.ours)
        lines.append(f"{topic:<18} {ours:>9}/{n:<4} {yt:>12}/{n:<4} {empty:>11}")
    steps = sorted({step for r in rows for step in r.timings})
    for step in steps:
        values = sorted(r.timings[step] for r in rows if step in r.timings)
        lines.append(f"step {step:<15} median {values[len(values) // 2]:.1f}s  max {values[-1]:.1f}s")
    n = TOP * len(rows)
    lines.append(f"{'all':<18} {sum(r.on_topic('ours') for r in rows):>9}/{n:<4} "
                 f"{sum(r.on_topic('youtube') for r in rows):>12}/{n:<4} {sum(1 for r in rows if not r.ours):>11}")
    return lines


def write_html(rows: list[Row], path: Path) -> None:
    def items(side: list[dict], ours: bool) -> str:
        if not side:
            return "<p class=none>No results</p>"
        out = []
        for v in side:
            mark = "on" if v["relevance"] >= ON_TOPIC else "off"
            extra = html.escape(v["why"]) if ours else html.escape(v["channel"])
            out.append(f'<li class={mark}><a href="{html.escape(v["url"])}">{html.escape(v["title"])}</a>'
                       f'<span>{v["relevance"]:.2f} · {extra}</span></li>')
        return "<ol>" + "".join(out) + "</ol>"

    sections = "".join(
        f"<section><h2>{html.escape(r.query)} <small>{html.escape(r.topic)} · ours {r.on_topic('ours')}/{len(r.ours)}"
        f" · YouTube {r.on_topic('youtube')}/{len(r.youtube)} · {r.ours_count} results in {r.seconds:.1f}s"
        f"{' · ' + html.escape(r.error) if r.error else ''}</small></h2>"
        f"<div class=cols><div><h3>Tutorial Finder</h3>{items(r.ours, True)}</div>"
        f"<div><h3>YouTube</h3>{items(r.youtube, False)}</div></div></section>"
        for r in rows
    )
    path.write_text(
        "<!doctype html><meta charset=utf-8><title>Tutorial Finder vs YouTube</title><style>"
        "body{font:15px/1.45 system-ui,sans-serif;max-width:1200px;margin:24px auto;padding:0 16px}"
        ".cols{display:grid;grid-template-columns:1fr 1fr;gap:24px}li{margin:6px 0}li span{display:block;"
        "color:#666;font-size:13px}li.off a{color:#b3261e}small{color:#666;font-weight:normal;font-size:13px}"
        "pre{background:#f4f4f4;padding:12px}@media(max-width:700px){.cols{grid-template-columns:1fr}}</style>"
        f"<h1>Tutorial Finder vs YouTube, {len(rows)} queries</h1><p>Red titles score below {ON_TOPIC} for "
        "the query on the local relevance model (titles only, a rough check).</p>"
        f"<pre>{html.escape(chr(10).join(summary(rows)))}</pre>{sections}",
        encoding="utf-8",
    )


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fresh", action="store_true", help="ignore our saved results and search again")
    parser.add_argument("--out", default="benchmark.html", help="where to write the HTML report")
    parser.add_argument("--topic", action="append", help="only these topics (repeatable)")
    args = parser.parse_args()
    queries = {t: q for t, q in QUERIES.items() if not args.topic or t in args.topic}
    # The server loads the model at start-up, so load it here too: timings then match what a user waits.
    start = time.perf_counter()
    preload()
    print(f"preload: {time.perf_counter() - start:.1f}s (the server does this once at start-up)")
    rows = asyncio.run(run(queries, args.fresh))
    print("\n" + "\n".join(summary(rows)))
    write_html(rows, Path(args.out))
    print(f"\nReport: {Path(args.out).resolve()}")


if __name__ == "__main__":
    main()
