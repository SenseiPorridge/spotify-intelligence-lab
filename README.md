# Spotify Intelligence Lab

A private app that runs on your own PC and turns your Spotify listening history into exact stats.
Type a question ("monthly hours for my top 6 artists over the last 4 years") and get a chart and a table.
Every number comes from an exact calculation on your own data. There is no AI in this release.

**Status:** Phase 1 (first release) in progress. See the [master plan](https://claude.ai/artifact/WkmCfM9GZ2jyFstg7rWBM7).

## Install it on Windows (one click, no Python, no PowerShell)

1. Download **SpotifyIntelligenceLab-Setup.exe** from the latest [GitHub Release](https://github.com/SenseiPorridge/spotify-intelligence-lab/releases) (or from the newest run of the *Windows app* workflow under Actions, Artifacts).
2. Run it. It installs for your user only (no admin needed) and offers a desktop shortcut. Windows may show a "SmartScreen" warning because the installer is not code-signed yet: click **More info**, then **Run anyway**.
3. Open **Spotify Intelligence Lab** from the desktop or Start menu. The app starts and your browser opens. A small green icon appears in the system tray (bottom right): click it to reopen the app, open your data folder or settings file, or **Quit**. Starting it again while it runs just reopens the browser.

Your data stays in `%USERPROFILE%\.spotify-intelligence-lab` and is never touched by updating or uninstalling. Optional settings (the free on-device AI model) go in `settings.env` in that folder (tray menu, **Open settings file**). Whisper voice transcription needs the from-source setup below; the browser's on-device voice recognition works in the installed app.

To build the installer yourself: `powershell -ExecutionPolicy Bypass -File installer\build.ps1` (needs Python 3.13+, Node.js, and Inno Setup 6). A release is built automatically when a `v*` tag is pushed.

## Run it from source on Windows (step by step)

You do this once. After that, step 5 is all you ever need.

1. **Install Python 3.13 or newer** (3.14 works too) from https://www.python.org/downloads/windows/. On the first installer screen, tick **"Add python.exe to PATH"** and also keep the **py launcher** option ticked.
2. **Install Node.js (LTS)** from https://nodejs.org. Accept the defaults.
3. **Get the code.** Easiest: on https://github.com/SenseiPorridge/spotify-intelligence-lab click the green **Code** button, then **Download ZIP**, then right-click the zip and **Extract All**. (If you use Git: `git clone https://github.com/SenseiPorridge/spotify-intelligence-lab.git`.)
4. **Open PowerShell in that folder.** Open the extracted folder in File Explorer, click the address bar, type `powershell` and press Enter.
5. **Start the app:** `./start.ps1`
   The first run installs everything and builds the app (a few minutes). Your browser opens at http://127.0.0.1:8765. Keep the PowerShell window open while you use the app; close it, or press Ctrl+C, to stop.

**If PowerShell says "running scripts is disabled on this system":** run this once, answer `Y`, then repeat step 5:

```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

If the zip came from a download and Windows still blocks the script, unblock the files first (this was needed on a real test PC):

```
Get-ChildItem -Recurse . | Unblock-File
```

**If `py` or `npm` is "not recognized":** close and reopen PowerShell after installing, and check Python was installed with "Add to PATH".

### Load your data

- **You have your Spotify export:** open **Data Library** in the app and drop in the zip exactly as Spotify sent it (Account, Privacy settings, Download your data, tick *Extended streaming history*).
- **No export yet? Try the sample data** (completely made up, 320 invented artists, 2019 to 2026). In the same PowerShell window, in a second tab or after stopping the app with Ctrl+C:

  ```
  .\.venv\Scripts\python tools\generate_sample.py --out sample-data
  ```

  Then in the app go to **Data Library** and drop in all the `Streaming_History_Audio_*.json` files from the new `sample-data` folder (select them all, drag them in together; ignore `sample_manifest.json`). Importing twice never doubles anything.

Your data is stored in one file in `%USERPROFILE%\.spotify-intelligence-lab\` and never leaves your PC. The app only listens on your own machine.

## Run it on macOS/Linux

You need Python 3.13 and Node 22. Run `./start.sh` and open http://127.0.0.1:8765.

## Command line (optional)

```
cd backend
python -m sil import path\to\my_spotify_data.zip
python -m sil ask "top 10 songs in 2025"
```

## What's in the app

My Music (dashboard), Insights (a feed of automatic findings such as surges, new obsessions, comebacks, records, streaks and milestones, each with its exact numbers, a sparkline and a link to its chart; rules in `backend/sil/feed.py`), Top charts (artists, songs, albums for any period, with rank movement), Recap (a Wrapped-style page for any year, month or week, each with a downloadable share image), Habits (daily calendar, streaks, listening sessions, new artists, blasts from the past), Play history (every stream, searchable), artist, song and album pages, Ask, Saved, Data Library. How this compares with stats.fm, Last.fm and Wrapped: [docs/gap-analysis.md](docs/gap-analysis.md).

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
| Artist, track and saved | `backend/sil/pages.py` | Artist and song pages (records, year-by-year rank, songs, when you play them) and saved questions. |
| Backup | `backend/sil/backup.py` | One zip of Parquet files. Restore checks the zip, backs up what you have first, and swaps everything in one transaction. |
| API | `backend/sil/api.py` | Local FastAPI service, also serves the built UI. |
| UI | `frontend/src` | React + ECharts: My Music, Ask, Saved, Data Library, artist and song pages. |

### Around the app

- **Click through:** any artist or song in a top list, ranking bar, answer table or chart line opens its page.
- **Saved questions:** “Save question” under any answer. Saved questions re-run on your latest data. Pin one and it appears on My Music.
- **Period on My Music:** all time, last 12 months, or any single year.
- **Backup and restore:** in Data Library. Backups live in `backups/` next to your database (copy them somewhere safe). An automatic backup is made before every restore or library wipe (the last 5 are kept).
- **Links:** pages have their own addresses (`#/artist/Muse`, `#/ask?q=…`), so the back button and bookmarks work.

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

### Optional: on-device AI for questions in your own words (experimental)

Off by default. When it is on, the Ask box still tries the rules first. Only when they can't read the
whole question does it ask a small AI model running **on your own PC** (free, nothing leaves your machine)
to fill in the same structured question. Names and dates are checked against your real history by code,
and every number still comes from the exact stats engine. If the model is off, missing or gives a name
that isn't in your history, you get the normal rule-based answer.

1. Install [Ollama](https://ollama.com) (free) and run `ollama pull qwen3.5:4b` (about 3 GB).
2. Start the app with the model named:
   `$env:SIL_AI_MODEL = "qwen3.5:4b"; powershell -ExecutionPolicy Bypass -File .\start.ps1`

Answers read this way show a "Read with on-device AI" note above the chart. To compare models, see
`tools/ai_eval/` (50 test questions, a runner for Ollama and a scorer).

### Optional: voice questions (free, on your own PC)

Off by default. Press the microphone next to the Ask box to set it up, or see Data Library. Speech is
only turned into the text of a question, on your PC, and then asked like a typed question, so every
number still comes from the exact stats engine. The app never uses cloud speech services.

- **In this browser:** recent Chrome or Edge can recognise speech on the device. The first time, the app
  offers to download the browser's speech pack (free, one time). If the browser can only do it in the
  cloud, this option is not offered.
- **Whisper on this PC:** works in any browser and is best with artist names (it is told your most-played
  artists). Start the app with `$env:SIL_VOICE_MODEL = "small.en"; powershell -ExecutionPolicy Bypass -File .\start.ps1`.
  start.ps1 then installs `faster-whisper`, and the first question downloads the model once (about 480 MB).
  With an NVIDIA graphics card add `$env:SIL_VOICE_DEVICE = "cuda"` (start.ps1 then also installs about 1 GB
  of CUDA libraries; `auto` falls back to the processor if the card can't be used). `SIL_VOICE_LANGUAGE`
  sets another language (with a model without `.en`, such as `small`).

  Tested on an i5-12600KF / RTX 4070 PC with `small.en`, 10 spoken questions: about 1.7 s a question on the
  processor, 0.12 s on the graphics card, and 9 of 10 read exactly right (the tenth still gave the right
  answer with a note about one misheard word).

Spoken years are turned into digits ("twenty twenty three" becomes 2023) unless the words are part of a
name in your history. The app shows what it heard above the answer.

## Tests

```
cd backend
python -m pytest -q
```

The tests generate the fictional sample (same seed, same data every time) and check every engine answer
against a separate plain-Python calculation over the raw JSON, including the Phase 1 acceptance question:
monthly listening hours for six bands over four years.
