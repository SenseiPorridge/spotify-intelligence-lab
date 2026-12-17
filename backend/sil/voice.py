"""Optional voice questions: speech to text on the user's own PC (free, nothing leaves the machine).

Speech only turns spoken words into the text of a question. The text then goes through the Ask box
exactly like a typed question, so every number still comes from the exact stats engine.

Two ways to listen, both free and both on the device:
- In the browser: Chrome/Edge on-device speech recognition (the frontend checks it really runs
  locally and never uses the cloud version). Nothing here is needed for that apart from tidy().
- On this PC with Whisper: set SIL_VOICE_MODEL (e.g. "small.en") and install faster-whisper
  (backend/requirements-voice.txt). The model is downloaded once from Hugging Face and cached.

tidy() fixes what speech tends to get wrong before the question is parsed: years said as words
("twenty twenty three" -> 2023), unless those words are part of a name in the listening history.
"""

from __future__ import annotations

import io
import os
import re
import threading

from .grammar import EntityIndex, norm

DEFAULT_MODEL = "small.en"
MAX_AUDIO_BYTES = 10 * 1024 ** 2   # about 10 minutes of compressed speech; a question is a few seconds
HINT_CHARS = 600                    # Whisper reads at most ~224 tokens of prompt


def settings() -> dict:
    """Off unless SIL_VOICE_MODEL is set. SIL_VOICE_DEVICE: cpu (default), cuda, or auto (graphics card if it works)."""
    return {"model": os.environ.get("SIL_VOICE_MODEL", "").strip(),
            "device": os.environ.get("SIL_VOICE_DEVICE", "cpu").strip() or "cpu",
            "language": os.environ.get("SIL_VOICE_LANGUAGE", "").strip() or None}


def installed() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def status() -> dict:
    cfg = settings()
    if not cfg["model"]:
        return {"enabled": False}
    return {"enabled": True, "model": cfg["model"], "device": _model.device or cfg["device"],
            "installed": installed(), "loaded": _model.key is not None}


# --------------------------------------------------------------------------- names to listen for

def hint_names(index: EntityIndex, limit: int = 60) -> list[str]:
    """The most-listened artists, so speech recognition spells them the way the history does."""
    best: dict[str, float] = {}
    for k, name in index.artists.items():
        w = index.artist_weight.get(k, 0)
        if w > best.get(name, -1):
            best[name] = w
    return [n for n, _ in sorted(best.items(), key=lambda x: -x[1])][:limit]


def hint_prompt(index: EntityIndex) -> str:
    """Whisper 'initial prompt': reads like earlier speech, so it biases spelling without being said."""
    out, size = [], 0
    for n in hint_names(index):
        if size + len(n) + 2 > HINT_CHARS:
            break
        out.append(n)
        size += len(n) + 2
    head = "Questions about my Spotify listening: top artists, songs, albums, hours, plays, skip rate, genres."
    return head + (" Artists: " + ", ".join(out) + "." if out else "")


# --------------------------------------------------------------------------- tidy spoken text

ONES = {"zero": 0, "oh": 0, "o": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
        "seven": 7, "eight": 8, "nine": 9}
TEENS = {"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
         "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
        "ninety": 90}
CENTURY = {"nineteen": 19, "twenty": 20}

_WORD = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)?")


def _two_digits(words: list[str], i: int) -> tuple[int, int] | None:
    """Read 0..99 said as words from position i: 'oh five', 'twelve', 'twenty three', 'twenty-three'."""
    if i >= len(words):
        return None
    w = words[i].lower()
    if "-" in w:
        a, _, b = w.partition("-")
        if a in TENS and b in ONES and ONES[b] > 0:
            return TENS[a] + ONES[b], 1
        return None
    if w in ("oh", "o") and i + 1 < len(words) and words[i + 1].lower() in ONES:
        return ONES[words[i + 1].lower()], 2
    if w in TEENS:
        return TEENS[w], 1
    if w in TENS:
        nxt = words[i + 1].lower() if i + 1 < len(words) else ""
        if nxt in ONES and ONES[nxt] > 0:
            return TENS[w] + ONES[nxt], 2
        return TENS[w], 1
    return None


def _year_at(words: list[str], i: int) -> tuple[int, int] | None:
    """A year said as words starting at i -> (year, words used). 1950..2099 only."""
    w = words[i].lower()
    if w == "two" and i + 1 < len(words) and words[i + 1].lower() == "thousand":
        j = i + 2
        if j < len(words) and words[j].lower() == "and":
            j += 1
        rest = _two_digits(words, j) if j < len(words) else None
        if rest and rest[0] < 100 and not (words[j].lower() in ("oh", "o")):
            return 2000 + rest[0], j + rest[1] - i
        return 2000, j - i
    if "-" in w:                                   # "twenty-twenty", "nineteen-ninety"
        a, _, b = w.partition("-")
        if a in CENTURY and (b in TENS or b in TEENS):
            year = CENTURY[a] * 100 + TENS.get(b, TEENS.get(b, 0))
            nxt = words[i + 1].lower() if i + 1 < len(words) else ""
            if b in TENS and nxt in ONES and ONES[nxt] > 0:
                return year + ONES[nxt], 2
            return (year, 1) if 1950 <= year <= 2099 else None
    if w in CENTURY:
        rest = _two_digits(words, i + 1)
        if rest:
            year = CENTURY[w] * 100 + rest[0]
            if 1950 <= year <= 2099:
                return year, 1 + rest[1]
    return None


def _in_a_name(phrase: str, index: EntityIndex | None) -> bool:
    if index is None:
        return False
    k = norm(phrase)
    pat = re.compile(r"(^|\s)" + re.escape(k) + r"(\s|$)")
    for d in (index.artists, index.tracks, index.albums, index.shows):
        for name in d:
            if k in name and pat.search(name):
                return True
    return False


def tidy(text: str, index: EntityIndex | None = None) -> str:
    """Clean a transcript into a question: collapse spaces, turn spoken years into digits."""
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if not text:
        return ""
    toks = list(_WORD.finditer(text))
    words = [m.group(0) for m in toks]
    out, pos, i = [], 0, 0
    while i < len(words):
        hit = _year_at(words, i)
        if hit:
            year, n = hit
            a, b = toks[i].start(), toks[i + n - 1].end()
            joined_by_spaces = all(text[toks[j].end():toks[j + 1].start()] == " " for j in range(i, i + n - 1))
            if joined_by_spaces and not _in_a_name(text[a:b], index):
                out.append(text[pos:a] + str(year))
                pos, i = b, i + n
                continue
        i += 1
    out.append(text[pos:])
    s = "".join(out).strip()
    # Common mishearing: "for my top 6" heard as "form my top 6". Left alone if the phrase is in a name.
    s = re.sub(r"\b([Ff])orm (my|the|all)\b",
               lambda m: m.group(0) if _in_a_name(m.group(0), index) else f"{m.group(1)}or {m.group(2)}", s)
    return s


# --------------------------------------------------------------------------- Whisper

def _add_nvidia_dlls() -> None:
    """Windows: let CTranslate2 find cuBLAS/cuDNN installed as pip packages (nvidia-cublas-cu12 etc.)."""
    if os.name != "nt":
        return
    import site
    import sys
    for base in [*site.getsitepackages(), site.getusersitepackages(), *sys.path]:
        root = os.path.join(base, "nvidia")
        if not os.path.isdir(root):
            continue
        for pkg in os.listdir(root):
            d = os.path.join(root, pkg, "bin")
            if os.path.isdir(d) and d not in os.environ.get("PATH", ""):
                os.add_dll_directory(d)
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


class _Model:
    def __init__(self):
        self.key: tuple | None = None
        self.model = None
        self.device: str | None = None      # what it really runs on: cpu or cuda
        self.lock = threading.Lock()

    def _load(self, name: str, device: str):
        from faster_whisper import WhisperModel
        if device == "cuda":
            _add_nvidia_dlls()
            m = WhisperModel(name, device="cuda", compute_type="float16")
            import numpy as np
            list(m.transcribe(np.zeros(16000, dtype=np.float32), language="en")[0])  # CUDA libraries load here
            return m
        return WhisperModel(name, device="cpu", compute_type="int8")

    def get(self, name: str, device: str):
        if self.key != (name, device):
            if device in ("cuda", "auto"):
                try:
                    self.model, self.device = self._load(name, "cuda"), "cuda"
                except Exception:
                    if device == "cuda":
                        raise
                    self.model, self.device = self._load(name, "cpu"), "cpu"
            else:
                self.model, self.device = self._load(name, "cpu"), "cpu"
            self.key = (name, device)
        return self.model


_model = _Model()


def decode_audio(audio: bytes, rate: int = 16000):
    """Any browser recording -> 16 kHz mono float32 samples, using PyAV (installed with faster-whisper).

    Done here rather than by faster-whisper's own decoder, which passes an argument that newer PyAV
    versions (19+) no longer accept.
    """
    import av
    import numpy as np

    parts = []
    with av.open(io.BytesIO(audio), mode="r") as box:
        stream = next(s for s in box.streams if s.type == "audio")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
        for frame in box.decode(stream):
            for out in resampler.resample(frame):
                parts.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):           # flush
            parts.append(out.to_ndarray().reshape(-1))
    if not parts:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(parts).astype(np.float32) / 32768.0


def transcribe(audio: bytes, index: EntityIndex | None = None) -> dict:
    """Speech (any format the browser records: webm/opus, ogg, wav, mp4) -> question text."""
    cfg = settings()
    if not cfg["model"]:
        raise RuntimeError("Voice on this PC is off. Set SIL_VOICE_MODEL (for example small.en) and restart.")
    if not installed():
        raise RuntimeError("Voice on this PC needs faster-whisper: run "
                           "'.venv\\Scripts\\python -m pip install -r backend\\requirements-voice.txt'.")
    language = cfg["language"] or ("en" if cfg["model"].endswith(".en") else None)
    with _model.lock:
        model = _model.get(cfg["model"], cfg["device"])
        segments, info = model.transcribe(
            decode_audio(audio), language=language, beam_size=5, vad_filter=True,
            initial_prompt=hint_prompt(index) if index else None, condition_on_previous_text=False)
        raw = " ".join(s.text.strip() for s in segments).strip()
    return {"raw": raw, "text": tidy(raw, index), "language": getattr(info, "language", language),
            "seconds": round(float(getattr(info, "duration", 0) or 0), 2)}
