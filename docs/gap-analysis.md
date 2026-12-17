# Gap analysis: us vs stats.fm, Last.fm and Spotify Wrapped

Checked 17 Dec 2026 against the apps' own store pages and release notes ([Wrapped 2025](https://newsroom.spotify.com/2025-12-03/2025-wrapped-user-experience/), [Last.fm Pro](https://www.last.fm/pro/benefits), [stats.fm on the App Store](https://apps.apple.com/jp/app/id1526912392), [a stats.fm review](https://maketecheasier.com/stats-fm-advanced-spotify-stats/)).
"Closed" means built in this PR and tested against plain-Python sums over the sample export.

| Feature they have | Who | Us before | Us now |
|---|---|---|---|
| Top artists/songs/albums for set periods (4 weeks, 6 months, 12 months, all time) | stats.fm, Last.fm | Dashboard top 10 only | **Closed**: Top charts page, top 100, any period or custom dates, rank by plays or hours |
| Rank movement vs earlier period | Last.fm, Wrapped sprint | None | **Closed**: up/down/new against the equally long period before |
| Play counts and listening clocks | stats.fm Plus | Yes | Already better (Ask any question, filters) |
| Item detail pages (artist, song, album) | stats.fm | Artist and song only | **Closed**: album page |
| Yearly recap | Wrapped | None | **Closed**: Recap page, any year (minutes, top 5s, busiest day, artist race, new favourites, vs last year) |
| Top artist sprint (rank by month) | Wrapped 2025 | None | **Closed**: artist race table plus top artist of each month |
| Daily scrobble grid | Last.fm | None | **Closed**: calendar of every listening day |
| Blasts from the past | Last.fm | None | **Closed**: favourites not played for 180 days |
| Recent tracks / streaming history, searchable | Last.fm, stats.fm | None | **Closed**: Play history, search, date filter, paging |
| Streaks | Last.fm-style apps | Longest only, hidden | **Closed**: current and longest streak |
| New vs repeat listening | Last.fm | None | **Closed**: new artists per month |
| Beyond them: listening sessions, how streams end, shuffle/offline share, device families | nobody | None | **Closed** |
| Ask any question in plain words, SQL shown | nobody | Yes | Ahead |
| Backup/restore, your data stays on your PC | nobody | Yes | Ahead |
| Top genres, genre charts | all three | None | **Closed (PR 6)**: optional free MusicBrainz lookup; top genres for any period, genre filters and genre-over-time in the Ask box, coverage shown on every answer |
| Listening Age (release years) | Wrapped | None | **Closed (PR 6)**: release year and decade of every album (MusicBrainz), listening by decade, median release year in Recap, "released in the 90s" filters |
| Mood / energy / danceability | stats.fm | None | **Open**: Spotify closed its audio-features API to new apps; needs another free source |
| Friends, compare, leaderboards, mainstream meter, musical matches | all three | None | **Open, out of scope for a private local app** (needs other users' data) |
| Live scrobbling of new plays | Last.fm, stats.fm | None | **Open**: only the export is read; needs Spotify login or a Last.fm bridge |
| Share cards for Instagram | stats.fm, Wrapped | None | **Closed**: "Share image" on year, month and week recaps, drawn in the browser, saved as PNG (no upload, no paid service) |
| Weekly/monthly report email | Last.fm | None | **Closed in app**: month and week recaps (Monday to Sunday, vs previous period, per-day chart); emailing is out of scope for a local app |

Suggested next: see the master plan.
