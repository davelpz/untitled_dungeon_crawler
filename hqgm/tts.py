"""Spoken lines for the board: text in, a WAV clip out, made on this machine by Kokoro (its ONNX build).

Owns: the voice roles and the respelling list (``data/voices.json``), the clip cache (``data/tts/cache/``) and
turning text into audio (``Speaker.clip``). Three roles: ``story`` reads the quest parchment and the ending
scroll, ``callout`` says the combat lines, ``zargon`` speaks what Claude narrates as Zargon.

Does not own: when a line is spoken or what it says. The board decides that (``web/js/board/voice.js``) and only
ever sends text it already shows, so nothing secret (quest notes, the deck) can be voiced through here. Serving
the clips is the ``/api/tts`` route in ``hqgm.server``.

The engine is optional. It needs the ``voice`` extra (``pip install -e ".[voice]"``) and the two model files
(``scripts/get_voice.py`` puts them in ``data/tts/``). Without either, ``available()`` is False, the server says
so at ``/api/tts/status`` and the board falls back to the browser's own voice. Nothing leaves the machine.

Speed: on Dave's i7-12700K, CPU only, Kokoro makes speech about six times faster than it plays (a call-out in
half a second, a parchment sentence in one or two). The board asks for the parchment one sentence at a time so
the reading starts at once, and every clip is cached, so a line heard before plays instantly.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import logging
import os
import re
import tempfile
import threading
import wave
from pathlib import Path
from typing import Any, Protocol

try:   # numpy comes with the voice extra; without it the engine is unavailable anyway
    import numpy as np
except ImportError:   # pragma: no cover - only without the voice extra
    np = None  # type: ignore[assignment]

log = logging.getLogger("hqgm.tts")

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "data" / "voices.json"
MODEL_DIR = ROOT / "data" / "tts"
MODEL_FILE = "kokoro-v1.0.onnx"
VOICES_FILE = "voices-v1.0.bin"

MAX_TEXT = 1000            # characters per clip; the board sends long text a sentence at a time
CACHE_LIMIT = 300 << 20    # bytes of cached clips kept on disk; the oldest go first
# Part of every cache key: bump it when the audio for the same text and settings would come out different
# (a new model file, a change to shape()), so old clips are not reused.
ENGINE_VERSION = "kokoro-1.0/1"


class VoiceError(ValueError):
    """A request the speaker refuses (unknown role, empty or too long text). ``code`` names the problem."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Engine(Protocol):
    """What Speaker needs from a speech engine: kokoro_onnx.Kokoro has this shape, tests pass a fake."""

    def create(self, text: str, voice: str, speed: float, lang: str) -> tuple[Any, int]: ...


def load_config(path: Path = CONFIG) -> dict[str, Any]:
    """The roles and the respellings. A missing or broken file must not stop the server: log it, use none."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.exception("could not read %s; no server voices", path)
        return {"voices": {}, "say": {}}
    return {"voices": data.get("voices") or {}, "say": data.get("say") or {}}


def tidy(text: str) -> str:
    """One line of plain text: whitespace collapsed, ends trimmed. The cache key is taken after this, so the
    same words from two boards hit the same clip."""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def respell(text: str, say: dict[str, str]) -> str:
    """Replace whole words the voice mispronounces with a spelling it reads right ("Ulag" -> "Oo-lag").
    Longest keys first, so "Sir Ragnar" wins over a plain "Ragnar". Case-sensitive: names are capitalised."""
    for word in sorted(say, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(word)}\b", say[word], text)
    return text


def lang_of(voice: str) -> str:
    """Kokoro voice ids start with the accent: b = British, a = American (the only two this board uses)."""
    return "en-gb" if voice.startswith("b") else "en-us"


def shape(samples: Any, rate: int, pitch: float, echo: float) -> tuple[Any, int]:
    """Deepen and echo a clip, for Zargon. Both are cheap and need no audio library.

    Pitch: the clip is labelled with a lower sample rate than it was made at, so it plays slower and deeper.
    The engine was asked to speak faster by the same factor (Speaker.clip), so the pace comes out as set.
    Echo: three quieter copies, delayed like reflections off stone walls, mixed in, then the peak brought
    back under full scale so it never clips.
    """
    out_rate = int(round(rate * pitch)) if pitch and pitch != 1.0 else rate
    if echo > 0:
        x = np.asarray(samples, dtype=np.float32)
        y = np.concatenate([x, np.zeros(int(0.4 * out_rate), dtype=np.float32)])
        for delay, gain in ((0.09, 0.5), (0.17, 0.3), (0.29, 0.18)):
            d = int(delay * out_rate)
            y[d:d + len(x)] += x * gain * echo
        peak = float(np.max(np.abs(y))) or 1.0
        samples = y * (0.95 / peak) if peak > 0.95 else y
    return samples, out_rate


def to_wav(samples: Any, rate: int) -> bytes:
    """Float samples in -1..1 as a 16-bit mono WAV (every browser plays it; no encoder needed)."""
    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def _kokoro(model_dir: Path) -> Engine:
    """Kokoro on onnxruntime, set up to share the machine with the board.

    onnxruntime's worker threads normally spin (busy-wait) after each run, ready for the next. Here clips come
    seconds apart, so the spinning only takes CPU from the browser drawing the 3D board; it is turned off.
    Half the cores are plenty for a voice six times faster than speech. (Found while testing, 7 Dec 2026: with
    the engine loaded in the server, the 3D smoke tests ran three times slower.) The packages are imported
    here, not at the top: they are optional, and loading them costs a second and a few hundred MB.
    """
    import os

    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    so = ort.SessionOptions()
    so.intra_op_num_threads = max(1, (os.cpu_count() or 2) // 2)
    so.inter_op_num_threads = 1
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    so.add_session_config_entry("session.inter_op.allow_spinning", "0")
    session = ort.InferenceSession(str(model_dir / MODEL_FILE), sess_options=so, providers=["CPUExecutionProvider"])
    return Kokoro.from_session(session, str(model_dir / VOICES_FILE))


class Speaker:
    """Makes and caches clips. One per server; ``clip`` is blocking (the server runs it in a worker thread).

    The engine loads on the first clip (about a second), not at server start, so a server whose board never
    talks pays nothing. One lock around the engine: clips are made one at a time, in the order asked.
    """

    def __init__(self, config: dict[str, Any] | None = None, cache_dir: Path | None = None,
                 model_dir: Path = MODEL_DIR, engine: Engine | None = None) -> None:
        self.config = config if config is not None else load_config()
        self.model_dir = model_dir
        self.cache_dir = cache_dir or (model_dir / "cache")
        self._engine = engine
        self._lock = threading.Lock()
        self._why_not: str | None = None

    def set_engine(self, engine: Engine | None) -> None:
        """Use ``engine`` from now on (tests hand in a fake one; None goes back to loading Kokoro)."""
        with self._lock:
            self._engine, self._why_not = engine, None

    def roles(self) -> list[str]:
        return sorted(self.config["voices"])

    def available(self) -> bool:
        """True when a clip can be made: an engine given (tests), or kokoro_onnx installed and its files there."""
        return self.unavailable_reason() is None

    def unavailable_reason(self) -> str | None:
        """Why the server cannot speak, in words for the log and /api/tts/status, or None when it can."""
        if self._engine is not None:
            return None
        if self._why_not:
            return self._why_not
        # Only whether it is installed: importing it pulls in onnxruntime, which waits for the first clip.
        if importlib.util.find_spec("kokoro_onnx") is None:
            return 'kokoro-onnx is not installed (pip install -e ".[voice]")'
        missing = [f for f in (MODEL_FILE, VOICES_FILE) if not (self.model_dir / f).is_file()]
        if missing:
            return f"model files missing in {self.model_dir}: {', '.join(missing)} (run scripts/get_voice.py)"
        return None

    def _load(self) -> Engine:
        """The engine, loaded once. A load failure is remembered, so every later clip fails fast."""
        if self._engine is None:
            why = self.unavailable_reason()
            if why:
                raise RuntimeError(why)
            try:
                self._engine = _kokoro(self.model_dir)
            except Exception as e:
                self._why_not = f"the voice engine failed to load: {e}"
                raise RuntimeError(self._why_not) from e
            log.info("voice engine loaded from %s", self.model_dir)
        return self._engine

    def key(self, role: str, text: str) -> str:
        """The cache file name: a hash of the role's settings, the respellings, the engine version and the text."""
        cfg = self.config["voices"][role]
        blob = json.dumps([ENGINE_VERSION, cfg, self.config["say"], text], sort_keys=True, ensure_ascii=False)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()

    def check(self, role: str, text: str) -> str:
        """The tidied text, or VoiceError saying what is wrong with the request."""
        if role not in self.config["voices"]:
            raise VoiceError("unknown-voice", f"no voice {role!r}; the voices are {', '.join(self.roles()) or 'none'}")
        text = tidy(text)
        if not text:
            raise VoiceError("empty", "give some text to speak")
        if len(text) > MAX_TEXT:
            raise VoiceError("too-long", f"at most {MAX_TEXT} characters per clip; send long text a sentence at a time")
        return text

    def clip(self, role: str, text: str) -> bytes:
        """The WAV for ``text`` in ``role``'s voice, from the cache or made now (and cached)."""
        text = self.check(role, text)
        path = self.cache_dir / f"{self.key(role, text)}.wav"
        if path.is_file():
            with contextlib.suppress(OSError):
                path.touch()               # recently heard: prune() keeps it
            return path.read_bytes()
        cfg = self.config["voices"][role]
        pitch = float(cfg.get("pitch") or 1.0)
        speed = float(cfg.get("speed") or 1.0) / pitch     # a deeper voice plays slower; speak faster to match
        with self._lock:
            engine = self._load()
            samples, rate = engine.create(respell(text, self.config["say"]), voice=str(cfg["voice"]),
                                          speed=max(0.5, min(2.0, speed)), lang=lang_of(str(cfg["voice"])))
        samples, rate = shape(samples, rate, pitch, float(cfg.get("echo") or 0.0))
        data = to_wav(samples, rate)
        self._store(path, data)
        return data

    def _store(self, path: Path, data: bytes) -> None:
        """Write a clip through a unique temp file and atomic replace, so concurrent threads requesting the same
        clip never clobber each other's temp file and a half-written clip is never served. The cache is a
        convenience: a write failure is logged, and the clip is still returned."""
        tmp_path: str | None = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp", delete=False) as f:
                tmp_path = f.name
                f.write(data)
            os.replace(tmp_path, path)
            tmp_path = None
        except OSError:
            log.exception("could not cache %s", path.name)
        finally:
            if tmp_path is not None:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_path)

    def prune(self, limit: int = CACHE_LIMIT) -> int:
        """Delete the oldest clips until the cache is under ``limit`` bytes. Returns how many went. Run at
        server start; Zargon's narration is new text every turn, so the cache would otherwise only grow."""
        try:
            files = sorted(self.cache_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime)
        except OSError:
            return 0
        total, gone = sum(p.stat().st_size for p in files), 0
        for p in files:
            if total <= limit:
                break
            total -= p.stat().st_size
            p.unlink(missing_ok=True)
            gone += 1
        return gone
