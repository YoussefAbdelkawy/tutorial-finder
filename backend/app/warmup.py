"""Run the 10 demo queries so the demo answers instantly from the cache.

    python -m app.warmup            # reuse fresh saved results
    python -m app.warmup --fresh    # search every source again
    python -m app.warmup "git rebase" "sourdough"   # other queries

Prints, per query: time taken, whether it came from the cache, result count,
sources that failed, and the top 3 titles with their why line. Never prints keys.
"""

import argparse
import asyncio
import sys
import time

import httpx

from app.config import get_settings
from app.db import SessionLocal
from app.pipeline.results import find_videos

DEMO_QUERIES = [
    "how to undo a git commit",
    "learn python for beginners",
    "docker compose tutorial",
    "react hooks explained",
    "linear algebra course",
    "how to write stand-up comedy jokes",
    "beginner guitar chords",
    "how to make sourdough bread",
    "figma ui design basics",
    "sql joins explained",
]


async def warm(queries: list[str], fresh: bool) -> list[tuple[str, int, float]]:
    settings = get_settings()
    summary = []
    async with httpx.AsyncClient(follow_redirects=True) as client:
        for query in queries:
            start = time.perf_counter()
            with SessionLocal() as session:
                page = await find_videos(session, query, client=client, settings=settings, use_cache=not fresh)
            took = time.perf_counter() - start
            failed = [s["name"] for s in page.sources if s.get("skipped") and not s["skipped"].startswith("not configured")]
            print(f"\n{query!r}: {len(page.results)} results in {took:.1f}s"
                  f"{' (cached)' if page.cached else ''}{f', failed: {failed}' if failed else ''}"
                  f"{f'  steps: {page.timings}' if page.timings else ''}")
            for r in page.results[:3]:
                print(f"  {r['rank']}. {r['title'] or r['video_id']}  [{r['level']}]\n     {r['why']}  {r['url']}")
            summary.append((query, len(page.results), took))
    return summary


def main() -> None:
    # Windows cmd prints in cp1252, which can't show emoji in titles ("🎤 How to write jokes").
    # Print in UTF-8 and replace anything the console still can't show, instead of crashing.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("queries", nargs="*", help="queries to run instead of the 10 demo queries")
    parser.add_argument("--fresh", action="store_true", help="ignore saved results and search again")
    args = parser.parse_args()
    summary = asyncio.run(warm(args.queries or DEMO_QUERIES, args.fresh))
    ready = sum(1 for _, n, _ in summary if n >= 5)
    print(f"\n{ready} of {len(summary)} queries have at least 5 results.")


if __name__ == "__main__":
    main()
