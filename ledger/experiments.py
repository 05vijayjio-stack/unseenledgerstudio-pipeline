"""Self-testing for Unseen Ledger: every factor that could move views is tested on its own, automatically, at $0.

Runs inside the daily GitHub Actions build (called from ledger/refill.py after the day's upload), no Claude.

Factors, each with its arms:
  slot    the time a Short goes public (US Eastern): 08:00 / 12:00 / 17:00   (chosen; the 5 AM build schedules it)
  length  short <=90 / medium 91-115 / long >115 spoken words   (observed: ledger/tighten.py makes new ones short)
  hook    number first / question / statement                     (the first line)
  title   why / how / "secretly" reveal / number / other          (the title's pattern)
  type    the story type from ledger/rank.py (pricing psychology, hidden money maker, ...)
  voice   af_heart / af_bella      (Kokoro's two A-grade voices; set as the script's "narrator" when it is picked)

Score of a posted Short = ledger/rank.py's score: views vs Shorts posted within 4 days x % watched vs the channel
median (1 until the analytics key allows it), public Shorts at least 2 days old.

After each upload, for the next Short:
  - exploit: each factor gets its best arm (highest median score, 2+ Shorts); with none tested yet, today's style.
  - test (every 5th Short): one factor at a time, rotating, gets its least-tried live arm. That keeps learning.
  - retire: an arm with 4+ Shorts scoring under 60% of the factor's best arm is never picked again.
  The choice goes in ledger/uploads/_experiment_next.json: next_script.py puts the best-matching queued script
  first and sets its voice; upload_short.py schedules it for the slot and saves the choice in the upload record.
View-drop alarm: median views of Shorts posted 2-8 days ago vs 9-15 days ago; down more than 30% -> alarm.
Results: ledger/uploads/_experiments.json and ledger/EXPERIMENTS.md (rewritten daily). Usage: python ledger/experiments.py"""
from __future__ import annotations

import datetime as dt
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UP = ROOT / "uploads"
sys.path.insert(0, str(ROOT))
import rank  # noqa: E402

OUT, NEXT, MD = UP / "_experiments.json", UP / "_experiment_next.json", ROOT / "EXPERIMENTS.md"
FACTORS = {
    "slot": ["12:00", "08:00", "17:00"],
    "length": ["short", "medium", "long"],
    "hook": ["number first", "question", "statement"],
    "title": ["why", "how", "secretly", "number", "other"],
    "type": list(rank.TYPES),
    "voice": ["af_heart", "af_bella"],
}
OBSERVED = {"length"}           # measured, not chosen
STEERED = {"type"}             # rank.py's order picks it; only a test overrides
TEST_EVERY, RETIRE_N, RETIRE_RATIO, MIN_N = 5, 4, 0.6, 2
DROP_ALARM = 0.30


def load(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def spoken(s: dict) -> list[str]:
    return [line for sc in s.get("scenes", []) for line in sc.get("lines", [])]


def length_arm(n: int) -> str:
    return "short" if n <= 90 else "medium" if n <= 115 else "long"


def hook_arm(first: str) -> str:
    f = str(first).strip()
    if re.search(r"[$\d]", " ".join(f.split()[:6])):
        return "number first"
    if "?" in f:
        return "question"
    return "statement"


def title_arm(title: str) -> str:
    t = re.sub(r"#\S+", "", str(title)).strip().lower()
    if t.startswith("why"):
        return "why"
    if t.startswith("how"):
        return "how"
    if re.search(r"\bsecretly\b|\bisn't\b|\bactually\b|\bnot\b", t):
        return "secretly"
    if re.search(r"\d", t):
        return "number"
    return "other"


def slot_of(rec: dict) -> str | None:
    if rec.get("experiment", {}).get("publish_et"):
        return rec["experiment"]["publish_et"]
    at = rec.get("publish_at")
    if at:
        from zoneinfo import ZoneInfo
        t = dt.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
        return f"{t.hour:02d}:{t.minute:02d}"
    return "05:00"              # before 2026-12-24 Shorts went public right after the 5 AM ET build


def features(stem: str, script: dict | None = None, rec: dict | None = None) -> dict:
    s = script if script is not None else load(ROOT / "scripts" / f"{stem}.json", {})
    lines = spoken(s)
    f = {"length": length_arm(sum(len(x.split()) for x in lines)), "hook": hook_arm(lines[0] if lines else ""),
         "title": title_arm(s.get("title", "")), "type": rank.type_of(stem, s),
         "voice": ((rec or {}).get("experiment", {}).get("voice") or (s.get("narrator") or {}).get("voice") or "af_heart")}
    if rec is not None:
        f["slot"] = slot_of(rec)
    return f


def rows(today: dt.date | None = None) -> list[dict]:
    out = []
    for v in rank.score_videos(load(rank.STATS, {}).get("videos", {}), today):
        rec = load(UP / f"{v['script']}.json", {})
        out.append({"id": v["id"], "script": v["script"], "views": v["views"], "score": v["score"],
                    "features": features(v["script"], rec=rec)})
    return out


def arm_table(rs: list[dict]) -> dict:
    tab = {}
    for f, arms in FACTORS.items():
        tab[f] = {}
        for a in arms + sorted({r["features"].get(f) for r in rs if r["features"].get(f)} - set(arms)):
            sc = [r["score"] for r in rs if r["features"].get(f) == a]
            tab[f][a] = {"n": len(sc), "median": round(statistics.median(sc), 3) if sc else None}
        tested = [x for x in tab[f].values() if x["n"] >= MIN_N]
        best = max((x["median"] for x in tested), default=None)
        for a, x in tab[f].items():
            x["status"] = ("retired" if best and x["n"] >= RETIRE_N and x["median"] < RETIRE_RATIO * best
                           else "untested" if x["n"] == 0 else "testing" if x["n"] < MIN_N
                           else "best" if x["median"] == best else "live")
    return tab


def plan(tab: dict, posted: int) -> dict:
    """Arms for Short number posted+1. Every TEST_EVERY-th Short tests one factor, rotating."""
    chosen = [f for f in FACTORS if f not in OBSERVED]
    test = posted % TEST_EVERY == TEST_EVERY - 1
    test_factor = chosen[(posted // TEST_EVERY) % len(chosen)] if test else None
    want = {}
    for f in chosen:
        live = {a: x for a, x in tab[f].items() if x["status"] != "retired" and a in FACTORS[f]}
        if not live:
            continue
        if f in STEERED and f != test_factor:
            continue
        tested = [a for a in live if live[a]["n"] >= MIN_N]
        best = (max(tested, key=lambda a: live[a]["median"]) if tested
                else FACTORS[f][0] if f in ("slot", "voice") else max(live, key=lambda a: (live[a]["n"], -FACTORS[f].index(a))))
        if f == test_factor:
            others = [a for a in live if a != best] or [best]
            want[f] = min(others, key=lambda a: (live[a]["n"], FACTORS[f].index(a)))
        else:
            want[f] = best
    return {"short": posted + 1, "test_factor": test_factor, "want": want,
            "publish_et": want.get("slot", "12:00"), "voice": want.get("voice", "af_heart")}


def match(stem: str, want: dict) -> int:
    f = features(stem)
    weight = {"type": 3, "hook": 2, "title": 1}
    return sum(w for k, w in weight.items() if k in want and f.get(k) == want[k])


def prefer(order: list[str]) -> list[str]:
    """next_script.py: put the queued script that best matches the planned arms first (else keep the order)."""
    want = load(NEXT, {}).get("want", {})
    if not order or not want:
        return order
    best = max(order, key=lambda s: (match(s, want), -order.index(s)))
    return [best] + [s for s in order if s != best]


def alarm(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    vids = [v for v in load(rank.STATS, {}).get("videos", {}).values() if v.get("privacy") == "public"]
    age = lambda v: (today - dt.date.fromisoformat(v["published"])).days
    now = [v["views"] for v in vids if 2 <= age(v) <= 8]
    before = [v["views"] for v in vids if 9 <= age(v) <= 15]
    if len(now) < 3 or len(before) < 3:
        return {"state": "not enough Shorts yet", "last7": len(now), "prior7": len(before)}
    m1, m0 = statistics.median(now), statistics.median(before)
    drop = 1 - m1 / m0 if m0 else 0
    return {"state": "ALARM: views down" if drop > DROP_ALARM else "ok", "median_last7": m1, "median_prior7": m0,
            "change_pct": round(-100 * drop, 1)}


def report(tab: dict, nxt: dict, al: dict, n_rows: int) -> None:
    OUT.write_text(json.dumps({"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%MZ"),
                               "scored_shorts": n_rows, "alarm": al, "factors": tab, "next": nxt},
                              indent=1, ensure_ascii=False) + "\n")
    md = [f"# Unseen Ledger experiments (updated {dt.date.today().isoformat()}, written by ledger/experiments.py)", "",
          f"View check: **{al['state']}**" + (f" (median views last 7 days {al.get('median_last7')}, prior 7 days "
                                              f"{al.get('median_prior7')}, {al.get('change_pct')}%)" if "change_pct" in al else ""),
          f"Scored Shorts: {n_rows}. Retention: {load(rank.STATS, {}).get('retention', 'not pulled')}", ""]
    for f, arms in tab.items():
        md += [f"## {f}", "| arm | Shorts | median score | status |", "|---|---|---|---|"]
        md += [f"| {a} | {x['n']} | {x['median'] if x['median'] is not None else '-'} | {x['status']} |" for a, x in arms.items()]
        md.append("")
    md.append(f"## Next Short (number {nxt['short']}): {'TEST ' + nxt['test_factor'] if nxt['test_factor'] else 'best arms'}"
              f" -> {', '.join(f'{k}={v}' for k, v in nxt['want'].items())}")
    MD.write_text("\n".join(md) + "\n")


def main() -> list[Path]:
    rs = rows()
    tab = arm_table(rs)
    posted = len([f for f in UP.glob("*.json") if not f.name.startswith("_")])
    nxt = plan(tab, posted)
    NEXT.write_text(json.dumps(nxt, indent=1) + "\n")
    al = alarm()
    report(tab, nxt, al, len(rs))
    if al["state"].startswith("ALARM"):
        print(f"::warning title=Unseen Ledger views down::{al['change_pct']}% median views vs the week before "
              "(see ledger/EXPERIMENTS.md)")
    print("experiments: next Short", "TEST " + nxt["test_factor"] if nxt["test_factor"] else "best arms",
          nxt["want"], "| views", al["state"])
    return [OUT, NEXT, MD]


if __name__ == "__main__":
    main()
