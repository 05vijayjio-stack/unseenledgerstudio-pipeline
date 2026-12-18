"""Per-frame layout safety for the generic Shorts scenes (render fails closed on a bad layout).

Every text and emoji a generic painter draws registers its box (in device pixels, so camera moves count):
    fr = begin(label, st)                         # once per frame, before drawing
    add(c, "label HOT", "text", x0, y0, x1, y1, vis=1.0, group=None)   # box in the current user space
    end()                                         # checks, raises LayoutError naming scene, time and items
Kinds: "text" (any words: labels, cards, stamps), "emoji", "gus" (the mascot's head and body).
Checked only for items that are fully shown (vis > 0.6, vis = alpha or pop-in progress):
  * two items of different groups overlap, where at least one is text, or both are emoji, or one is Gus
  * a text or emoji box leaves the frame (8 px margin)
  * a text or emoji box enters the Shorts UI zones: right 15% between 55% and 85% height, or the bottom 20%
  * a text or emoji box enters the scene's caption band (cap_y from the script; make_short draws captions there)
Items of one group (a card and the words on it, a stamp on its myth card) may overlap each other.
SHORTS_LAYOUT=warn prints problems instead of raising (for looking at stills only; never in the pipeline).
"""

from __future__ import annotations

import os

from draw import H, W

UI_ZONES = (("Shorts buttons (right 15%, 55-85% height)", (W * 0.85, H * 0.55, W, H * 0.85)),
            ("Shorts title bar (bottom 20%)", (0, H * 0.80, W, H)))
MARGIN = 8
VIS_MIN = 0.6
TOL = 2.0          # overlaps of a couple of pixels (anti-aliasing) are ignored


class LayoutError(RuntimeError):
    pass


def caption_band(cap_y: float) -> tuple:
    """Vertical extent make_short's captions can cover for a scene (96 px Inter Black, outline, pop overshoot)."""
    y = H * cap_y
    return (0, y - 112, W, y + 42)


class Frame:
    def __init__(self, label: str, t: float, T: float, cap_y):
        self.label, self.t, self.T = label, t, T
        self.band = caption_band(cap_y) if cap_y is not None else None
        self.items = []

    def add(self, c, name, kind, x0, y0, x1, y1, vis=1.0, group=None):
        pts = [c.user_to_device(x, y) for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        box = (min(xs), min(ys), max(xs), max(ys))
        self.items.append({"name": name, "kind": kind, "box": box, "vis": vis, "group": group or name})
        return box

    def problems(self) -> list:
        out = []
        shown = [it for it in self.items if it["vis"] > VIS_MIN]
        for it in shown:
            if it["kind"] == "gus":
                continue
            x0, y0, x1, y1 = it["box"]
            if x0 < MARGIN or y0 < MARGIN or x1 > W - MARGIN or y1 > H - MARGIN:
                out.append(f"{it['name']} leaves the frame {_fmt(it['box'])}")
            for zname, z in UI_ZONES:
                if _overlap(it["box"], z) > TOL:
                    out.append(f"{it['name']} is in the {zname} {_fmt(it['box'])}")
            if self.band and _overlap(it["box"], self.band) > TOL:
                out.append(f"{it['name']} is in the caption band y {self.band[1]:.0f}-{self.band[3]:.0f} {_fmt(it['box'])}")
        for i, a in enumerate(shown):
            for b in shown[i + 1:]:
                if a["group"] == b["group"]:
                    continue
                kinds = {a["kind"], b["kind"]}
                if kinds == {"gus"}:
                    continue
                if _overlap(a["box"], b["box"]) > TOL:
                    out.append(f"{a['name']} {_fmt(a['box'])} overlaps {b['name']} {_fmt(b['box'])}")
        return out


def _overlap(a, b) -> float:
    """Depth of the overlap of two boxes (0 when apart)."""
    return max(0.0, min(min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])))


def _fmt(b) -> str:
    return "[%d,%d-%d,%d]" % tuple(round(v) for v in b)


_cur: Frame | None = None


def begin(label: str, st, cap_y) -> Frame:
    global _cur
    _cur = Frame(label, st.t, st.T, cap_y)
    return _cur


def add(c, name, kind, x0, y0, x1, y1, vis=1.0, group=None):
    if _cur is not None:
        return _cur.add(c, name, kind, x0, y0, x1, y1, vis, group)
    return None


def end() -> None:
    global _cur
    fr, _cur = _cur, None
    if fr is None:
        return
    probs = fr.problems()
    if probs:
        msg = f"layout check failed in scene {fr.label} at t={fr.t:.2f}s (video {fr.T:.2f}s): " + "; ".join(probs)
        if os.environ.get("SHORTS_LAYOUT") == "warn":
            print("WARNING " + msg, flush=True)
        else:
            raise LayoutError(msg)
