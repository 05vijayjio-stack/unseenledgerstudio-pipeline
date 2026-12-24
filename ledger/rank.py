"""Rank Unseen Ledger story types by views x retention. Free: reads files, no API, no Claude.

Every Short has a story type: the "refill" template a script was written from (refill.py), a "story_type"
field in the script, or the hand-made queue's own type below.

Score of one public Short (at least 2 days old):
  views relative to Shorts posted within 4 days of it (so the channel's own ups and downs and a video's age
  don't decide it), times its average % watched relative to the channel median (1 until retention is pulled).
Score of a type = median of its Shorts' scores. Then:
  winner  2+ Shorts, score >= 1.2   -> weight 3 (posted sooner; refill writes it first)
  loser   3+ Shorts, score <  0.6   -> weight 0 (refill stops writing it; its queued scripts wait aside
                                       while 10+ others are queued, and come back if the type recovers)
  testing anything else             -> weight 1 (untested types still get tried)
Writes ledger/uploads/_ranking.json. Usage: python ledger/rank.py"""
from __future__ import annotations

import datetime as dt
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UP = ROOT / "uploads"
OUT = UP / "_ranking.json"
STATS = UP / "_stats.json"
WIN, LOSE, MIN_WIN_N, MIN_LOSE_N, FLOOR = 1.2, 0.6, 2, 3, 10

# refill.py templates -> story type
TEMPLATE_TYPE = {
    "high_gross_margin": "margin shock", "high_operating_margin": "margin shock", "thin_margin_volume": "margin shock",
    "negative_equity": "where the cash goes", "buybacks_vs_profit": "where the cash goes",
    "dividends_payout": "where the cash goes", "stock_pay": "where the cash goes",
    "rnd_per_day": "giant spending", "ads_vs_profit": "giant spending", "capex_build": "giant spending",
    "sales_per_minute": "sheer scale",
}
# the hand-made queue (ul001-ul031)
HAND_TYPE = {
    "ul001": "pricing psychology", "ul004": "pricing psychology", "ul011": "pricing psychology",
    "ul017": "pricing psychology", "ul019": "pricing psychology",
    "ul002": "hidden money maker", "ul003": "hidden money maker", "ul006": "hidden money maker",
    "ul014": "hidden money maker", "ul016": "hidden money maker", "ul021": "hidden money maker",
    "ul023": "hidden money maker", "ul030": "hidden money maker", "ul031": "hidden money maker",
    "ul005": "holds your money", "ul012": "holds your money", "ul015": "holds your money", "ul024": "holds your money",
    "ul007": "less on purpose", "ul008": "less on purpose", "ul010": "less on purpose", "ul013": "less on purpose",
    "ul020": "less on purpose", "ul029": "less on purpose",
    "ul009": "clever business model", "ul018": "clever business model", "ul022": "clever business model",
    "ul025": "clever business model", "ul026": "clever business model", "ul027": "clever business model",
    "ul028": "clever business model",
}
TYPES = sorted(set(HAND_TYPE.values()) | set(TEMPLATE_TYPE.values()))


def load(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {}


def type_of(stem: str, script: dict | None = None) -> str:
    """Story type of a script id ("other" when it has none)."""
    s = script if script is not None else load(ROOT / "scripts" / f"{stem}.json")
    if s.get("story_type"):
        return str(s["story_type"]).strip().lower()
    tpl = (s.get("refill") or {}).get("template")
    if tpl in TEMPLATE_TYPE:
        return TEMPLATE_TYPE[tpl]
    return HAND_TYPE.get(stem[:5], "other")


def score_videos(videos: dict, today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    pub = [dict(v, id=k) for k, v in videos.items()
           if v.get("privacy") == "public" and v.get("script")
           and (today - dt.date.fromisoformat(v["published"])).days >= 2]
    if not pub:
        return []
    all_views = statistics.median(v["views"] for v in pub) or 1
    pcts = [v["avg_view_pct"] for v in pub if v.get("avg_view_pct")]
    med_pct = statistics.median(pcts) if pcts else None
    spv = [v["subs_gained"] / max(v["views"], 1) for v in pub if "subs_gained" in v]
    med_spv = statistics.median(spv) if spv and statistics.median(spv) > 0 else None
    for v in pub:
        d = dt.date.fromisoformat(v["published"])
        near = [w["views"] for w in pub if w["id"] != v["id"]
                and abs((dt.date.fromisoformat(w["published"]) - d).days) <= 4]
        base = statistics.median(near) if len(near) >= 3 else all_views
        v["rel_views"] = round(v["views"] / max(base, 1), 3)
        v["rel_retention"] = round(v["avg_view_pct"] / med_pct, 3) if med_pct and v.get("avg_view_pct") else 1.0
        # subscribers gained per 1,000 views vs the channel median (revenue engine: subscribers unlock the Partner
        # Program); 1 until the analytics key allows it, kept between 0.5 and 2 so one lucky Short can't decide
        v["rel_subs"] = (round(min(2.0, max(0.5, (v["subs_gained"] / max(v["views"], 1)) / med_spv)), 3)
                         if med_spv and "subs_gained" in v else 1.0)
        v["score"] = round(v["rel_views"] * v["rel_retention"] * v["rel_subs"], 3)
        v["type"] = type_of(v["script"])
    return pub


def pending() -> list[str]:
    """Queued script ids with no upload record and not set aside by a failed check, in queue order."""
    out = []
    for s in sorted((ROOT / "scripts").glob("*.json")):
        if not (UP / f"{s.stem}.json").exists() and not (ROOT / "failed" / f"{s.stem}.json").exists():
            out.append(s.stem)
    return out


def rank(videos: dict, today: dt.date | None = None) -> dict:
    scored = score_videos(videos, today)
    types = {}
    for t in TYPES + sorted({v["type"] for v in scored} - set(TYPES)):
        mine = [v for v in scored if v["type"] == t]
        n = len(mine)
        idx = round(statistics.median(v["score"] for v in mine), 2) if mine else None
        if n >= MIN_WIN_N and idx >= WIN:
            status, weight = "winner", 3
        elif n >= MIN_LOSE_N and idx < LOSE:
            status, weight = "loser", 0
        else:
            status, weight = ("untested" if n == 0 else "testing"), 1
        pcts = [v["avg_view_pct"] for v in mine if v.get("avg_view_pct")]
        best = max(mine, key=lambda v: v["score"]) if mine else None
        types[t] = {"n": n, "score": idx, "status": status, "weight": weight,
                    "views": sum(v["views"] for v in mine),
                    "avg_view_pct": round(statistics.median(pcts), 1) if pcts else None,
                    "best": best["title"] if best else ""}
    if "other" in types:   # Shorts with no known type never steer the queue
        types["other"].update(status="unplaced", weight=1)
    # never drop so much that fewer than 3 types are left to write
    live = [t for t in TYPES if types[t]["weight"] > 0]
    for t in sorted((t for t in TYPES if types[t]["weight"] == 0), key=lambda t: -(types[t]["score"] or 0)):
        if len(live) >= 3:
            break
        types[t].update(status="testing", weight=1)
        live.append(t)
    # losers' queued scripts wait aside while at least FLOOR others are queued
    queue = pending()
    losers = {t for t, v in types.items() if v["weight"] == 0}
    aside = [s for s in queue if type_of(s) in losers]
    keep = len(queue) - len(aside)
    while aside and keep < FLOOR:
        aside.pop()          # put back the last ones first, so the earliest stay aside
        keep += 1
    return {"types": types, "set_aside": aside,
            "videos": {v["id"]: {k: v[k] for k in ("title", "script", "type", "views", "rel_views", "rel_retention",
                                                   "score")} for v in sorted(scored, key=lambda v: -v["score"])}}


def weights() -> dict:
    """story type -> weight from _ranking.json (1 for every type if there is no ranking yet)."""
    r = load(OUT).get("types", {})
    return {t: r.get(t, {}).get("weight", 1) for t in set(TYPES) | set(r)}


def set_aside() -> set[str]:
    return set(load(OUT).get("set_aside", []))


def template_weight(tpl: str) -> int:
    return weights().get(TEMPLATE_TYPE.get(tpl, "other"), 1)


def pick(queue: list[str], recent: list[str]) -> str | None:
    """Next script to post: the queue's own order, but winning types come sooner, losing ones last, and the
    same type is not posted twice in a row when another is waiting. recent = types of the last posts, newest last."""
    if not queue:
        return None
    w = weights()
    def key(i_stem):
        i, stem = i_stem
        t = type_of(stem)
        repeat = sum(1 for r in recent[-2:] if r == t)
        return (-(w.get(t, 1) / (1 + repeat)), i)
    return min(enumerate(queue), key=key)[1]


def recent_types(n: int = 2) -> list[str]:
    """Story types of the last n posted Shorts, oldest first: by publish date from _stats.json, else by id."""
    vids = load(STATS).get("videos", {})
    by_date = sorted((v["published"], v["script"]) for v in vids.values() if v.get("script"))
    stems = [s for _, s in by_date] or sorted(f.stem for f in UP.glob("*.json") if not f.name.startswith("_"))
    return [type_of(s) for s in stems[-n:]]


def main() -> dict:
    stats = load(STATS)
    out = rank(stats.get("videos", {}))
    out = {"checked": stats.get("checked", ""), "retention": stats.get("retention", "not pulled"),
           "method": "views vs Shorts posted within 4 days x avg % watched vs channel median; "
                     f"winner {MIN_WIN_N}+ Shorts and score >= {WIN}, loser {MIN_LOSE_N}+ and < {LOSE}", **out}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print("ranking:", ", ".join(f"{t} {v['status']} ({v['n']}, {v['score']})" for t, v in out["types"].items()),
          "| set aside:", out["set_aside"] or "none")
    return out


if __name__ == "__main__":
    main()
