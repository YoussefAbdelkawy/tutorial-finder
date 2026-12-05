# Tutorial Finder

Find the YouTube tutorial that real people actually recommend for what you want to learn.

Type a question or a skill. The app searches communities where people recommend videos
(Stack Exchange, Hacker News, forums, curated lists, articles), keeps the videos people
vouch for, and ranks them by how well they match your question and how many trusted
people and sites recommend them. Each result says why, and opens on YouTube.

## Project layout

```
backend/
  app/
    sources/     one file per place we search (Hacker News, Stack Exchange, ...)
    pipeline/    link extraction, scoring, ranking
  tests/
    fixtures/    saved API responses, so tests run offline
frontend/        the search page
docs/            demo queries and notes
```

## Setup

You need Docker Desktop, Python 3.12, Git and PyCharm Community.

1. Clone the repo:
   `git clone https://github.com/YoussefAbdelkawy/tutorial-finder.git`
2. Copy `.env.example` to `.env` and fill in your API keys.
   `.env` is ignored by git, so keys stay on your machine.

More run steps (database, API server, tests) are added as those parts land.

## Run the API server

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

## Database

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

## Tests

Install the test tools once (from `backend/`): `pip install -r requirements-dev.txt`

Run every test: `pytest`. In PyCharm, right-click the `tests` folder and choose
Run 'pytest in tests'. Tests use their own settings, so they don't need your `.env`
or any API keys.

## Relevance model (optional)

Ranking uses a free local model, all-MiniLM-L6-v2, to judge how well each video
matches the query. Install it once (from `backend/`, about 200 MB with its
dependencies; the model itself downloads on first use):

```
python -m pip install -r requirements-ml.txt
python -m app.relevance "blender donut" "Blender donut tutorial" "Easy donuts recipe"
```

Without it, relevance falls back to keyword matching, which still works but
understands less (it can't tell that "undo a commit" and "git reset" are related).

## Claude mode (optional, off by default)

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
