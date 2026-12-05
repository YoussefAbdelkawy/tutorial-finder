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
