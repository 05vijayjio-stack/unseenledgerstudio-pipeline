"""Tighten queued Unseen Ledger scripts to about 30 seconds (owner 2026-12-24: views must grow, hands off).

The first 31 hand-made scripts run 110-140 spoken words (about 45-50 s). Posted ones held few viewers, so before a
script posts, a free GitHub Models writer (GH_MODELS_TOKEN, same as refill.py) rewrites only its spoken lines to
75-90 words: the hook states the shocking fact and the question, the answer waits until after the brand line.

A rewrite is kept only if every check passes, otherwise the original stays as it is:
- every scene, painter and on-screen field unchanged (only "lines" may change);
- no number that the original lines did not already say (the sources stay true);
- the house rules (refill.house_problems: structure, line length, 70-95 words);
- the engine's own speech, rule 23 and layout checks (make_short.py --layout-check);
- an editor pass that the new version is sharper and drops no key fact.
Runs inside refill.py (after each daily upload, free GitHub Actions, no Claude). Next-to-post scripts go first,
PER_RUN a day, each tried at most twice. Usage: python ledger/tighten.py"""
from __future__ import annotations

import copy
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import rank  # noqa: E402
import refill  # noqa: E402

PER_RUN, MAX_TRIES, TARGET = 2, 2, (75, 90)


def spoken_words(s: dict) -> int:
    return sum(len(line.split()) for sc in s.get("scenes", []) for line in sc.get("lines", []))


def needs(s: dict) -> bool:
    return not s.get("tightened") and s.get("tighten_tries", 0) < MAX_TRIES and spoken_words(s) > refill.WORDS[1]


def shape_problems(old: dict, new: dict) -> list[str]:
    """Only the spoken lines may change; no new numbers."""
    p = []
    if len(new.get("scenes", [])) != len(old["scenes"]):
        return [f"keep all {len(old['scenes'])} scenes"]
    for i, (a, b) in enumerate(zip(old["scenes"], new["scenes"])):
        if {k: v for k, v in a.items() if k not in ("lines", "hi")} != {k: v for k, v in b.items() if k not in ("lines", "hi")}:
            p.append(f"scene {i + 1}: change only its lines (and hi); every other field must stay exactly as it was")
        if not b.get("lines"):
            p.append(f"scene {i + 1}: needs at least one line")
        for h in b.get("hi") or []:
            if h.lower() not in " ".join(b.get("lines", [])).lower():
                p.append(f'scene {i + 1}: hi word "{h}" must appear in that scene\'s lines')
    old_vals = [v for sc in old["scenes"] for line in sc.get("lines", []) for _, v, *_ in refill.numbers_in(line)]
    for i, sc in enumerate(new.get("scenes", [])):
        for line in sc.get("lines", []):
            for txt, v, *_ in refill.numbers_in(line):
                if not any(abs(v - o) <= 1e-6 * max(1, abs(o)) for o in old_vals):
                    p.append(f'scene {i + 1}: "{txt}" is not a number the original said; use only the original numbers')
    return p


PROMPT = """Rewrite ONLY the spoken "lines" (and the "hi" highlight words) of this Unseen Ledger Short so it runs about
30 seconds: {lo}-{hi} spoken words in total (it has {n} now). Reply with the full script as one JSON object.

Rules:
- Keep every scene, its painter and every other field exactly as it is (emoji, tag, stamp, values, labels, cards...).
- Every on-screen word and number must still be said in its own scene's lines (the build checks this).
- Use only facts and numbers already in the lines. Add nothing new.
- Scene 1: the shocking fact and the question it raises, in the first line. Do NOT give the answer in scene 1.
- Scene 2 keeps exactly one line: "{brand}"
- The answer comes after scene 2. Last line exactly: "{follow}"
- Lines 6-13 words, plain and punchy, one idea each. Cut any line that doesn't move the story.

Script:
{script}"""

JUDGE = """Two versions of the same YouTube Short script. Reply with JSON only:
{{"sharper": true or false, "lost_key_fact": "" or the key fact the short version lost, "hook_gives_answer": true or false}}
"sharper": the short version hooks harder and is clearer to a business-minded viewer who swipes fast.
"hook_gives_answer": scene 1 of the short version already reveals the answer to its own question.

Long version lines:
{old}

Short version lines:
{new}"""


def lines_of(s: dict) -> str:
    return "\n".join(f"scene {i + 1}: " + " / ".join(sc.get("lines", [])) for i, sc in enumerate(s["scenes"]))


def tighten(path: Path, deadline: float) -> bool:
    old = json.loads(path.read_text())
    msgs = [{"role": "user", "content": PROMPT.format(lo=TARGET[0], hi=TARGET[1], n=spoken_words(old),
                                                      brand=refill.BRAND_LINE, follow=refill.FOLLOW_LINE,
                                                      script=json.dumps(old, ensure_ascii=False, indent=1))}]
    tmp = path.with_name(f"_tight_{path.name}")
    base = set(refill.house_problems(old))
    try:
        for round_ in range(3):
            if time.time() > deadline:
                return False
            try:
                new = refill.parse_json(refill.chat(msgs, 0.5 if round_ == 0 else 0.3))
            except (RuntimeError, ValueError) as e:
                refill.log(path.stem, "tighten writer:", e)
                return False
            merged = copy.deepcopy(old)
            if isinstance(new.get("scenes"), list) and len(new["scenes"]) == len(old["scenes"]):
                for a, b in zip(merged["scenes"], new["scenes"]):
                    if isinstance(b, dict):
                        a["lines"] = [str(x) for x in b.get("lines") or []]
                        if b.get("hi"):
                            a["hi"] = [str(x) for x in b["hi"]]
            probs = (["reply with the full script, all scenes"] if not isinstance(new.get("scenes"), list)
                     else shape_problems(old, merged)
                     + [x for x in refill.house_problems(merged)          # old on-screen issues stay as they were
                        if x not in base or x.startswith("total spoken words")])
            if not probs:
                tmp.write_text(json.dumps(merged, indent=1, ensure_ascii=False) + "\n")
                probs = refill.engine_problems(tmp)
            if not probs:
                try:
                    j = refill.parse_json(refill.chat([{"role": "user", "content": JUDGE.format(
                        old=lines_of(old), new=lines_of(merged))}], 0.1))
                except (RuntimeError, ValueError) as e:
                    refill.log(path.stem, "tighten judge:", e)
                    return False
                if j.get("sharper") and not str(j.get("lost_key_fact") or "").strip() and not j.get("hook_gives_answer"):
                    merged["tightened"] = {"on": date.today().isoformat(), "words_before": spoken_words(old),
                                           "words": spoken_words(merged)}
                    merged.pop("tighten_tries", None)
                    path.write_text(json.dumps(merged, indent=1, ensure_ascii=False) + "\n")
                    refill.log(path.stem, f"tightened {spoken_words(old)} -> {spoken_words(merged)} words")
                    return True
                probs = [f"editor: sharper={j.get('sharper')}, lost key fact: {j.get('lost_key_fact')!r}, "
                         f"hook gives the answer: {j.get('hook_gives_answer')}"]
            refill.log(path.stem, f"tighten round {round_ + 1}: {probs[:3]}")
            msgs += [{"role": "assistant", "content": json.dumps(new, ensure_ascii=False)},
                     {"role": "user", "content": "Fix every problem and reply with the full script JSON.\n- " + "\n- ".join(probs[:10])}]
        return False
    finally:
        tmp.unlink(missing_ok=True)


def main(deadline: float | None = None) -> list[Path]:
    """Tighten up to PER_RUN of the next scripts to post. Returns the files it changed (for the commit)."""
    deadline = deadline or time.time() + 10 * 60
    queue = [s for s in rank.pending() if s not in rank.set_aside()]
    order, recent, rest = [], rank.recent_types(), list(queue)
    while rest:                                  # the same order next_script.py posts in
        nxt = rank.pick(rest, recent)
        order.append(nxt)
        rest.remove(nxt)
        recent = (recent + [rank.type_of(nxt)])[-2:]
    changed, done = [], 0
    for stem in order:
        if done >= PER_RUN or time.time() > deadline:
            break
        p = refill.SCRIPTS / f"{stem}.json"
        s = json.loads(p.read_text())
        if not needs(s):
            continue
        done += 1
        if not tighten(p, deadline):
            s = json.loads(p.read_text())
            s["tighten_tries"] = s.get("tighten_tries", 0) + 1
            p.write_text(json.dumps(s, indent=1, ensure_ascii=False) + "\n")
        changed.append(p)
    return changed


if __name__ == "__main__":
    try:
        print([p.name for p in main()])
    except Exception as e:                       # noqa: BLE001 - never block the day's Short
        print("tighten skipped:", type(e).__name__, e)
