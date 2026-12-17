"""Voice questions: transcripts are tidied by code, and speech never changes how a question is answered."""
import io

import pytest
from fastapi.testclient import TestClient

from sil import api, voice
from sil.grammar import EntityIndex


@pytest.fixture(scope="module")
def index(db):
    idx = EntityIndex.build(db)
    idx.artists["twenty one pilots"] = "Twenty One Pilots"   # a name made of number words
    return idx


@pytest.fixture(scope="module")
def client(db):
    api.state.db = db
    api.state.index = None
    return TestClient(api.app)


@pytest.mark.parametrize("said, text", [
    ("how many hours did I listen to muse in twenty twenty three", "how many hours did I listen to muse in 2023"),
    ("how much the nineteen seventy five last year", "how much the 1975 last year"),
    ("songs from nineteen ninety nine", "songs from 1999"),
    ("plays in twenty oh nine", "plays in 2009"),
    ("since two thousand and nineteen", "since 2019"),
    ("since two thousand", "since 2000"),
    ("top albums in twenty-twenty", "top albums in 2020"),
    ("Don't count Dr. Hook in twenty twenty-four", "Don't count Dr. Hook in 2024"),
    ("  Top 10 songs   this year? ", "Top 10 songs this year?"),
    ("Monthly hours form my top six artists", "Monthly hours for my top six artists"),
])
def test_spoken_years_become_digits(index, said, text):
    assert voice.tidy(said, index) == text


@pytest.mark.parametrize("said", ["top twenty songs", "top twenty five songs", "top nineteen artists",
                                  "twenty one pilots this year"])
def test_counts_and_names_are_left_alone(index, said):
    assert voice.tidy(said, index) == said


def test_hints_are_top_artists_by_listening_time(index):
    names = voice.hint_names(index)
    assert names[:2] == ["Muse", "The 1975"] and len(names) == len(set(names))
    prompt = voice.hint_prompt(index)
    assert "Muse" in prompt and len(prompt) < voice.HINT_CHARS + 200


def test_spoken_question_gets_the_same_answer_as_typed(client):
    said = client.post("/api/voice/tidy", json={"text": "how many hours did I listen to Muse in twenty twenty three"}).json()["text"]
    typed = client.post("/api/ask", json={"text": "how many hours did I listen to Muse in 2023"}).json()
    spoken = client.post("/api/ask", json={"text": said}).json()
    assert spoken["result"]["total"] == typed["result"]["total"] and spoken["spec"] == typed["spec"]


def test_voice_on_this_pc_is_off_by_default(client, monkeypatch):
    monkeypatch.delenv("SIL_VOICE_MODEL", raising=False)
    assert client.get("/api/status").json()["voice"] == {"enabled": False}
    info = client.get("/api/voice").json()
    assert info["pc"] == {"enabled": False} and info["hints"][0] == "Muse"
    r = client.post("/api/voice/transcribe", files={"audio": ("q.webm", b"fake", "audio/webm")})
    assert r.status_code == 503 and "SIL_VOICE_MODEL" in r.json()["detail"]


def test_transcribe_uses_whisper_then_tidies(client, monkeypatch):
    seen = {}

    class Seg:
        text = " Top artists in twenty twenty two."

    class Info:
        language, duration = "en", 2.4

    class Fake:
        def transcribe(self, audio, **kw):
            seen.update(kw, audio=audio.read())
            return iter([Seg()]), Info()

    monkeypatch.setenv("SIL_VOICE_MODEL", "small.en")
    monkeypatch.setattr(voice, "installed", lambda: True)
    monkeypatch.setattr(voice._model, "get", lambda name, device: Fake())
    monkeypatch.setattr(voice, "decode_audio", lambda audio: io.BytesIO(audio))
    r = client.post("/api/voice/transcribe", files={"audio": ("q.webm", b"RIFFaudio", "audio/webm")}).json()
    assert r == {"raw": "Top artists in twenty twenty two.", "text": "Top artists in 2022.", "language": "en", "seconds": 2.4}
    assert seen["audio"] == b"RIFFaudio" and seen["language"] == "en" and seen["vad_filter"] is True
    assert "Muse" in seen["initial_prompt"]


def test_empty_and_oversized_audio_rejected(client, monkeypatch):
    monkeypatch.setenv("SIL_VOICE_MODEL", "small.en")
    assert client.post("/api/voice/transcribe", files={"audio": ("q.webm", b"", "audio/webm")}).status_code == 400
    monkeypatch.setattr(voice, "MAX_AUDIO_BYTES", 10)
    assert client.post("/api/voice/transcribe", files={"audio": ("q.webm", b"x" * 11, "audio/webm")}).status_code == 413


def test_decode_audio_resamples_to_16k_mono():
    av = pytest.importorskip("av")    # only installed with the optional voice extra
    np = pytest.importorskip("numpy")
    buf = io.BytesIO()
    with av.open(buf, mode="w", format="webm") as box:  # what Chrome and Edge record
        st = box.add_stream("libopus", rate=48000, layout="stereo")
        t = np.arange(48000) / 48000
        tone = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(np.stack([tone, tone]).reshape(1, -1), format="s16", layout="stereo")
        frame.rate = 48000
        for pkt in st.encode(frame):
            box.mux(pkt)
        for pkt in st.encode(None):
            box.mux(pkt)
    samples = voice.decode_audio(buf.getvalue())
    assert samples.dtype == np.float32 and 15000 < len(samples) < 17500 and 0.1 < abs(samples).max() < 0.5
