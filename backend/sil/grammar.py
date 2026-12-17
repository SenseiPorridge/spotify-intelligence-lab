"""The Ask box grammar (first release: no AI).

parse(text, index, bounds, previous) reads a plain-English question and returns
a QuerySpec plus a description of what it understood and what it did not.
It never produces numbers; the stats engine does that from the QuerySpec.

How it works: the question is lower-cased and scanned by a series of small,
ordered extractors (names, period, ranking, measure, breakdown, filters,
modifiers). Each extractor claims the words it uses, so later ones cannot
reuse them. Words nobody claims are reported back as "not understood".
"""

from __future__ import annotations

import calendar
import datetime as dt
import difflib
import re
from dataclasses import dataclass, field

from .db import Database
from .spec import QuerySpec

# --------------------------------------------------------------------------- vocab

NUM_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
    "thirty": 30, "fifty": 50, "hundred": 100, "couple": 2, "few": 3, "dozen": 12,
}
NUM = r"(?:\d{1,3}|" + "|".join(sorted(NUM_WORDS, key=len, reverse=True)) + r")"

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS["sept"] = 9
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
YEAR = r"(?:19|20)\d\d"
SEASON = r"(?:spring|summer|autumn|fall|winter)"
ISO = r"\d{4}-\d{2}-\d{2}"
DAYNUM = r"\d{1,2}(?:st|nd|rd|th)?"
DATEISH = (rf"(?:{ISO}|{DAYNUM}\s+{MONTH}\s+{YEAR}|{MONTH}\s+{DAYNUM},?\s+{YEAR}|{MONTH}\s+{YEAR}"
           rf"|{SEASON}\s+(?:of\s+)?{YEAR}|{YEAR})")

ENTITY_NOUNS = {
    "artist": r"artists?|bands?|singers?|musicians?|groups?|acts?|rappers?",
    "track": r"songs?|tracks?|tunes?",
    "album": r"albums?|records?|lps?|eps?",
    "show": r"podcasts?|shows?",
    "genre": r"genres?|styles?",
}
ANY_NOUN = "|".join(ENTITY_NOUNS.values())

WEEKDAYS = {"monday": 1, "tuesday": 2, "wednesday": 3, "thursday": 4, "friday": 5, "saturday": 6, "sunday": 7}
PARTS_OF_DAY = {
    "early morning": list(range(5, 8)), "morning": list(range(5, 12)), "afternoon": list(range(12, 17)),
    "evening": list(range(17, 22)), "late night": list(range(0, 5)), "night": [22, 23, 0, 1, 2, 3, 4],
    "lunchtime": [12, 13], "lunch": [12, 13],
}
COUNTRIES = {
    "uk": "GB", "united kingdom": "GB", "britain": "GB", "england": "GB", "scotland": "GB", "wales": "GB",
    "spain": "ES", "france": "FR", "germany": "DE", "italy": "IT", "portugal": "PT", "ireland": "IE",
    "netherlands": "NL", "holland": "NL", "belgium": "BE", "usa": "US", "us": "US", "america": "US",
    "united states": "US", "canada": "CA", "australia": "AU", "japan": "JP", "greece": "GR",
    "sweden": "SE", "norway": "NO", "denmark": "DK", "poland": "PL", "switzerland": "CH",
    "austria": "AT", "mexico": "MX", "brazil": "BR", "india": "IN", "turkey": "TR", "croatia": "HR",
}

STOPWORDS = set("""
a an the my me i i'm im did do does have has had was were is are be been to of for in on at by with
and or vs versus v compare comparing comparison show give list tell what which who whom how much many
when where why that this these those it its over across during per each every between from until till
since than then so up about please can could would you your we our us all time listening listen listened
listening's to? chart graph plot table see view get some any most more very really just only also ever
total overall amount spent spend number count stats statistics data history whole entire
music audio stuff like usually normally mostly lot lots thing things my i've ive i'd go went been compared against
""".split())


# --------------------------------------------------------------------------- entity index

def norm_tokens(s: str) -> list[str]:
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("&", " and ")
    out = []
    for t in re.findall(r"[^\s,;?\"()]+", s):
        t = t.strip(".!:").removesuffix("'s") if len(t) > 1 else t
        if t:
            out.append(t)
    return out


def norm(s: str) -> str:
    return " ".join(norm_tokens(s))


def genre_key(s: str) -> str:
    """'Hip-Hop', 'hip hop' -> 'hip hop'; 'R&B' -> 'r and b'."""
    s = s.lower().replace("&", " and ").replace("-", " ").replace("’", "'")
    s = re.sub(r"[^\w\s']", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class EntityIndex:
    artists: dict[str, str] = field(default_factory=dict)        # normalised -> canonical
    artist_weight: dict[str, float] = field(default_factory=dict)
    tracks: dict[str, dict[str, str]] = field(default_factory=dict)   # norm track -> {artist: canonical track}
    albums: dict[str, dict[str, str]] = field(default_factory=dict)
    shows: dict[str, str] = field(default_factory=dict)
    genres: dict[str, str] = field(default_factory=dict)          # genre_key -> MusicBrainz genre name
    max_words: int = 1
    version: int = -1

    @classmethod
    def build(cls, db: Database) -> "EntityIndex":
        idx = cls()
        for r in db.query("SELECT artist, sum(ms_played) AS ms FROM plays WHERE artist IS NOT NULL GROUP BY 1"):
            k = norm(r["artist"])
            if not k:
                continue
            if k not in idx.artists or r["ms"] > idx.artist_weight.get(k, 0):
                idx.artists[k] = r["artist"]
                idx.artist_weight[k] = r["ms"]
            if k.startswith("the ") and k[4:] not in idx.artists:
                idx.artists[k[4:]] = r["artist"]
        for r in db.query("SELECT DISTINCT track, artist FROM plays WHERE track IS NOT NULL"):
            idx.tracks.setdefault(norm(r["track"]), {})[r["artist"] or ""] = r["track"]
        for r in db.query("SELECT DISTINCT album, artist FROM plays WHERE album IS NOT NULL"):
            idx.albums.setdefault(norm(r["album"]), {})[r["artist"] or ""] = r["album"]
        for r in db.query("SELECT DISTINCT show_name FROM plays WHERE show_name IS NOT NULL"):
            idx.shows[norm(r["show_name"])] = r["show_name"]
        from .db import GENRES_PER_ARTIST
        for r in db.query(f"SELECT DISTINCT genre FROM artist_genres WHERE rank <= {GENRES_PER_ARTIST}"):
            k = genre_key(r["genre"])
            if k and k not in STOPWORDS and k not in KEYWORDS:
                idx.genres[k] = r["genre"]
        idx.max_words = max([len(k.split()) for d in (idx.artists, idx.tracks, idx.albums, idx.shows) for k in d] + [1])
        idx.max_words = min(idx.max_words, 12)
        return idx

    def search(self, text: str, limit: int = 8) -> list[dict]:
        """Autocomplete for the chip editor: prefix matches first, then substring, by listening time."""
        q = norm(text)
        if not q:
            return []
        out = []
        for k, name in self.artists.items():
            if q in k:
                out.append({"kind": "artist", "name": name, "score": (0 if k.startswith(q) else 1, -self.artist_weight.get(k, 0))})
        out.sort(key=lambda x: x["score"])
        seen, res = set(), []
        for o in out:
            if o["name"] not in seen:
                seen.add(o["name"])
                res.append({"kind": o["kind"], "name": o["name"]})
        for k, name in self.shows.items():
            if q in k:
                res.append({"kind": "show", "name": name})
        return res[:limit]

    def suggest(self, phrase: str) -> list[str]:
        keys = difflib.get_close_matches(norm(phrase), list(self.artists), n=3, cutoff=0.75)
        return list(dict.fromkeys(self.artists[k] for k in keys))


# --------------------------------------------------------------------------- parse result

@dataclass
class ParseResult:
    spec: QuerySpec | None
    interpretation: str = ""
    chips: list[dict] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    is_followup: bool = False
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "spec": self.spec.model_dump(mode="json") if self.spec else None,
            "interpretation": self.interpretation,
            "chips": self.chips,
            "unknown": self.unknown,
            "suggestions": self.suggestions,
            "is_followup": self.is_followup,
            "error": self.error,
        }


class _Text:
    """The question with a record of which characters have been claimed."""

    def __init__(self, raw: str):
        self.raw = raw
        self.s = raw.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
        self.used = [False] * len(self.s)

    def free(self, a: int, b: int) -> bool:
        return not any(self.used[a:b])

    def claim(self, a: int, b: int) -> None:
        for i in range(a, b):
            self.used[i] = True

    def find(self, pattern: str, claim: bool = True):
        """All non-overlapping matches over unclaimed text; claims them by default."""
        out = []
        for m in re.finditer(pattern, self.s):
            if self.free(m.start(), m.end()):
                out.append(m)
                if claim:
                    self.claim(m.start(), m.end())
        return out

    def masked(self) -> str:
        """The text with claimed characters replaced by '§', so patterns can step over names."""
        return "".join("§" if u else c for c, u in zip(self.s, self.used))

    def first_masked(self, pattern: str):
        """Like first(), but matches on masked text; claimed characters inside the match are allowed."""
        ms = self.masked()
        for m in re.finditer(pattern, ms):
            if "§" in m.group(0)[:1] or "§" in m.group(0)[-1:]:
                continue
            for i in range(m.start(), m.end()):
                self.used[i] = True
            return m
        return None

    def first(self, pattern: str, claim: bool = True):
        for m in re.finditer(pattern, self.s):
            if self.free(m.start(), m.end()):
                if claim:
                    self.claim(m.start(), m.end())
                return m
        return None

    def tokens(self) -> list[tuple[str, int, int]]:
        out = []
        for m in re.finditer(r"[^\s,;?\"()]+", self.s):
            t = m.group().replace("&", "and")
            a, b = m.start(), m.end()
            stripped = t.strip(".!:")
            if stripped.endswith("'s") and len(stripped) > 2:
                stripped = stripped[:-2]
            if stripped:
                out.append((stripped, a, b))
        return out

    def leftovers(self) -> list[str]:
        words = []
        for t, a, b in self.tokens():
            if self.free(a, b) and t not in STOPWORDS and not re.fullmatch(r"[\W_]+", t):
                words.append(t)
        return words


def _num(s: str | None, default: int | None = None) -> int | None:
    if s is None:
        return default
    s = s.strip()
    return int(s) if s.isdigit() else NUM_WORDS.get(s, default)


# --------------------------------------------------------------------------- dates

def _add_months(d: dt.date, n: int) -> dt.date:
    y, m = divmod(d.month - 1 + n, 12)
    return dt.date(d.year + y, m + 1, 1)


def _resolve_dateish(s: str, ref: dt.date) -> tuple[dt.date, dt.date, str]:
    s = s.strip()
    if re.fullmatch(ISO, s):
        d = dt.date.fromisoformat(s)
        return d, d + dt.timedelta(days=1), f"{d:%d %b %Y}"
    m = re.fullmatch(rf"({DAYNUM})\s+({MONTH})\s+({YEAR})|({MONTH})\s+({DAYNUM}),?\s+({YEAR})", s)
    if m:
        day, mon, yr = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(5), m.group(4), m.group(6))
        d = dt.date(int(yr), MONTHS[mon[:3] if mon[:3] in MONTHS else mon], int(re.sub(r"\D", "", day)))
        return d, d + dt.timedelta(days=1), f"{d:%d %b %Y}"
    m = re.fullmatch(rf"({MONTH})\s+({YEAR})", s)
    if m:
        d = dt.date(int(m.group(2)), MONTHS[m.group(1)[:3]], 1)
        return d, _add_months(d, 1), f"{d:%B %Y}"
    m = re.fullmatch(rf"({SEASON})\s+(?:of\s+)?({YEAR})", s)
    if m:
        y = int(m.group(2))
        start_m = {"spring": 3, "summer": 6, "autumn": 9, "fall": 9, "winter": 12}[m.group(1)]
        d = dt.date(y, start_m, 1)
        return d, _add_months(d, 3), f"{m.group(1)} {y}"
    if re.fullmatch(YEAR, s):
        y = int(s)
        return dt.date(y, 1, 1), dt.date(y + 1, 1, 1), str(y)
    m = re.fullmatch(MONTH, s)
    if m:  # a month on its own: the most recent one in the history
        mon = MONTHS[s[:3]]
        y = ref.year if mon <= ref.month else ref.year - 1
        d = dt.date(y, mon, 1)
        return d, _add_months(d, 1), f"{d:%B %Y}"
    raise ValueError(s)


def _extract_period(t: _Text, ref_end: dt.date | None, data_start: dt.date | None):
    """Return (date_from, date_to, label, explicit_all_time) or None."""
    if ref_end is None:
        return None
    ref = ref_end - dt.timedelta(days=1)  # last day with data
    if t.first(r"\b(?:of\s+)?all[- ]time\b|\bever\b|\bwhole (?:history|time)\b|\bsince (?:i )?(?:started|began|the start|the beginning)\b"):
        return None, None, "all time", True

    m = t.first(rf"\b(?:from|between)\s+({DATEISH}|{MONTH})\s+(?:to|and|until|till|through|-|–)\s+({DATEISH}|{MONTH})\b")
    if not m:
        m = t.first(rf"\b({DATEISH})\s*(?:-|–|to|until|through)\s*({DATEISH})\b")
    if m:
        a = _resolve_dateish(m.group(1), ref)
        b = _resolve_dateish(m.group(2), ref)
        # "Jan to Jun 2023": take the year from the end if the start has none.
        if re.fullmatch(MONTH, m.group(1).strip()) and re.search(YEAR, m.group(2)):
            y = int(re.search(YEAR, m.group(2)).group())
            a = (_resolve_dateish(f"{m.group(1).strip()} {y}", ref))
        return a[0], b[1], f"{a[2]} – {b[2]}", False

    m = t.first(rf"\b(since|after|from|starting)\s+({DATEISH}|{MONTH})\b")
    if m:
        a = _resolve_dateish(m.group(2), ref)
        start = a[1] if m.group(1) == "after" else a[0]
        return start, None, f"since {a[2]}" if m.group(1) != "after" else f"after {a[2]}", False
    m = t.first(rf"\b(before|until|till|up to)\s+({DATEISH})\b")
    if m:
        a = _resolve_dateish(m.group(2), ref)
        end = a[1] if m.group(1) in ("until", "till", "up to") else a[0]
        return None, end, f"{m.group(1)} {a[2]}", False

    m = t.first(rf"\b(?:in |over |during |for |within )?(?:the |my )?(?:last|past|previous|recent)\s+({NUM})\s*(years?|months?|weeks?|days?)\b")
    if not m:
        m = t.first(r"\b(?:in |over |during |for |within )?(?:the (?:last|past)|past)\s+()(year|month|week|day)\b")
    if m:
        n = _num(m.group(1) or None, 1)
        unit = m.group(2).rstrip("s")
        if unit in ("year", "month"):
            end = ref_end if ref_end.day == 1 else _add_months(ref_end, 1)
            start = _add_months(end, -(n * 12 if unit == "year" else n))
        else:
            end = ref_end
            start = end - dt.timedelta(days=n * (7 if unit == "week" else 1))
        word = f"{n} {unit}{'s' if n != 1 else ''}"
        return start, end, f"last {word} (to {ref:%d %b %Y})", False

    m = t.first(r"\b(this|last|previous)\s+(year|month|week)\b")
    if m:
        which, unit = m.group(1), m.group(2)
        if unit == "year":
            y = ref.year - (0 if which == "this" else 1)
            return dt.date(y, 1, 1), dt.date(y + 1, 1, 1), str(y), False
        if unit == "month":
            start = _add_months(dt.date(ref.year, ref.month, 1), 0 if which == "this" else -1)
            return start, _add_months(start, 1), f"{start:%B %Y}", False
        monday = ref - dt.timedelta(days=ref.weekday())
        start = monday - dt.timedelta(days=0 if which == "this" else 7)
        return start, start + dt.timedelta(days=7), f"week of {start:%d %b %Y}", False

    m = t.first(rf"\b(?:(?:in|during|of|for|throughout)\s+)?({DATEISH})\b")
    if m:
        a = _resolve_dateish(m.group(1), ref)
        return a[0], a[1], a[2], False
    m = t.first(rf"\b(?:in|during|of|throughout)\s+({MONTH})\b")
    if m:
        a = _resolve_dateish(m.group(1), ref)
        return a[0], a[1], a[2], False
    return None


# --------------------------------------------------------------------------- entities

def _extract_entities(t: _Text, idx: EntityIndex) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {"artist": [], "track": [], "album": [], "show": []}

    pos: dict[str, int] = {}  # where each artist was mentioned, so the answer keeps the user's order

    def add(kind, name):
        if name not in found[kind]:
            found[kind].append(name)

    # 1. Quoted names: exact lookups in every list.
    for m in t.find(r'"([^"]+)"'):
        k = norm(m.group(1))
        if k in idx.artists:
            add("artist", idx.artists[k])
        elif k in idx.tracks:
            add("track", next(iter(idx.tracks[k].values())))
        elif k in idx.albums:
            add("album", next(iter(idx.albums[k].values())))
        elif k in idx.shows:
            add("show", idx.shows[k])
        else:
            t.unknown_names.append(m.group(1))

    toks = t.tokens()

    # 2. Cue words: "the song X", "album X", "podcast X".
    cue_kinds = {"song": "track", "track": "track", "tune": "track", "album": "album", "record": "album",
                 "ep": "album", "podcast": "show", "show": "show"}
    for i, (tok, a, b) in enumerate(toks):
        kind = cue_kinds.get(tok)
        if not kind or not t.free(a, b):
            continue
        j0 = i + 1
        if j0 < len(toks) and toks[j0][0] in ("called", "named"):
            j0 += 1
        table = {"track": idx.tracks, "album": idx.albums, "show": idx.shows}[kind]
        for n in range(min(idx.max_words, len(toks) - j0), 0, -1):
            span = toks[j0:j0 + n]
            if not span or not t.free(span[0][1], span[-1][2]):
                continue
            k = " ".join(x[0] for x in span)
            if k in table:
                val = table[k]
                name = val if isinstance(val, str) else next(iter(val.values()))
                # "song X by ARTIST": keep the artist pairing when we can see it.
                if kind in ("track", "album") and j0 + n + 1 < len(toks) and toks[j0 + n][0] == "by":
                    for an in range(min(idx.max_words, len(toks) - j0 - n - 1), 0, -1):
                        aspan = toks[j0 + n + 1:j0 + n + 1 + an]
                        ak = " ".join(x[0] for x in aspan)
                        if ak in idx.artists and idx.artists[ak] in val:
                            name = f"{val[idx.artists[ak]]} — {idx.artists[ak]}"
                            t.claim(toks[j0 + n][1], aspan[-1][2])
                            break
                add(kind, name)
                t.claim(a, span[-1][2])
                break

    # 3. Artist and show names anywhere, longest first.
    toks = t.tokens()
    for n in range(min(idx.max_words, len(toks)), 0, -1):
        for i in range(len(toks) - n + 1):
            span = toks[i:i + n]
            if not t.free(span[0][1], span[-1][2]):
                continue
            k = " ".join(x[0] for x in span)
            if n == 1 and (k in STOPWORDS or k in KEYWORDS or k.isdigit()):
                continue
            if k in idx.artists:
                artist = idx.artists[k]
                # "TRACK by ARTIST" without a cue word.
                if i >= 2 and toks[i - 1][0] == "by" and t.free(toks[i - 1][1], toks[i - 1][2]):
                    for tn in range(min(8, i - 1), 0, -1):
                        tspan = toks[i - 1 - tn:i - 1]
                        if not t.free(tspan[0][1], tspan[-1][2]):
                            continue
                        tk = " ".join(x[0] for x in tspan)
                        if tk in idx.tracks and artist in idx.tracks[tk]:
                            add("track", f"{idx.tracks[tk][artist]} — {artist}")
                            t.claim(tspan[0][1], span[-1][2])
                            break
                    else:
                        add("artist", artist)
                        pos.setdefault(artist, span[0][1])
                        t.claim(span[0][1], span[-1][2])
                    continue
                add("artist", artist)
                pos.setdefault(artist, span[0][1])
                t.claim(span[0][1], span[-1][2])
            elif k in idx.shows:
                add("show", idx.shows[k])
                t.claim(span[0][1], span[-1][2])
    found["artist"].sort(key=lambda n: pos.get(n, -1))  # stable: quoted names keep their place
    return found


# Words that drive the grammar; a one-word artist with one of these names needs quotes.
KEYWORDS = set("""
hours hour minutes minute plays play played streams stream skips skip skipped time monthly weekly daily yearly
annually quarterly month week day year years months weeks days top favourite favorite most weekend weekends
weekday weekdays morning afternoon evening night podcasts podcast music songs song tracks track artists artist
albums album percentage percent share cumulative running heatmap trend combined together instead only add
remove without
""".split())


# --------------------------------------------------------------------------- genres and release years

def _extract_genres(t: _Text, idx: EntityIndex) -> list[str]:
    """Genre names anywhere in the free text, longest first ("indie rock" before "rock")."""
    if not idx.genres:
        return []
    found: list[str] = []
    toks = t.tokens()
    longest = min(max(len(k.split()) for k in idx.genres) + 1, 6)
    for n in range(min(longest, len(toks)), 0, -1):
        for i in range(len(toks) - n + 1):
            span = toks[i:i + n]
            a, b = span[0][1], span[-1][2]
            if not t.free(a, b):
                continue
            k = genre_key(t.s[a:b].strip(".!:"))
            if k in idx.genres:
                if idx.genres[k] not in found:
                    found.append(idx.genres[k])
                t.claim(a, b)
    return found


DECADE_BODY = r"'?((?:19|20)?\d0)'?s\b"
DECADE = r"(?<![\w'])" + DECADE_BODY


def _decade(s: str) -> int:
    d = int(s)
    return d if d >= 100 else (1900 + d if d >= 30 else 2000 + d)


def _extract_release(t: _Text) -> tuple[int | None, int | None, str | None] | None:
    """Release-year filters ("released in the 90s", "80s songs", "released before 2000") and the
    release decade/year breakdown. Returns (released_from, released_to, split) or None."""
    split = None
    if t.first(r"\b(?:(?:by|per|for each|each|across|split by|broken down by)\s+)?(?:the\s+)?release\s+decades?\b"
               r"|\b(?:by|per|for each|each|across|which|what)\s+decades?\b|\bdecades?\b"):
        split = "decade"
    elif t.first(r"\b(?:(?:by|per|for each|each|across|split by|broken down by)\s+)?(?:the\s+)?release\s+years?\b"
                 r"|\bwhen (?:it|they|the (?:songs|music|albums)) (?:was|were) released\b"):
        split = "release_year"
    rel = r"(?:released|recorded|that came out|which came out|came out)"
    m = t.first(rf"\b{rel}\s+(?:between|from)\s+({YEAR})\s+(?:and|to|until|-|–)\s+({YEAR})\b")
    if m:
        a, b = sorted([int(m.group(1)), int(m.group(2))])
        return a, b, split
    m = t.first(rf"\b{rel}\s+(before|until|up to|after|since|from)\s+({YEAR})\b")
    if m:
        y = int(m.group(2))
        return {"before": (None, y - 1), "until": (None, y), "up to": (None, y),
                "after": (y + 1, None), "since": (y, None), "from": (y, None)}[m.group(1)] + (split,)
    m = t.first(rf"\b{rel}\s+(?:in|during)?\s*(?:the\s+)?{DECADE_BODY}")
    if not m:
        m = t.first(rf"\b(?:from|of|in)\s+the\s+{DECADE}") or t.first(DECADE)
    if m:
        d = _decade(m.group(1))
        return d, d + 9, split
    m = t.first(rf"\b{rel}\s+(?:in|during)?\s*({YEAR})\b")
    if m:
        y = int(m.group(1))
        return y, y, split
    m = t.first(rf"\b(?:new|this year's) (?:releases|music|songs) from ({YEAR})\b")
    if m:
        y = int(m.group(1))
        return y, y, split
    return (None, None, split) if split else None


# --------------------------------------------------------------------------- main parse

FOLLOWUP_START = re.compile(
    r"^\s*(and|also|now|only|just|but|what about|how about|same|instead|then|add|plus|remove|drop|without|"
    r"exclude|except|as a|as percentage|make it|switch|change|swap|include|minus|not)\b")


def parse(text: str, idx: EntityIndex, bounds: tuple[dt.date | None, dt.date | None],
          previous: QuerySpec | None = None) -> ParseResult:
    data_start, data_end = bounds
    t = _Text(text)
    t.unknown_names = []
    if not t.s.strip():
        return ParseResult(None, error="Type a question, for example: “monthly hours for my top 5 artists”.")

    # Follow-up verbs, read before anything claims their words.
    adding = bool(re.search(r"^\s*(and|also|add|plus|include)\b|\b(add|also|plus|include|including)\b", t.s))
    removing = bool(re.search(r"\b(remove|drop|without|exclude|excluding|except|minus)\b", t.s)) and \
        not re.search(r"\b(without|excluding|except|no)\s+(skips|skipped|podcasts)\b", t.s)
    replacing = bool(re.search(r"\b(instead|swap|replace|what about|how about)\b", t.s))

    # ---- filters that contain words other extractors would grab
    exclude_skipped = bool(t.first(r"\b(?:excluding|without|no|ignore|ignoring|not counting)\s+skip(?:s|ped(?: (?:songs|tracks))?)\b|\bnot skipped\b|\bfully played\b"))
    include_skips = bool(t.first(r"\b(?:including|include|with) skips\b"))
    media = None
    if t.first(r"\b(?:including|include|with|and) podcasts\b|\beverything\b|\ball audio\b|\bmusic and podcasts\b"):
        media = "all"
    elif t.first(r"\b(?:excluding|without|no) podcasts\b|\bmusic only\b|\bonly music\b|\bjust music\b"):
        media = "music"
    elif t.first(r"\baudiobooks?\b"):
        media = "audiobook"

    # ---- names
    ents = _extract_entities(t, idx)
    genres = _extract_genres(t, idx)
    release = _extract_release(t)

    # ---- heatmap
    heat = t.first(r"\bwhen do i (?:usually |normally |mostly )?listen\b|\bheat ?map\b|\blistening clock\b|\bhour (?:and|by|x) (?:week)?day\b|\b(?:week)?day (?:and|by|x) hour\b")

    # ---- period
    period = _extract_period(t, data_end, data_start)

    # ---- ranking
    rank_kind = None
    top_n = None
    singular = False
    m = t.first_masked(rf"\b(?:my\s+)?(?:top|most|favou?rite|biggest|best|number one|no\.? ?1)\s*({NUM})?\s*(?:§+\s*)?(?:most\s+)?(?:played|listened(?:\s+to)?|streamed|heard|loved)?\s*(?:§+\s*)?({ANY_NOUN})\b")
    if not m:
        m = t.first(rf"\b({NUM})\s+(?:most\s+(?:played|listened(?:\s+to)?|streamed)|favou?rite|top|biggest)\s+({ANY_NOUN})\b")
    rank_by_plays = bool(m and re.search(r"\b(?:played|streamed)\b", m.group(0)))
    if m:
        top_n = _num(m.group(1))
        noun = m.group(2)
        rank_kind = next(k for k, pat in ENTITY_NOUNS.items() if re.fullmatch(pat, noun))
        singular = not noun.endswith("s") or noun in ("bass",)
        if re.search(r"number one|no\.? ?1", m.group(0)):
            top_n, singular = 1, True
    else:
        snapshot = list(t.used)
        m = t.first_masked(rf"\b(?:which|what|who)\b(?:\s*§+)?(?:\s+(\w+))?(?:\s+({ANY_NOUN}))?(?=.*\b(?:most|more|least|top)\b)")
        if m:
            noun = m.group(2) or (m.group(1) if m.group(1) and re.fullmatch(ANY_NOUN, m.group(1)) else None)
            if noun:
                rank_kind = next(k for k, pat in ENTITY_NOUNS.items() if re.fullmatch(pat, noun))
                singular = not noun.endswith("s")
            elif re.match(r"\s*who\b", m.group(0)):
                rank_kind, singular = "artist", True
            else:
                t.used = snapshot
    if rank_kind and top_n is None:
        top_n = 1 if singular else 10
    m = t.first(rf"\btop\s+({NUM})\b")
    if m and top_n is None:
        top_n = _num(m.group(1))
    t.first(r"\b(?:the\s+)?most\b|\bleast\b|\bmore\b")

    # ---- time grain and split
    grain = None
    grains = [
        ("weekday", r"\b(?:(?:by |per |each )?days? of (?:the )?week|by weekday|per weekday|which day|what day|each weekday)\b"),
        ("hour", r"\b(?:(?:by |per |each )?(?:hour|time)s? of (?:the )?day|hourly|by hour|per hour|each hour|what time)\b"),
        ("year", r"\b(?:yearly|annual(?:ly)?|per year|by year|each year|every year|a year|year by year|year on year|years)\b"),
        ("quarter", r"\b(?:quarterly|per quarter|by quarter|each quarter)\b"),
        ("month", r"\b(?:monthly|per month|by month|each month|every month|a month|month by month|months)\b"),
        ("week", r"\b(?:weekly|per week|by week|each week|every week|a week|week by week|weeks)\b"),
        ("day", r"\b(?:daily|per day|by day|each day|every day|a day|day by day|days)\b"),
    ]
    for g, pat in grains:
        if t.first(pat):
            grain = grain or g
    # ---- measure
    measure = None
    distinct = t.first(rf"\b(?:how many|number of|count of)\s+(?:different\s+|unique\s+|distinct\s+|new\s+)?({ANY_NOUN})\b|\b(?:different|unique|distinct)\s+({ANY_NOUN})\b")
    if distinct:
        noun = distinct.group(1) or distinct.group(2)
        kind = next(k for k, pat in ENTITY_NOUNS.items() if re.fullmatch(pat, noun))
        measure = {"artist": "artists", "track": "tracks", "album": "albums", "show": "artists"}.get(kind)
        if kind == "genre":   # "how many genres": rank them instead
            rank_kind, top_n = rank_kind or "genre", top_n or 100
    if t.first(r"\bskip(?:ping)?\s*(?:rate|percentage|%)\b|\bhow often do i skip\b|\bskipp?(?:ed|ing|s)\b"):
        measure = "skip_rate"
    if measure is None and rank_by_plays:
        measure = "plays"
    if measure is None:
        if t.first(r"\b(?:all|every|raw|total)\s+streams\b|\bstreams of any length\b"):
            measure = "streams"
        elif t.first(r"\b(?:plays?|played|play count|times|streams?|listens)\b"):
            measure = "plays"
        elif t.first(r"\bminutes?\b|\bmins?\b"):
            measure = "minutes"
        elif t.first(r"\bhours?\b|\bhrs?\b|\blistening time\b|\btime (?:listened|spent|listening)\b|\bhow (?:long|much)\b|\btime\b"):
            measure = "hours"

    trend = bool(t.first(r"\bover time\b|\btrend(?:s)?\b|\bover the years\b|\bthrough the years\b|\bhistory of\b|\bgraph\b|\bchart\b"))
    split = None
    m = t.first(rf"\b(?:by|per|for each|each|split by|broken down by|across)\s+(artist|band|song|track|album|podcast|show|country|platform|device|weekday|hour|year|genre|style)s?\b")
    if m:
        split = {"band": "artist", "song": "track", "podcast": "show", "device": "platform",
                 "style": "genre"}.get(m.group(1), m.group(1))

    # ---- day / time filters
    weekdays: list[int] | None = None
    if t.first(r"\b(?:on |at |over )?(?:the )?weekends?\b"):
        weekdays = [6, 7]
    elif t.first(r"\b(?:on )?(?:weekdays|workdays|work days|working days)\b|\bmonday to friday\b"):
        weekdays = [1, 2, 3, 4, 5]
    else:
        days = [WEEKDAYS[d] for d in WEEKDAYS if t.first(rf"\b(?:on )?{d}s?\b")]
        if days:
            weekdays = days
    if t.first(r"\b(?:all|any|every) days?\b|\bwhole week\b"):
        weekdays = []
    hours: list[int] | None = None
    m = t.first(r"\bbetween\s+(\d{1,2})\s*(am|pm)?\s+and\s+(\d{1,2})\s*(am|pm)\b")
    if m:
        h1 = int(m.group(1)) % 12 + (12 if (m.group(2) or m.group(4)) == "pm" else 0)
        h2 = int(m.group(3)) % 12 + (12 if m.group(4) == "pm" else 0)
        hours = list(range(h1, h2)) if h1 < h2 else list(range(h1, 24)) + list(range(0, h2))
    m = None if hours is not None else t.first(r"\b(after|before)\s+(\d{1,2})\s*(am|pm)\b")
    if m:
        h = int(m.group(2)) % 12 + (12 if m.group(3) == "pm" else 0)
        hours = list(range(h, 24)) if m.group(1) == "after" else list(range(0, h))
    if hours is None:
        for part, hs in PARTS_OF_DAY.items():
            if t.first(rf"\b(?:in the |at |during the |late at )?{part}s?\b"):
                hours = hs
                break
    if t.first(r"\bany time\b|\ball day\b"):
        hours = []
    countries: list[str] | None = None
    for name, code in COUNTRIES.items():
        if t.first(rf"\b(?:in|while in|from|when in)\s+(?:the\s+)?{name}\b"):
            countries = (countries or []) + [code]
    if rank_kind == "show" or ents["show"]:
        media = media or "podcast"
    elif t.first(r"\bpodcasts?\b"):
        media = media or "podcast"
        if split is None and rank_kind is None and grain is None:
            rank_kind, top_n = "show", 10

    # ---- modifiers
    percent = None
    if t.first(r"\bas (?:a )?percent(?:age)?s?\b|\bpercent(?:age)?s?\b|%|\bshare\b|\bproportion\b|\bfraction\b"):
        percent = True
    if t.first(r"\b(?:actual|absolute|raw) (?:numbers|values|hours)\b|\bnot (?:as )?(?:a )?percentage\b"):
        percent = False
    cumulative = None
    if t.first(r"\bcumulative(?:ly)?\b|\brunning total\b|\badd(?:ed)? up\b|\bin total over time\b"):
        cumulative = True
    combine = None
    if t.first(r"\bcombined\b|\btogether\b|\badded together\b|\bas one\b"):
        combine = True
    if t.first(r"\bseparately\b|\bseparate lines\b|\beach one\b"):
        combine = False
    t.find(r"\b(?:add|also|plus|include|including|remove|drop|without|exclude|excluding|except|minus|instead|swap|replace|what about|how about|only|just)\b")

    # ---- leftovers
    unknown = t.leftovers()
    suggestions = []
    if unknown:
        phrase = " ".join(unknown)
        suggestions = idx.suggest(phrase)
        if not suggestions and len(unknown) > 1:
            for w in unknown:
                suggestions += [s for s in idx.suggest(w) if s not in suggestions]
    unknown = t.unknown_names + unknown

    if release and release[2] and not split:
        split = release[2]
    core = any(ents.values()) or rank_kind or measure or grain or heat or split or genres or release
    fresh = any(ents.values()) or rank_kind or heat or split or distinct or (measure and grain) or genres or \
        (release and release[0] is None and release[1] is None)
    is_followup = previous is not None and (
        bool(FOLLOWUP_START.match(t.s)) or bool(re.search(r"\binstead\b", t.s)) or not fresh)

    # ---- build the spec
    if is_followup:
        spec = previous.model_copy(deep=True)
    else:
        spec = QuerySpec()

    def merge_list(old: list[str], new: list[str]) -> list[str]:
        if not new:
            return old
        if is_followup and removing:
            low = {n.lower() for n in new}
            return [o for o in old if o.lower() not in low]
        if is_followup and adding and not replacing:
            return old + [n for n in new if n.lower() not in {o.lower() for o in old}]
        return new

    if is_followup and removing and ents["artist"]:
        missing = [a for a in ents["artist"] if a.lower() not in {o.lower() for o in spec.artists}]
        spec.exclude_artists = list(dict.fromkeys(spec.exclude_artists + missing))
    spec.artists = merge_list(spec.artists, ents["artist"])
    spec.tracks = merge_list(spec.tracks, ents["track"])
    spec.albums = merge_list(spec.albums, ents["album"])
    spec.shows = merge_list(spec.shows, ents["show"])
    spec.genres = merge_list(spec.genres, genres)
    if release and (release[0] is not None or release[1] is not None):
        if is_followup and removing:
            spec.released_from = spec.released_to = None
        else:
            spec.released_from, spec.released_to = release[0], release[1]
    if is_followup and ents["artist"] and not removing and (replacing or not adding):
        spec.top_n = None if spec.split_by in (None, "artist") and spec.time_grain else spec.top_n

    if period is not None:
        spec.date_from, spec.date_to, spec.period_label = period[0], period[1], period[2]
        if period[3]:
            spec.period_label = None
    if measure:
        spec.measure = measure
    if rank_kind:
        spec.split_by = rank_kind
        spec.top_n = top_n
        if is_followup and (replacing or not adding):
            if rank_kind == "artist":
                spec.artists = ents["artist"]
    elif top_n is not None:
        spec.top_n = top_n
        if is_followup and spec.split_by in (None, "artist") and not ents["artist"]:
            spec.artists = []
            spec.split_by = spec.split_by or "artist"
    if split:
        spec.split_by = split
    if heat:
        spec.time_grain, spec.split_by, spec.top_n = "hour", "weekday", None
    elif grain:
        spec.time_grain = grain
        if grain in ("hour", "weekday") and spec.split_by in ("hour", "weekday") and spec.split_by == grain:
            spec.split_by = None
    if weekdays is not None:
        spec.weekdays = weekdays
    if hours is not None:
        spec.hours = hours
    if countries is not None:
        spec.countries = countries
    if exclude_skipped:
        spec.exclude_skipped = True
    if include_skips:
        spec.exclude_skipped = False
    if media:
        spec.media = media
    if percent is not None:
        spec.percent = percent
    if cumulative is not None:
        spec.cumulative = cumulative
    if combine is not None:
        spec.combine = combine

    if not is_followup:
        n_ent = len(spec.artists) + len(spec.tracks) + len(spec.albums) + len(spec.shows) + len(spec.genres)
        if trend and spec.time_grain is None:
            spec.time_grain = _auto_grain(spec, bounds)
        if n_ent and not spec.time_grain and not spec.split_by and not measure and period is None and not percent:
            # A bare name ("Lunar Cathedrals"): show its listening over time.
            spec.time_grain = _auto_grain(spec, bounds)
        if len(spec.artists) > 1 and not spec.time_grain and not spec.split_by:
            spec.split_by = "artist"       # compare named artists side by side
        if spec.split_by and spec.split_by != "artist" and spec.artists and spec.time_grain is None \
                and spec.split_by in ("track", "album") and not spec.top_n:
            spec.top_n = 10
        if not core and period is None and not any([weekdays, hours, countries, percent]):
            sugg = f" Did you mean {', '.join(suggestions)}?" if suggestions else ""
            return ParseResult(None, unknown=unknown, suggestions=suggestions, error=(
                "I couldn't match that to a question I know." + sugg +
                " Try: “monthly hours for my top 6 artists over the last four years”, "
                "“top 10 songs in 2023”, or “when do I listen?”"))
    if spec.percent and spec.measure not in ("hours", "minutes", "plays", "streams"):
        spec.percent = False
    chips, sentence = describe(spec)
    error = None
    if unknown:
        sugg = f" Did you mean {', '.join(suggestions)}?" if suggestions else ""
        error = (f"I didn't understand “{' '.join(unknown)}”, so I left it out. If it's a name, it isn't in "
                 f"your listening history.{sugg} Check the chips below before trusting the answer.")
    return ParseResult(spec, interpretation=sentence, chips=chips, unknown=unknown,
                       suggestions=suggestions, is_followup=is_followup, error=error)


def _auto_grain(spec: QuerySpec, bounds) -> str:
    a = spec.date_from or bounds[0]
    b = spec.date_to or bounds[1]
    if a and b and (b - a).days <= 62:
        return "day"
    if a and b and (b - a).days <= 200:
        return "week"
    return "month"


# --------------------------------------------------------------------------- description

MEASURE_WORDS = {
    "hours": "Hours listened", "minutes": "Minutes listened", "plays": "Plays (30s+)",
    "streams": "Streams (any length)", "skip_rate": "Skip rate", "tracks": "Different tracks",
    "artists": "Different artists", "albums": "Different albums",
}
GRAIN_WORDS = {"year": "by year", "quarter": "by quarter", "month": "by month", "week": "by week",
               "day": "by day", "hour": "by hour of day", "weekday": "by day of week"}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _hours_label(hs: list[int]) -> str:
    for name, v in PARTS_OF_DAY.items():
        if sorted(v) == sorted(hs):
            return name
    hs = sorted(hs)
    # A range that wraps past midnight, e.g. 21:00-02:00.
    for start in hs:
        run = [(start + i) % 24 for i in range(len(hs))]
        if sorted(run) == hs:
            return f"{start:02d}:00–{(run[-1] + 1) % 24:02d}:00"
    return f"{hs[0]:02d}:00–{(hs[-1] + 1) % 24:02d}:00" if hs == list(range(hs[0], hs[-1] + 1)) else \
        ", ".join(f"{h:02d}h" for h in hs)


def released_label(a: int | None, b: int | None) -> str:
    if a is not None and b is not None:
        if a == b:
            return f"released in {a}"
        if a % 10 == 0 and b == a + 9:
            return f"released in the {a}s"
        return f"released {a}–{b}"
    return f"released in {a} or later" if a is not None else f"released in {b} or earlier"


def describe(spec: QuerySpec) -> tuple[list[dict], str]:
    """Chips (field, label) for the UI and a one-line summary of the question."""
    chips: list[dict] = [{"field": "measure", "label": MEASURE_WORDS[spec.measure]}]
    if spec.percent:
        chips.append({"field": "percent", "label": "as % of all listening"})
    if spec.cumulative:
        chips.append({"field": "cumulative", "label": "running total"})
    if spec.time_grain:
        chips.append({"field": "time_grain", "label": GRAIN_WORDS[spec.time_grain]})
    if spec.split_by and not (spec.time_grain == "hour" and spec.split_by == "weekday"):
        if spec.top_n and not (spec.artists and spec.split_by == "artist"):
            chips.append({"field": "top_n", "label": f"top {spec.split_by}" if spec.top_n == 1
                          else f"top {spec.top_n} {spec.split_by}s"})
        else:
            chips.append({"field": "split_by", "label": f"per {spec.split_by.replace('_', ' ')}"})
    elif spec.time_grain == "hour" and spec.split_by == "weekday":
        chips[-1] = {"field": "time_grain", "label": "hour × day of week"}
    for a in spec.artists:
        chips.append({"field": "artists", "value": a, "label": a})
    if spec.combine and len(spec.artists) > 1:
        chips.append({"field": "combine", "label": "added together"})
    for a in spec.exclude_artists:
        chips.append({"field": "exclude_artists", "value": a, "label": f"not {a}"})
    for x in spec.tracks:
        chips.append({"field": "tracks", "value": x, "label": f"song: {x}"})
    for x in spec.albums:
        chips.append({"field": "albums", "value": x, "label": f"album: {x}"})
    for x in spec.shows:
        chips.append({"field": "shows", "value": x, "label": f"podcast: {x}"})
    for x in spec.genres:
        chips.append({"field": "genres", "value": x, "label": f"genre: {x}"})
    if spec.released_from is not None or spec.released_to is not None:
        chips.append({"field": "released", "label": released_label(spec.released_from, spec.released_to)})
    if spec.date_from or spec.date_to:
        lab = spec.period_label or " – ".join(
            [f"{spec.date_from:%d %b %Y}" if spec.date_from else "start",
             f"{spec.date_to - dt.timedelta(days=1):%d %b %Y}" if spec.date_to else "now"])
        chips.append({"field": "period", "label": lab})
    else:
        chips.append({"field": "period", "label": "all time"})
    if spec.weekdays:
        wd = sorted(spec.weekdays)
        lab = "weekends" if wd == [6, 7] else "weekdays" if wd == [1, 2, 3, 4, 5] else ", ".join(DAY_NAMES[d - 1] for d in wd)
        chips.append({"field": "weekdays", "label": lab})
    if spec.hours:
        chips.append({"field": "hours", "label": _hours_label(spec.hours)})
    if spec.countries:
        chips.append({"field": "countries", "label": "in " + ", ".join(spec.countries)})
    if spec.media != "music" or spec.shows:
        chips.append({"field": "media", "label": {"all": "music + podcasts", "podcast": "podcasts",
                                                  "audiobook": "audiobooks", "music": "music"}[spec.media]})
    if spec.exclude_skipped:
        chips.append({"field": "exclude_skipped", "label": "skips excluded"})
    sentence = " · ".join(c["label"] for c in chips)
    return chips, sentence
