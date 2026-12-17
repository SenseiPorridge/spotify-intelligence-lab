"""Local HTTP API (FastAPI). Binds to 127.0.0.1 only; nothing leaves your PC."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import tempfile
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from . import ai_bridge, backup, cache, charts, engine, feed, grammar, importer, insights, musicdata, pages, voice
from .db import Database
from .spec import QuerySpec

MAX_UPLOAD = 2 * 1024 ** 3  # 2 GB per file


class State:
    db: Database | None = None
    index: grammar.EntityIndex | None = None
    index_version: object = -1


state = State()


def get_db() -> Database:
    if state.db is None:
        state.db = Database()
    return state.db


def get_index() -> grammar.EntityIndex:
    db = get_db()
    version = (int(db.scalar("SELECT coalesce(max(id), 0) FROM import_batches") or 0) * 1_000_000 + db.play_count(),
               int(db.scalar("SELECT count(*) FROM artist_genres") or 0))   # genres arrive while lookups run
    if state.index is None or state.index_version != version:
        state.index = grammar.EntityIndex.build(db)
        state.index_version = version
    return state.index


def _respond(spec: QuerySpec, parse: grammar.ParseResult | None = None) -> dict:
    db = get_db()
    try:
        result = cache.cached(db, ("query", spec.model_dump_json()), lambda: engine.run(db, spec).to_dict())
        err = None
    except engine.QueryError as exc:
        result, err = None, str(exc)
    chips, sentence = grammar.describe(spec)
    out = {"chips": chips, "interpretation": sentence, "spec": spec.model_dump(mode="json"),
           "result": result, "error": err}
    if parse is not None:
        out.update(unknown=parse.unknown, suggestions=parse.suggestions, is_followup=parse.is_followup,
                   warning=parse.error)
    return out


app = FastAPI(title="Spotify Intelligence Lab", version="0.1.0")


class AskBody(BaseModel):
    text: str
    previous: Optional[QuerySpec] = None


class QueryBody(BaseModel):
    spec: QuerySpec


class TzBody(BaseModel):
    timezone: str


@app.get("/api/status")
def status():
    db = get_db()
    lo, hi = engine.data_bounds(db)
    return {"plays": db.play_count(), "first_day": lo, "last_day": hi - dt.timedelta(days=1) if hi else None,
            "timezone": db.timezone, "db_path": db.path, "ai": _ai_status(),
            "voice": voice.status()}


def _ai_status() -> dict:
    cfg = ai_bridge.settings()
    if not cfg["model"]:
        return {"enabled": False}
    return {"enabled": True, "model": cfg["model"], **ai_bridge.ollama_status(cfg["model"], cfg["host"])}


@app.post("/api/import")
async def import_files(files: list[UploadFile] = File(...)):
    db = get_db()
    with tempfile.TemporaryDirectory(prefix="sil-upload-") as tmp:
        paths = []
        for i, f in enumerate(files):
            name = Path(f.filename or f"upload_{i}").name
            dest = Path(tmp) / f"{i:03d}_{name}"
            size = 0
            with dest.open("wb") as out:
                while chunk := await f.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise HTTPException(413, f"{name} is larger than 2 GB.")
                    out.write(chunk)
            paths.append(dest)
        report = importer.import_paths(db, paths, source_name=", ".join(f.filename or "" for f in files))
    state.index = None
    return jsonable_encoder(report.to_dict())


@app.get("/api/quality")
def quality():
    db = get_db()
    return cache.cached(db, ("quality",), lambda: jsonable_encoder(insights.quality(db)))


@app.get("/api/dashboard")
def dashboard(date_from: Optional[dt.date] = None, date_to: Optional[dt.date] = None):
    db = get_db()
    return cache.cached(db, ("dashboard", date_from, date_to),
                        lambda: jsonable_encoder(insights.dashboard(db, date_from, date_to)))


@app.get("/api/insights")
def insights_feed(as_of: Optional[dt.date] = None):
    """The insights feed. as_of (exclusive) shows the feed as it would have looked on that day."""
    db = get_db()

    def build():
        out = feed.feed(db, as_of)
        feed.check_asks(out["items"], get_index(), engine.data_bounds(db))
        return jsonable_encoder(out)
    return cache.cached(db, ("insights", as_of), build)


def _try_ai(body: AskBody, parse: grammar.ParseResult, bounds) -> dict | None:
    """Optional: when the rules could not read the whole question, ask the on-device model.

    Only for fresh questions (follow-ups stay with the rules, which know the previous answer), and only
    when every name the model gives is in the listening history. Any failure falls back to the rules.
    """
    cfg = ai_bridge.settings()
    if not cfg["model"] or bounds[1] is None:
        return None
    if parse.spec is not None and not parse.unknown:
        return None
    if body.previous is not None and parse.spec is not None:
        return None
    try:
        form = ai_bridge.ollama_form(body.text, bounds[1] - dt.timedelta(days=1), cfg["model"], cfg["host"])
        spec, unknown = ai_bridge.form_to_spec(form, get_index(), bounds)
    except Exception:  # noqa: BLE001  (runtime off, model missing, bad output: keep the rules' answer)
        return None
    if unknown:
        return None
    out = _respond(spec)
    out.update(unknown=[], suggestions=[], is_followup=False, warning=None,
               ai_note=f"Read with on-device AI ({cfg['model']}). The numbers still come from the exact stats "
                       "engine. Check the chips below match what you meant.")
    return jsonable_encoder(out)


@app.post("/api/ask")
def ask(body: AskBody):
    db = get_db()
    bounds = engine.data_bounds(db)
    parse = grammar.parse(body.text, get_index(), bounds, body.previous)
    ai = _try_ai(body, parse, bounds)
    if ai is not None:
        return ai
    if parse.spec is None:
        return {"error": parse.error, "unknown": parse.unknown, "suggestions": parse.suggestions,
                "result": None, "spec": None, "chips": []}
    return jsonable_encoder(_respond(parse.spec, parse))


@app.post("/api/query")
def query(body: QueryBody):
    return jsonable_encoder(_respond(body.spec))


class TidyBody(BaseModel):
    text: str


@app.get("/api/voice")
def voice_info():
    """Voice settings for the Ask box, plus the names speech recognition should listen for."""
    return {"pc": voice.status(), "hints": voice.hint_names(get_index(), limit=40)}


@app.post("/api/voice/tidy")
def voice_tidy(body: TidyBody):
    """Clean a transcript made in the browser (spoken years to digits). Pure text, no audio."""
    return {"text": voice.tidy(body.text[:1000], get_index())}


@app.post("/api/voice/transcribe")
async def voice_transcribe(audio: UploadFile = File(...)):
    """Speech to question text with Whisper on this PC. Off unless SIL_VOICE_MODEL is set."""
    data = await audio.read(voice.MAX_AUDIO_BYTES + 1)
    if len(data) > voice.MAX_AUDIO_BYTES:
        raise HTTPException(413, "That recording is too long for a question.")
    if not data:
        raise HTTPException(400, "No audio was recorded.")
    try:
        return await run_in_threadpool(voice.transcribe, data, get_index())
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except Exception as e:  # noqa: BLE001  (bad audio, model download failed, ...)
        raise HTTPException(500, f"Could not turn the recording into text: {e}")


@app.get("/api/entities")
def entities(q: str = "", limit: int = 8):
    return get_index().search(q, limit=min(max(limit, 1), 50))


@app.post("/api/settings/timezone")
def set_tz(body: TzBody):
    try:
        importer.set_timezone(get_db(), body.timezone)
    except Exception:
        raise HTTPException(400, f"Unknown time zone: {body.timezone}")
    return {"timezone": body.timezone}


@app.delete("/api/library")
def clear_library():
    db = get_db()
    safety = backup.create_backup(db, "before-clear") if db.play_count() else None
    importer.clear_library(db)
    state.index = None
    return {"ok": True, "safety_backup": safety["name"] if safety else None}


# --- backup and restore ---------------------------------------------------------

@app.get("/api/backups")
def list_backups():
    db = get_db()
    return {"folder": str(backup.backup_dir(db)), "backups": backup.list_backups(db)}


@app.post("/api/backups")
def create_backup():
    return backup.create_backup(get_db())


@app.get("/api/backups/{name}")
def download_backup(name: str):
    try:
        path = backup.backup_path(get_db(), name)
    except backup.BackupError as exc:
        raise HTTPException(404, str(exc))
    return FileResponse(path, media_type="application/zip", filename=name)


@app.post("/api/backups/{name}/restore")
def restore_named(name: str):
    db = get_db()
    try:
        out = backup.restore_backup(db, backup.backup_path(db, name))
    except backup.BackupError as exc:
        raise HTTPException(400, str(exc))
    state.index = None
    return out


@app.post("/api/restore")
async def restore_upload(file: UploadFile = File(...)):
    db = get_db()
    with tempfile.TemporaryDirectory(prefix="sil-restore-up-") as tmp:
        dest = Path(tmp) / "upload.zip"
        size = 0
        with dest.open("wb") as out:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "That file is larger than 2 GB.")
                out.write(chunk)
        try:
            res = backup.restore_backup(db, dest)
        except backup.BackupError as exc:
            raise HTTPException(400, str(exc))
    state.index = None
    return res


# --- artist and track pages -------------------------------------------------------

@app.get("/api/artist")
def artist(name: str):
    try:
        db = get_db()
        return cache.cached(db, ("artist", name), lambda: jsonable_encoder(pages.artist_page(db, name)))
    except pages.NotFound:
        raise HTTPException(404, f"“{name}” isn't in your listening history.")


@app.get("/api/track")
def track(artist: str, track: str):
    try:
        db = get_db()
        return cache.cached(db, ("track", artist, track), lambda: jsonable_encoder(pages.track_page(db, artist, track)))
    except pages.NotFound:
        raise HTTPException(404, f"“{track}” by {artist} isn't in your listening history.")



# --- charts, recap, habits, history ---------------------------------------------------

def _bad(fn, *a, **k):
    db = get_db()
    try:
        return cache.cached(db, (fn.__name__, a, tuple(sorted(k.items()))), lambda: jsonable_encoder(fn(db, *a, **k)))
    except charts.BadRequest as e:
        raise HTTPException(400, str(e))


@app.get("/api/top")
def top(kind: str = "artist", date_from: Optional[dt.date] = None, date_to: Optional[dt.date] = None,
        sort: str = "plays", limit: int = 100):
    return _bad(charts.top_chart, kind, date_from, date_to, sort, limit)


@app.get("/api/recap")
def recap(year: int):
    return _bad(charts.recap, year)


@app.get("/api/recap/period")
def recap_period(kind: str, key: str | None = None):
    from .period_recap import period_recap
    return _bad(period_recap, kind, key)


@app.get("/api/activity")
def activity(year: int):
    return _bad(charts.activity, year)


@app.get("/api/habits")
def habits(date_from: Optional[dt.date] = None, date_to: Optional[dt.date] = None):
    return _bad(charts.habits, date_from, date_to)


@app.get("/api/discovery")
def discovery(date_from: Optional[dt.date] = None, date_to: Optional[dt.date] = None):
    return _bad(charts.discovery, date_from, date_to)


@app.get("/api/history")
def history(q: str = "", date_from: Optional[dt.date] = None, date_to: Optional[dt.date] = None,
            limit: int = 50, offset: int = 0):
    return _bad(charts.history, q, date_from, date_to, limit, offset)


@app.get("/api/album")
def album(artist: str, album: str):
    try:
        db = get_db()
        return cache.cached(db, ("album", artist, album), lambda: jsonable_encoder(charts.album_page(db, artist, album)))
    except pages.NotFound:
        raise HTTPException(404, f"“{album}” by {artist} isn't in your listening history.")

# --- genres and release years (optional, MusicBrainz) ------------------------------

class LookupBody(BaseModel):
    limit: Optional[int] = None


@app.get("/api/musicdata")
def musicdata_status():
    return jsonable_encoder(musicdata.status(get_db()))


@app.post("/api/musicdata/start")
def musicdata_start(body: LookupBody):
    musicdata.start(get_db(), body.limit)
    return jsonable_encoder(musicdata.status(get_db()))


@app.post("/api/musicdata/stop")
def musicdata_stop():
    musicdata.stop()
    return jsonable_encoder(musicdata.status(get_db()))


@app.delete("/api/musicdata")
def musicdata_clear():
    if musicdata.is_running():
        raise HTTPException(409, "Stop the lookup first.")
    musicdata.clear_cache(get_db())
    state.index = None
    return jsonable_encoder(musicdata.status(get_db()))


@app.get("/api/genres")
def genres_summary(date_from: Optional[dt.date] = None, date_to: Optional[dt.date] = None, top: int = 10):
    db, n = get_db(), min(max(top, 1), 100)
    return cache.cached(db, ("genres", date_from, date_to, n), lambda: jsonable_encoder(musicdata.summary(db, date_from, date_to, n)))


# --- saved questions ------------------------------------------------------------

class SaveBody(BaseModel):
    title: str
    question: Optional[str] = None
    spec: QuerySpec
    pinned: bool = False


class SavedPatch(BaseModel):
    title: Optional[str] = None
    pinned: Optional[bool] = None
    spec: Optional[QuerySpec] = None


@app.get("/api/saved")
def saved_list():
    return jsonable_encoder(pages.list_saved(get_db()))


@app.post("/api/saved")
def saved_create(body: SaveBody):
    return pages.save_question(get_db(), body.title, body.question, body.spec, body.pinned)


@app.patch("/api/saved/{qid}")
def saved_update(qid: int, body: SavedPatch):
    try:
        pages.update_saved(get_db(), qid, body.title, body.pinned, body.spec)
    except pages.NotFound:
        raise HTTPException(404, "No such saved question.")
    return {"ok": True}


@app.delete("/api/saved/{qid}")
def saved_delete(qid: int):
    pages.delete_saved(get_db(), qid)
    return {"ok": True}


# Serve the built frontend if it exists (frontend/dist), so one command runs the app.
# The packaged Windows app bundles it and sets SIL_FRONTEND_DIST (see backend/sil/launcher.py).
_dist = Path(os.environ.get("SIL_FRONTEND_DIST") or Path(__file__).resolve().parents[2] / "frontend" / "dist")
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = _dist / path
        if path and f.is_file() and _dist in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(_dist / "index.html")
