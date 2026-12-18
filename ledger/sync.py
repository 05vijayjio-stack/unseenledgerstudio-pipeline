"""Visuals land with the words they show (VIDEO_RULES.md rule 23, owner, Dec 3 2026).

The owner saw on-screen text arrive before the narration said it ("30 MIN" while Gus still asked "why would
your body bother?"). Every on-screen text now waits for its word:

- `word_times(lines, starts, durs)` estimates when each spoken word starts, by letters inside each caption line
  (the same model the captions use, so a visual and its caption word land together).
- `spoken_at(text, words)` finds the first spoken word that names an on-screen text. A text with a number is
  matched by its number ("12% FASTER" waits for "12"); otherwise by any content word, allowing endings
  ("NERVES" matches "nervous", "TREADS" matches "tread").
- `visual_texts(scene)` lists a scene's on-screen texts from its script fields (hook question, labels, stat
  value, compare sides and verdict, chain steps, myth and fact, timeline years, scale labels, gag stamp,
  payoff answer).

Painters call `generic.cue()` so each text appears no earlier than WORD_LEAD before its word, and record what
they did. The render writes those records to sync.json; `check()` fails a Short whose text never comes up in
its own scene's narration, or appears early. Lint runs `script_problems()` before any render, so a script that
shows a word its scene never says is rejected up front.
"""
from __future__ import annotations

import re

WORD_LEAD = 0.15          # a text may start landing this much before its word (its pop-in takes ~0.3 s)
STOP = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "at", "by", "for", "is", "it", "its", "it's",
        "your", "you", "do", "does", "did", "be", "are", "was", "not", "no", "so", "as", "with", "from", "up",
        "why", "what", "how", "who", "this", "that", "than", "then", "vs", "min", "percent", "per", "into",
        "can", "has", "have", "they", "their", "our", "we", "my", "me", "out", "all", "too", "just"}
TIMED_PAINTERS = {"g_hook", "g_labels", "g_stat", "g_compare", "g_chain", "g_myth", "g_timeline", "g_scale",
                  "g_gag", "g_payoff", "g_stage"}


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", str(text).lower().replace(",", ""))


def keys(text: str) -> list[str]:
    """What must be heard for this text: its numbers if it has any, else its content words."""
    # "$20B" / "$412M" on screen is heard as "$20 billion": split a whole number from its unit letter
    toks = tokens(re.sub(r"(?<![\d.])(\d+)([kmbt])\b", r"\1 \2", str(text).lower().replace(",", "")))
    nums = [t for t in toks if t.isdigit()]
    if nums:
        return nums
    return [t for t in toks if t not in STOP and len(t) >= 2]


def same_word(key: str, word: str) -> bool:
    if key == word:
        return True
    if key.isdigit() or word.isdigit():
        return False
    n = 0
    for a, b in zip(key, word):
        if a != b:
            break
        n += 1
    if n == len(key) >= 3:                  # "CUT" -> "cutting"
        return True
    return n >= max(4, min(len(key), len(word)) - 2)


def word_times(lines: list[str], starts: list[float], durs: list[float]) -> list[tuple[str, float]]:
    out = []
    for line, s0, d in zip(lines, starts, durs):
        words = line.split()
        total = sum(len(w) + 1 for w in words) or 1
        at = 0
        for w in words:
            for t in tokens(w):
                out.append((t, s0 + d * at / total))
            at += len(w) + 1
    return out


def spoken_at(text: str, words: list[tuple[str, float]]) -> tuple[float, str] | None:
    ks = keys(text)
    for w, t in words:                      # words are in spoken order: the first match is the earliest
        if any(same_word(k, w) for k in ks):
            return t, w
    return None


def visual_texts(sc: dict) -> list[str]:
    p = sc.get("painter")
    if p == "g_hook":
        return [sc.get("question", "")] if sc.get("question") else []
    if p == "g_labels":
        return [x.get("label", x) if isinstance(x, dict) else x for x in sc.get("labels", [])]
    if p == "g_stat":
        return [str(sc.get("value", ""))]
    if p == "g_compare":
        return [sc["left"]["label"], sc["right"]["label"]] + ([sc["verdict"]] if sc.get("verdict") else [])
    if p == "g_chain":
        return [s["label"] for s in sc.get("steps", [])]
    if p == "g_myth":
        return [sc["myth"], sc["fact"]]
    if p == "g_timeline":
        return [str(e["year"]) for e in sc.get("events", [])]
    if p == "g_scale":
        return [sc["small"]["label"], sc["big"]["label"]]
    if p == "g_gag":
        return [sc["stamp"]] if sc.get("stamp") else []
    if p == "g_payoff":
        return [sc["answer"]] if sc.get("answer") else []
    if p == "g_stage":
        return [ev["text"] for ev in sc.get("beats", []) if ev.get("do") in ("tag", "note", "stamp") and ev.get("text")]
    return []


def script_problems(script: dict) -> list[str]:
    """Before render: every on-screen text must be said in its own scene (else it can only arrive early or
    show something unsaid). Timing is checked after render from the painters' records."""
    probs = []
    for k, sc in enumerate(script.get("scenes", [])):
        if sc.get("painter") not in TIMED_PAINTERS:
            continue
        said = [(t, 0.0) for line in sc.get("lines", []) for t in tokens(line)]
        for text in visual_texts(sc):
            if keys(text) and not spoken_at(text, said):
                probs.append(f'scene {k + 1} ({sc["painter"]}): on-screen "{text}" is never said in that scene; '
                             f'say it in the narration (rule 23: pictures land with their words)')
    return probs


def check(records: list[dict]) -> dict:
    """After render: records from the painters (scene, painter, text, shown_at, word_at)."""
    probs, seen = [], set()
    for r in records:
        key = (r["scene"], r["text"])
        if key in seen:
            continue
        seen.add(key)
        if r.get("word_at") is None:
            probs.append(f'scene {r["scene"] + 1}: "{r["text"]}" shows but is never said in that scene')
        elif r["shown_at"] < r["word_at"] - WORD_LEAD - 0.02:
            probs.append(f'scene {r["scene"] + 1}: "{r["text"]}" shows {r["word_at"] - r["shown_at"]:.1f} s '
                         f'before "{r.get("word", "")}" is said')
    return {"passed": not probs, "problems": probs, "checked": len(seen)}
