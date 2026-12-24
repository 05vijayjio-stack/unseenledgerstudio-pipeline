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


def order(stems: list[str]) -> list[str]:
    """Posting order (ledger/rank.py): a script the owner asked to replace first, then winning story types sooner,
    losing ones last, no type twice in a row when another waits. Types set aside by the ranking wait while 10+
    others are queued. Falls back to plain id order if the ranking can't be read."""
    try:
        sys.path.insert(0, str(root))
        import rank
        aside = rank.set_aside()
        live = [s for s in stems if s not in aside] or stems
        first = [s for s in live if s in repl]
        rest = [s for s in live if s not in repl]
        recent, out = rank.recent_types(), []
        while rest:
            nxt = rank.pick(rest, recent)
            out.append(nxt)
            rest.remove(nxt)
            recent = (recent + [rank.type_of(nxt)])[-2:]
        import experiments                               # best match to the planned test/best arms first
        import quality                                   # a script graded under the pass mark posts last
        return first + experiments.prefer(quality.last_if_weak(out))
    except Exception as e:                               # noqa: BLE001 - never block the day's Short
        print(f"ranking order skipped: {e}", file=sys.stderr)
        return stems


scripts = {s.stem: s for s in sorted((root / "scripts").glob("*.json"))}
if want:
    if want in scripts:
        print(want)
else:
    for stem in order([st for st in scripts if pending(st)]):
        if not repeats(scripts[stem]):
            try:   # the planned voice (ledger/experiments.py) becomes this Short's narrator
                nxt = json.loads((root / "uploads" / "_experiment_next.json").read_text())
                s = json.loads(scripts[stem].read_text())
                if nxt.get("voice") and (s.get("narrator") or {}).get("voice") != nxt["voice"]:
                    s["narrator"] = {"tts": "kokoro", "voice": nxt["voice"]}
                    scripts[stem].write_text(json.dumps(s, indent=1, ensure_ascii=False) + "\n")
            except (OSError, ValueError):
                pass
            print(stem)
            break
