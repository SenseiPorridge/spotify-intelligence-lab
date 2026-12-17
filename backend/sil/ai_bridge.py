"""Optional on-device AI for the Ask box (experiment).

The model never sees the user's listening data and never produces a number.
It only fills in a small form (FORM_SCHEMA) describing what the question asks
for. form_to_spec() then turns that form into a QuerySpec using the same name
index and date rules as the grammar, so names are checked against the real
history and periods are resolved by code, not by the model. The stats engine
does the rest, exactly as for a typed question.

The model runs on the user's own machine (a free local runtime such as Ollama,
or in the browser), so it costs nothing to run however many people use the app.
"""

from __future__ import annotations

import datetime as dt
import difflib
import re

from .grammar import COUNTRIES, PARTS_OF_DAY, WEEKDAYS, EntityIndex, _auto_grain, _extract_period, _Text, norm
from .spec import QuerySpec

MEASURES = ["hours", "minutes", "plays", "streams", "skip_rate", "tracks", "artists", "albums"]
GRAINS = ["year", "quarter", "month", "week", "day", "hour", "weekday"]
SPLITS = ["artist", "track", "album", "show", "weekday", "hour", "year", "country", "platform",
          "genre", "decade", "release_year"]
DAY_NAMES = list(WEEKDAYS)
PARTS = ["morning", "afternoon", "evening", "night", "late night", "lunchtime"]

FORM_SCHEMA = {
    "type": "object",
    "properties": {
        "measure": {"enum": MEASURES},
        "time_grain": {"enum": GRAINS + ["none"]},
        "split_by": {"enum": SPLITS + ["none"]},
        "top_n": {"type": "integer", "minimum": 0, "maximum": 500},
        "artists": {"type": "array", "items": {"type": "string"}},
        "tracks": {"type": "array", "items": {"type": "string"}},
        "albums": {"type": "array", "items": {"type": "string"}},
        "period": {"type": "string"},
        "weekdays": {"type": "array", "items": {"enum": DAY_NAMES}},
        "part_of_day": {"enum": PARTS + ["none"]},
        "after_hour": {"type": "integer", "minimum": -1, "maximum": 23},
        "countries": {"type": "array", "items": {"type": "string"}},
        "media": {"enum": ["music", "podcast", "all"]},
        "exclude_skipped": {"type": "boolean"},
        "percent": {"type": "boolean"},
        "cumulative": {"type": "boolean"},
    },
    "required": ["measure", "time_grain", "split_by", "top_n", "artists", "tracks", "albums", "period",
                 "weekdays", "part_of_day", "after_hour", "countries", "media", "exclude_skipped",
                 "percent", "cumulative"],
}

SYSTEM_PROMPT = """You turn a question about someone's Spotify listening history into a JSON form.
Never answer the question and never invent numbers. Only fill in the form.

Fields:
- measure: hours (default; "how much", "time"), minutes, plays ("how many times", "most played", "play count"), streams (every stream incl. very short), skip_rate ("skip", "how often do I skip"), tracks / artists / albums (count of DIFFERENT ones: "how many different/new/unique songs").
- time_grain: how to group over time for a line chart: year, quarter, month, week, day, hour (time of day), weekday (day of week). "none" when there is no time breakdown. "over time" or "over the years" without a unit means year.
- split_by: what to rank or compare: artist, track, album, show (podcasts), country, platform. Use artist for "who", "which band/singer". Use track for songs/tunes. "none" when not ranking or splitting. When two or more artists are named to compare, use artist.
- top_n: how many to show in a ranking ("top 5" = 5, "my favourite artist" = 1, "my top artists" = 10). 0 when not a ranking.
- artists, tracks, albums: names exactly as written in the question (fix obvious typos only). A song name goes in tracks; if the question says "SONG by ARTIST", put the song in tracks and the artist in artists. Leave empty if none.
- period: the time range in a few plain words copied from the question, e.g. "2023", "last year", "this year", "last 6 months", "summer 2022", "since march 2025", "march 2025", "from jan 2024 to jun 2024", "all time". Empty string "" if no range.
- weekdays: days the listening must be on, e.g. ["saturday","sunday"] for weekends. Empty for any day.
- part_of_day: morning, afternoon, evening, night, late night, lunchtime, or "none".
- after_hour: only listening at or after this hour (24h clock) e.g. "after 10pm" = 22. -1 if not mentioned.
- countries: countries mentioned as where the listening happened. Empty if none.
- media: music (default), podcast (questions about podcasts/shows), all (music and podcasts together).
- exclude_skipped: true only if the question says to leave out skipped songs.
- percent: true for share / percentage / proportion questions.
- cumulative: true for running total / cumulative questions."""

EXAMPLES = [
    ("monthly hours for my top 6 artists over the last four years",
     dict(measure="hours", time_grain="month", split_by="artist", top_n=6, period="last four years")),
    ("how often did I play Robbers by The 1975 in 2024?",
     dict(measure="plays", tracks=["Robbers"], artists=["The 1975"], period="2024")),
]


def blank_form() -> dict:
    return {"measure": "hours", "time_grain": "none", "split_by": "none", "top_n": 0, "artists": [], "tracks": [],
            "albums": [], "period": "", "weekdays": [], "part_of_day": "none", "after_hour": -1,
            "countries": [], "media": "music", "exclude_skipped": False, "percent": False, "cumulative": False}


def messages(question: str, today: dt.date | None = None) -> list[dict]:
    import json
    sys_ = SYSTEM_PROMPT + (f"\nToday is {today:%d %B %Y}." if today else "")
    msgs = [{"role": "system", "content": sys_}]
    for q, f in EXAMPLES:
        form = blank_form() | f
        msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": json.dumps(form)}]
    msgs.append({"role": "user", "content": question})
    return msgs


# --------------------------------------------------------------------------- form -> QuerySpec

def _match(name: str, table: dict, cutoff: float = 0.82):
    k = norm(name)
    if k in table:
        return k
    if k.startswith("the ") and k[4:] in table:
        return k[4:]
    close = difflib.get_close_matches(k, list(table), n=1, cutoff=cutoff)
    return close[0] if close else None


def form_to_spec(form: dict, idx: EntityIndex, bounds) -> tuple[QuerySpec, list[str]]:
    """Return the QuerySpec and any names that are not in the listening history."""
    data_start, data_end = bounds
    unknown: list[str] = []
    spec = QuerySpec()
    spec.measure = form.get("measure") if form.get("measure") in MEASURES else "hours"

    artists = []
    for a in form.get("artists") or []:
        k = _match(a, idx.artists)
        if k:
            artists.append(idx.artists[k])
        elif _match(a, idx.albums, 0.9):
            form.setdefault("albums", []).append(a)     # an album put in the wrong list
        elif _match(a, idx.tracks, 0.9):
            form.setdefault("tracks", []).append(a)
        elif a.strip():
            unknown.append(a)
    tracks = []
    for tr in form.get("tracks") or []:
        k = _match(tr, idx.tracks)
        if not k:
            # Small models sometimes put an artist or album in the wrong list.
            ka = _match(tr, idx.artists, 0.9)
            kb = _match(tr, idx.albums, 0.9)
            if ka:
                artists.append(idx.artists[ka])
            elif kb:
                form.setdefault("albums", []).append(tr)
            elif tr.strip():
                unknown.append(tr)
            continue
        by = idx.tracks[k]
        pair = next((a for a in artists if a in by), None)
        if pair:
            artists.remove(pair)
            tracks.append(f"{by[pair]} — {pair}")
        else:
            tracks.append(next(iter(by.values())))
    albums = []
    for al in form.get("albums") or []:
        k = _match(al, idx.albums)
        if k:
            albums.append(next(iter(idx.albums[k].values())))
        elif al.strip():
            unknown.append(al)
    spec.artists = list(dict.fromkeys(artists))
    spec.tracks = list(dict.fromkeys(tracks))
    spec.albums = list(dict.fromkeys(albums))

    period = (form.get("period") or "").strip()
    if period:
        p = _extract_period(_Text(period), data_end, data_start)
        if p is None and re.fullmatch(r"(?:19|20)\d\d", period):
            p = _extract_period(_Text("in " + period), data_end, data_start)
        if p:
            spec.date_from, spec.date_to, spec.period_label = p[0], p[1], (None if p[3] else p[2])
        else:
            unknown.append(period)

    grain = form.get("time_grain")
    spec.time_grain = grain if grain in GRAINS else None
    split = form.get("split_by")
    spec.split_by = split if split in SPLITS else None
    n = form.get("top_n") or 0
    if spec.split_by in ("artist", "track", "album", "show") and not spec.time_grain:
        spec.top_n = n if n > 0 else 10
        if spec.split_by == "artist" and len(spec.artists) > 1:
            spec.top_n = None          # comparing named artists, not ranking
    elif n > 0 and spec.split_by:
        spec.top_n = n

    spec.weekdays = sorted({WEEKDAYS[d] for d in form.get("weekdays") or [] if d in WEEKDAYS})
    part = form.get("part_of_day")
    if part in PARTS_OF_DAY:
        spec.hours = PARTS_OF_DAY[part]
    ah = form.get("after_hour", -1)
    if isinstance(ah, int) and 0 <= ah <= 23:
        spec.hours = list(range(ah, 24))
    codes = []
    for c in form.get("countries") or []:
        code = COUNTRIES.get(c.lower().strip())
        if code:
            codes.append(code)
        elif c.strip():
            unknown.append(c)
    spec.countries = codes
    spec.media = form.get("media") if form.get("media") in ("music", "podcast", "all") else "music"
    if spec.split_by == "show":
        spec.media = "podcast"
    spec.exclude_skipped = bool(form.get("exclude_skipped"))
    spec.percent = bool(form.get("percent")) and spec.measure in ("hours", "minutes", "plays", "streams")
    spec.cumulative = bool(form.get("cumulative")) and spec.measure in ("hours", "minutes", "plays", "streams")

    # Same defaults as the grammar.
    if len(spec.artists) > 1 and not spec.time_grain and not spec.split_by:
        spec.split_by = "artist"
    if spec.split_by == "artist" and len(spec.artists) > 1:
        spec.top_n = None
    if (spec.cumulative or spec.percent) and not spec.time_grain and not spec.split_by:
        spec.time_grain = _auto_grain(spec, bounds)
    return spec, unknown


# --------------------------------------------------------------------------- local runtime (Ollama)

def settings() -> dict:
    """Off unless SIL_AI_MODEL is set, e.g. SIL_AI_MODEL=qwen3.5:4b (any model pulled into Ollama)."""
    import os
    return {"model": os.environ.get("SIL_AI_MODEL", "").strip(),
            "host": os.environ.get("SIL_AI_HOST", "http://127.0.0.1:11434").rstrip("/")}


def ollama_form(question: str, today: dt.date | None, model: str, host: str, timeout: float = 60) -> dict:
    """Ask a local Ollama model to fill in the form. Raises on any failure; callers fall back to the rules."""
    import json
    import urllib.request
    body = {"model": model, "messages": messages(question, today), "stream": False, "format": FORM_SCHEMA,
            "think": False, "options": {"temperature": 0, "num_ctx": 4096}, "keep_alive": "30m"}
    req = urllib.request.Request(host + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(json.loads(r.read())["message"]["content"])


def ollama_status(model: str, host: str) -> dict:
    """Whether the local runtime is running and has the model, without loading it."""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(host + "/api/tags", timeout=2) as r:
            names = {m["name"] for m in json.loads(r.read()).get("models", [])}
    except Exception:  # noqa: BLE001
        return {"running": False, "has_model": False}
    return {"running": True, "has_model": model in names or f"{model}:latest" in names}
