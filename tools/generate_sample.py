"""Generate a realistic, synthetic Spotify Extended Streaming History.

The output mimics the JSON files Spotify sends in "Download your data"
(Extended streaming history), so the importer and the Ask box can be built
and tested before the real export arrives.

The songs, artists and albums come from Owen's "Musical Emporium" playlist
(tools/data/playlist_musical_emporium.tsv, 735 tracks with real Spotify URIs)
so he recognises the names when testing the Ask box. The *plays* are still
invented: when, how often, skips, tastes changing over the years.

Usage:
    python generate_sample.py --out ../sample-data            # ~150k plays
    python generate_sample.py --out big --target-plays 1000000  # stress test
    python generate_sample.py --out big --target-plays 1500000 --start-year 2014   # heavy listener, 12+ years
    python generate_sample.py --out x --playlist my_export.csv  # another playlist (Exportify CSV or our TSV)
    python generate_sample.py --out x --synthetic               # fully made-up artists (fallback)

The same --seed always produces the same files.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import random
import re
from zoneinfo import ZoneInfo
from collections import defaultdict
from pathlib import Path

DEFAULT_PLAYLIST = Path(__file__).parent / "data" / "playlist_musical_emporium.tsv"

LONDON = ZoneInfo("Europe/London")
START = dt.date(2019, 3, 1)
END = dt.date(2026, 11, 30)

ADJ = [
    "Amber", "Paper", "Hollow", "Neon", "Velvet", "Static", "Copper", "Glass",
    "Silent", "Lunar", "Rusty", "Golden", "Crimson", "Faded", "Electric",
    "Wild", "Northern", "Tidal", "Hidden", "Broken", "Quiet", "Distant",
    "Midnight", "Coral", "Iron", "Polar", "Scarlet", "Cosmic", "Feral", "Pale",
]
NOUN = [
    "Lanterns", "Harbour", "Foxes", "Satellites", "Orchard", "Avenue",
    "Cartographers", "Machines", "Tides", "Ghosts", "Pilots", "Gardens",
    "Engines", "Wolves", "Signals", "Rivers", "Arcade", "Cathedrals",
    "Swimmers", "Mountains", "Postcards", "Comets", "Mirrors", "Sparrows",
    "Telescopes", "Dunes", "Archives", "Parades", "Kites", "Islands",
]
FIRST = [
    "Mara", "Theo", "Isla", "Juno", "Felix", "Nadia", "Otis", "Lena", "Rafa",
    "Elsie", "Kofi", "Ivy", "Soren", "Priya", "Bram", "Wren", "Cato", "Noor",
]
LAST = [
    "Vale", "Okafor", "Lindqvist", "Marsh", "Delacroix", "Hale", "Moreno",
    "Achterberg", "Quill", "Szabo", "Nakamura", "Fenwick", "Ilunga", "Rook",
]
WORDS = [
    "Summer", "Static", "Heart", "River", "Signal", "Ghost", "Gold", "Line",
    "Paper", "Fire", "Echo", "Window", "Slow", "Drive", "Light", "Room",
    "Ocean", "Glass", "City", "Night", "Bloom", "Weather", "Small", "Hours",
    "Distance", "Animal", "Satellite", "Velvet", "Stranger", "Tunnel",
    "Morning", "Mirror", "Kingdom", "Wires", "Lullaby", "Thunder", "Honey",
]
GENRES = [
    "indie rock", "synth-pop", "hip hop", "jazz", "electronic", "folk",
    "metal", "soul", "classical", "drum and bass", "punk", "ambient",
]
PODCASTS = [
    ("The Long Answer", 55), ("Tiny Histories", 25), ("Pitch & Tempo", 40),
    ("Back Pages Football", 60), ("Deep Field Science", 45),
]
PLATFORMS_BY_ERA = [
    (2019, ["Android OS 9 API 28 (samsung, SM-G960F)", "Windows 10 (10.0.18362; x64)"]),
    (2021, ["Android OS 11 API 30 (samsung, SM-G991B)", "Windows 10 (10.0.19044; x64)", "web_player windows 10;chrome 96.0.4664.110;desktop"]),
    (2023, ["android", "windows", "web_player windows 10;chrome 120.0.0.0;desktop"]),
    (2025, ["android", "windows", "Partner sonos_speaker"]),
]


def platform_for(day: dt.date, rng: random.Random) -> str:
    options = PLATFORMS_BY_ERA[0][1]
    for year, plats in PLATFORMS_BY_ERA:
        if day.year >= year:
            options = plats
    weights = [6, 3, 1][: len(options)]
    return rng.choices(options, weights=weights)[0]


def make_uri(rng: random.Random, kind: str) -> str:
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return f"spotify:{kind}:" + "".join(rng.choice(alphabet) for _ in range(22))


def year_frac(day: dt.date) -> float:
    return day.year + (day.timetuple().tm_yday - 1) / 365.25


def build_catalogue(rng: random.Random, n_artists: int) -> list[dict]:
    names: set[str] = set()
    artists = []
    while len(artists) < n_artists:
        style = rng.random()
        if style < 0.45:
            name = f"{rng.choice(ADJ)} {rng.choice(NOUN)}"
        elif style < 0.65:
            name = f"The {rng.choice(ADJ)} {rng.choice(NOUN)}"
        else:
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        if name in names:
            continue
        names.add(name)
        genre = rng.choice(GENRES)
        # Taste curve: when the listener was into this artist, and how long for.
        kind = rng.random()
        if kind < 0.06:
            peak, spread, weight = rng.uniform(2019, 2027), 6.0, rng.uniform(4, 8)  # long-term favourite
        elif kind < 0.30:
            peak, spread, weight = rng.uniform(2019.2, 2026.9), rng.uniform(0.3, 1.2), rng.uniform(2, 6)  # phase
        else:
            peak, spread, weight = rng.uniform(2019, 2027), rng.uniform(0.5, 3), rng.uniform(0.1, 1.2)  # background
        albums = []
        for a in range(rng.randint(1, 4)):
            album_name = f"{rng.choice(WORDS)} {rng.choice(WORDS)}" if rng.random() < 0.7 else rng.choice(WORDS)
            tracks = []
            for t in range(rng.randint(6, 13)):
                title = " ".join(rng.sample(WORDS, rng.choice([1, 2, 2, 3])))
                dur = int(rng.gauss(215, 50 if genre != "classical" else 150) * 1000)
                dur = max(70_000, min(dur, 720_000))
                tracks.append({"name": title, "uri": make_uri(rng, "track"), "ms": dur,
                               "appeal": rng.paretovariate(1.6)})
            albums.append({"name": album_name, "tracks": tracks})
        artists.append({"name": name, "genre": genre, "peak": peak, "spread": spread,
                        "weight": weight, "albums": albums})
    return artists


def _mmss_to_ms(text: str) -> int:
    parts = [int(x) for x in text.strip().split(":")]
    secs = 0
    for x in parts:
        secs = secs * 60 + x
    return secs * 1000


def load_playlist(path: Path) -> list[dict]:
    """Read tracks from our TSV (track_uri, track_name, artists, album, duration m:ss) or an
    Exportify CSV (Track URI, Track Name, Artist Name(s), Album Name, Duration (ms))."""
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        raise SystemExit(f"{path}: file is empty")
    delim = "\t" if text.splitlines()[0].count("\t") >= 4 else ","
    rows = list(csv.DictReader(text.splitlines(), delimiter=delim))
    low = [{k.strip().lower(): (v or "").strip() for k, v in r.items() if k} for r in rows]

    def pick(r: dict, *names: str) -> str:
        for n in names:
            if r.get(n):
                return r[n]
        return ""

    tracks, seen = [], set()
    for r in low:
        uri = pick(r, "track_uri", "track uri")
        name = pick(r, "track_name", "track name")
        artists = pick(r, "artists", "artist name(s)", "artist name")
        if not (uri and name and artists) or uri in seen:
            continue
        seen.add(uri)
        dur = pick(r, "duration", "duration (ms)")
        ms = int(dur) if dur.isdigit() else (_mmss_to_ms(dur) if ":" in dur else 210_000)
        # Exportify separates artists with ";" (or ","); the first one is the primary artist.
        primary = re.split(r"\s*;\s*", artists)[0]
        tracks.append({"uri": uri if uri.startswith("spotify:") else f"spotify:track:{uri}",
                       "name": name, "artist": primary,
                       "album": pick(r, "album", "album name") or "Unknown album", "ms": max(30_000, ms)})
    if len(tracks) < 20:
        raise SystemExit(f"{path}: only {len(tracks)} usable tracks; need at least 20")
    return tracks


def build_catalogue_from_playlist(rng: random.Random, tracks: list[dict]) -> list[dict]:
    by_artist: dict[str, dict[str, list[dict]]] = {}
    for t in tracks:
        by_artist.setdefault(t["artist"], {}).setdefault(t["album"], []).append(t)
    artists = []
    for name, albums in by_artist.items():
        n_tracks = sum(len(v) for v in albums.values())
        kind = rng.random()
        # More songs in the playlist = a bigger artist for this listener.
        boost = 1 + math.log(n_tracks)
        if kind < 0.08 or n_tracks >= 8:
            peak, spread, weight = rng.uniform(2019, 2027), 6.0, rng.uniform(4, 8)
        elif kind < 0.35:
            peak, spread, weight = rng.uniform(2019.2, 2026.9), rng.uniform(0.3, 1.2), rng.uniform(2, 6)
        else:
            peak, spread, weight = rng.uniform(2019, 2027), rng.uniform(0.5, 3), rng.uniform(0.1, 1.2)
        artists.append({
            "name": name, "genre": None, "peak": peak, "spread": spread, "weight": weight * boost,
            "albums": [{"name": al, "tracks": [{"name": t["name"], "uri": t["uri"], "ms": t["ms"],
                                                "appeal": rng.paretovariate(1.6)} for t in ts]}
                       for al, ts in albums.items()]})
    return artists


def artist_weight(artist: dict, yf: float) -> float:
    z = (yf - artist["peak"]) / artist["spread"]
    return artist["weight"] * math.exp(-0.5 * z * z) + 0.02


HOUR_WEEKDAY = [0.3, 0.1, 0.05, 0.02, 0.02, 0.1, 0.5, 2.2, 3.0, 1.2, 0.9, 1.0,
                1.6, 1.1, 0.9, 1.0, 1.4, 2.6, 2.4, 2.0, 2.3, 2.5, 1.8, 0.9]
HOUR_WEEKEND = [0.9, 0.6, 0.3, 0.1, 0.05, 0.05, 0.1, 0.3, 0.7, 1.3, 1.8, 2.0,
                2.0, 1.8, 1.7, 1.6, 1.7, 1.9, 2.0, 2.1, 2.4, 2.4, 1.9, 1.3]


def generate(seed: int, target_plays: int, playlist: Path | None = None) -> tuple[list[dict], dict]:
    """playlist=None -> fully made-up artists (the fallback)."""
    rng = random.Random(seed)
    if playlist is not None:
        catalogue = build_catalogue_from_playlist(rng, load_playlist(playlist))
    else:
        catalogue = build_catalogue(rng, 320 if target_plays <= 300_000 else 900)
    podcasts = [{"name": n, "mins": m, "episodes": [
        {"name": f"Ep. {i}: {rng.choice(WORDS)} {rng.choice(WORDS)}", "uri": make_uri(rng, "episode")}
        for i in range(1, 160)]} for n, m in PODCASTS]

    days = (END - START).days + 1
    sessions_per_day = target_plays / days / 11.0

    # Planted gaps and trips the tests can check for.
    gaps = [(dt.date(2020, 8, 10), dt.date(2020, 8, 23)),   # no listening at all
            (dt.date(2024, 2, 1), dt.date(2024, 2, 9))]
    trips = [(dt.date(2022, 7, 14), dt.date(2022, 7, 28), "ES"),
             (dt.date(2025, 4, 3), dt.date(2025, 4, 10), "FR")]

    events: list[dict] = []
    weight_cache: dict[int, list[float]] = {}
    for d in range(days):
        day = START + dt.timedelta(days=d)
        if any(a <= day <= b for a, b in gaps):
            continue
        yf = year_frac(day)
        month_key = day.year * 12 + day.month
        if month_key not in weight_cache:
            weight_cache[month_key] = [artist_weight(a, yf) for a in catalogue]
        weights = weight_cache[month_key]
        country = next((c for a, b, c in trips if a <= day <= b), "GB")
        weekend = day.weekday() >= 5
        # Listening grows a little over the years, with a December bump.
        level = sessions_per_day * (0.75 + 0.06 * (day.year - 2019)) * (1.25 if day.month == 12 else 1.0)
        n_sessions = max(0, int(rng.gauss(level, level * 0.5) + 0.5))
        hours = HOUR_WEEKEND if weekend else HOUR_WEEKDAY
        for _ in range(n_sessions):
            hour = rng.choices(range(24), weights=hours)[0]
            t = dt.datetime(day.year, day.month, day.day, hour, rng.randrange(60), rng.randrange(60),
                            tzinfo=dt.timezone.utc)
            platform = platform_for(day, rng)
            offline = rng.random() < 0.04
            if rng.random() < 0.06:  # podcast session
                pod = rng.choices(podcasts, weights=[3, 2, 1, 2, 1])[0]
                ep = rng.choice(pod["episodes"])
                full = int(pod["mins"] * 60_000 * rng.uniform(0.8, 1.2))
                played = full if rng.random() < 0.6 else int(full * rng.uniform(0.05, 0.9))
                t += dt.timedelta(milliseconds=played)
                events.append(_episode(t, played, pod, ep, platform, country, offline, rng))
                continue
            # Music session: one or a few artists, album or shuffle mode.
            shuffle = rng.random() < 0.55
            n_tracks = max(1, int(rng.expovariate(1 / 11)))
            artist = rng.choices(catalogue, weights=weights)[0]
            album = rng.choice(artist["albums"])
            pos = rng.randrange(len(album["tracks"]))
            reason_start = rng.choice(["clickrow", "playbtn", "appload", "remote"])
            for i in range(n_tracks):
                if shuffle or rng.random() < 0.15:
                    if rng.random() < 0.35:
                        artist = rng.choices(catalogue, weights=weights)[0]
                    album = rng.choice(artist["albums"])
                    track = rng.choices(album["tracks"], weights=[x["appeal"] for x in album["tracks"]])[0]
                else:
                    track = album["tracks"][pos % len(album["tracks"])]
                    pos += 1
                skip = rng.random() < (0.22 if shuffle else 0.08) / max(0.5, track["appeal"] ** 0.5)
                if skip:
                    played = int(rng.uniform(800, min(40_000, track["ms"])))
                    reason_end = "fwdbtn"
                elif i == n_tracks - 1 and rng.random() < 0.3:
                    played = int(track["ms"] * rng.uniform(0.2, 0.95))
                    reason_end = rng.choice(["endplay", "logout", "unexpected-exit-while-paused"])
                else:
                    played = track["ms"]
                    reason_end = "trackdone"
                t += dt.timedelta(milliseconds=played)
                events.append(_track(t, played, artist, album, track, platform, country, offline,
                                     shuffle, skip, reason_start, reason_end, rng))
                reason_start = "fwdbtn" if skip else "trackdone"
                t += dt.timedelta(seconds=rng.randint(0, 3))
            # Occasionally a near-empty entry with no metadata, as real exports have.
            if rng.random() < 0.01:
                events.append(_track(t, rng.randint(0, 900), None, None, None, platform, country,
                                     offline, shuffle, None, "clickrow", "endplay", rng))
    # A session that runs past midnight must not leak into a planted gap (dates are London time,
    # and a play is placed at its start).
    def starts_in_gap(e: dict) -> bool:
        end = dt.datetime.strptime(e["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        local = (end - dt.timedelta(milliseconds=e["ms_played"])).astimezone(LONDON).date()
        return any(a <= local <= b for a, b in gaps)

    events = [e for e in events if not starts_in_gap(e)]
    events.sort(key=lambda e: e["ts"])
    manifest = {
        "seed": seed,
        "date_range": [START.isoformat(), END.isoformat()],
        "fictional": True,  # the plays are invented, even when the songs are real
        "source": playlist.name if playlist else "synthetic",
        "planted_gaps": [[a.isoformat(), b.isoformat()] for a, b in gaps],
        "planted_trips": [[a.isoformat(), b.isoformat(), c] for a, b, c in trips],
        "artists": [{"name": a["name"], "genre": a["genre"], "peak_year": round(a["peak"], 2),
                     "spread_years": round(a["spread"], 2),
                     "albums": [{"name": al["name"], "tracks": [{"name": t["name"], "uri": t["uri"],
                                                                 "duration_ms": t["ms"]} for t in al["tracks"]]}
                                for al in a["albums"]]} for a in catalogue],
        "podcasts": [p["name"] for p in podcasts],
    }
    return events, manifest


def _base(t: dt.datetime, played: int, platform: str, country: str, offline: bool, rng: random.Random) -> dict:
    return {
        "ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": platform,
        "ms_played": played,
        "conn_country": country,
        "ip_addr": f"192.0.2.{rng.randint(1, 254)}",
        "master_metadata_track_name": None,
        "master_metadata_album_artist_name": None,
        "master_metadata_album_album_name": None,
        "spotify_track_uri": None,
        "episode_name": None,
        "episode_show_name": None,
        "spotify_episode_uri": None,
        "audiobook_title": None,
        "audiobook_uri": None,
        "audiobook_chapter_uri": None,
        "audiobook_chapter_title": None,
        "reason_start": None,
        "reason_end": None,
        "shuffle": False,
        "skipped": False,
        "offline": offline,
        "offline_timestamp": int(t.timestamp()) if offline else None,
        "incognito_mode": rng.random() < 0.01,
    }


def _track(t, played, artist, album, track, platform, country, offline, shuffle, skip,
           reason_start, reason_end, rng):
    e = _base(t, played, platform, country, offline, rng)
    if track is not None:
        e["master_metadata_track_name"] = track["name"]
        e["master_metadata_album_artist_name"] = artist["name"]
        e["master_metadata_album_album_name"] = album["name"]
        e["spotify_track_uri"] = track["uri"]
    e.update(reason_start=reason_start, reason_end=reason_end, shuffle=shuffle, skipped=skip)
    return e


def _episode(t, played, pod, ep, platform, country, offline, rng):
    e = _base(t, played, platform, country, offline, rng)
    e.update(episode_name=ep["name"], episode_show_name=pod["name"], spotify_episode_uri=ep["uri"],
             reason_start=rng.choice(["clickrow", "playbtn"]),
             reason_end="trackdone" if played > 0.7 * pod["mins"] * 60_000 else "endplay")
    return e


def write_files(events: list[dict], manifest: dict, out: Path, per_file: int = 15_000) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("Streaming_History_Audio_*.json"):
        old.unlink()
    written = []
    chunks = [events[i:i + per_file] for i in range(0, len(events), per_file)]
    counters: dict[str, int] = defaultdict(int)
    for chunk in chunks:
        y0, y1 = chunk[0]["ts"][:4], chunk[-1]["ts"][:4]
        span = y0 if y0 == y1 else f"{y0}-{y1}"
        name = f"Streaming_History_Audio_{span}_{counters[span]}.json"
        counters[span] += 1
        path = out / name
        path.write_text(json.dumps(chunk, indent=1, ensure_ascii=False), encoding="utf-8")
        written.append(path)
    (out / "sample_manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return written


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--target-plays", type=int, default=150_000)
    p.add_argument("--playlist", type=Path, default=None,
                   help="playlist file (our TSV or an Exportify CSV); default: the bundled Musical Emporium list")
    p.add_argument("--synthetic", action="store_true", help="ignore playlists, invent every artist")
    p.add_argument("--start-year", type=int, default=None,
                   help="start listening on 1 March of this year instead of 2019 (e.g. 2014 for a 12-year history)")
    args = p.parse_args()
    if args.start_year:
        global START
        START = dt.date(args.start_year, 3, 1)
    playlist = None if args.synthetic else (args.playlist or (DEFAULT_PLAYLIST if DEFAULT_PLAYLIST.exists() else None))
    if args.playlist and not args.playlist.exists():
        raise SystemExit(f"playlist file not found: {args.playlist}")
    events, manifest = generate(args.seed, args.target_plays, playlist)
    files = write_files(events, manifest, args.out)
    print(f"{len(events):,} plays in {len(files)} files -> {args.out} "
          f"({len(manifest['artists'])} artists, source: {manifest['source']})")


if __name__ == "__main__":
    main()
