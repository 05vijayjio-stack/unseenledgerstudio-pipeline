"""Print the next script in ledger/scripts that has no upload record yet, or whose live video the owner asked
to replace with a corrected one (ledger/replace.json). Empty if none."""
import contextlib
import json
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
# Runs queue one after another, but each checks out the commit that started it. Pull first so a run that
# waited sees the upload record the run before it pushed, and never posts the same Short twice.
subprocess.run(["git", "pull", "-q", "--ff-only"], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
want = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else ""
repl = json.loads((root / "replace.json").read_text()) if (root / "replace.json").exists() else {}


def pending(stem: str) -> bool:
    if (root / "failed" / f"{stem}.json").exists():       # set aside by ledger/skip.py
        return False
    rec = root / "uploads" / f"{stem}.json"
    if not rec.exists():
        return True
    return stem in repl and json.loads(rec.read_text()).get("video_id") == repl[stem]["old"]


def repeats(s: Path) -> bool:
    """Before anything is rendered: does a posted or live video already tell this story? (owner 2026-12-18)"""
    sys.path.insert(0, str(root))
    import dupes
    import skip
    old = [repl[s.stem]["old"]] if s.stem in repl else []
    title = json.loads(s.read_text()).get("title", "")
    hit = dupes.duplicate_of(title, dupes.taken(exclude_stem=s.stem, exclude_ids=dupes.cleaned_ids() | set(old),
                                                queued=False), stem=s.stem)
    if hit:
        with contextlib.redirect_stdout(sys.stderr):
            skip.mark(s.stem, f'duplicate: already {hit["where"]} as {hit["id"]} ("{hit["title"]}")')
        return True
    return False


for s in sorted((root / "scripts").glob("*.json")):
    if want and s.stem != want:
        continue
    if want or (pending(s.stem) and not repeats(s)):
        print(s.stem)
        break
