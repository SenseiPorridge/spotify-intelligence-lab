"""The exact stats engine.

run(db, spec) turns a QuerySpec into one SQL query assembled only from the
fragments in this file. User-supplied values (names, dates, numbers) are always
bound as parameters, never pasted into SQL. The response includes the SQL and
its parameters so every number can be checked.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from .db import GENRES_PER_ARTIST, Database
from .spec import ADDITIVE_MEASURES, QuerySpec

MIN_PLAY_MS = 30_000

MEASURES = {
    "hours": ("sum(ms_played) / 3600000.0", "Hours listened"),
    "minutes": ("sum(ms_played) / 60000.0", "Minutes listened"),
    "plays": (f"count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS})", "Plays (30s or more)"),
    "streams": ("count(*)", "Streams (any length)"),
    "skip_rate": ("100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END)", "Skip rate (%)"),
    "tracks": ("count(DISTINCT track || ' — ' || coalesce(artist, ''))", "Different tracks"),
    "artists": ("count(DISTINCT artist)", "Different artists"),
    "albums": ("count(DISTINCT album || ' — ' || coalesce(artist, ''))", "Different albums"),
}

# Time buckets. Calendar grains produce a DATE; cyclic grains an INTEGER.
TIME_GRAINS = {
    "year": "CAST(date_trunc('year', ts_local) AS DATE)",
    "quarter": "CAST(date_trunc('quarter', ts_local) AS DATE)",
    "month": "CAST(date_trunc('month', ts_local) AS DATE)",
    "week": "CAST(date_trunc('week', ts_local) AS DATE)",   # ISO weeks start Monday
    "day": "CAST(ts_local AS DATE)",
    "hour": "CAST(hour(ts_local) AS INTEGER)",
    "weekday": "CAST(isodow(ts_local) AS INTEGER)",
}
CYCLIC = {"hour": list(range(24)), "weekday": list(range(1, 8))}
INTERVAL = {"year": "1 year", "quarter": "3 months", "month": "1 month", "week": "1 week", "day": "1 day"}

# Split dimensions: (key expression, label expression).
SPLITS = {
    "artist": ("artist", "artist"),
    "track": ("track || ' — ' || coalesce(artist, '?')", "track || ' — ' || coalesce(artist, '?')"),
    "album": ("album || ' — ' || coalesce(artist, '?')", "album || ' — ' || coalesce(artist, '?')"),
    "show": ("show_name", "show_name"),
    "weekday": ("CAST(isodow(ts_local) AS INTEGER)", "CAST(isodow(ts_local) AS INTEGER)"),
    "hour": ("CAST(hour(ts_local) AS INTEGER)", "CAST(hour(ts_local) AS INTEGER)"),
    "year": ("CAST(year(ts_local) AS INTEGER)", "CAST(year(ts_local) AS INTEGER)"),
    "country": ("country", "country"),
    "platform": ("platform", "platform"),
    # Optional MusicBrainz data (musicdata.py): these read the plays_g / plays_x views.
    "genre": ("genre", "genre"),
    "decade": ("CAST(release_year // 10 * 10 AS INTEGER)", "CAST(release_year // 10 * 10 AS INTEGER)"),
    "release_year": ("release_year", "release_year"),
}
ENTITY_SPLITS = {"artist", "track", "album", "show"}
RANKED_SPLITS = ENTITY_SPLITS | {"genre"}   # ordered by value and cut to a top N; the rest are ordered by key
WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class QueryError(ValueError):
    pass


@dataclass
class Result:
    spec: QuerySpec
    view: str                       # number | bar | line | heatmap | table
    measure_label: str
    columns: list[str]
    rows: list[list]
    series: list[str] = field(default_factory=list)
    x_values: list = field(default_factory=list)
    total: float | None = None
    sql: str = ""
    params: list = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    entities: list[dict | None] = field(default_factory=list)   # per row, for click-through to pages

    def to_dict(self) -> dict:
        def enc(v):
            if isinstance(v, (dt.date, dt.datetime)):
                return v.isoformat()
            if isinstance(v, float):
                return round(v, 6)
            return v
        return {
            "spec": self.spec.model_dump(mode="json"),
            "view": self.view,
            "measure_label": self.measure_label,
            "columns": self.columns,
            "rows": [[enc(v) for v in r] for r in self.rows],
            "series": self.series,
            "x_values": [enc(v) for v in self.x_values],
            "total": enc(self.total) if self.total is not None else None,
            "sql": self.sql,
            "params": [enc(p) for p in self.params],
            "notes": self.notes,
            "entities": self.entities,
        }


# --------------------------------------------------------------------------- filters

def _source(spec: QuerySpec) -> str:
    """The table a question reads: plays, or a view that adds release years / genres when it needs them."""
    if spec.split_by == "genre":
        return "plays_g"            # one row per play and genre
    if spec.uses_release():
        return "plays_x"            # plays + release_year (NULL when unknown)
    return "plays"


def _where(spec: QuerySpec, params: list, *, include_entities: bool = True) -> str:
    """WHERE clause for the spec. include_entities=False gives the denominator for percentages.

    Genre and release-year filters count as entity filters: a percentage is a share of all listening.
    """
    w: list[str] = []
    media = spec.media
    if spec.shows and media == "music":
        media = "podcast"
    if media != "all":
        w.append("media = ?")
        params.append(media)
    if spec.date_from:
        w.append("ts_local >= ?")
        params.append(dt.datetime.combine(spec.date_from, dt.time()))
    if spec.date_to:
        w.append("ts_local < ?")
        params.append(dt.datetime.combine(spec.date_to, dt.time()))
    if spec.weekdays:
        w.append("list_contains(?, CAST(isodow(ts_local) AS INTEGER))")
        params.append(sorted(set(spec.weekdays)))
    if spec.hours:
        w.append("list_contains(?, CAST(hour(ts_local) AS INTEGER))")
        params.append(sorted(set(spec.hours)))
    if spec.countries:
        w.append("list_contains(?, upper(country))")
        params.append([c.upper() for c in spec.countries])
    if spec.exclude_skipped:
        w.append("NOT skipped")
    if include_entities:
        for col, values in (("artist", spec.artists), ("show_name", spec.shows)):
            if values:
                w.append(f"list_contains(?, lower({col}))")
                params.append([v.lower() for v in values])
        # Tracks and albums match either "Name" or "Name — Artist".
        for col, values in (("track", spec.tracks), ("album", spec.albums)):
            if values:
                w.append(f"(list_contains(?, lower({col})) OR "
                         f"list_contains(?, lower({col} || ' — ' || coalesce(artist, '?'))))")
                vals = [v.lower() for v in values]
                params += [vals, vals]
    if spec.exclude_artists:
        w.append("NOT list_contains(?, lower(coalesce(artist, '')))")
        params.append([v.lower() for v in spec.exclude_artists])
    if include_entities and spec.genres:
        if spec.split_by == "genre":   # plays_g: keep only the named genres' rows
            w.append("list_contains(?, genre)")
        else:
            w.append("lower(artist) IN (SELECT artist_key FROM artist_genres "
                     f"WHERE rank <= {GENRES_PER_ARTIST} AND list_contains(?, genre))")
        params.append([g.lower() for g in spec.genres])
    if include_entities and spec.released_from is not None:
        w.append("release_year >= ?")
        params.append(spec.released_from)
    if include_entities and spec.released_to is not None:
        w.append("release_year <= ?")
        params.append(spec.released_to)
    return ("WHERE " + " AND ".join(w)) if w else ""


def data_bounds(db: Database) -> tuple[dt.date | None, dt.date | None]:
    """First local date with data, and the day after the last one (exclusive end)."""
    row = db.query("SELECT CAST(min(ts_local) AS DATE) AS a, CAST(max(ts_local) AS DATE) AS b FROM plays")[0]
    if row["a"] is None:
        return None, None
    return row["a"], row["b"] + dt.timedelta(days=1)


def _validate(spec: QuerySpec) -> None:
    if spec.percent and spec.measure not in ADDITIVE_MEASURES:
        raise QueryError("Percentages only work for hours, minutes, plays or streams.")
    if spec.cumulative and spec.measure not in ADDITIVE_MEASURES:
        raise QueryError("Running totals only work for hours, minutes, plays or streams.")
    if spec.cumulative and spec.time_grain in CYCLIC:
        raise QueryError("A running total needs a calendar grain such as month or year.")
    if spec.time_grain and spec.split_by and spec.time_grain in CYCLIC and spec.split_by in CYCLIC \
            and spec.time_grain == spec.split_by:
        raise QueryError("Pick two different breakdowns.")
    if spec.date_from and spec.date_to and spec.date_from >= spec.date_to:
        raise QueryError("The start date must be before the end date.")
    if spec.released_from is not None and spec.released_to is not None and spec.released_from > spec.released_to:
        raise QueryError("The earliest release year must not be after the latest.")


# --------------------------------------------------------------------------- run

def run(db: Database, spec: QuerySpec) -> Result:
    _validate(spec)
    if db.play_count() == 0:
        raise QueryError("No listening history has been imported yet.")
    m_expr, m_label = MEASURES[spec.measure]
    if spec.percent:
        m_label = f"Share of {m_label.lower()} (%)"
    if spec.cumulative:
        m_label = f"Running total: {m_label.lower()}"

    # Which entity breakdown? Named artists with a time grain -> one series per artist.
    split = spec.split_by
    if split is None and spec.time_grain and len(spec.artists) > 1 and not spec.combine:
        split = "artist"
    if split is None and len(spec.genres) > 1 and not spec.combine and not spec.artists:
        split = "genre"            # "rock vs pop": one bar / line per genre
    if split is None and spec.time_grain and spec.top_n and not spec.combine:
        split = "artist"
    spec = spec.model_copy(update={"split_by": split})
    music_notes = _music_data_notes(db, spec)

    if spec.time_grain is None and split is None:
        res = _single(db, spec, m_expr, m_label)
    elif spec.time_grain is None:
        res = _ranking(db, spec, m_expr, m_label)
    else:
        res = _series(db, spec, m_expr, m_label)
    res.notes += music_notes
    return res


def _music_data_notes(db: Database, spec: QuerySpec) -> list[str]:
    """Genre / release-year questions: refuse if nothing was looked up, else say how much is covered."""
    if not (spec.uses_genres() or spec.uses_release()):
        return []
    from . import musicdata
    if not db.scalar("SELECT count(*) FROM mb_artists") and not db.scalar("SELECT count(*) FROM mb_albums"):
        raise QueryError("Genres and release years aren't looked up yet. They come from MusicBrainz, a free music "
                         "database: go to Data Library → Genres and release years and press Look up.")
    params: list = []
    where = _where(spec, params, include_entities=False).removeprefix("WHERE ") or "true"
    cov = musicdata.coverage(db, where, params)
    notes = []
    if spec.uses_genres():
        notes.append(f"Genres (MusicBrainz) are known for {cov['artists_with_genres']:,} of {cov['artists']:,} artists here, "
                     f"{cov['genre_pct']:.0f}% of the listening time. A play counts for each of its artist's top "
                     f"{GENRES_PER_ARTIST} genres, so genre shares add up to more than 100%.")
    if spec.uses_release():
        notes.append(f"Release years (MusicBrainz, first release of the album) are known for {cov['year_pct']:.0f}% of the "
                     "listening time here; the rest is left out.")
    return notes




def _single(db, spec, m_expr, m_label) -> Result:
    params: list = []
    sql = f"SELECT {m_expr} AS value FROM {_source(spec)} {_where(spec, params)}"
    value = db.scalar(sql, params) or 0
    if spec.percent:
        dparams: list = []
        denom = db.scalar(f"SELECT {m_expr} FROM plays {_where(spec, dparams, include_entities=False)}", dparams) or 0
        value = 100.0 * value / denom if denom else 0.0
    return Result(spec, "number", m_label, ["value"], [[value]], total=value, sql=sql, params=params)


def _ranking(db, spec, m_expr, m_label) -> Result:
    key, label = SPLITS[spec.split_by]
    params: list = []
    where = _where(spec, params)
    not_null = f"{key} IS NOT NULL"
    where = f"{where} AND {not_null}" if where else f"WHERE {not_null}"
    limit = spec.top_n if spec.top_n else (None if spec.split_by not in RANKED_SPLITS else 10)
    order = "value DESC, k" if spec.split_by in RANKED_SPLITS else "k"
    sql = (f"SELECT {key} AS k, any_value({label}) AS label, {m_expr} AS value, "
           f"any_value(artist) AS ent_artist, any_value(track) AS ent_track, any_value(album) AS ent_album, "
           f"count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays, sum(ms_played) / 3600000.0 AS hours "
           f"FROM {_source(spec)} {where} GROUP BY 1 ORDER BY {order}")
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    rows = db.query(sql, params)

    tparams: list = []
    total = db.scalar(f"SELECT {m_expr} FROM plays {_where(spec, tparams, include_entities=False)}", tparams) or 0
    if spec.split_by in CYCLIC:  # fill missing hours / weekdays with zero
        have = {r["k"]: r for r in rows}
        rows = [have.get(k, {"k": k, "label": k, "value": 0, "plays": 0, "hours": 0.0}) for k in CYCLIC[spec.split_by]]
    out = []
    entities: list[dict | None] = []
    for r in rows:
        if spec.split_by == "artist":
            entities.append({"kind": "artist", "artist": r["label"]})
        elif spec.split_by == "track" and r.get("ent_artist"):
            entities.append({"kind": "track", "artist": r["ent_artist"], "track": r["ent_track"]})
        elif spec.split_by == "album" and r.get("ent_artist"):
            entities.append({"kind": "artist", "artist": r["ent_artist"]})
        else:
            entities.append(None)
    for i, r in enumerate(rows, 1):
        v = r["value"] or 0
        if spec.percent:
            v = 100.0 * v / total if total else 0.0
        lab = _split_label(spec.split_by, r["label"])
        out.append([i, lab, v])
    view = "bar"
    cols = ["rank", spec.split_by, m_label]
    if spec.split_by not in RANKED_SPLITS:
        cols = [spec.split_by, m_label]
        out = [[r[1], r[2]] for r in out]
    notes = []
    if limit and len(rows) == limit:
        notes.append(f"Top {limit} shown. Ties are broken alphabetically.")
    return Result(spec, view, m_label, cols, out, total=total, sql=sql, params=params, notes=notes,
                  entities=entities)


def _buckets(db, spec) -> list:
    grain = spec.time_grain
    if grain in CYCLIC:
        return CYCLIC[grain]
    lo, hi = data_bounds(db)
    start = spec.date_from or lo
    end = spec.date_to or hi
    trunc = db.scalar(f"SELECT CAST(date_trunc('{grain}', ?::DATE) AS DATE)", [start])
    rows = db.query(
        f"SELECT CAST(b AS DATE) AS b FROM range(?::TIMESTAMP, ?::TIMESTAMP, INTERVAL '{INTERVAL[grain]}') t(b)",
        [trunc, end])
    return [r["b"] for r in rows]


def _series(db, spec, m_expr, m_label) -> Result:
    grain_expr = TIME_GRAINS[spec.time_grain]
    split = spec.split_by
    params: list = []
    where = _where(spec, params)

    if split:
        key, label = SPLITS[split]
        not_null = f"{key} IS NOT NULL"
        where = f"{where} AND {not_null}" if where else f"WHERE {not_null}"
        cte = ""
        if split in RANKED_SPLITS and not _named_values(spec, split) and spec.top_n is None:
            spec = spec.model_copy(update={"top_n": 5})
        if split in RANKED_SPLITS and spec.top_n and not _named_values(spec, split):
            # Pick the top N over the whole period first, then chart them.
            tparams = list(params)
            cte = (f"WITH top AS (SELECT {key} AS k FROM {_source(spec)} {where} GROUP BY 1 "
                   f"ORDER BY {m_expr} DESC, 1 LIMIT ?) ")
            tparams.append(spec.top_n)
            params = tparams + list(params)
            where = f"{where} AND {key} IN (SELECT k FROM top)"
        sql = (f"{cte}SELECT {grain_expr} AS x, {key} AS s, any_value({label}) AS label, {m_expr} AS value "
               f"FROM {_source(spec)} {where} GROUP BY 1, 2")
    else:
        sql = (f"SELECT {grain_expr} AS x, NULL AS s, NULL AS label, {m_expr} AS value "
               f"FROM {_source(spec)} {where} GROUP BY 1")
    raw = db.query(sql, params)

    # Denominator per bucket for percentages: same filters, no entity filters, no split.
    denom: dict = {}
    if spec.percent:
        dparams: list = []
        dwhere = _where(spec, dparams, include_entities=False)
        for r in db.query(f"SELECT {grain_expr} AS x, {m_expr} AS value FROM plays {dwhere} GROUP BY 1", dparams):
            denom[r["x"]] = r["value"] or 0

    xs = _buckets(db, spec)
    # Series order: by total value, descending; or named order if the user listed names.
    totals: dict = {}
    labels: dict = {}
    grid: dict = {}
    for r in raw:
        totals[r["s"]] = totals.get(r["s"], 0) + (r["value"] or 0)
        labels[r["s"]] = r["label"]
        grid[(r["x"], r["s"])] = r["value"] or 0
    named = _named_values(spec, split) if split else []
    if named:
        lower_to_key = {str(k).lower(): k for k in totals}
        order = [lower_to_key[n.lower()] for n in named if n.lower() in lower_to_key]
        order += [k for k in sorted(totals, key=lambda k: -totals[k]) if k not in order]
    elif split in CYCLIC:
        order = [k for k in CYCLIC[split] if k in totals] or CYCLIC[split]
    elif split in ("decade", "release_year"):
        order = sorted(totals)
    else:
        order = sorted(totals, key=lambda k: (-totals[k], str(k)))
    if not split:
        order = [None]
    missing = [n for n in named if n.lower() not in {str(k).lower() for k in totals}]

    def name(k):
        if k is None:
            return m_label
        return str(_split_label(split, labels.get(k, k)))

    series_names = [name(k) for k in order]
    rows = []
    running = {k: 0 for k in order}
    for x in xs:
        row = [x]
        for k in order:
            v = grid.get((x, k), 0)
            if spec.percent:
                d = denom.get(x, 0)
                v = 100.0 * v / d if d else 0.0
            if spec.cumulative:
                running[k] += v
                v = running[k]
            row.append(v)
        rows.append(row)

    x_label = spec.time_grain
    if spec.time_grain == "weekday":
        rows = [[WEEKDAY_NAMES[r[0] - 1]] + r[1:] for r in rows]
    view = "heatmap" if (spec.time_grain in CYCLIC and split in CYCLIC) else (
        "bar" if spec.time_grain in CYCLIC else "line")
    notes = []
    if missing:
        notes.append("No plays found for: " + ", ".join(missing) + " (in this period and filters).")
    if spec.top_n and split in RANKED_SPLITS and not named:
        notes.append(f"Showing your top {spec.top_n} {split}s over the whole period by {MEASURES[spec.measure][1].lower()}.")
    if spec.time_grain not in CYCLIC and xs:
        lo, hi = data_bounds(db)
        if (spec.date_from and lo and spec.date_from < lo) or (spec.date_to and hi and spec.date_to > hi):
            notes.append(f"Your history covers {lo:%d %b %Y} to {hi - dt.timedelta(days=1):%d %b %Y}; "
                         "buckets outside that show zero.")
    return Result(spec, view, m_label, [x_label] + series_names, rows, series=series_names,
                  x_values=[r[0] for r in rows], sql=sql, params=params, notes=notes)


def _named_values(spec: QuerySpec, split: str | None) -> list[str]:
    return {"artist": spec.artists, "track": spec.tracks, "album": spec.albums, "show": spec.shows,
            "genre": spec.genres}.get(split or "", [])


def _split_label(split: str | None, v):
    if split == "weekday":
        return WEEKDAY_NAMES[v - 1]
    if split == "decade" and v is not None:
        return f"{v}s"
    return v
