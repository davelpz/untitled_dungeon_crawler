"""The server voice (hqgm.tts) and its /api/tts routes, with a fake engine: no model files needed."""

import io
import os
import wave

import pytest
from fastapi.testclient import TestClient

from hqgm import tts
from hqgm.server import create_app

np = pytest.importorskip("numpy")

CONFIG = {
    "voices": {"callout": {"voice": "bm_lewis", "speed": 1.0, "pitch": 1.0, "echo": 0.0},
               "zargon": {"voice": "am_onyx", "speed": 1.0, "pitch": 0.8, "echo": 0.3}},
    "say": {"Ulag": "Oo-lag", "Sir Ragnar": "Sir Rag-nar", "Ragnar": "RAG"},
}


class FakeEngine:
    """Half a second of a quiet tone per call; remembers what it was asked to say."""

    def __init__(self):
        self.calls = []

    def create(self, text, voice, speed, lang):
        self.calls.append({"text": text, "voice": voice, "speed": speed, "lang": lang})
        rate = 24000
        return 0.3 * np.sin(np.linspace(0, 440 * np.pi, rate // 2, dtype=np.float32)), rate


def speaker(tmp_path, engine=None):
    return tts.Speaker(CONFIG, cache_dir=tmp_path / "cache", model_dir=tmp_path / "models", engine=engine)


def wav_info(data):
    with wave.open(io.BytesIO(data)) as w:
        return w.getframerate(), w.getnframes(), w.getsampwidth(), w.getnchannels()


def test_respell_whole_words_longest_first():
    say = CONFIG["say"]
    assert tts.respell("Ulag and Sir Ragnar", say) == "Oo-lag and Sir Rag-nar"
    assert tts.respell("Ragnar alone", say) == "RAG alone"
    assert tts.respell("Ulagish", say) == "Ulagish"          # not inside another word


def test_clip_is_made_once_then_cached(tmp_path):
    eng = FakeEngine()
    sp = speaker(tmp_path, eng)
    a = sp.clip("callout", "  The Orc   attacks Ulag! ")
    b = sp.clip("callout", "The Orc attacks Ulag!")       # same words after tidying: from the cache
    assert a == b and len(eng.calls) == 1
    assert eng.calls[0] == {"text": "The Orc attacks Oo-lag!", "voice": "bm_lewis", "speed": 1.0, "lang": "en-gb"}
    assert wav_info(a) == (24000, 12000, 2, 1)
    assert len(list((tmp_path / "cache").glob("*.wav"))) == 1


def test_changed_settings_make_a_new_clip(tmp_path):
    eng = FakeEngine()
    sp = speaker(tmp_path, eng)
    sp.clip("callout", "A miss!")
    sp.config = {**CONFIG, "voices": {**CONFIG["voices"], "callout": {**CONFIG["voices"]["callout"], "voice": "bm_george"}}}
    sp.clip("callout", "A miss!")
    assert [c["voice"] for c in eng.calls] == ["bm_lewis", "bm_george"]


def test_zargon_is_deeper_with_an_echo(tmp_path):
    eng = FakeEngine()
    rate, frames, _, _ = wav_info(speaker(tmp_path, eng).clip("zargon", "You will never leave."))
    assert rate == 19200                                   # 24000 * 0.8: played slower, so deeper
    assert eng.calls[0]["speed"] == pytest.approx(1.25)    # spoken faster to keep the pace
    assert eng.calls[0]["lang"] == "en-us"
    assert frames > 12000                                  # the echo's tail


def test_bad_requests(tmp_path):
    sp = speaker(tmp_path, FakeEngine())
    for role, text, code in (("bard", "Hi", "unknown-voice"), ("callout", "   ", "empty"),
                             ("callout", "x" * (tts.MAX_TEXT + 1), "too-long")):
        with pytest.raises(tts.VoiceError) as e:
            sp.clip(role, text)
        assert e.value.code == code


def test_without_model_files_the_speaker_says_why(tmp_path):
    sp = speaker(tmp_path)
    assert not sp.available()
    assert "missing" in sp.unavailable_reason() or "not installed" in sp.unavailable_reason()
    with pytest.raises(RuntimeError):
        sp.clip("callout", "Hello.")


def test_prune_drops_the_oldest(tmp_path):
    sp = speaker(tmp_path, FakeEngine())
    for i, t in enumerate(("One.", "Two.", "Three.")):
        sp.clip("callout", t)
        p = sp.cache_dir / f"{sp.key('callout', t)}.wav"
        os.utime(p, (1000 + i, 1000 + i))
    size = (sp.cache_dir / f"{sp.key('callout', 'One.')}.wav").stat().st_size
    assert sp.prune(limit=2 * size) == 1
    assert not (sp.cache_dir / f"{sp.key('callout', 'One.')}.wav").exists()


def test_routes_with_an_engine(tmp_path):
    with TestClient(create_app(tmp_path / "session.json", speaker(tmp_path, FakeEngine()))) as c:
        st = c.get("/api/tts/status").json()
        assert st == {"ok": True, "roles": ["callout", "zargon"], "why": None}
        r = c.get("/api/tts", params={"role": "callout", "text": "Blocked!"})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
        r = c.get("/api/tts", params={"role": "bard", "text": "Hi"})
        assert r.status_code == 400 and r.json()["error"] == "unknown-voice"


def test_routes_without_an_engine(tmp_path):
    with TestClient(create_app(tmp_path / "session.json", speaker(tmp_path))) as c:
        st = c.get("/api/tts/status").json()
        assert st["ok"] is False and st["why"]
        r = c.get("/api/tts", params={"role": "callout", "text": "Blocked!"})
        assert r.status_code == 503 and r.json()["error"] == "voice-unavailable"


def test_concurrent_cache_writes_do_not_clobber_tmp_files(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    sp = speaker(tmp_path, FakeEngine())
    target = tmp_path / "cache" / "shared.wav"
    payload = b"RIFF" + b"\x00" * 1024

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(sp._store, target, payload) for _ in range(16)]
        for f in futs:
            f.result()

    assert target.read_bytes() == payload
    assert list((tmp_path / "cache").glob("*.tmp")) == []
