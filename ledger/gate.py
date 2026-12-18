"""Fail the build unless the render passed every quality check (Shorts length, loudness, no black frames,
steady 30 fps with even timing, audio and video the same length, no swoosh sound, every amount spoken
as words: "a dollar fifty", never "one point five zero")."""
import json
import re
import subprocess
import sys
from pathlib import Path

d = Path(sys.argv[1])
vid = next(d.glob("*.mp4"))
q = json.loads((d / "qc.json").read_text())
problems = []
if not q.get("under_60s"):
    problems.append(f"too long: {q.get('duration_s')} s")
if not -18 <= q.get("lufs", 0) <= -10:
    problems.append(f"loudness {q.get('lufs')} LUFS")
if q.get("true_peak_db", 0) > -1.0:
    problems.append(f"true peak {q.get('true_peak_db')} dB")
if q.get("black_segments"):
    problems.append("black frames")
pts = [float(x) for x in subprocess.run(
    ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(vid)],
    capture_output=True, text=True, check=True).stdout.split() if x]
pts.sort()
gaps = {round(b - a, 3) for a, b in zip(pts, pts[1:])}
if gaps != {0.033}:
    problems.append(f"uneven frame timing {sorted(gaps)[:5]}")
durs = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=duration", "-of", "csv=p=0", str(vid)],
                      capture_output=True, text=True, check=True).stdout.split()
durs = [float(x) for x in durs if x]
if len(durs) != 2 or abs(durs[0] - durs[1]) > 0.1:
    problems.append(f"audio and video lengths differ {durs}")
sfx_file, spoken_file = d / "sfx.json", d / "spoken.json"
if not sfx_file.exists() or not spoken_file.exists():
    problems.append("missing sfx.json or spoken.json")
else:
    swoosh = [n for n in json.loads(sfx_file.read_text()) if n in ("whoosh", "swoosh", "paint")]
    if swoosh:
        problems.append(f"swoosh sound in the mix {swoosh}")
    for line in json.loads(spoken_file.read_text()):
        if "$" in line or re.search(r"\d\.\d", line):
            problems.append(f"amount not spoken as words: {line!r}")
sync_file = d / "sync.json"
if not sync_file.exists() or not json.loads(sync_file.read_text()).get("passed"):
    problems.append("rule 23 sync failed: a visual shows before (or without) its words")
print(json.dumps(q, indent=1))
if problems:
    print("QUALITY GATE FAILED:", "; ".join(problems))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import skip                                      # set it aside so tomorrow's run moves on (ledger/skip.py)
    skip.mark(vid.stem, "quality gate: " + "; ".join(problems))
    sys.exit(1)
print("quality gate passed")
