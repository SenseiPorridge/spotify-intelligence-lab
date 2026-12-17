"""The structured question.

Every answer in the app is produced from a QuerySpec. The Ask box turns words
into a QuerySpec; the chips in the UI edit a QuerySpec; the stats engine turns
a QuerySpec into SQL built only from the approved parts below. Nothing else
(and in later phases, no AI) ever produces a number.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal, Optional

from pydantic import BaseModel, Field

Measure = Literal[
    "hours",      # sum of ms_played / 3,600,000 (every stream counts, however short)
    "minutes",    # sum of ms_played / 60,000
    "plays",      # streams of 30 seconds or more (Spotify's own definition of a stream)
    "streams",    # every row in the export, including very short ones
    "skip_rate",  # % of streams marked skipped
    "tracks",     # distinct tracks (track name + artist)
    "artists",    # distinct artists
    "albums",     # distinct albums (album + artist)
]
ADDITIVE_MEASURES = {"hours", "minutes", "plays", "streams"}

TimeGrain = Literal["year", "quarter", "month", "week", "day", "hour", "weekday"]
Split = Literal["artist", "track", "album", "show", "weekday", "hour", "year", "country", "platform",
                "genre",          # artist's top genres from MusicBrainz (optional lookup)
                "decade",         # release decade of the album (MusicBrainz)
                "release_year"]   # release year of the album (MusicBrainz)
Media = Literal["music", "podcast", "audiobook", "all"]


class QuerySpec(BaseModel):
    measure: Measure = "hours"
    time_grain: Optional[TimeGrain] = None
    split_by: Optional[Split] = None
    top_n: Optional[int] = Field(default=None, ge=1, le=500)

    artists: list[str] = []
    exclude_artists: list[str] = []
    tracks: list[str] = []
    albums: list[str] = []
    shows: list[str] = []
    genres: list[str] = []                # plays by artists with any of these among their top genres

    released_from: Optional[int] = None   # album first released in or after this year (inclusive)
    released_to: Optional[int] = None     # ... in or before this year (inclusive)

    date_from: Optional[dt.date] = None   # inclusive, local date
    date_to: Optional[dt.date] = None     # exclusive, local date
    period_label: Optional[str] = None

    weekdays: list[int] = []              # ISO 1=Mon .. 7=Sun; empty = all
    hours: list[int] = []                 # 0..23 local; empty = all
    countries: list[str] = []
    media: Media = "music"
    exclude_skipped: bool = False

    combine: bool = False                 # named artists added together instead of one line each
    percent: bool = False                 # share of everything in the same bucket
    cumulative: bool = False

    def is_ranking(self) -> bool:
        return self.time_grain is None and self.split_by in {"artist", "track", "album", "show", "genre"}

    def uses_genres(self) -> bool:
        return bool(self.genres) or self.split_by == "genre"

    def uses_release(self) -> bool:
        return self.released_from is not None or self.released_to is not None or \
            self.split_by in ("decade", "release_year")
