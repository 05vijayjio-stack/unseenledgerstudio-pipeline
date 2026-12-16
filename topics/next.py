"""Pick today's Short from topics/queue/ and write topics/NEXT.json for Muse.
Muse reads NEXT.json, draws one scene per entry in 'scenes' (scene_prompt says what to
show, matching that narration line), then pushes the scene files plus NEXT.json copied to
inbox/latest.json. The daily run then narrates, stitches, uploads and schedules it."""
import datetime as dt, json
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
today = dt.datetime.now(ZoneInfo("America/New_York")).date().isoformat()
done = {p.stem[5:] for p in (ROOT / "inbox").glob("done-*.json")}
queue = sorted((ROOT / "topics" / "queue").glob("*.json"))
pick = next((q for q in queue if q.name[:10] >= today and q.name[:10] not in done), None)
if pick is None:
    raise SystemExit("topic queue is empty: add scripts to topics/queue/")
spec = json.loads(pick.read_text())
for sc, line in zip(spec["scenes"], spec["lines"]):
    sc["scene_prompt"] = (f"Gus Asks Why cartoon style, same Gus face every scene, 9:16 vertical, "
                          f"bright pastel, clear motion. Show exactly this: {line} No text in the picture.")
(ROOT / "topics" / "NEXT.json").write_text(json.dumps(spec, indent=1))
print(f"NEXT = {pick.name}")
