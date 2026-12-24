# Tutorial Finder

Find the tutorials, books, courses and articles that real people actually recommend for what you want to learn.

**Try it live: https://tutorial-finder-black.vercel.app**

Type a question or a skill, on any topic. The app searches where people recommend things
(Stack Exchange, Hacker News, forums, curated lists, articles, Reddit through web search, and
the comments under YouTube videos), and ranks what it finds by how well it matches your
question first and how many people vouch for it second. Each card says why: who recommended
it, how many viewers said it worked against how many had problems, and the main complaint.
Books show their author, year, reader ratings and how many people have read them.
The first results appear within a few seconds and the list fills in as the rest arrives.

## Quick start (Windows, cmd)

You need Docker Desktop, Python 3.12 and Git.

```
git clone https://github.com/YoussefAbdelkawy/tutorial-finder.git
cd tutorial-finder
rem Copy the settings file, then fill in your keys (see the table below)
copy .env.example .env
rem Start Postgres
docker compose up -d db
cd backend
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
rem Create the tables
alembic upgrade head
rem Optional: pre-run the 10 demo queries so the demo is instant
python -m app.warmup
uvicorn app.main:app
```

Open http://127.0.0.1:8000 and search. For smarter relevance, also run
`python -m pip install -r requirements-ml.txt` (a free local model, about 200 MB).
On macOS or Linux use `cp`,
`python3.12 -m venv .venv` and `source .venv/bin/activate`.

### Keys

| Key in `.env` | Needed? | What it adds | Where to get it |
| --- | --- | --- | --- |
| `YOUTUBE_API_KEY` | Recommended | Titles, length, captions flag, removed videos | Google Cloud Console, enable YouTube Data API v3 |
| `TAVILY_API_KEY` or `SERPER_API_KEY` | Recommended | Articles, forum threads, Reddit pages | tavily.com or serper.dev (free tiers) |
| `STACKEXCHANGE_KEY` | Optional | Higher daily quota | stackapps.com |
| `GITHUB_TOKEN` | Optional | Higher GitHub rate limit for curated lists | GitHub, fine-grained token, public read only |
| `ANTHROPIC_API_KEY` | Optional | Claude mode (see below) | console.anthropic.com |

Without any keys the app still runs on Hacker News, Stack Exchange, Discourse
forums, curated GitHub lists and dev.to. `/api/health` shows which keys are set
(true or false, never the keys).

## How it works

```
query --> spell fix --> topic --> sources (in parallel, 30 s limit each)
                                    |  Hacker News, Stack Exchange, Discourse forums,
                                    |  curated GitHub lists, dev.to, web search
                                    v
                         YouTube links in what people wrote  (mentions)
                                    |
       YouTube details  <-----------+-----------> vote per mention: for / against / none
       (title, length, captions,    |             level: beginner / intermediate / advanced
        removed or blocked)         v
                         relevance to the query (local model + keyword match)
                                    v
               score = relevance x (1 + ln(1 + trust)) x age factor
                                    v
          ranked cards: why line, quotes, warnings, start time, filters
```

- **Relevance first.** A famous video about something else can't win on popularity.
- **Trust** counts each person once, weighted by where they said it: curated lists 3,
  voted communities 1.5, articles 1, and by how recent the post is. Warnings
  ("outdated", "avoid") subtract, so a criticized video drops.
- **Age** halves the score every 3 years, but never below half, so classics stay.
- **Re-uploads** (same title and length) are merged into one card.
- **Start time:** if people linked a moment (`?t=125`), the video opens there.
  Otherwise the top 3 videos open where their captions match the query.
- **Cache:** API answers and finished results are saved in Postgres, so a repeat
  search answers in under a second and costs no API quota.

Everything runs on free rules and local models by default. Claude mode is optional.

## Accessibility and inclusion

- The Atkinson Hyperlegible font, designed for readers with low vision.
- Light and dark mode follow the system. Keyboard focus is always visible, there's a
  skip link, and result counts and errors are announced to screen readers.
- Filters for captions written by a person, videos under 10 minutes (short sessions
  or slow data) and videos from the last 2 years.
- Works at phone width with no sideways scrolling.
- Typos are fixed, and empty results suggest how to rephrase.

## Put it online (Vercel + Neon, free)

The repository deploys to Vercel as it is: `index.py` (root) hands Vercel the FastAPI app,
`pyproject.toml` lists what to install (the PyTorch-free relevance model, which fits
Vercel's 500 MB limit), and `backend/vercel_build.py` runs on each deploy to download the
model and create the database tables.

1. On vercel.com, **Add New > Project**, import `tutorial-finder`. Keep the root directory
   as the repository root and the framework preset as detected (FastAPI).
2. In the project, **Storage > Create Database > Neon** (free). It adds `DATABASE_URL`
   for you; `postgres://` URLs are converted to the psycopg driver automatically.
3. **Settings > Environment Variables**: add `YOUTUBE_API_KEY`, `SERPER_API_KEY` and/or
   `TAVILY_API_KEY`, `GITHUB_TOKEN`, `STACKEXCHANGE_KEY` (optional), and
   `RELEVANCE_ENGINE=onnx`.
4. **Deployments > Redeploy** so the build sees the database and keys. Open the link and
   search once for each demo query to warm the cache.

## Project layout

```
backend/
  app/
    sources/       one file per place we search
    pipeline/      search.py (collect mentions), results.py (score, rank, save)
    ranker.py      the score formula
    relevance.py   local model + keyword match
    votes.py       for / against / none rules
    levels.py      beginner / intermediate / advanced rules
    transcripts.py jump to the matching moment in the captions
    claude_mode.py optional Claude Haiku votes and levels
    warmup.py      pre-run the demo queries
  migrations/      Alembic database migrations
  tests/           offline tests with saved fixtures
frontend/          the search page (plain HTML, CSS and JS)
extension/         the Chrome extension (plain JS, no build step)
docs/              demo queries
```

## Sources and credits

| Source | Used for | Terms |
| --- | --- | --- |
| [Hacker News Search API](https://hn.algolia.com/api) (Algolia) | Comments and stories that link videos | Public API |
| [Stack Exchange API](https://api.stackexchange.com) | Answers that link videos | Public API, attribution to Stack Exchange |
| [Discourse](https://www.discourse.org) forums (freeCodeCamp, Python and others) | Forum posts | Public search API |
| GitHub curated lists, such as [free-programming-books](https://github.com/EbookFoundation/free-programming-books) and [cs-video-courses](https://github.com/Developer-Y/cs-video-courses) | Hand-picked courses | Their licenses (CC BY 4.0 and others) |
| [dev.to API](https://developers.forem.com/api) | Articles | Public API |
| [Tavily](https://tavily.com) or [Serper](https://serper.dev) | Web search for articles and Reddit threads | API terms |
| [YouTube Data API v3](https://developers.google.com/youtube/v3) | Video and playlist details | YouTube API Services Terms |
| YouTube comments (YouTube Data API v3) | Viewers who say a video worked or didn't | YouTube API Services Terms |
| [Open Library API](https://openlibrary.org/developers/api) | Book authors, years, descriptions, ratings, reader counts, covers | Public API, data CC0 |
| [Google Books API](https://developers.google.com/books) (when enabled) | Book ratings and descriptions | Google APIs Terms |
| [youtube-transcript-api](https://github.com/jdepoix/youtube-transcript-api) | Captions for the start time | MIT |
| [sentence-transformers](https://www.sbert.net) all-MiniLM-L6-v2 | Relevance | Apache 2.0 |
| [SymSpell (symspellpy)](https://github.com/mammothb/symspellpy) | Typo fixing | MIT |
| [Atkinson Hyperlegible](https://www.brailleinstitute.org/freefont/) | Font | SIL Open Font License |
| [Claude Haiku](https://www.anthropic.com) (optional) | Votes and levels in Claude mode | Anthropic API terms |

Built with FastAPI, SQLAlchemy, Alembic, Postgres, httpx and pydantic-settings.
Reddit is reached only through web search results, never scraped.

## Limits and next steps

- Results depend on what people have linked. Very new or niche topics may show
  "Not enough recommendations yet".
- Reddit's own API isn't used yet (access wasn't approved in time).
- Votes and levels use keyword rules unless Claude mode is on, so sarcasm can fool them.
- Next: more non-tech communities and saving results per user.

### Browser extension (in `extension/`)

A small Chrome/Edge extension (Manifest V3, plain JavaScript) that shows the why line under a video's
title on YouTube: "Recommended by N people on M sites", a "Warning: ..." line when people warned against
it, and the best quote on hover. It asks `GET /api/why` (saved results only, no new searches) with just
the video ids, without cookies. Videos the site has not seen get nothing. Load it with Developer mode >
Load unpacked; steps and privacy notes are in [extension/README.md](extension/README.md) and
[extension/PRIVACY.md](extension/PRIVACY.md). It is not on the Chrome Web Store.

## Developer notes

### Looking up saved results: `GET /api/why?ids=ID1,ID2,...`

For the browser extension. Give 1 to 30 YouTube video ids (11 characters each; anything else is a 422).
It reads only results that earlier searches already saved: no search, no YouTube or web calls, no writes.
For each id we know it returns the best-scoring saved row:
`{id, why, recommenders, sites, best_quote, warning, level, search_query}` (quote and warning carry
`text`, `author`, `site`, `url`, or `null`). Unknown ids are left out. Each visitor gets
`LOOKUPS_PER_MINUTE` (60) lookups a minute, then a 429. Answers are cached for 5 minutes, and only pages
on `https://www.youtube.com` may read them from the browser (CORS).

### Run the API server in PyCharm

1. Create a virtual environment for the backend. In PyCharm: Settings, Project,
   Python Interpreter, Add Interpreter, Add Local Interpreter, Virtualenv,
   base Python 3.12, location `backend/.venv`.
2. Install the packages (in PyCharm's terminal):
   ```
   cd backend
   pip install -r requirements.txt
   ```
3. Start the server:
   ```
   uvicorn app.main:app --reload
   ```
   `--reload` restarts the server whenever you save a file.
   In PyCharm you can make this a run configuration instead: type Python,
   module `uvicorn`, parameters `app.main:app --reload`, working directory `backend`.
4. Open http://localhost:8000/api/health. It should show `"ok": true` and which
   API keys are set (true or false, never the keys themselves).
   http://localhost:8000/docs lists every endpoint and lets you try them.

### Database

Postgres runs in Docker. Tables are created and changed with Alembic migrations,
so everyone's database has the same structure.

1. Start the database: `docker compose up -d db`
2. Create or update the tables (from `backend/`, with the virtualenv active):
   ```
   alembic upgrade head
   ```
   `upgrade head` applies every migration that hasn't run yet.
3. To undo all tables (useful when testing): `alembic downgrade base`
4. To see the tables, connect DBeaver to `localhost:5432`, database `finder`,
   user `finder`, password `finder`.

When you change `app/models.py`, make a new migration with
`alembic revision --autogenerate -m "describe the change"`, read the generated file
in `migrations/versions/`, then run `alembic upgrade head`.

### Tests

Install the test tools once (from `backend/`): `pip install -r requirements-dev.txt`

Run every test: `pytest`. In PyCharm, right-click the `tests` folder and choose
Run 'pytest in tests'. Tests use their own settings, so they don't need your `.env`
or any API keys.

### Relevance model (optional)

Ranking uses a free local model, all-MiniLM-L6-v2, to judge how well each video
matches the query. Install it once (from `backend/`, about 200 MB with its
dependencies; the model itself downloads on first use):

```
python -m pip install -r requirements-ml.txt
python -m app.relevance "blender donut" "Blender donut tutorial" "Easy donuts recipe"
```

No room for PyTorch (the public site on Vercel)? `requirements-onnx.txt` runs
the same model with onnxruntime, about 60 MB instead of 700 MB. The app picks it
by itself when sentence-transformers isn't installed. `python -m app.onnx_embedder`
compares the two (needs both installed).

Without either, relevance falls back to keyword matching, which still works but
understands less (it can't tell that "undo a commit" and "git reset" are related).

### Sentiment model (optional)

A small second model reads a mention's whole sentence, so a later step can catch
sarcasm ("great, another tutorial that wastes your time") that the word rules
read as praise. It is DistilBERT fine-tuned on SST-2 (Apache-2.0), the 8-bit
ONNX build, about 68 MB, run on the CPU with onnxruntime (`requirements-onnx.txt`).
Nothing downloads by itself. Fetch it once from `backend/`:

```
python -m app.sentiment_model --download
python -m app.sentiment_model "great, another tutorial that wastes my time"
```

With it, a "for" vote that has a sarcasm cue ("great, another ...", "oh sure") and a strongly negative
tone becomes "against"; with a cue but no model it becomes "none". It never turns an "against" into a "for".

It goes into `backend/.models` (or `MODEL_CACHE_DIR`), which git ignores. Without
it, or without onnxruntime, everything behaves as it does today.

### Claude mode (optional, off by default)

By default, votes ("recommends it", "warns against it") and levels come from
free keyword rules. Set `AI_MODE=claude` and `ANTHROPIC_API_KEY` in `.env`,
and install the SDK (from `backend/`):

```
python -m pip install -r requirements-ai.txt
```

Each new search then makes one Claude Haiku 5.5 request for its votes and
levels. Repeat searches are served from the cache and make no request. If the
key is missing, the request fails or Claude declines, the search uses the free
rules, so it never breaks.
