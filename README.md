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
