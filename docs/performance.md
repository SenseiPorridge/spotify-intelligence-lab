# Performance with huge listening histories

Measured on a 4-core cloud container (no GPU, nothing tuned), with a made-up "heavy listener" export from
`tools/generate_sample.py`. Every number is wall-clock time of the full API call (parsing, SQL, JSON).

* **1.13 million plays over 12.7 years** (about 250 plays a day): `--target-plays 1500000 --start-year 2014`
* **5.25 million plays over 12.7 years** (a stress test, five times bigger than a very heavy real account):
  `--target-plays 7000000 --start-year 2014`

Before this work every page already answered in under 0.6 s at 1.1 million plays. At 5 million the slowest were
Habits (1.6 to 2 s), Genres (0.8 s), the Home dashboard (0.8 s), and importing took 43 s.

## What changed (no result changes)

| Change | Effect |
|---|---|
| Import reads all files of a kind in one parallel `read_json` call (falls back to one file at a time to find a broken file) | Import 2.2x to 2.7x faster |
| Habits builds the listening sessions once instead of twice | Habits about 2x faster |
| Genres and release-decade summary and coverage: add up per artist / per album first, then join the genre and year tables | Genres about 3x faster |
| Answer cache: each page's answer is kept until the library changes (import, time zone, restore, clear, new genres) | Revisiting a page takes about 10 ms at any size |
| Importer keeps the first copy of a duplicated play deterministically | Same plays every run |

The answer cache is dropped as soon as the data version changes (play count and total time, import count, time
zone, MusicBrainz tables), so it can never show a stale number. See `backend/sil/cache.py`.

## How we know nothing changed

`tools/bench.py` fingerprints every answer (SHA-256 of the JSON) and the imported table. The "Same answer"
column compares the old code and the new code on the same library. Two things are ignored on purpose because they
are arbitrary in the old code too: the sample track DuckDB picks for an artist or album row (`any_value`), and
the last digit of parallel floating-point sums. `backend/tests/test_performance.py` also checks each rewritten
query against the original query on the sample data, and that the cache never serves stale answers.

One honest note on import: when two rows in an export share Spotify's duplicate key (same end time, length, item
and device) but differ in another field, which copy is kept was arbitrary in the old importer (two runs of the old
code on the 5.25M export disagreed on 7 rows). It is now the first one in file order. The set of plays is the same.

## Reproduce

```
python tools/generate_sample.py --out /tmp/big --target-plays 1500000 --start-year 2014
python tools/bench.py /tmp/big --db /tmp/bench/after.duckdb --json after.json
python tools/bench.py --compare before.json after.json     # prints the table below
```

"Cold" is the first request (the real work). "Repeat" is the median of the next requests (served from the cache).

## 1.13 million plays, 12.7 years

| What | Before (cold / repeat) | After (cold / repeat) | Same answer |
|---|---|---|---|
| Import (1,133,644 plays) | 9.58s | 4.38s | yes, every row |
| status | 0.037s / 0.007s | 0.027s / 0.006s | yes |
| quality | 0.039s / 0.035s | 0.04s / 0.008s | yes |
| dashboard | 0.232s / 0.241s | 0.217s / 0.008s | yes |
| dashboard (1 year) | 0.079s / 0.082s | 0.064s / 0.009s | yes |
| entities | 0.038s / 0.005s | 0.038s / 0.005s | yes |
| artist page | 0.088s / 0.088s | 0.096s / 0.008s | yes |
| track page | 0.15s / 0.178s | 0.144s / 0.008s | yes |
| album page | 0.107s / 0.094s | 0.113s / 0.01s | yes |
| top artists | 0.025s / 0.027s | 0.037s / 0.009s | yes |
| top tracks | 0.088s / 0.084s | 0.1s / 0.011s | yes |
| top albums | 0.085s / 0.089s | 0.107s / 0.011s | yes |
| top tracks (year) | 0.069s / 0.068s | 0.076s / 0.01s | yes |
| recap | 0.101s / 0.1s | 0.11s / 0.01s | yes |
| activity | 0.016s / 0.016s | 0.021s / 0.01s | yes |
| habits | 0.439s / 0.438s | 0.267s / 0.008s | yes |
| discovery | 0.052s / 0.047s | 0.053s / 0.009s | yes |
| history | 0.017s / 0.018s | 0.017s / 0.008s | yes |
| history search | 0.024s / 0.022s | 0.025s / 0.009s | yes |
| genres | 0.247s / 0.226s | 0.085s / 0.008s | yes |
| saved | 0.004s / 0.004s | 0.004s / 0.004s | yes |
| ask: monthly listening hours for Muse, The 1975, Cavetown, Lemaitre, Kid Cudi and Keane over the last four years | 0.032s / 0.02s | 0.039s / 0.014s | yes |
| ask: monthly hours for my top 6 artists over the last 4 years | 0.023s / 0.025s | 0.029s / 0.015s | yes |
| ask: top 10 songs in 2023 | 0.024s / 0.019s | 0.027s / 0.013s | yes |
| ask: who did I listen to most last year | 0.015s / 0.014s | 0.019s / 0.011s | yes |
| ask: when do I listen? | 0.015s / 0.015s | 0.02s / 0.012s | yes |
| ask: how many hours did I listen in 2024 | 0.01s / 0.011s | 0.014s / 0.011s | yes |
| ask: how many different artists per year | 0.026s / 0.026s | 0.033s / 0.011s | yes |
| ask: skip rate by month in 2025 | 0.018s / 0.018s | 0.019s / 0.014s | yes |
| ask: hours by hour of day on weekends | 0.017s / 0.016s | 0.024s / 0.012s | yes |
| ask: weekly minutes from jan 2024 to jun 2024 | 0.018s / 0.017s | 0.021s / 0.011s | yes |
| ask: most played albums since March 2025 | 0.024s / 0.024s | 0.024s / 0.012s | yes |
| ask: top 5 tracks of all time excluding skips | 0.045s / 0.048s | 0.049s / 0.012s | yes |
| ask: cumulative hours by month | 0.023s / 0.022s | 0.028s / 0.012s | yes |
| ask: top artists in the evening | 0.028s / 0.027s | 0.034s / 0.011s | yes |
| ask: plays by country | 0.017s / 0.019s | 0.03s / 0.012s | yes |
| ask: top 10 genres | 0.143s / 0.139s | 0.083s / 0.011s | yes |
| ask: top 10 genres in 2023 | 0.051s / 0.05s | 0.036s / 0.011s | yes |
| ask: plays by decade | 0.145s / 0.154s | 0.085s / 0.012s | yes |
| ask: top artists released after 2010 | 0.145s / 0.133s | 0.07s / 0.011s | yes |
| ask: daily hours for the last 12 years | 0.051s / 0.047s | 0.054s / 0.028s | yes |

All answers identical.

## 5.25 million plays, 12.7 years

| What | Before (cold / repeat) | After (cold / repeat) | Same answer |
|---|---|---|---|
| Import (5,252,793 plays) | 42.58s | 19.14s | yes: same plays (only which copy of a duplicated play is kept differs, as between any two runs) |
| status | 0.03s / 0.004s | 0.031s / 0.004s | yes |
| quality | 0.086s / 0.087s | 0.085s / 0.009s | yes |
| dashboard | 0.936s / 0.809s | 0.718s / 0.008s | yes |
| dashboard (1 year) | 0.189s / 0.196s | 0.165s / 0.008s | yes |
| entities | 0.11s / 0.006s | 0.089s / 0.004s | yes |
| artist page | 0.27s / 0.266s | 0.186s / 0.009s | yes |
| track page | 0.502s / 0.483s | 0.437s / 0.009s | yes |
| album page | 0.398s / 0.338s | 0.278s / 0.008s | yes |
| top artists | 0.072s / 0.075s | 0.056s / 0.009s | yes |
| top tracks | 0.327s / 0.357s | 0.254s / 0.012s | yes |
| top albums | 0.276s / 0.279s | 0.276s / 0.009s | yes |
| top tracks (year) | 0.188s / 0.178s | 0.2s / 0.012s | yes |
| recap | 0.254s / 0.244s | 0.287s / 0.013s | yes |
| activity | 0.032s / 0.031s | 0.039s / 0.011s | yes |
| habits | 2.006s / 1.827s | 0.998s / 0.01s | yes |
| discovery | 0.139s / 0.147s | 0.133s / 0.01s | yes |
| history | 0.032s / 0.031s | 0.036s / 0.011s | yes |
| history search | 0.058s / 0.054s | 0.057s / 0.011s | yes |
| genres | 0.872s / 0.823s | 0.257s / 0.009s | yes |
| saved | 0.004s / 0.003s | 0.004s / 0.003s | yes |
| ask: monthly listening hours for Muse, The 1975, Cavetown, Lemaitre, Kid Cudi and Keane over the last four years | 0.048s / 0.042s | 0.051s / 0.017s | yes |
| ask: monthly hours for my top 6 artists over the last 4 years | 0.069s / 0.055s | 0.052s / 0.016s | yes |
| ask: top 10 songs in 2023 | 0.038s / 0.035s | 0.057s / 0.019s | yes |
| ask: who did I listen to most last year | 0.024s / 0.025s | 0.036s / 0.015s | yes |
| ask: when do I listen? | 0.033s / 0.035s | 0.041s / 0.016s | yes |
| ask: how many hours did I listen in 2024 | 0.015s / 0.015s | 0.023s / 0.014s | yes |
| ask: how many different artists per year | 0.058s / 0.055s | 0.058s / 0.015s | yes |
| ask: skip rate by month in 2025 | 0.024s / 0.02s | 0.028s / 0.017s | yes |
| ask: hours by hour of day on weekends | 0.032s / 0.034s | 0.043s / 0.013s | yes |
| ask: weekly minutes from jan 2024 to jun 2024 | 0.019s / 0.017s | 0.024s / 0.015s | yes |
| ask: most played albums since March 2025 | 0.049s / 0.059s | 0.06s / 0.015s | yes |
| ask: top 5 tracks of all time excluding skips | 0.154s / 0.134s | 0.148s / 0.014s | yes |
| ask: cumulative hours by month | 0.05s / 0.047s | 0.053s / 0.013s | yes |
| ask: top artists in the evening | 0.069s / 0.066s | 0.075s / 0.016s | yes |
| ask: plays by country | 0.04s / 0.04s | 0.05s / 0.015s | yes |
| ask: top 10 genres | 0.466s / 0.483s | 0.242s / 0.015s | yes |
| ask: top 10 genres in 2023 | 0.089s / 0.083s | 0.07s / 0.016s | yes |
| ask: plays by decade | 0.501s / 0.502s | 0.257s / 0.013s | yes |
| ask: top artists released after 2010 | 0.43s / 0.498s | 0.207s / 0.014s | yes |
| ask: daily hours for the last 12 years | 0.073s / 0.059s | 0.074s / 0.032s | yes |

All answers identical.
