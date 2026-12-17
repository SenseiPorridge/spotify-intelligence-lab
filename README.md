# Spotify Intelligence Lab

A private app that runs on your own PC and turns your Spotify listening history into exact stats.
Type a question ("monthly hours for my top 6 artists over the last 4 years") and get a chart and a table.
Every number comes from an exact calculation on your own data. There is no AI in this release.

**Status:** Phase 1 (first release) in progress. See the [master plan](https://claude.ai/artifact/WkmCfM9GZ2jyFstg7rWBM7).

## Run it

You need Python 3.13 and Node 22.

**Windows (PowerShell):** `./start.ps1`
**macOS/Linux:** `./start.sh`

Then open http://127.0.0.1:8765, go to **Data Library** and drop in your Spotify export zip.
The service only listens on your own machine. Your data is stored in one DuckDB file in
`%USERPROFILE%\.spotify-intelligence-lab\` (set `SIL_DB` to put it elsewhere).

Command line, without the browser:

```
cd backend
python -m sil import path\to\my_spotify_data.zip
python -m sil ask "top 10 songs in 2025"
```

No export yet? Make a realistic fictional one: `python tools/generate_sample.py --out sample-data`
and import that folder. (It's clearly made up: 320 invented artists, 2019–2026.)

## How it works

```
Spotify export ──► importer ──► DuckDB (plays) ──► stats engine ──► chart + table
                                                      ▲
         "your question" ──► grammar ──► QuerySpec ───┘  ◄── chips / editor in the UI
```

| Part | File | Job |
|---|---|---|
| Importer | `backend/sil/importer.py` | Reads zips, folders or JSON. Extended and short-form histories. Drops IP addresses. Rejects broken rows with a reason, skips duplicates, never merges two real plays. |
| Stats engine | `backend/sil/engine.py` | Turns a `QuerySpec` into one SQL query built only from approved parts, with values bound as parameters. Returns the SQL so every answer can be checked. |
| Ask grammar | `backend/sil/grammar.py` | Turns English into a `QuerySpec`: names, periods, rankings, measures, breakdowns, filters, follow-ups. Says what it didn't understand instead of guessing. |
| Dashboard and data quality | `backend/sil/insights.py` | Home screen numbers, top lists, records, gaps, coverage. |
| API | `backend/sil/api.py` | Local FastAPI service, also serves the built UI. |
| UI | `frontend/src` | React + ECharts: My Music, Ask, Data Library. |

### Definitions (also shown in the app)

- **Hours**: all time played, including short streams. Music only unless you choose podcasts or everything.
- **Plays**: streams of 30 seconds or more, Spotify's own threshold.
- **Time of a play**: when it *started* (Spotify's timestamp is when it stopped), in UK time with daylight saving handled. Changeable in Data Library.
- **Weeks** start on Monday.

### What the Ask box understands today

- Measures: hours, minutes, plays, streams, skip rate, number of different tracks/artists/albums
- Over time: by year, quarter, month, week, day, hour of day, day of week, "over time"
- Rankings: top N artists/songs/albums/podcasts, "who did I listen to most", "most played"
- Names: any artist or podcast in your history; songs and albums with "song …", "album …" or "… by Artist"; quotes for anything ambiguous
- Periods: 2023, March 2024, summer 2022, 2021 to 2023, from Jan 2024 to Jun 2024, since/before …, last N years/months/weeks/days, this/last year, all time
- Filters: weekends, weekdays, Mondays…, morning/afternoon/evening/night, between 9pm and 2am, in Spain…, excluding skips, podcasts, everything
- Options: as a percentage, running total, combined
- Follow-ups: "only weekends", "as a percentage", "add X", "remove X", "what about 2021", "by year instead", "top 3 instead", "in plays"

## Tests

```
cd backend
python -m pytest -q
```

The tests generate the fictional sample (same seed, same data every time) and check every engine answer
against a separate plain-Python calculation over the raw JSON, including the Phase 1 acceptance question:
monthly listening hours for six bands over four years.
