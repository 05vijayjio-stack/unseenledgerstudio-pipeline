"""Print the next script in ledger/scripts that has no upload record yet (empty if none)."""
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
want = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else ""
for s in sorted((root / "scripts").glob("*.json")):
    if want and s.stem != want:
        continue
    if want or not (root / "uploads" / f"{s.stem}.json").exists():
        print(s.stem)
        break
