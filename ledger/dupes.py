"""No duplicate Shorts (owner 2026-12-18: "check for duplicate videos already present, and make sure you're not
generating a duplicate video before even starting on the task").

One place decides whether a topic is already taken. It is used three times:
  - ledger/refill.py, before an idea is chosen (company and angle) and again on the drafted title;
  - ledger/next_script.py, before a queued script is rendered;
  - shorts/upload_short.py, against the live channel right before an upload.
"Taken" means: a queued script, an upload record, or a video on the channel (uploads/_channel_videos.json, saved by
each upload run). Two titles are the same topic when they share most of their meaningful words."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHANNEL = ROOT / "uploads" / "_channel_videos.json"
STOP = set("""a an and are as at be been but by can do does for from get gets got has have how i in into is it
its it's just make makes made more most never no not of on one or out over own pay pays paid real really
secretly so still than that the their them then there they this to too up us very was what when where which
who why will with without won't you your yours business shorts""".split())


def words(title: str) -> set[str]:
    t = re.sub(r"#\w+", " ", str(title).lower()).replace("'s", "").replace("’s", "")
    out = set()
    for w in re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", t):
        if w in STOP or len(w) < 2:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(w)
    return out


def same_topic(a: str, b: str) -> bool:
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return False
    return wa == wb or len(wa & wb) / len(wa | wb) >= 0.5


def taken(exclude_stem: str = "", exclude_ids=(), queued: bool = True) -> list[dict]:
    """Every queued, recorded and live title, each {where, id, stem, title}. queued=False leaves out scripts that
    are only waiting (the queue's own order decides between two waiting scripts)."""
    out = []
    stem_of = {}
    for f in (ROOT / "uploads").glob("*.json"):
        if not f.name.startswith("_"):
            stem_of[json.loads(f.read_text()).get("video_id")] = f.stem
    for f in sorted((ROOT / "scripts").glob("*.json")) if queued else []:
        if f.stem == exclude_stem:
            continue
        try:
            s = json.loads(f.read_text())
        except ValueError:
            continue
        out.append({"where": "queued script", "id": f.stem, "stem": f.stem, "title": s.get("title", ""),
                    "refill": s.get("refill")})
    for f in sorted((ROOT / "uploads").glob("*.json")):
        if f.name.startswith("_") or f.stem == exclude_stem:
            continue
        r = json.loads(f.read_text())
        out.append({"where": "posted", "id": r.get("video_id", f.stem), "stem": f.stem, "title": r.get("title", "")})
    if CHANNEL.exists():
        own = {json.loads(f.read_text()).get("video_id") for f in (ROOT / "uploads").glob(f"{exclude_stem}.json")}
        for v in json.loads(CHANNEL.read_text()).get("videos", []):
            if v.get("id") in exclude_ids or v.get("id") in own:
                continue
            out.append({"where": "on the channel", "id": v.get("id"), "stem": stem_of.get(v.get("id"), ""),
                        "title": v.get("title", "")})
    return out


def company_tag(title: str) -> str:
    """The company hashtag a title carries first (#costco), or the title's opening word."""
    tags = [x.lower() for x in re.findall(r"#(\w+)", str(title)) if x.lower() not in ("business", "shorts", "money")]
    if tags:
        return re.sub(r"[^a-z0-9]", "", tags[0])
    first = re.findall(r"[A-Za-z0-9']+", str(title))
    return re.sub(r"[^a-z0-9]", "", first[0].lower().replace("'s", "")) if first else ""


def company_taken(names, others: list[dict]) -> dict | None:
    """A company is taken when a queued, posted or live video already has it as its subject."""
    keys = {re.sub(r"[^a-z0-9]", "", str(n).lower()) for n in names if n}
    for o in others:
        if company_tag(o["title"]) in keys:
            return o
    return None


def duplicate_of(title: str, others: list[dict], stem: str = "") -> dict | None:
    for o in others:
        if stem and o.get("stem") == stem:
            continue
        if same_topic(title, o["title"]):
            return o
    return None


def cleaned_ids() -> set[str]:
    """Videos already listed for removal (ledger/cleanup.json) do not block anything."""
    f = ROOT / "cleanup.json"
    return set(json.loads(f.read_text())) if f.exists() else set()


if __name__ == "__main__":       # report duplicates among everything taken
    rows = taken(exclude_ids=cleaned_ids())
    hits = 0
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if a["stem"] and a["stem"] == b["stem"]:
                continue
            if same_topic(a["title"], b["title"]):
                hits += 1
                print(f"SAME TOPIC: {a['where']} {a['id']}: {a['title']}  <->  {b['where']} {b['id']}: {b['title']}")
    print(f"{len(rows)} titles checked, {hits} same-topic pairs")
