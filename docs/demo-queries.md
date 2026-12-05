# Demo queries

The 10 queries we tune the ranking on and show in the demo. For each one, note
YouTube's top result so we can compare it with ours.

Pre-run them all before the demo (from `backend/`, with Postgres running):

```
python -m app.warmup          # uses saved results when they're fresh
python -m app.warmup --fresh  # searches every source again
```

| # | Query | Topic | YouTube's top result (title, length, year) |
| --- | --- | --- | --- |
| 1 | how to undo a git commit | git |  |
| 2 | learn python for beginners | python |  |
| 3 | docker compose tutorial | docker |  |
| 4 | react hooks explained | react |  |
| 5 | linear algebra course | math |  |
| 6 | how to write stand-up comedy jokes | comedy |  |
| 7 | beginner guitar chords | guitar |  |
| 8 | how to make sourdough bread | baking |  |
| 9 | figma ui design basics | design |  |
| 10 | sql joins explained | sql |  |
