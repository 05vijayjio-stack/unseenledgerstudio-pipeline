"""Daily health check for Unseen Ledger: heartbeat, health score, self-heal actions, and the revenue engine.

Free and automatic: runs inside ledger/refill.py after each daily upload. No Claude, no paid API.

Heartbeat (ledger/uploads/_heartbeat.json), for the weekly Claude review and the VM merge watcher:
  "ok" while a Short went public in the last 36 hours or one is scheduled in the next 24; "stale" otherwise:
  the build should be dispatched again (unseen_ledger.yml).
Health score 0-100 (ledger/uploads/_health.json, ledger/HEALTH.md):
  posting 30   Shorts in the last 3 days vs 3 expected (1 a day)
  key     15   the YouTube upload key works (shorts/token_health.py)
  queue   15   10+ scripts waiting
  views   20   median views of Shorts 2-8 days old vs 9-15 days old: not down 10% = full, not down 30% = half
  data    10   retention (% watched) is being pulled
  scripts 10   1 or fewer scripts set aside by checks in the last 7 days (ledger/failed/)
Each weak part names the automatic fix already in the pipeline, or what only the owner can do.
Revenue engine: subscribers and 90-day Shorts views against YouTube's thresholds (Fan Funding: 500 subscribers
and 3M Shorts views in 90 days; ads: 1,000 subscribers and 10M in 90 days, 20M for new applicants from
2027-02-01, per YouTube's Dec 2026 Partner Program update), with the days to each at the current pace.
Subscribers gained per view also feed ledger/rank.py's score once the analytics key allows.
Usage: python ledger/health.py"""
from __future__ import annotations

import datetime as dt
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UP = ROOT / "uploads"
OUT, BEAT, MD = UP / "_health.json", UP / "_heartbeat.json", ROOT / "HEALTH.md"
STALE_H, PER_DAY, FLOOR = 36, 1, 10
GOALS = [("Fan Funding", 500, 3_000_000), ("Shorts ad revenue", 1000, 10_000_000)]


def load(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def posts() -> list[dt.datetime]:
    """When each recorded Short went (or goes) public, UTC."""
    pub = {v.get("script"): v.get("published") for v in load(UP / "_stats.json", {}).get("videos", {}).values()}
    out = []
    for f in UP.glob("*.json"):
        if f.name.startswith("_"):
            continue
        r = load(f, {})
        at = r.get("publish_at")
        if at:
            out.append(dt.datetime.fromisoformat(at.replace("Z", "+00:00")))
        elif pub.get(f.stem):
            out.append(dt.datetime.fromisoformat(pub[f.stem] + "T10:00:00+00:00"))
    return sorted(out)


def heartbeat(now: dt.datetime) -> dict:
    ps = posts()
    past, future = [p for p in ps if p <= now], [p for p in ps if p > now]
    hours = round((now - past[-1]).total_seconds() / 3600, 1) if past else None
    soon = bool(future and (future[0] - now).total_seconds() <= 24 * 3600)
    return {"updated": now.strftime("%Y-%m-%dT%H:%MZ"),
            "state": "ok" if (hours is not None and hours <= STALE_H) or soon else "stale",
            "last_public": past[-1].strftime("%Y-%m-%dT%H:%MZ") if past else None, "hours_since_last_public": hours,
            "next_scheduled": future[0].strftime("%Y-%m-%dT%H:%MZ") if future else None,
            "rule": f"stale = no Short public in {STALE_H} h and none scheduled in the next 24 h: dispatch unseen_ledger.yml"}


def views_trend(stats: dict, today: dt.date):
    vids = [v for v in stats.get("videos", {}).values() if v.get("privacy") == "public"]
    age = lambda v: (today - dt.date.fromisoformat(v["published"])).days
    now = [v["views"] for v in vids if 2 <= age(v) <= 8]
    before = [v["views"] for v in vids if 9 <= age(v) <= 15]
    if len(now) < 3 or len(before) < 3 or not statistics.median(before):
        return None, "not enough Shorts yet"
    return (round(100 * (statistics.median(now) / statistics.median(before) - 1), 1),
            f"{statistics.median(now):.0f} vs {statistics.median(before):.0f} median views")


def revenue(stats: dict, today: dt.date) -> dict:
    vids = [v for v in stats.get("videos", {}).values() if v.get("privacy") == "public"]
    age = lambda v: (today - dt.date.fromisoformat(v["published"])).days
    v90 = sum(v["views"] for v in vids if age(v) <= 90)
    pace = sum(v["views"] for v in vids if age(v) <= 14) / 14
    subs = int(stats.get("subscribers", 0))
    daily = load(UP / "_stats_daily.json", {})
    old = [daily[d]["subscribers"] for d in sorted(daily) if (today - dt.date.fromisoformat(d)).days >= 14]
    sub_pace = (subs - old[-1]) / 14 if old else None
    goals = [{"goal": name, "subscribers": f"{subs}/{ns}", "views_90d": f"{v90:,}/{nv:,}",
              "views_pct": round(100 * v90 / nv, 2), "days_at_pace": round((nv - v90) / pace) if pace else None,
              "subs_days_at_pace": round((ns - subs) / sub_pace) if sub_pace and sub_pace > 0 else None}
             for name, ns, nv in GOALS]
    return {"subscribers": subs, "views_90d": v90, "views_per_day_14d": round(pace), "subs_per_day_14d": sub_pace,
            "goals": goals,
            "steering": "subscribers gained per view multiply each Short's score in ledger/rank.py (needs % watched key)"}


def score(now: dt.datetime) -> dict:
    today = now.date()
    stats = load(UP / "_stats.json", {})
    parts, fixes = {}, []
    recent = [p for p in posts() if 0 <= (now - p).total_seconds() <= 3 * 86400 or p > now]
    parts["posting"] = round(30 * min(1, len(recent) / (3 * PER_DAY)))
    if parts["posting"] < 30:
        fixes.append(f"posting: {len(recent)} Shorts in 3 days (3 expected). Auto: a script that fails its render or "
                     "check is set aside (ledger/skip.py) and the next run builds the next one.")
    try:
        sys.path.insert(0, str(ROOT.parent / "shorts"))
        import token_health
        key = token_health.check("Unseen Ledger")
    except Exception as e:                                   # noqa: BLE001
        key = {"state": "unknown", "reason": str(e)}
    parts["key"] = 15 if key["state"] in ("ok", "unknown") else 0
    if not parts["key"]:
        fixes.append(f"key: {key['reason']} OWNER: one YouTube sign-in (shorts/connect_channel.py).")
    sys.path.insert(0, str(ROOT))
    import rank
    q = len([s for s in rank.pending() if s not in rank.set_aside()])
    parts["queue"] = 15 if q >= FLOOR else round(15 * q / FLOOR)
    if q < FLOOR:
        fixes.append(f"queue: {q} scripts. Auto: ledger/refill.py writes up to 3 a day from SEC filings.")
    ch, why = views_trend(stats, today)
    parts["views"] = 20 if ch is None or ch > -10 else 10 if ch > -30 else 0
    if parts["views"] < 20:
        fixes.append(f"views: {ch}% ({why}). Auto: ranking drops losing story types, experiments test one factor in 5.")
    parts["data"] = 10 if str(stats.get("retention", "")).startswith("ok") else 0
    if not parts["data"]:
        fixes.append("data: % watched not pulled. OWNER: one YouTube sign-in with the analytics permission.")
    failed = 0
    for f in (ROOT / "failed").glob("*.json"):
        try:
            failed += (today - dt.date.fromisoformat(str(load(f, {}).get("at", ""))[:10])).days <= 7
        except ValueError:
            pass
    parts["scripts"] = 10 if failed <= 1 else 5 if failed <= 3 else 0
    if parts["scripts"] < 10:
        fixes.append(f"scripts: {failed} set aside in 7 days. Auto: the next run moves on to the next script.")
    return {"score": sum(parts.values()), "parts": parts, "fixes": fixes, "key": key, "views_change_pct": ch}


def main(now: dt.datetime | None = None) -> list[Path]:
    now = now or dt.datetime.now(dt.timezone.utc)
    beat = heartbeat(now)
    BEAT.write_text(json.dumps(beat, indent=1) + "\n")
    h = score(now)
    rev = revenue(load(UP / "_stats.json", {}), now.date())
    OUT.write_text(json.dumps({"updated": beat["updated"], "heartbeat": beat, "health": h, "revenue": rev}, indent=1) + "\n")
    md = [f"# Unseen Ledger health ({beat['updated']}, written by ledger/health.py)", "",
          f"Heartbeat: **{beat['state']}** (last public {beat['last_public']}, next {beat['next_scheduled']})",
          f"Health score: **{h['score']}/100** " + ", ".join(f"{k} {v}" for k, v in h["parts"].items()), "",
          "## Fixes"] + ([f"- {f}" for f in h["fixes"]] or ["- none needed"]) + ["",
          "## Revenue", f"Subscribers {rev['subscribers']}, Shorts views in 90 days {rev['views_90d']:,}, "
          f"{rev['views_per_day_14d']:,} views a day lately.",
          "| goal | subscribers | 90-day views | % of views | days at this pace |", "|---|---|---|---|---|"]
    md += [f"| {g['goal']} | {g['subscribers']} | {g['views_90d']} | {g['views_pct']}% | {g['days_at_pace'] or '-'} |"
           for g in rev["goals"]]
    MD.write_text("\n".join(md) + "\n")
    if beat["state"] == "stale":
        print(f"::error title=Unseen Ledger: no Short in {STALE_H} hours::nothing public since {beat['last_public']} "
              "and nothing scheduled; dispatch unseen_ledger.yml", flush=True)
    print(f"health {h['score']}/100, heartbeat {beat['state']}, subscribers {rev['subscribers']}")
    return [OUT, BEAT, MD]


if __name__ == "__main__":
    main()
