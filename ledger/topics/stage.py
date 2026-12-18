"""g_stage: ONE cutaway scene that keeps building, beat by beat (animal-story format, owner test Dec 5 2026).

Why: the owner's reference Short (a prairie-dog chase story, 65k views on a 655-subscriber channel) keeps a single
picture on screen and adds to it every few seconds ("But ... So ..." beats), instead of cutting to a new card per
line. Here every g_stage scene redraws the same stage: everything earlier g_stage scenes put there is still on
screen, and this scene's beats land on their spoken words.

Script: "module": "generic" as usual; story scenes use "painter": "g_stage" with "beats": a list of events.
Every event has "say": the word in this scene's lines that triggers it (it lands when that word is spoken).

  enter    {"id", "emoji", "x", "y", "size", "from": "left"|"right"|"top"|"pop"}  an animal/thing appears
  tag      {"id", "text"}                         name tag under an actor (say the name: rule 23)
  untag    {"id"}                                 its tag goes away
  move     {"id", "x", "y", "hop": px, "spin": turns, "dur": s}   moves (a jump when hop > 0)
  lunge    {"id", "to": actor id, "reach": 0..1}  darts toward another actor and back (a strike that misses)
  kick     {"id", "to": actor id, "x", "y"}       darts in, the other actor is knocked to (x, y) spinning
  swallow  {"id": eaten, "by": eater, "mouth": [dx, dy], "belly": [dx, dy, r]}  eaten goes in; an x-ray belly
  blast    {"id"}                                 a burst inside the eater's belly (or round an actor) + shake
  spit     {"id", "x", "y", "hop"}                comes back out of its eater, flies to (x, y)
  spray    {"id", "x", "y"}                       a jet of hot droplets and steam from an actor toward (x, y)
  note     {"text", "x", "y", "size", "max_w", "style": "note"|"question"|"answer"|"pop", "keep": bool}
  stamp    {"text", "on": note text}              a red rubber stamp slams onto a note (the "Nope" beat)
  eyes     {"id"}                                 a drawn animal's eyes light up with pulsing rings (this scene only)
  eyesoff  {"id"}                                 a drawn animal's eyes go dark and stay dark
  wander   {"id", "x", "y", "dur"}                zigzags lost toward (x, y), turning this way and that
Drawn animals (no emoji exists): "emoji": "draw:starfish" (orange) or "draw:starfish_blue", a flat five-armed
sea star with a red eye at each arm tip, drawn with code (added Dec 6 2026 for the starfish eyes Short).
Notes and tags are on-screen text, so each one waits for its own word (generic.cue, VIDEO_RULES rule 23).
"keep": false (default for question/stamp/notes on the gag) means the note is gone in later scenes.
Optional per scene: "focus": [x, y, zoom] eases the camera toward a point (zoom <= 1.15) so each beat's frame
is clearly its own picture (the picture check fails two scenes that look the same).

Stage layout (1080 x 1920): captions sit at the top (cap_y 0.15), Gus stands lower left, so the stage uses
y 380-1060 across the frame and x 400-900 down to y 1400. Everything registers with shorts/layout.py.
"""

from __future__ import annotations

import emoji as EM
import layout as LY
import sync
from kit import *  # noqa: F401,F403
from topics.generic import (G, RED, WHITE, back_out, burst, checked, clamp, cue, ease, fit_size, star, world,
                            wrap2)

LAND = 0.10                    # a non-text beat starts this long before its word's estimated start
DUR = {"enter": 0.45, "tag": 0.35, "untag": 0.3, "move": 0.9, "lunge": 0.55, "kick": 0.7, "swallow": 0.9,
       "blast": 1.2, "spit": 0.9, "spray": 1.6, "note": 0.4, "stamp": 0.3, "eyes": 2.4, "eyesoff": 0.6,
       "wander": 2.6}
TEXT_EVENTS = ("tag", "note", "stamp")
STEAM = (1.0, 1.0, 1.0)
HOT = [(1.0, 0.85, 0.25), (1.0, 0.55, 0.15), (0.95, 0.30, 0.12)]


# ------------------------------------------------------------------ timing

def _words(st):
    sc = st.sc
    if sc.get("_words") is None:
        sc["_words"] = sync.word_times(sc.get("lines", []), st.sstart, sc.get("sdur") or [1.5] * len(st.sstart))
    return sc["_words"]


def _when(st, ev):
    hit = sync.spoken_at(ev.get("say", ""), _words(st)) if ev.get("say") else None
    t = (hit[0] - LAND) if hit else st.sstart[0] + 0.3
    return max(0.0, t)


def _text_of(ev):
    return ev.get("text", "")


def timed(st):
    """This scene's events with their start times (texts go through generic.cue so rule 23 is logged/checked)."""
    out = []
    for ev in st.sc.get("beats", []):
        t = _when(st, ev)
        out.append((t, ev))
    out.sort(key=lambda p: p[0])
    return out


# ------------------------------------------------------------------ state

class Actor:
    def __init__(self, ev):
        self.id, self.emoji = ev["id"], ev["emoji"]
        self.x, self.y, self.size = float(ev["x"]), float(ev["y"]), float(ev.get("size", 260))
        self.base = self.size
        self.p = 1.0                 # pop-in progress
        self.rot = 0.0
        self.alpha = 1.0
        self.inside = None           # eater id while swallowed
        self.belly = None            # (dx, dy, r) x-ray window when something is inside
        self.tag, self.tag_p = None, 0.0
        self.tag_word = None
        self.moving = False          # mid-flight: drawn but not layout-checked (it passes over things)
        self.shake = 0.0
        self.dx = self.dy = 0.0      # transient offsets (lunges)
        self.eyes = 1.0              # drawn animals: 1 = eyes lit, 0 = eyes gone (eyesoff)
        self.glow = -1.0             # drawn animals: progress of an "eyes" glow in this scene (-1 = none)


def build(st, t_now):
    """Replay every event up to scene time t_now: earlier g_stage scenes fully, this scene by its clock."""
    actors, notes, fx = {}, [], []
    seq = [(-1e9, ev, True) for ev in st.sc.get("_prior", [])] + [(t, ev, False) for t, ev in timed(st)]
    for t_ev, ev, prior in seq:
        kind = ev["do"]
        if prior and kind in ("note", "stamp") and not ev.get("keep", False):
            continue
        if prior and kind in ("blast", "spray", "lunge", "eyes"):
            continue                                     # transient effects stay in their own scene
        if kind in TEXT_EVENTS and not prior:
            t_ev = cue(st, _text_of(ev), max(t_ev, 0.0))
        u = (t_now - t_ev) / ev.get("dur", DUR[kind]) if not prior else 9.0
        if u <= 0:
            continue
        p = clamp(u)
        a = actors.get(ev.get("id"))
        if kind == "enter":
            a = Actor(ev)
            a.p = p
            side = ev.get("from", "pop")
            if side in ("left", "right") and p < 1:
                x0 = -260 if side == "left" else W + 260
                a.x = lerp(x0, a.x, ease_out(p))
                a.p, a.moving = 1.0, True
            elif side == "top" and p < 1:
                a.y = lerp(-260, a.y, p * p)
                a.p, a.moving = 1.0, True
            actors[a.id] = a
            if not prior:
                fx.append(("cue", t_ev, "whoosh" if side != "pop" else "pop"))
        elif a is None:
            if kind in ("note", "stamp"):
                notes.append({"ev": ev, "p": p, "t": t_ev, "prior": prior})
                if not prior:
                    fx.append(("cue", t_ev, "slap" if kind == "stamp" else "pop"))
            continue
        elif kind == "tag":
            a.tag, a.tag_p = ev["text"], p
        elif kind == "untag":
            a.tag_p = 1 - p if a.tag else 0.0
            if p >= 1:
                a.tag = None
        elif kind == "move":
            u2 = clamp((t_now - t_ev) / ev.get("dur", DUR["move"])) if not prior else 1.0
            x0, y0 = a.x, a.y
            e = ease(u2)
            a.x, a.y = lerp(x0, ev["x"], e), lerp(y0, ev["y"], e) - ev.get("hop", 0) * math.sin(math.pi * u2)
            a.rot = 2 * math.pi * ev.get("spin", 0) * ease(u2)
            a.moving = u2 < 1
            if not prior:
                fx.append(("cue", t_ev, "whoosh"))
        elif kind in ("lunge", "kick"):
            b = actors.get(ev["to"])
            if b is None:
                continue
            reach = ev.get("reach", 0.75 if kind == "lunge" else 0.9)
            k = math.sin(math.pi * p) if p < 1 else 0.0
            a.dx, a.dy = (b.x - a.x) * reach * k, (b.y - a.y) * reach * k
            a.moving = p < 1
            if kind == "lunge":
                fx.append(("speed", a, b, k))
            if kind == "kick" and p > 0.5:
                v = clamp((p - 0.5) / 0.5) if not prior else 1.0
                bx0, by0 = b.x, b.y
                b.x, b.y = lerp(bx0, ev["x"], ease_out(v)), lerp(by0, ev["y"], ease_out(v)) - 120 * math.sin(math.pi * v)
                b.rot = (1 - v) * 0.0 + 2 * math.pi * ease_out(v) if v < 1 else 0.0
                b.moving = v < 1
                if not prior and 0 < (t_now - t_ev) - DUR[kind] * 0.5 < 0.5:
                    fx.append(("star", (a.x + b.x) / 2, (a.y + b.y) / 2, (t_now - t_ev) - DUR[kind] * 0.5))
            if not prior:
                fx.append(("cue", t_ev, "whoosh"))
                if kind == "kick":
                    fx.append(("cue", t_ev + DUR[kind] * 0.5, "slap"))
        elif kind == "swallow":
            eater = actors.get(ev["by"])
            if eater is None:
                continue
            mdx, mdy = ev.get("mouth", [-0.25, 0.05])
            bdx, bdy, br = ev.get("belly", [0.0, 0.18, 0.30])
            mx, my = eater.x + mdx * eater.base, eater.y + mdy * eater.base
            eater.mouth = (mdx, mdy)
            if p < 0.55:                                      # flies (tongue-quick) into the mouth
                v = p / 0.55
                a.x, a.y = lerp(a.x, mx, ease(v)), lerp(a.y, my, ease(v)) - 80 * math.sin(math.pi * v)
                a.size = lerp(a.base, a.base * 0.5, v)
                a.moving = True
            else:
                a.inside = eater.id
                a.x, a.y = eater.x + bdx * eater.base, eater.y + bdy * eater.base
                a.size = a.base * 0.5
                eater.belly = (bdx, bdy, br, clamp((p - 0.55) / 0.45))
            a.tag = None
            if not prior:
                fx.append(("cue", t_ev, "whoosh"))
                fx.append(("cue", t_ev + DUR[kind] * 0.55, "pop"))
        elif kind == "blast":
            host = actors.get(a.inside) if a.inside else a
            if host is None:
                continue
            k = 1 - p
            host.shake = 18 * k * math.sin((t_now - t_ev) * 55)
            if host.belly:
                bdx, bdy, br, _ = host.belly
                fx.append(("blast", host.x + bdx * host.base, host.y + bdy * host.base, br * host.base, p))
            else:
                fx.append(("blast", a.x, a.y, a.size * 0.6, p))
            if not prior:
                fx.append(("cue", t_ev, "slap"))
        elif kind == "spit":
            eater = actors.get(a.inside)
            if eater is None:
                continue
            mdx, mdy = getattr(eater, "mouth", (-0.25, 0.05))
            mx, my = eater.x + mdx * eater.base, eater.y + mdy * eater.base
            v = p
            a.inside = None
            a.x, a.y = lerp(mx, ev["x"], ease_out(v)), lerp(my, ev["y"], ease_out(v)) - ev.get("hop", 160) * math.sin(math.pi * v)
            a.size = lerp(a.base * 0.5, a.base, v)
            a.rot = 2 * math.pi * ease_out(v)
            a.moving = v < 1
            if eater.belly:
                bdx, bdy, br, bp = eater.belly
                eater.belly = (bdx, bdy, br, bp * (1 - clamp(v * 2)))
                if v >= 0.5:
                    eater.belly = None
            fx.append(("slime", mx, my, a.x, a.y, v))
            if not prior:
                fx.append(("cue", t_ev, "whoosh"))
        elif kind == "spray":
            fx.append(("spray", a.x, a.y - a.size * 0.1, ev["x"], ev["y"], (t_now - t_ev)))
            if not prior:
                fx.append(("cue", t_ev, "whoosh"))
        elif kind == "eyes":
            a.glow = p if p < 1 else -1.0
            if not prior:
                fx.append(("cue", t_ev, "pop"))
        elif kind == "eyesoff":
            a.eyes = 1.0 - p
            if not prior:
                fx.append(("cue", t_ev, "pop"))
        elif kind == "wander":
            x0, y0 = a.x, a.y
            a.x = lerp(x0, ev["x"], p) + 70 * math.sin(p * math.pi * 5) * (1 - p * 0.3)
            a.y = lerp(y0, ev["y"], p) + 45 * math.sin(p * math.pi * 3.3)
            a.rot = 0.5 * math.sin(p * math.pi * 4)
            a.moving = p < 1
            if not prior:
                fx.append(("cue", t_ev, "whoosh"))
    return actors, notes, fx


# ------------------------------------------------------------------ drawing

def _belly(c, x, y, r, k, T):
    """An x-ray window in the eater's belly: dark glass, dashed rim, a few ribs."""
    if k <= 0:
        return
    rr = r * back_out(k) if k < 1 else r
    c.save()
    c.arc(x, y, rr, 0, 2 * math.pi)
    c.set_source_rgba(0.08, 0.10, 0.20, 0.78 * min(1, k * 2))
    c.fill_preserve()
    c.set_source_rgba(0.55, 0.95, 1.0, 0.9 * min(1, k * 2))
    c.set_line_width(7)
    c.set_dash([18, 12], T * 30)
    c.stroke()
    c.set_dash([])
    c.set_source_rgba(0.55, 0.95, 1.0, 0.25 * min(1, k * 2))
    c.set_line_width(5)
    for j in (-1, 0, 1):
        c.arc(x, y + j * rr * 0.32, rr * 0.82, math.pi * 1.15, math.pi * 1.85)
        c.stroke()
    c.restore()


def _spray(c, x0, y0, x1, y1, age):
    """A jet of hot droplets arcing from (x0, y0) to (x1, y1), then steam puffs where it lands."""
    if age <= 0 or age > DUR["spray"] + 0.6:
        return
    rng = random.Random(7)
    n = 46
    for i in range(n):
        born = i * 0.022
        u = (age - born) / 0.55
        if not 0 < u < 1:
            continue
        sx, sy = rng.uniform(-16, 16), rng.uniform(-16, 16)
        x = lerp(x0, x1, u) + sx * u
        y = lerp(y0, y1, u) - 140 * math.sin(math.pi * u) + sy * u
        col = HOT[i % 3]
        circle(c, x, y, 12 * (1 - 0.5 * u) + 3, col, alpha=0.95)
    k = clamp((age - 0.45) / 1.2)
    if 0 < k < 1:
        for j in range(7):
            a = j * 0.9
            r = 40 + 60 * k
            circle(c, x1 + math.cos(a) * 60 * k, y1 - 50 * k + math.sin(a) * 30 * k, r, STEAM, alpha=0.55 * (1 - k))


def _speed(c, a, b, k):
    if k <= 0.05:
        return
    ang = math.atan2(b.y - a.y, b.x - a.x)
    c.save()
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_source_rgba(1, 1, 1, 0.75 * k)
    c.set_line_width(8)
    for j in (-1, 0, 1):
        ox, oy = -math.sin(ang) * j * 40, math.cos(ang) * j * 40
        sx, sy = a.x + a.dx + ox, a.y + a.dy + oy
        c.move_to(sx - math.cos(ang) * 60, sy - math.sin(ang) * 60)
        c.line_to(sx - math.cos(ang) * (60 + 180 * k), sy - math.sin(ang) * (60 + 180 * k))
        c.stroke()
    c.restore()


def _slime(c, mx, my, x, y, v):
    if v >= 1:
        return
    rng = random.Random(3)
    for i in range(9):
        u = clamp(v * 1.3 - i * 0.04)
        px, py = lerp(mx, x, u) + rng.uniform(-30, 30), lerp(my, y, u) + rng.uniform(-20, 40) + 90 * u * u
        circle(c, px, py, 10 + 6 * rng.random(), (0.55, 0.85, 0.35), alpha=0.85 * (1 - v))


def _note(c, st, n, idx, notes_by_text):
    ev, p = n["ev"], n["p"]
    style = ev.get("style", "note")
    name = f"note {ev.get('text', '')!r}"
    if ev["do"] == "stamp":
        target = notes_by_text.get(ev.get("on", ""))
        if target is None:
            return
        tx, ty = target["ev"]["x"], target["ev"]["y"]
        size = fit_size(c, ev["text"], ev.get("size", 80), ev.get("max_w", 420))
        stamp(c, tx, ty + 4, ev["text"], p, size=size, rot=-0.12)
        return
    x, y = ev["x"], ev["y"]
    if style == "question":
        lines, size = wrap2(c, ev["text"], ev.get("size", 86), ev.get("max_w", 940), min_size=44)
        lh = size * 1.12
        y0 = y - (len(lines) - 1) * lh / 2
        k = back_out(p) if p < 1 else 1.0
        c.save()
        c.translate(x, y)
        wmax = max(text_size(c, ln, size).x_advance for ln in lines)
        LY.add(c, name, "text", -wmax / 2 - 10, -len(lines) * lh / 2 - size * 0.25, wmax / 2 + 10,
               len(lines) * lh / 2, vis=p, group=name)
        c.scale(k, k)
        for j, ln in enumerate(lines):
            text(c, ln, 0, (y0 - y) + j * lh + size * 0.36, size, fill=YELLOW, sw=12)
        c.restore()
        return
    if style == "answer":
        lines, size = wrap2(c, ev["text"], ev.get("size", 66), ev.get("max_w", 460) - 80, min_size=36)
        lh = size * 1.12
        cw = max(text_size(c, ln, size).x_advance for ln in lines) + 80
        ch_ = len(lines) * lh + 70
        c.save()
        c.translate(x, y + 4 * math.sin(st.T * 1.5))
        LY.add(c, name, "text", -cw / 2, -ch_ / 2 - 26, cw / 2, ch_ / 2, vis=p, group=name)
        k = back_out(p) if p < 1 else 1.0
        c.scale(k, k)
        c.set_source_rgba(*INK, 0.92)
        rrect(c, -cw / 2, -ch_ / 2, cw, ch_, 34)
        c.fill()
        y0 = -(len(lines) - 1) * lh / 2 + size * 0.36
        for j, ln in enumerate(lines):
            text(c, ln, 0, y0 + j * lh, size, fill=WHITE, stroke=None, sw=0)
        pill(c, 0, -ch_ / 2, "THE ANSWER", size=30, bg=YELLOW, fg=INK)
        c.restore()
        return
    size = fit_size(c, ev["text"], ev.get("size", 60), ev.get("max_w", 460), "Black", 26, pad=1.1)
    e = text_size(c, ev["text"], size, "Black")
    pw, ph = e.x_advance + size * 1.1, size * 1.6
    bg = {"note": YELLOW, "pop": (1.0, 0.42, 0.20)}.get(style, YELLOW)
    fg = INK if style == "note" else WHITE
    c.save()
    c.translate(x, y + 3 * math.sin(st.T * 1.8 + idx))
    c.rotate(ev.get("tilt", (-0.04, 0.035, -0.02)[idx % 3]))
    LY.add(c, name, "text", -pw / 2, -ph / 2, pw / 2, ph / 2, vis=p, group=name)
    k = back_out(p) if p < 1 else 1.0
    c.scale(k, k)
    c.set_source_rgba(0, 0, 0, 0.18)
    rrect(c, -pw / 2 + 6, -ph / 2 + 8, pw, ph, 18)
    c.fill()
    c.set_source_rgb(*bg)
    rrect(c, -pw / 2, -ph / 2, pw, ph, 18)
    c.fill_preserve()
    c.set_source_rgb(*INK)
    c.set_line_width(5)
    c.stroke()
    text(c, ev["text"], 0, size * 0.36, size, fill=fg, stroke=None, sw=0, weight="Black")
    c.restore()


def _actor(c, st, a, actors):
    host = actors.get(a.inside) if a.inside else None
    if host is not None and host.belly is None:
        return
    bob = 0.0 if a.moving else 6 * math.sin(st.T * 2.2 + hash(a.id) % 7)
    x, y = a.x + a.dx + a.shake, a.y + a.dy + bob
    if host is not None:
        x += host.shake
    group = host.id if host is not None else a.id
    vis = 0.0 if (a.moving or a.dx or a.dy) else a.p
    r = a.size * 0.45
    LY.add(c, f"{a.id} {a.emoji}", "emoji", x - r, y - r, x + r, y + r, vis=vis, group=group)
    size = a.size * (back_out(a.p) if a.p < 1 else 1.0)
    rot = a.rot + 0.04 * math.sin(st.T * 1.7 + len(a.id))
    if a.emoji.startswith("draw:"):
        DRAWN[a.emoji[5:]](c, x, y, size, rot, a, st.T)
    else:
        EM.draw(c, a.emoji, x, y, size, rot=rot, alpha=a.alpha)
    if a.belly and a.belly[3] > 0:
        bdx, bdy, br, bk = a.belly
        _belly(c, x + bdx * a.base, y + bdy * a.base, br * a.base, bk, st.T)
        for o in actors.values():                    # whatever is inside is drawn in the window, on top
            if o.inside == a.id:
                ox, oy = x + bdx * a.base, y + bdy * a.base
                EM.draw(c, o.emoji, ox + o.shake, oy + 4 * math.sin(st.T * 3), o.size,
                        rot=0.2 * math.sin(st.T * 2.5))


STAR_COLORS = {"starfish": ((1.0, 0.56, 0.24), (0.80, 0.32, 0.10)),
               "starfish_blue": ((0.30, 0.55, 0.95), (0.13, 0.28, 0.66))}
EYE_RED = (0.88, 0.08, 0.12)


def star_tips(x, y, size, rot):
    """Where a drawn starfish's five arm-tip eyes are."""
    R = size * 0.42
    return [(x + R * math.cos(rot - math.pi / 2 + k * 2 * math.pi / 5),
             y + R * math.sin(rot - math.pi / 2 + k * 2 * math.pi / 5)) for k in range(5)]


def _starfish(c, x, y, size, rot, a, T, kind="starfish"):
    """A flat five-armed sea star seen from above: rounded arms, bumpy skin, a red eye at each arm tip."""
    body, rim = STAR_COLORS.get(kind, STAR_COLORS["starfish"])
    R, r = size * 0.41, size * 0.155
    pts = []
    for k in range(10):
        ang = rot - math.pi / 2 + k * math.pi / 5
        rad = R if k % 2 == 0 else r
        pts.append((x + rad * math.cos(ang), y + rad * math.sin(ang)))
    c.save()
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    # soft shadow
    c.save()
    c.translate(10, 14)
    c.move_to(*pts[0])
    for px, py in pts[1:]:
        c.line_to(px, py)
    c.close_path()
    c.set_source_rgba(0, 0, 0, 0.18 * a.alpha)
    c.set_line_width(size * 0.11)
    c.stroke_preserve()
    c.fill()
    c.restore()
    for col, lw in ((rim, size * 0.13), (body, size * 0.085)):
        c.move_to(*pts[0])
        for px, py in pts[1:]:
            c.line_to(px, py)
        c.close_path()
        c.set_source_rgba(*col, a.alpha)
        c.set_line_width(lw)
        c.stroke_preserve()
        c.fill()
    # bumpy skin: rows of dots down each arm, and a ring in the middle
    for k in range(5):
        ang = rot - math.pi / 2 + k * 2 * math.pi / 5
        for j in range(1, 5):
            d = R * (0.18 + 0.17 * j)
            rad = size * (0.028 - 0.003 * j)
            c.arc(x + d * math.cos(ang), y + d * math.sin(ang), rad, 0, 2 * math.pi)
            c.set_source_rgba(1, 1, 1, 0.45 * a.alpha)
            c.fill()
    c.arc(x, y, size * 0.05, 0, 2 * math.pi)
    c.set_source_rgba(*rim, 0.8 * a.alpha)
    c.fill()
    # the eyes
    for k, (ex, ey) in enumerate(star_tips(x, y, size, rot)):
        er = size * 0.034
        if a.eyes < 1:                                   # the spot where the eye was
            c.arc(ex, ey, er, 0, 2 * math.pi)
            c.set_source_rgba(*rim, 0.9 * a.alpha)
            c.fill()
        if a.eyes > 0:
            c.arc(ex, ey, er * (0.4 + 0.6 * a.eyes), 0, 2 * math.pi)
            c.set_source_rgba(*EYE_RED, a.eyes * a.alpha)
            c.fill()
            c.arc(ex - er * 0.3, ey - er * 0.3, er * 0.28, 0, 2 * math.pi)
            c.set_source_rgba(1, 1, 1, 0.9 * a.eyes * a.alpha)
            c.fill()
        if a.glow >= 0 and a.eyes > 0:                   # "eyes" beat: pulsing rings round every eye
            g = a.glow
            for ring in range(2):
                ph = (g * 3 + ring * 0.5) % 1.0
                c.arc(ex, ey, er * (1.4 + 3.2 * ph), 0, 2 * math.pi)
                c.set_source_rgba(1.0, 0.85, 0.2, 0.9 * (1 - ph) * min(1.0, (1 - g) * 4))
                c.set_line_width(6)
                c.stroke()
    c.restore()


DRAWN = {"starfish": lambda c, x, y, s, rot, a, T: _starfish(c, x, y, s, rot, a, T, "starfish"),
         "starfish_blue": lambda c, x, y, s, rot, a, T: _starfish(c, x, y, s, rot, a, T, "starfish_blue")}


def _tag(c, st, a):
    if not a.tag or a.tag_p <= 0 or a.inside:
        return
    y = a.y + a.size * 0.5 + 44
    size = fit_size(c, a.tag, 46, 400, "ExtraBold", 26, pad=1.1)
    e = text_size(c, a.tag, size, "ExtraBold")
    pw, ph = e.x_advance + size * 1.1, size * 1.6
    vis = 0.0 if a.moving else a.tag_p
    c.save()
    c.translate(a.x, y)
    LY.add(c, f"tag {a.tag!r}", "text", -pw / 2, -ph / 2, pw / 2, ph / 2, vis=vis, group=a.id)
    k = back_out(a.tag_p) if a.tag_p < 1 else 1.0
    c.scale(k, k)
    pill(c, 0, 0, a.tag, size=size, bg=INK, fg=WHITE)
    c.restore()


@checked
def g_stage(c, st):
    """{"beats": [...]}: the one growing scene. See the module docstring for the beat types."""
    actors, notes, fx = build(st, st.t)
    for item in fx:
        if item[0] == "cue":
            if st.at(item[1]):
                st.cues.append((st.t, item[2]))
    focus = st.sc.get("focus")
    with world(c, st, push=0.03, pan=0):
        if focus:
            fx_, fy, z = focus
            u = ease(clamp(st.t / 0.8))
            k = 1 + (min(z, 1.15) - 1) * u
            cx, cy = lerp(W / 2, fx_, 0.5 * u), lerp(H / 2, fy, 0.5 * u)
            c.translate(W / 2, H / 2)
            c.scale(k, k)
            c.translate(-cx, -cy)
        _ground(c, st)
        for f in fx:
            if f[0] == "spray":
                _spray(c, *f[1:])
        for a in actors.values():
            if not a.inside:
                _actor(c, st, a, actors)
        for f in fx:
            if f[0] == "blast":
                _, bx, by, br, p = f
                burst(c, bx, by, st.T, 0.9 * (1 - p), n=10, col=(1.0, 0.75, 0.2), r=br * 2.4)
                for j in range(6):
                    a_ = j * 1.05 + st.T
                    star(c, bx + math.cos(a_) * br * (0.6 + p), by + math.sin(a_) * br * (0.6 + p), 16 * (1 - p) + 4,
                         YELLOW, alpha=1 - p)
            elif f[0] == "speed":
                _speed(c, *f[1:])
            elif f[0] == "slime":
                _slime(c, *f[1:])
            elif f[0] == "star":
                _, sx, sy, age = f
                for j in range(5):
                    a_ = j * 1.25
                    star(c, sx + math.cos(a_) * 90 * age * 2, sy + math.sin(a_) * 90 * age * 2, 26 * (1 - age * 2) + 6,
                         YELLOW, alpha=clamp(1 - age * 2))
        for a in actors.values():
            _tag(c, st, a)
        by_text = {n["ev"].get("text", ""): n for n in notes if n["ev"]["do"] == "note"}
        for i, n in enumerate(notes):
            _note(c, st, n, i, by_text)
    G(c, st, look=0.6, brow=0.5, arm=st.sc.get("gus_arm", "point"),
      mood=st.sc.get("gus_mood", "smile"))


def _ground(c, st):
    """A soft shadow line the animals stand on, so the stage reads as one place."""
    y = st.sc.get("_ground", 1000)
    c.save()
    c.set_source_rgba(0, 0, 0, 0.10)
    c.save()
    c.translate(W / 2, y)
    c.scale(1, 0.12)
    c.arc(0, 0, W * 0.55, 0, 2 * math.pi)
    c.restore()
    c.fill()
    c.restore()


PAINTERS = {"g_stage": g_stage}
REQUIRED = {"g_stage": ("beats",)}
EVENT_KEYS = {"enter": ("id", "emoji", "x", "y"), "tag": ("id", "text"), "untag": ("id",),
              "move": ("id", "x", "y"), "lunge": ("id", "to"), "kick": ("id", "to", "x", "y"),
              "swallow": ("id", "by"), "blast": ("id",), "spit": ("id", "x", "y"), "spray": ("id", "x", "y"),
              "note": ("text", "x", "y"), "stamp": ("text", "on"), "eyes": ("id",), "eyesoff": ("id",),
              "wander": ("id", "x", "y")}


def emojis(sc) -> list:
    return [ev["emoji"] for ev in sc.get("beats", []) if ev.get("do") == "enter"]


def link(script: dict) -> None:
    """Check every beat and give each g_stage scene the beats of the g_stage scenes before it (the stage so far)."""
    prior = []
    ids = set()
    for idx, sc in enumerate(script["scenes"]):
        if sc.get("painter") != "g_stage":
            continue
        for j, ev in enumerate(sc["beats"]):
            kind = ev.get("do")
            if kind not in EVENT_KEYS:
                raise ValueError(f"g_stage: scene {idx} beat {j} has unknown 'do' {kind!r}")
            for k in EVENT_KEYS[kind]:
                if k not in ev:
                    raise ValueError(f"g_stage: scene {idx} beat {j} ({kind}) needs {k!r}")
            if not ev.get("say"):
                raise ValueError(f"g_stage: scene {idx} beat {j} ({kind}) needs 'say' (the word it lands on)")
            said = [(t, 0.0) for line in sc.get("lines", []) for t in sync.tokens(line)]
            if not sync.spoken_at(ev["say"], said):
                raise ValueError(f"g_stage: scene {idx} beat {j}: '{ev['say']}' is never said in that scene")
            if kind == "enter":
                ids.add(ev["id"])
                if ev["emoji"].startswith("draw:") and ev["emoji"][5:] not in DRAWN:
                    raise ValueError(f"g_stage: scene {idx} beat {j}: no drawn animal {ev['emoji']!r}")
            elif kind in ("tag", "untag", "move", "lunge", "kick", "swallow", "blast", "spit", "spray", "eyes",
                          "eyesoff", "wander") and ev["id"] not in ids:
                raise ValueError(f"g_stage: scene {idx} beat {j} ({kind}): no actor {ev['id']!r} yet")
        sc["_prior"] = list(prior)
        prior += sc["beats"]


def visual_texts(sc) -> list:
    return [ev["text"] for ev in sc.get("beats", []) if ev.get("do") in TEXT_EVENTS and ev.get("text")]
