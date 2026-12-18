"""Code-drawn Shorts: the free BlobbyWorld engine behind the ~1K-view winners (lighthouse, port and
starboard, wombat). Owner 2026-12-17: "We were generating videos in the past using some other free
option... use that style." No picture API, no cost: cairo drawing, Twemoji icons, Captain Gus, Kokoro voice.

render(spec, work) turns a queue script (3 narration lines + a "draw" block) into the engine's script,
renders it on the GitHub runner, and blocks the upload unless every check passes:
  - the engine's own layout check (nothing overlaps, nothing off frame or under the Shorts buttons),
  - sync.json: every picture appears when the narration says it,
  - qc.json: no black frames, loudness in range, under 60 s,
  - steady 30 fps, even frame timing, no duplicated frames, sound as long as the picture.

"draw" block (written once per script, by hand or by refill's Gemini text step):
  {"theme": "forest",                       # sky ocean desert forest night lab city snow reef
   "hook":   {"emoji": "🪲", "question": "A BEETLE THAT EXPLODES?"},
   "middle": {"painter": "g_chain", "steps": [{"emoji": "🐸", "label": "FROG GRABS"}, ...]},
   "payoff": {"emoji": "💥", "answer": "TWO TANKS MIX AND BOIL"}}
Middle painters: g_chain, g_labels, g_compare, g_stat, g_myth, g_timeline, g_scale (see codeart/topics/generic.py).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CREDIT = "Emoji graphics: Twemoji, CC BY 4.0."
OPENER = {"painter": "opener", "nocap": True, "min_dur": 4.0, "lead": 0.35,
          "lines": ["Gus Asks Why.", "Tiny questions, true answers."]}
FPS = 30


def ensure_deps() -> None:
    """The daily workflow installs only ffmpeg and Kokoro; add cairo, Twemoji rendering and the Inter font."""
    try:
        import cairo  # noqa: F401
        import cairosvg  # noqa: F401
    except ImportError:
        if shutil.which("apt-get") and shutil.which("sudo"):
            subprocess.run("sudo apt-get update -qq && sudo apt-get install -y -qq libcairo2-dev pkg-config "
                           "fontconfig >/dev/null", shell=True, check=True)
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pycairo", "cairosvg", "pillow",
                        "edge-tts", "kokoro-onnx", "numpy"], check=True)
    fonts = Path.home() / ".fonts"
    if not (fonts / "Inter-Black.otf").exists():
        fonts.mkdir(parents=True, exist_ok=True)
        for f in (HERE / "fonts").glob("*.otf"):
            shutil.copy(f, fonts / f.name)
        subprocess.run(["fc-cache", "-f"], check=False)


def sentences(line: str) -> list[str]:
    """One narration line -> caption sentences (a '...' pause stays inside its sentence)."""
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", line.strip())
    return [p for p in parts if p]


def build_script(spec: dict) -> dict:
    d = spec.get("draw")
    if not d:
        raise SystemExit("NO DRAW PLAN: this script has no 'draw' block for the code-drawn scenes")
    lines = spec["lines"]
    if len(lines) != 3:
        raise SystemExit(f"code-drawn Shorts need 3 narration lines, got {len(lines)}")
    mid = dict(d["middle"])
    painter = mid.pop("painter")
    scenes = [dict(painter="g_hook", lines=sentences(lines[0]), **d["hook"]),
              dict(OPENER),
              dict(painter=painter, lines=sentences(lines[1]), **mid),
              dict(painter="g_payoff", lines=sentences(lines[2]), **d["payoff"])]
    desc = spec.get("description", spec["title"])
    if CREDIT not in desc:
        desc = desc.rstrip() + "\n\nAnimated with code. Narration is an AI voice. " + CREDIT
    return {"id": spec.get("id", "short"), "module": "generic", "title": spec["title"], "description": desc,
            "tags": spec.get("tags", []), "sources": spec.get("sources", []), "place": None,
            "theme": d.get("theme", "sky"), "scenes": scenes}


def _probe(path: Path, stream: str, entries: str) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", stream, "-count_frames", "-show_entries",
                        entries, "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def check(out: Path, work: Path) -> None:
    problems = []
    sync = json.loads((work / "sync.json").read_text())
    if sync.get("passed") is not True:
        problems.append("pictures out of sync with the narration: " + "; ".join(map(str, sync.get("problems", [])[:3])))
    qc = json.loads((work / "qc.json").read_text())
    if qc.get("black_segments", 1) != 0:
        problems.append("black frames")
    if not qc.get("under_60s"):
        problems.append(f"too long: {qc.get('duration_s')} s")
    if not -18 <= float(qc.get("lufs", -99)) <= -10:
        problems.append(f"loudness {qc.get('lufs')} LUFS out of range")
    v = _probe(out, "v:0", "stream=r_frame_rate,avg_frame_rate")["streams"][0]
    if v["r_frame_rate"] != f"{FPS}/1" or v["avg_frame_rate"] != f"{FPS}/1":
        problems.append(f"frame rate {v['r_frame_rate']} / {v['avg_frame_rate']} (want steady {FPS})")
    pts = [float(f["pts_time"]) for f in _probe(out, "v:0", "frame=pts_time")["frames"]]
    bad = [i for i in range(1, len(pts)) if abs(pts[i] - pts[i - 1] - 1 / FPS) > 0.002]
    if bad:
        problems.append(f"uneven frame timing at {len(bad)} frames (first at {pts[bad[0]]:.2f}s)")
    a = float(_probe(out, "a:0", "stream=duration")["streams"][0]["duration"])
    if abs(a - len(pts) / FPS) > 0.1:
        problems.append(f"sound {a:.2f}s vs picture {len(pts) / FPS:.2f}s")
    md5 = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-map", "0:v", "-f", "framemd5", "-"],
                         capture_output=True, text=True, check=True).stdout
    hashes = [ln.rsplit(",", 1)[1].strip() for ln in md5.splitlines() if ln and not ln.startswith("#")]
    dups = [i for i in range(1, len(hashes)) if hashes[i] == hashes[i - 1]]
    if dups:
        problems.append(f"{len(dups)} duplicated frames (first at {dups[0] / FPS:.2f}s): motion stops or stutters")
    if problems:
        raise SystemExit("CODE-DRAWN SHORT FAILED ITS CHECKS - not uploading:\n  " + "\n  ".join(problems))
    print(f"code-drawn checks: ok ({len(pts)} frames at {FPS} fps, in sync, no black or duplicate frames)")


def render(spec: dict, work: Path) -> Path:
    ensure_deps()
    script = build_script(spec)
    spec["description"] = script["description"]
    work.mkdir(parents=True, exist_ok=True)
    sp = work / "code_script.json"
    sp.write_text(json.dumps(script, indent=1, ensure_ascii=False))
    out_dir = work / "code"
    subprocess.run([sys.executable, str(HERE / "make_short.py"), str(sp), "--out", str(out_dir)],
                   check=True, env=dict(os.environ, PYTHONPATH=str(HERE)))
    out = out_dir / f"{script['id']}.mp4"
    check(out, out_dir)
    return out


if __name__ == "__main__":   # local test: python codeart/run.py topics/queue/01-bombardier-beetle.json out/test
    s = json.loads(Path(sys.argv[1]).read_text())
    s.setdefault("id", Path(sys.argv[1]).stem.split("-", 1)[1])
    print(render(s, Path(sys.argv[2] if len(sys.argv) > 2 else "out/test")))
