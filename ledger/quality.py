"""Pre-publish quality grade for an Unseen Ledger script, 0-100. Free: reads the script and the records, no API.

YouTube pays on engaged views: a Short counts once someone keeps watching past its first seconds
(blog.youtube, "engaged views explained"). So the grade weighs what holds a viewer early:
  hook      25  the first line opens on a number or a question, in 13 words or fewer (16 = half)
  reveal    20  scene 1 raises the question without giving the answer (no "because"/"that's why" in scene 1)
  length    15  75-95 spoken words (about 30 s); up to 120 = half
  captions  10  every on-screen text 18 characters or fewer
  visual    15  each scene's highlighted words are said in that scene
  novelty   15  title not close to a posted or live one (word overlap <= 40%; <= 60% = half)
ledger/next_script.py posts a script under PASS last, after every other waiting script.
Usage: python ledger/quality.py ledger/scripts/ul010_hermes_birkin.json"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PASS = 60
STOP = set("a an the of to in on is are do does did you your why how what which can it its and or for with this that "
           "so be at by from as was were they them their our we us business".split())


def content(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", re.sub(r"#\S+", "", str(text)).lower()) if len(w) > 2 and w not in STOP}


def taken_titles(stem: str) -> list[str]:
    out = []
    for f in (ROOT / "uploads").glob("*.json"):
        if f.name.startswith("_") or f.stem == stem:
            continue
        try:
            out.append(json.loads(f.read_text()).get("title", ""))
        except ValueError:
            pass
    try:
        out += [v.get("title", "") for v in json.loads((ROOT / "uploads" / "_channel_videos.json").read_text()).get("videos", [])]
    except (OSError, ValueError):
        pass
    return out


def screen_texts(sc: dict) -> list[str]:
    """Short on-screen labels the house rules cap at 18 characters (tag, stamp, pill, labels)."""
    out = [str(sc[k]) for k in ("tag", "stamp", "pill") if isinstance(sc.get(k), str)]
    for v in sc.values():
        if isinstance(v, dict) and isinstance(v.get("label"), str):
            out.append(v["label"])
        elif isinstance(v, list):
            out += [str(x["label"]) for x in v if isinstance(x, dict) and isinstance(x.get("label"), str)]
    return [t for t in out if t]


def grade(s: dict, stem: str = "", taken: list[str] | None = None) -> dict:
    sc = s.get("scenes") or []
    if not sc or not sc[0].get("lines"):
        return {"score": 0, "parts": {}, "problems": ["no scenes"], "pass": False}
    parts, probs = {}, []
    first = sc[0]["lines"][0]
    n = len(first.split())
    opens = bool(re.search(r"[$\d]", " ".join(first.split()[:6])) or "?" in first)
    parts["hook"] = 25 if opens and n <= 13 else 12 if opens and n <= 16 else 0
    if parts["hook"] < 25:
        probs.append(f"hook: first line {n} words{'' if opens else ', no number or question'}")
    hook_text = " ".join(sc[0]["lines"]).lower()
    parts["reveal"] = 0 if re.search(r"\b(because|that's why|which is why|the reason is|the answer is)\b", hook_text) else 20
    if not parts["reveal"]:
        probs.append("reveal: scene 1 gives the answer away")
    w = sum(len(x.split()) for c in sc for x in c.get("lines", []))
    parts["length"] = 15 if 75 <= w <= 95 else 7 if w <= 120 else 0
    if parts["length"] < 15:
        probs.append(f"length: {w} spoken words (best 75-95)")
    long = [t for c in sc for t in screen_texts(c) if len(t) > 18]
    parts["captions"] = 10 if not long else 5 if len(long) == 1 else 0
    if long:
        probs.append(f"captions: too long on screen: {long[:2]}")
    miss = [h for c in sc for h in c.get("hi") or [] if h.lower() not in " ".join(c.get("lines", [])).lower()]
    parts["visual"] = 15 if not miss else 7 if len(miss) == 1 else 0
    if miss:
        probs.append(f"visual: highlighted words not said: {miss[:3]}")
    tw = content(s.get("title", ""))
    worst = max((len(tw & content(t)) / max(1, len(tw | content(t)))
                 for t in (taken if taken is not None else taken_titles(stem))), default=0)
    parts["novelty"] = 15 if worst <= 0.4 else 7 if worst <= 0.6 else 0
    if parts["novelty"] < 15:
        probs.append(f"novelty: title overlaps a posted one ({worst:.0%})")
    score = sum(parts.values())
    return {"score": score, "parts": parts, "problems": probs, "pass": score >= PASS}


def last_if_weak(order: list[str]) -> list[str]:
    """next_script.py: scripts under PASS go after every other waiting script."""
    weak = []
    for stem in order:
        try:
            g = grade(json.loads((ROOT / "scripts" / f"{stem}.json").read_text()), stem)
        except (OSError, ValueError):
            continue
        if not g["pass"]:
            weak.append(stem)
            print(f"quality {g['score']}/100, posting later: {stem}: {'; '.join(g['problems'][:3])}", file=sys.stderr)
    return [s for s in order if s not in weak] + weak


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(p, json.dumps(grade(json.loads(Path(p).read_text()), Path(p).stem)))
