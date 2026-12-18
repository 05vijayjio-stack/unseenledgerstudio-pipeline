"""Render one Short from a script JSON: narration, animation, captions, sound effects, QC. No background music
(owner's rule, Dec 2 2026: Shorts carry narration and sound effects only).

usage: python shorts/make_short.py channel/scripts/s001_lighthouses.json --out out/s001 [--stills 1.0,5.2]
Everything is free and runs on a plain CPU (GitHub Actions ubuntu-latest).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
import wave
from multiprocessing import Pool
from pathlib import Path

import cairo
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from draw import H, W, caption  # noqa: E402
from scenes import PAINTERS, SceneTime  # noqa: E402
import tts  # noqa: E402
import geo  # noqa: E402
import importlib  # noqa: E402

PAINTERS = dict(PAINTERS, locator=geo.locator)


def load_topic(script: dict) -> None:
    """A Short's own scenes live in shorts/topics/<script["module"]>.py (PAINTERS dict)."""
    if script.get("module"):
        mod = importlib.import_module(f"topics.{script['module']}")
        PAINTERS.update(mod.PAINTERS)
        if hasattr(mod, "prepare"):        # optional: validate the script, fill scene defaults, fetch assets
            mod.prepare(script)

FPS = 30
SR = tts.SR


# ------------------------------------------------------------------ narration + timeline

END_PUNCT = (".", "!", "?", "...", "\u2026", ":")


def utterances(lines: list[str]) -> list[list[int]]:
    """Group a scene's caption lines into whole sentences, so each sentence is spoken in one go (one natural
    rise and fall) instead of line by line with a robotic drop at every caption break."""
    groups, cur = [], []
    for i, line in enumerate(lines):
        cur.append(i)
        if line.rstrip().rstrip("\"')").endswith(END_PUNCT):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def pause_after(text: str) -> float:
    """A person's pause: longer after a question or a full stop than after a colon or a cut-off line."""
    t = text.rstrip().rstrip("\"')")
    if t.endswith("?"):
        return 0.42
    if t.endswith(("!", ".", "\u2026")):
        return 0.30
    return 0.16


def narrate(script: dict, cache: Path, spoken_log: list | None = None):
    cache.mkdir(parents=True, exist_ok=True)
    scenes, pieces, t = [], [], 0.0
    nar = script.get("narrator") or {}             # per-Short narrator (voice test); default is the channel voice
    n_engine, n_voice = nar.get("tts"), nar.get("voice")
    for sc in script["scenes"]:
        lead, tail = sc.get("lead", 0.10), sc.get("tail", 0.22)
        start, cur = t, lead
        starts, durs = [0.0] * len(sc["lines"]), [0.0] * len(sc["lines"])
        last_pause = 0.0
        for grp in utterances(sc["lines"]):
            text = " ".join(sc["lines"][i].strip() for i in grp)
            said = tts.speakable(text)
            if tts.speech_problems(said):
                raise SystemExit(f"speech check: {tts.speech_problems(said)} in {said!r}")
            if spoken_log is not None:
                spoken_log.append(said)
            key = hashlib.sha1(f"{n_voice or tts.VOICE}|{n_engine}|{tts.EDGE_VOICE}|{tts.SPEED}|{os.environ.get("SHORTS_TTS", tts.ENGINE)}|{said}".encode()).hexdigest()[:16]
            f = cache / f"{key}.npy"
            if f.exists():
                a = np.load(f)
            else:
                a = tts.say(text, voice=n_voice, engine=n_engine) if n_voice else tts.say(text)
                np.save(f, a)
            d = len(a) / SR
            pieces.append((start + cur, a))
            weights = [len(sc["lines"][i]) + 4 for i in grp]          # time inside a sentence, shared by letters
            off = cur
            for i, w in zip(grp, weights):
                starts[i], durs[i] = off, d * w / sum(weights)
                off += durs[i]
            last_pause = pause_after(text)
            cur += d + last_pause
        spoken = cur - last_pause + tail
        # min_dur holds a card or map on screen, but with no music bed any padding is dead air: allow at most
        # 0.6 s of it, so no silence ever reaches 1 s (code QC fails a gap over 1 s)
        dur = max(spoken, min(sc.get("min_dur", 0.0), spoken + 0.6))
        scenes.append({**sc, "start": start, "dur": dur, "sstart": starts, "sdur": durs})
        t += dur
    total = t
    voice = np.zeros(int(total * SR) + SR, np.float32)
    for st, a in pieces:
        i = int(st * SR)
        voice[i:i + len(a)] += a
    return scenes, total, voice


def talk_envelope(voice: np.ndarray, n_frames: int) -> np.ndarray:
    hop = SR // FPS
    env = np.array([np.sqrt(np.mean(voice[i * hop:(i + 1) * hop] ** 2) + 1e-12) for i in range(n_frames)])
    ref = np.percentile(env[env > 1e-3], 90) if np.any(env > 1e-3) else 1.0
    env = np.clip(env / ref, 0, 1)
    out = np.copy(env)
    for i in range(1, len(out)):                    # quick open, slower close: reads as speech
        out[i] = max(env[i], out[i - 1] * 0.55)
    return out


def caption_chunks(scenes: list) -> list:
    """Split every line into 1-3 word chunks, timed by letters within the line's audio."""
    chunks = []
    for sc in scenes:
        if sc.get("nocap"):
            continue
        hi = tuple(w.lower() for w in sc.get("hi", ()))
        for line, s0, d in zip(sc["lines"], sc["sstart"], sc["sdur"]):
            words = line.split()
            groups, g = [], []
            for w in words:
                if g and len(" ".join(g + [w])) > 18:       # keep chunks short enough for full-size captions
                    groups.append(g)
                    g = []
                g.append(w)
                if len(g) == 3 or w.endswith((",", ".", "?", "!", ":")) or (len(g) >= 2 and len(" ".join(g)) > 14):
                    groups.append(g)
                    g = []
            if g:
                groups.append(g)
            total = sum(len(" ".join(x)) + 2 for x in groups)
            t = sc["start"] + s0
            for x in groups:
                dt = d * (len(" ".join(x)) + 2) / total
                chunks.append({"t0": t, "t1": t + dt, "words": x, "hi": hi, "y": sc.get("cap_y", 0.66),
                               "end": sc["start"] + sc["dur"]})
                t += dt
    # hold each chunk until the next one starts (no flicker in short gaps)
    for a, b in zip(chunks, chunks[1:]):
        if 0 < b["t0"] - a["t1"] < 0.45:
            a["t1"] = b["t0"]
    for ch in chunks:                                # a caption never runs over a cut
        ch["t1"] = min(ch["t1"], ch["end"] - 1 / FPS)
    return chunks


# ------------------------------------------------------------------ frames

_G = {}


class SafeContext(cairo.Context):
    """A pop-in scale of exactly 0 makes cairo's matrix non-invertible and kills the render; clamp it."""

    def scale(self, sx, sy):
        sx = sx if abs(sx) > 1e-4 else (1e-4 if sx >= 0 else -1e-4)
        sy = sy if abs(sy) > 1e-4 else (1e-4 if sy >= 0 else -1e-4)
        super().scale(sx, sy)


def _init(scenes, chunks, env, script=None):
    _G.update(scenes=scenes, chunks=chunks, env=env)
    if script is not None:        # worker processes may start fresh (forkserver/spawn), so load the topic here too
        load_topic(script)


def render_frame(i: int):
    T = i / FPS
    scenes = _G["scenes"]
    k = 0
    while k + 1 < len(scenes) and T >= scenes[k + 1]["start"]:
        k += 1
    sc = scenes[k]
    t = T - sc["start"]
    sent = 0
    while sent + 1 < len(sc["sstart"]) and t >= sc["sstart"][sent + 1]:
        sent += 1
    s0, sd = sc["sstart"][sent], sc["sdur"][sent]
    env = _G["env"]
    st = SceneTime(t=t, dur=sc["dur"], sent=sent, sp=min(1, max(0, (t - s0) / max(sd, 0.1))), sstart=sc["sstart"],
                   talk=float(env[min(i, len(env) - 1)]), T=T, sc=sc)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    c = SafeContext(surf)
    c.set_antialias(cairo.ANTIALIAS_BEST)
    PAINTERS[sc["painter"]](c, st)
    for ch in _G["chunks"]:
        if ch["t0"] <= T < ch["t1"]:
            caption(c, ch["words"], H * ch["y"], pop=(T - ch["t0"]) / 0.16, hi=ch["hi"])
            break
    surf.flush()
    cues = [(sc["start"] + ct, name) for ct, name in st.cues]
    return bytes(surf.get_data()), cues


def still(i, path):
    data, _ = render_frame(i)
    surf = cairo.ImageSurface.create_for_data(bytearray(data), cairo.FORMAT_ARGB32, W, H)
    surf.write_to_png(str(path))


# ------------------------------------------------------------------ sound

def _env(n, a, d):
    x = np.arange(n) / SR
    return np.minimum(1, x / max(a, 1e-4)) * np.exp(-x / d)


NO_SFX = {"whoosh", "swoosh", "paint"}           # owner 2026-12-18: "the swoosh sound should be stopped"


def sfx(name: str, rng) -> np.ndarray:
    if name.startswith("bell"):
        f = (988, 784, 659)[int(name[-1]) % 3]
        n = int(SR * 1.6)
        x = np.arange(n) / SR
        s = sum(amp * np.sin(2 * np.pi * f * m * x) * np.exp(-x / (0.9 / m)) for m, amp in ((1, 1), (2.76, .35), (5.4, .12)))
        return 0.22 * s * np.minimum(1, x / 0.004)
    if name == "pop":
        n = int(SR * 0.09)
        x = np.arange(n) / SR
        return 0.25 * np.sin(2 * np.pi * (500 * x + 5000 * x * x)) * _env(n, 0.003, 0.03)
    if name in NO_SFX:
        raise ValueError(f"{name} sound is switched off for good (owner, 2026-12-18)")
    if name in ("paint", "whoosh"):
        n = int(SR * (0.30 if name == "paint" else 0.42))
        noise = rng.standard_normal(n).astype(np.float32)
        out, y, x = np.zeros(n, np.float32), 0.0, np.linspace(0, 1, n)
        alpha = 0.04 + 0.5 * x if name == "whoosh" else 0.6 - 0.3 * x
        for j in range(n):
            y += alpha[j] * (noise[j] - y)
            out[j] = y
        shape = np.sin(np.pi * x) ** (1.5 if name == "whoosh" else 0.6)
        return (0.30 if name == "whoosh" else 0.20) * out * shape
    if name == "sting":                              # channel sting: quick rising arpeggio + bell
        out = np.zeros(int(SR * 1.4), np.float32)
        for j, f in enumerate((523, 659, 784, 1047)):
            n = int(SR * 0.9)
            x = np.arange(n) / SR
            tone = (np.sin(2 * np.pi * f * x) + 0.3 * np.sin(4 * np.pi * f * x)) * _env(n, 0.004, 0.25)
            i0 = int(j * 0.09 * SR)
            out[i0:i0 + n] += 0.16 * tone[:len(out) - i0]
        return out + np.pad(sfx("bell0", rng), (int(0.36 * SR), 0))[:len(out)] * 0.8
    if name == "bubble":
        out = np.zeros(int(SR * 0.5), np.float32)
        for j in range(5):
            n = int(SR * 0.06)
            x = np.arange(n) / SR
            f = 300 + 180 * rng.random()
            b = np.sin(2 * np.pi * (f * x + 2500 * x * x)) * _env(n, 0.002, 0.02)
            i0 = int((0.05 + j * 0.08 + 0.03 * rng.random()) * SR)
            out[i0:i0 + n] += 0.12 * b
        return out
    if name == "slap":
        n = int(SR * 0.25)
        x = np.arange(n) / SR
        return 0.35 * (np.sin(2 * np.pi * 120 * x) * _env(n, 0.002, 0.05) + 0.4 * rng.standard_normal(n) * _env(n, 0.001, 0.01))
    return np.zeros(1, np.float32)


def sea_bed(total: float, rng) -> np.ndarray:
    n = int(total * SR) + SR
    noise = rng.standard_normal(n).astype(np.float32)
    # one-pole low-pass via cumulative trick (fast): filter in blocks
    k = 0.02
    b = np.empty(n, np.float32)
    y = 0.0
    step = 4096
    for s in range(0, n, step):
        seg = noise[s:s + step]
        out = np.empty_like(seg)
        for j in range(len(seg)):
            y += k * (seg[j] - y)
            out[j] = y
        b[s:s + step] = out
    swell = 0.6 + 0.4 * np.sin(2 * np.pi * np.arange(n) / SR / 6.5) ** 2
    return 0.9 * b * swell


def write_wav(path: Path, a: np.ndarray, sr=SR):
    a = np.clip(a, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((a * 32767).astype(np.int16).tobytes())


SEA_SCENES = ("hook", "deck", "codes", "chart", "day", "paint", "gag", "wrap")   # s001's outdoor scenes


def mix(voice, total, scenes, cues, out: Path) -> Path:
    rng = np.random.default_rng(7)
    n = len(voice)
    sea = sea_bed(total, rng)[:n]
    # sea is loud only in outdoor scenes
    seag = np.zeros(n, np.float32)
    for sc in scenes:
        g = sc.get("sea", 1.0 if sc["painter"] in SEA_SCENES else 0.0)
        seag[int(sc["start"] * SR):int((sc["start"] + sc["dur"]) * SR)] = g
    seag = np.convolve(seag, np.ones(SR // 4) / (SR // 4), mode="same")
    fx = np.zeros(n, np.float32)
    seen = {}
    cues[:] = [c for c in cues if c[1] not in NO_SFX]  # no swoosh on scene changes or reveals
    for at, name in sorted(cues):
        if name in seen and at - seen[name] < 0.12:
            continue
        seen[name] = at
        s = sfx(name, rng)
        i = max(0, int(at * SR))
        seg = fx[i:i + len(s)]
        seg += s[:len(seg)].astype(np.float32)
    (out / "sfx.json").write_text(json.dumps(sorted({n for _, n in cues})))
    total_mix = voice * 1.0 + sea * 0.10 * seag + fx      # no music bed (owner's rule)
    raw = out / "mix_raw.wav"
    write_wav(raw, total_mix / max(1e-6, np.max(np.abs(total_mix))) * 0.9)
    # two-pass loudness normalisation to -14 LUFS, true peak -1.5 dB
    p1 = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(raw), "-af",
                         "loudnorm=I=-13.5:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                        capture_output=True, text=True).stderr
    m = json.loads(p1[p1.rindex("{"):p1.rindex("}") + 1])
    final = out / "mix.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af",
                    f"loudnorm=I=-13.5:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
                    f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:"
                    "linear=true,alimiter=limit=0.79:level=false", "-ar", "48000", str(final)], check=True)
    return final


# ------------------------------------------------------------------ QC

def qc(video: Path, out: Path, total: float) -> dict:
    r = {}
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    summ = p[p.rfind("Summary:"):]
    for key, tag in (("lufs", "I:"), ("true_peak_db", "Peak:")):
        try:
            r[key] = float(summ.split(tag)[1].split()[0])
        except Exception:
            r[key] = None
    b = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-vf", "blackdetect=d=0.3:pic_th=0.97",
                        "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
    r["black_segments"] = b.count("black_start")
    pr = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,codec_name",
                         "-of", "json", str(video)], capture_output=True, text=True).stdout
    r["probe"] = json.loads(pr)
    r["duration_s"] = round(total, 2)
    r["under_60s"] = total < 60.0
    sheet = out / "contact_sheet.jpg"
    step = max(1.0, total / 30)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf",
                    f"fps=1/{step:.3f},scale=216:384,tile=6x5", "-frames:v", "1", "-q:v", "3", str(sheet)], check=True)
    return r


# ------------------------------------------------------------------ main

def sync_pass(scenes, chunks, env, script, n_frames) -> dict:
    """Rule 23: draw one frame of every scene in this process so each painter records when its on-screen texts
    appear and when the narration says them (topics.generic.cue). sync.check() turns that into pass/fail;
    review and one_short refuse to upload a Short whose sync.json did not pass."""
    import sync
    for k, sc in enumerate(scenes):
        sc["_k"] = k
    try:
        gen = importlib.import_module("topics.generic")
    except Exception:
        return {"passed": True, "problems": [], "checked": 0, "note": "no generic painters"}
    gen.SYNC_LOG.clear()
    _init(scenes, chunks, env, script)
    for sc in scenes:
        if sc["painter"] in sync.TIMED_PAINTERS:
            render_frame(min(n_frames - 1, int(sc["start"] * FPS) + 1))
    rep = sync.check(gen.SYNC_LOG)
    rep["records"] = list(gen.SYNC_LOG)
    return rep


def location_gate(script: dict) -> None:
    """VIDEO_RULES.md rule 21: a Short about a place names it in the first seconds of the story and shows it
    on a locator map. Scripts declare it: "place": {"name": "North Carolina", "spoken": "Outer Banks of North
    Carolina"}. Refuse to render when the spoken name isn't in the hook or the first scene after the opener,
    or no scene is a locator map. "place": null states the Short isn't about a place."""
    if "place" not in script:
        raise SystemExit('rule 21: script needs "place" (or "place": null when no place is involved)')
    pl = script["place"]
    if pl is None:
        return
    story = [s for s in script["scenes"] if s["painter"] != "opener"]
    early = " ".join(" ".join(s.get("lines", [])) for s in story[:2]).lower()
    if pl["spoken"].lower() not in early:
        raise SystemExit(f'rule 21: say "{pl["spoken"]}" in the hook or the first scene after the opener')
    if not any(s.get("locator") for s in script["scenes"][:4]):
        raise SystemExit("rule 21: one of the first scenes must be a locator map (\"locator\": true)")
    if pl["name"].lower() not in script["title"].lower():
        print(f'rule 21 note: "{pl["name"]}" is not in the title; put it there wherever it fits', flush=True)


def ensure_fonts():
    """Install the bundled Inter fonts for fontconfig before anything is drawn. Without them cairo silently
    falls back to a wider font, so text overflows its boxes (first Actions run, 2026-12-18)."""
    import shutil
    here = Path(__file__).resolve().parent / "fonts"
    dest = Path.home() / ".fonts"
    if not all((dest / f.name).exists() for f in here.glob("*.otf")):
        dest.mkdir(parents=True, exist_ok=True)
        for f in here.glob("*.otf"):
            shutil.copy(f, dest / f.name)
        subprocess.run(["fc-cache", "-f"], check=False)
    got = subprocess.run(["fc-match", "Inter:weight=black"], capture_output=True, text=True).stdout
    if "Inter" not in got:
        raise SystemExit(f"Inter font not available to cairo (fc-match gave {got.strip()!r})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("--out", default="out/short")
    ap.add_argument("--stills", default="")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--layout-check", action="store_true",
                    help="no audio or video: silent timing, draw every 3rd frame, exit 3 with the first layout problem")
    a = ap.parse_args()
    ensure_fonts()
    if a.layout_check:
        os.environ["SHORTS_TTS"] = "silent"
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    script = json.loads(Path(a.script).read_text())
    location_gate(script)
    load_topic(script)
    t0 = time.time()
    spoken = []
    scenes, total, voice = narrate(script, out / "tts_cache", spoken)
    (out / "spoken.json").write_text(json.dumps(spoken, indent=1))
    n_frames = int(math.ceil(total * FPS))
    env = talk_envelope(voice, n_frames)
    chunks = caption_chunks(scenes)
    print(f"narration done: {total:.1f}s, {n_frames} frames ({time.time() - t0:.0f}s)", flush=True)
    sync_report = sync_pass(scenes, chunks, env, script, n_frames)
    (out / "sync.json").write_text(json.dumps(sync_report, indent=1))
    print(f"rule 23 sync: {'passed' if sync_report['passed'] else 'FAILED'} {sync_report['problems'][:3]}", flush=True)
    timeline = [{"painter": s["painter"], "start": round(s["start"], 2), "dur": round(s["dur"], 2),
                 "lines": s["lines"]} for s in scenes]
    (out / "timeline.json").write_text(json.dumps(timeline, indent=1))
    if a.layout_check:
        from layout import LayoutError
        _init(scenes, chunks, env, script)
        for i in range(0, n_frames, 3):
            try:
                render_frame(i)
            except LayoutError as e:
                print(f"LAYOUT PROBLEM: {e}", flush=True)
                sys.exit(3)
        print("layout check passed", flush=True)
        return
    if a.stills:
        _init(scenes, chunks, env)
        for tt in a.stills.split(","):
            still(int(float(tt) * FPS), out / f"still_{float(tt):05.1f}.png")
        print("stills written", flush=True)
        return
    vid = out / "video_only.mp4"
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                            "-pix_fmt", "yuv420p", str(vid)], stdin=subprocess.PIPE)
    cues = []
    with Pool(a.workers, initializer=_init, initargs=(scenes, chunks, env, script)) as pool:
        for i, (data, cc) in enumerate(pool.imap(render_frame, range(n_frames), chunksize=6)):
            enc.stdin.write(data)
            cues.extend(cc)
            if i % 150 == 0:
                print(f"frame {i}/{n_frames} ({time.time() - t0:.0f}s)", flush=True)
    enc.stdin.close()
    enc.wait()
    audio = mix(voice, total, scenes, cues, out)
    final = out / f"{script['id']}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(vid), "-i", str(audio), "-c:v", "copy", "-c:a", "aac",
                    "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(final)], check=True)
    report = qc(final, out, total)
    report["render_seconds"] = round(time.time() - t0)
    (out / "qc.json").write_text(json.dumps(report, indent=1))
    meta = {k: script[k] for k in ("id", "title", "description", "tags", "sources")}
    meta.update(made_for_kids=False, privacy="private", altered_or_synthetic=True, place=script.get("place"))
    (out / "metadata.json").write_text(json.dumps(meta, indent=1))
    for f in ("mix_raw.wav", "video_only.mp4"):
        (out / f).unlink(missing_ok=True)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise
    except BaseException as e:                       # a script that cannot render is set aside (ledger/skip.py)
        if isinstance(e, SystemExit) and not e.code:
            raise
        if "--layout-check" not in sys.argv and "--stills" not in sys.argv:
            import skip
            skip.mark(Path(sys.argv[1]).stem, f"render: {type(e).__name__}: {e}")
        raise
