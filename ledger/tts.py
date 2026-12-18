"""Natural-sounding narration, free.

Main voice: Kokoro-82M (open model, Apache-2.0 licence, commercial use allowed), run on
the CPU with kokoro-onnx. The model files (about 340 MB) are downloaded once and cached.
Fallback: edge-tts (Microsoft's free online neural voices; unofficial, so only a fallback).
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import urllib.request
from pathlib import Path

import numpy as np

SR = 24000
MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")
# af_heart is Kokoro's most natural voice (grade A in its own voice list; the US male voices are C+). Speed 1.0:
# the old 1.12 sounded rushed. (Owner asked for a more natural voice, Dec 2 2026.)
# A one-off owner batch can set the narrator in channel/batch_settings.json ("tts", "voice", "edge_voice", "speed");
# env vars still win. Dec 2 2026: Gus is a man, so new Shorts get the most natural male voice a sample test picks.
def _settings() -> dict:
    import json
    f = Path(__file__).resolve().parents[1] / "channel" / "batch_settings.json"
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        return {}


_ST = _settings()
ENGINE = os.environ.get("SHORTS_TTS", _ST.get("tts", "kokoro"))
VOICE = os.environ.get("SHORTS_VOICE", _ST.get("voice", "af_heart"))
SPEED = float(os.environ.get("SHORTS_SPEED", _ST.get("speed", 1.0)))
EDGE_VOICE = os.environ.get("SHORTS_EDGE_VOICE", _ST.get("edge_voice", "en-US-AndrewNeural"))

_kokoro = None


def model_dir() -> Path:
    d = Path(os.environ.get("KOKORO_DIR", Path.home() / ".cache" / "kokoro"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ensure_model() -> Path:
    d = model_dir()
    for name in MODEL_FILES:
        p = d / name
        if not p.exists() or p.stat().st_size < 1_000_000:
            print(f"downloading {name}", flush=True)
            urllib.request.urlretrieve(MODEL_URL + name, p)
    return d


def _get_kokoro():
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro
        d = _ensure_model()
        _kokoro = Kokoro(str(d / MODEL_FILES[0]), str(d / MODEL_FILES[1]))
    return _kokoro


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text.strip())
    return [p.strip() for p in parts if p.strip()]


def speakable(text: str) -> str:
    """Small fixes so numbers and symbols are read the way a person would say them."""
    t = text.replace("%", " percent").replace("&", " and ").replace("~", "about ")
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    t = t.replace("km", " kilometers") if re.search(r"\d\s?km\b", t) else t
    return re.sub(r"\s+", " ", t).strip()


def _trim(a: np.ndarray) -> np.ndarray:
    nz = np.nonzero(np.abs(a) > 0.008)[0]
    return a[max(0, nz[0] - 600): nz[-1] + 1800] if len(nz) else a


EDGE_FOR = {"af": "en-US-AvaNeural", "am": "en-US-AndrewNeural", "bf": "en-GB-SoniaNeural", "bm": "en-GB-RyanNeural"}


def _edge(text: str, voice: str | None = None) -> np.ndarray:
    return _edge_named(text, EDGE_FOR.get((voice or "")[:2], EDGE_VOICE) if voice else EDGE_VOICE)


def _edge_named(text: str, ev: str) -> np.ndarray:
    import tempfile
    import edge_tts
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
        path = f.name
    asyncio.run(edge_tts.Communicate(text, ev, rate="-3%").save(path))
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    os.unlink(path)
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


def say(text: str, voice: str | None = None, speed: float | None = None, engine: str | None = None) -> np.ndarray:
    """One sentence -> mono float32 audio at 24 kHz. voice: a Kokoro voice for a cast member (default narrator),
    or with engine="edge" an edge-tts voice name (a per-Short narrator test)."""
    t = speakable(text)
    if engine == "edge" and voice:
        return _trim(_edge_named(t, voice))
    engine = engine or os.environ.get("SHORTS_TTS", ENGINE)
    if engine == "silent":                         # only for checking pictures offline
        return np.zeros(int(SR * (0.3 + 0.33 * len(t.split()))), np.float32)
    if engine == "kokoro":
        try:
            v = voice or VOICE
            a, sr = _get_kokoro().create(t, voice=v, speed=speed or SPEED, lang="en-gb" if v[:1] == "b" else "en-us")
            a = np.asarray(a, np.float32)
            if sr != SR:
                a = np.interp(np.linspace(0, len(a), int(len(a) * SR / sr), endpoint=False),
                              np.arange(len(a)), a).astype(np.float32)
            return _trim(a)
        except Exception as e:                     # model download or runtime problem
            print(f"kokoro failed ({e}); using edge-tts", flush=True)
    return _trim(_edge(t, voice))
