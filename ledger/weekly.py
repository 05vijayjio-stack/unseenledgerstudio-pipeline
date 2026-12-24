"""Weekly long video for Unseen Ledger: the week's Shorts as one edited 16:9 video (owner 2026-12-24: build it
for both channels, hands off, free).

Runs by itself at the end of the daily upload step (shorts/upload_short.py, after the refill) on Sunday, with
Monday as a catch-up. One record per week, ledger/uploads/_weekly_<sunday>.json, stops repeats; the
workflow's own "Record the upload" step commits it with the other upload records.

Its own work on top of the Shorts (YouTube does not pay for mass-produced repeats): narrated intro, one chapter
per Short (most viewed first), a narrated "why it matters" takeaway after each chapter written by the free
GitHub Models writer (no numbers allowed, so nothing unchecked is added; fallback: the Short's own answer),
narrated recap, its own title, chapter timestamps and thumbnail.

Time: the daily job has 45 minutes. The runner's uptime is the job's age, so this only starts with enough
time left and stops adding chapters at its deadline (needs 3; otherwise it tries again on Monday).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent          # ledger/
UP = ROOT / "uploads"
ET = ZoneInfo("America/New_York")
MIN_CH, MAX_CH = 3, 5
MAX_TRIES = 2
JOB_LIMIT_S = 42 * 60                           # workflow timeout is 45 min; keep 3 for the record step
NEED_S = 8 * 60
STYLE = {"font_bold": str(ROOT / "fonts" / "Inter-Black.otf"), "font_body": str(ROOT / "fonts" / "Inter-SemiBold.otf"),
         "bg": (31, 46, 87), "fg": (247, 242, 230), "muted": (214, 220, 235), "accent": (255, 209, 64),
         "intro_label": "THIS WEEK ON UNSEEN LEDGER", "thumb_label": "UNSEEN LEDGER", "outro_title": "This week's money moves"}


def target_sunday(today: dt.date) -> dt.date:
    return today - dt.timedelta(days=(today.weekday() + 1) % 7)


def record_for(sunday: dt.date) -> Path:
    return UP / f"_weekly_{sunday.isoformat()}.json"


def due(today: dt.date) -> dt.date | None:
    sun = target_sunday(today)
    if (today - sun).days > 1:
        return None
    rec = record_for(sun)
    if rec.exists():
        r = json.loads(rec.read_text())
        if r.get("video_id") or r.get("status") == "skipped" or r.get("tries", 0) >= MAX_TRIES:
            return None
    return sun


def clean_title(t: str) -> str:
    return re.sub(r"\s*#\S+", "", str(t)).strip()


def pick(sunday: dt.date, up: Path | None = None, scripts: Path | None = None) -> list[dict]:
    """Shorts that went public in the 7 days ending that Sunday (ET), most viewed first, with their script."""
    up = up or UP
    scripts = scripts or ROOT / "scripts"
    try:
        stats = json.loads((up / "_stats.json").read_text()).get("videos", {})
    except (OSError, ValueError):
        stats = {}
    lo = sunday - dt.timedelta(days=6)
    out = []
    for f in sorted(up.glob("*.json")):
        if f.name.startswith("_"):
            continue
        try:
            r = json.loads(f.read_text())
        except ValueError:
            continue
        vid, st = r.get("video_id"), stats.get(r.get("video_id"), {})
        if not vid or (st and st.get("privacy") not in (None, "public")):
            continue
        if r.get("publish_at"):
            day = dt.datetime.fromisoformat(r["publish_at"].replace("Z", "+00:00")).astimezone(ET).date()
        elif st.get("published"):
            day = dt.date.fromisoformat(st["published"])
        else:
            continue
        sp = scripts / f"{f.stem}.json"
        if not (lo <= day <= sunday) or not sp.is_file():
            continue
        out.append({"video_id": vid, "stem": f.stem, "script": sp, "spec": json.loads(sp.read_text()),
                    "title": clean_title(r.get("title") or ""), "views": int(st.get("views", 0) or 0)})
    out.sort(key=lambda c: -c["views"])
    return out[:MAX_CH]


def answer_of(spec: dict) -> str:
    for sc in reversed(spec.get("scenes", [])):
        if sc.get("answer"):
            return str(sc["answer"]).capitalize().rstrip(".") + "."
    return clean_title(spec.get("title", ""))


def title_for(chs: list[dict]) -> str:
    t = f"{chs[0]['title']} + {len(chs) - 1} More Hidden Money Moves"
    return t if len(t) <= 100 else f"{len(chs)} Hidden Ways Big Companies Really Make Money"


def extras(chs: list[dict]) -> dict:
    """Intro, outro and a 'why it matters' takeaway per chapter. No digits allowed (nothing unchecked)."""
    out = {"intro": f"{len(chs)} companies, and the money most people never see. Here's where it really comes from.",
           "outro": "That's the week's ledger. Follow Unseen Ledger for a new money secret every day.",
           "takeaway": {}, "source": "fallback"}
    try:
        import refill
        brief = [{"id": c["video_id"], "title": c["title"],
                  "script": [ln for sc in c["spec"].get("scenes", []) for ln in sc.get("lines", [])]} for c in chs]
        got = refill.parse_json(refill.chat([
            {"role": "system", "content": "You write extras for a weekly compilation of business Shorts on Unseen "
             "Ledger. Use NO digits or numbers at all. Never add a fact the script does not state."},
            {"role": "user", "content": "For each Short write one spoken 'why it matters' takeaway: one plain sentence "
             "under 25 words, a lesson for the viewer drawn only from that script. Also a 2-sentence spoken intro and "
             'a 1-sentence outro. Return JSON {"intro":"...","outro":"...","takeaway":[{"id":"...","text":"..."}]}\n'
             + json.dumps(brief)}], 0.4))
        ok = lambda s: s and not re.search(r"\d", s) and 25 <= len(s) <= 200   # noqa: E731
        out["takeaway"] = {t.get("id"): str(t.get("text", "")).strip() for t in got.get("takeaway", [])
                           if ok(str(t.get("text", "")).strip())}
        for k in ("intro", "outro"):
            v = str(got.get(k, "")).strip()
            if ok(v):
                out[k] = v
        out["source"] = "github models"
    except Exception as e:                                        # noqa: BLE001
        print(f"weekly extras: using answer cards ({str(e)[:160]})")
    return out


def render(c: dict, work: Path, timeout: float) -> Path:
    d = work / c["stem"]
    subprocess.run([sys.executable, str(ROOT / "make_short.py"), str(c["script"]), "--out", str(d)], check=True,
                   cwd=str(ROOT), timeout=max(60, timeout))
    v = d / f"{c['spec'].get('id', c['stem'])}.mp4"
    if not v.exists():
        raise FileNotFoundError(v)
    return v


def tts_say(text: str):
    import numpy as np
    sys.path.insert(0, str(ROOT))
    import tts
    parts = [p for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    a = [np.concatenate([np.asarray(tts.say(p), np.float32), np.zeros(7200, np.float32)]) for p in parts]
    return (np.concatenate(a) if a else np.zeros(12000, np.float32)), getattr(tts, "SR", 24000)


def description(chs: list[dict], marks, intro: str) -> str:
    import longform
    links = "\n".join(f"- {c['title']} https://youtube.com/shorts/{c['video_id']}" for c in chs)
    return (f"{intro}\n\n{longform.chapter_lines(marks)}\n\nThe Shorts in this video:\n{links}\n\n"
            "Numbers come from each company's own filings, as cited in each Short.\n#Business #Money #UnseenLedger")


def publish_time(now: dt.datetime) -> str | None:
    want = now.astimezone(ET).replace(hour=12, minute=0, second=0, microsecond=0)   # channel posts at noon ET
    if want - now < dt.timedelta(minutes=20):
        return None
    return want.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def uptime() -> float:
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def run(yt=None, today=None, now=None, render_fn=None, budget_s: float | None = None) -> dict | None:
    now = now or dt.datetime.now(dt.timezone.utc)
    today = today or now.astimezone(ET).date()
    sun = due(today)
    if not sun:
        return None
    left = budget_s if budget_s is not None else JOB_LIMIT_S - uptime()
    if left < NEED_S:
        print(f"weekly long video: only {int(left)} s left in this job, trying again on the next run")
        return None
    rec_p = record_for(sun)
    rec = json.loads(rec_p.read_text()) if rec_p.exists() else {}
    chs = pick(sun)
    if len(chs) < MIN_CH:
        rec.update(status="skipped", why=f"only {len(chs)} Shorts went public that week (needs {MIN_CH})")
        rec_p.write_text(json.dumps(rec, indent=1))
        return rec
    rec["tries"] = rec.get("tries", 0) + 1
    rec_p.write_text(json.dumps(rec, indent=1))
    deadline = time.monotonic() + left - 4 * 60           # keep 4 min for the long build and the upload
    try:
        sys.path.insert(0, str(ROOT.parent / "shorts"))
        sys.path.insert(0, str(ROOT))
        import longform
        work = ROOT.parent / "renders" / f"weekly-{sun}"
        ex = extras(chs)
        parts, used = [], []
        for c in chs:
            if time.monotonic() > deadline - 90:
                print("weekly long video: out of time, building with the chapters made so far")
                break
            v = (render_fn or render)(c, work, deadline - time.monotonic())
            t = ex["takeaway"].get(c["video_id"])
            parts.append({"title": c["title"], "video": str(v), "card_label": "WHY IT MATTERS" if t else "THE ANSWER",
                          "card_text": t or answer_of(c["spec"])})
            used.append(c)
        if len(used) < MIN_CH:
            raise RuntimeError(f"only {len(used)} chapters fit in the time left")
        title = title_for(used)
        built = longform.build(parts, ex["intro"], ex["outro"], title, work / "long", tts_say,
                               dict(STYLE, thumb_title=used[0]["title"]))
        if yt is None:
            sys.path.insert(0, str(ROOT.parent))
            from shorts.upload_short import youtube
            yt = youtube("Unseen Ledger")
        tags = ["business", "money", "unseen ledger", "how companies make money"] + \
               [t for c in used for t in c["spec"].get("tags", [])][:8]
        up = longform.upload(yt, built["mp4"], built["thumb"], title, description(used, built["chapters"], ex["intro"]),
                             tags, publish_time(now))
        rec.update(status="uploaded", video_id=up["video_id"], title=up["title"], publish_at=up["publish_at"],
                   thumbnail=up["thumbnail"], seconds=built["seconds"], extras=ex["source"],
                   chapters=[{"video_id": c["video_id"], "title": c["title"], "views_then": c["views"],
                              "takeaway": ex["takeaway"].get(c["video_id"], "")} for c in used])
        print(f"weekly long video: https://youtube.com/watch?v={up['video_id']} ({built['seconds']} s)")
    except Exception as e:                                        # noqa: BLE001 the day's Short already posted
        rec.update(status="failed", error=f"{type(e).__name__}: {str(e)[:300]}")
        traceback.print_exc()
    rec_p.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    return rec


if __name__ == "__main__":
    if "--dry" in sys.argv:
        s = target_sunday(dt.datetime.now(ET).date())
        print(s, [(c["views"], c["title"]) for c in pick(s)])
    else:
        run()
