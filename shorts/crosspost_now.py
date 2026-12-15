"""Cross-post an existing Short everywhere without re-uploading to YouTube.
Reads inbox/crosspost.json {video_id,title,file} + the mp4 beside it."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
os.environ["CROSSPOST_ENABLED"] = "1"
from crosspost import main
root = Path(__file__).resolve().parents[1]
spec = json.loads((root / "inbox" / "crosspost.json").read_text())
rec = root / "inbox" / "crosspost_record.json"
rec.write_text(json.dumps({"video_id": spec["video_id"], "title": spec["title"], "privacy": "public"}))
raise SystemExit(main([str(root / "inbox" / spec["file"]), str(rec)]))
