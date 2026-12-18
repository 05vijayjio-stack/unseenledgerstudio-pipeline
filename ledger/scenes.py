"""Scene painters for the pilot Short (s001: why every lighthouse on the Outer Banks is dressed differently).

Each painter draws one frame: fn(c, st) where st is a SceneTime with
  t      seconds since the scene started      dur   scene length
  sent   index of the sentence being spoken   sp    0..1 progress through that sentence
  sstart list of sentence start times (scene-local)
  talk   0..1 voice loudness right now (drives Gus's mouth)
  T      seconds since the video started (for waves/twinkle so motion never jumps)
Painters may append sound cues to st.cues as (scene_time, name).

Layout rules (from the render QC): nothing important in the right-hand 15% between 55% and 85% of the height
(Shorts buttons) or in the bottom 20% (title bar); labels never overlap each other, captions or the mascot.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import cairo

from draw import (text_size, H, INK, W, YELLOW, back_out, coast, ease, ease_out, glow, gus, lerp, lighthouse, moon, pill,
                  rrect, sea, sky, stars, text)

NIGHT_TOP, NIGHT_BOT = (0.02, 0.03, 0.10), (0.10, 0.16, 0.34)
DAY_TOP, DAY_BOT = (0.36, 0.62, 0.92), (0.80, 0.90, 0.98)

# Light characteristics (USCG Light List Vol. II and NPS): Hatteras Fl W 7.5s, Lookout Fl W 15s,
# Bodie Island Fl(2) W 30s = on 2.5, off 2.5, on 2.5, off 22.5.
# Single flashes are drawn 1.4 s long in light-time so they stay visible on screen at 4x speed (~0.35 s).
CODES = {"hatteras": (7.5, [(0.0, 1.4)]), "lookout": (15.0, [(0.0, 1.4)]), "bodie": (30.0, [(0.0, 2.5), (5.0, 7.5)])}
# The four towers north to south, with their daymarks (NPS).
TOWERS = [("currituck", "CURRITUCK", "brick"), ("bodie", "BODIE ISLAND", "bands"),
          ("hatteras", "HATTERAS", "spiral"), ("lookout", "LOOKOUT", "diamonds")]
XS4 = [W * 0.13, W * 0.37, W * 0.61, W * 0.85]


def light_on(name: str, tt: float) -> float:
    period, ons = CODES[name]
    p = tt % period
    for a, b in ons:
        if a <= p < b:
            return min(1.0, (p - a) / 0.12, (b - p) / 0.18 + 0.2)
    return 0.0


@dataclass
class SceneTime:
    t: float
    dur: float
    sent: int
    sp: float
    sstart: list
    talk: float
    T: float
    cues: list = field(default_factory=list)
    sc: dict = field(default_factory=dict)

    def since(self, i: int) -> float:
        """Seconds since sentence i started (negative before it, -1 if there is no sentence i)."""
        return self.t - self.sstart[i] if i < len(self.sstart) else -1.0

    def at(self, when: float) -> bool:
        """True on the one frame where scene time crosses `when` (for sound cues)."""
        return when <= self.t < when + 1 / 30

    def at_sent(self, i: int, delay: float = 0.0) -> bool:
        return i < len(self.sstart) and self.at(self.sstart[i] + delay)


def camera(c, st, push=0.05, cx=W / 2, cy=H / 2, pan=0.0):
    """Slow push-in (and optional sideways pan) over the scene plus a small zoom punch on the cut."""
    k = 1 + push * ease(st.t / max(st.dur, 0.1)) + 0.035 * (1 - ease_out(st.t / 0.35))
    pe = pan * ease(st.t / max(st.dur, 0.1))
    room = min(cx, W - cx)
    if pe and room > abs(pe):              # zoom in just enough that a pan never shows the canvas edge
        k = max(k, 1.005 / (1 - abs(pe) / room))
    c.translate(cx, cy)
    c.scale(k, k)
    c.translate(-cx - pe, -cy)


def beam(c, x, y, ang, length, alpha):
    """A soft searchlight wedge from the lamp."""
    if alpha <= 0.01:
        return
    c.save()
    c.translate(x, y)
    c.rotate(ang)
    g = cairo.LinearGradient(0, 0, length, 0)
    g.add_color_stop_rgba(0, 1, 0.95, 0.7, 0.55 * alpha)
    g.add_color_stop_rgba(1, 1, 0.95, 0.7, 0)
    c.set_source(g)
    c.move_to(0, -6)
    c.line_to(length, -length * 0.09)
    c.line_to(length, length * 0.09)
    c.line_to(0, 6)
    c.close_path()
    c.fill()
    c.restore()


def fog(c, t, y, alpha=0.18):
    for i in range(4):
        x = ((t * (18 + 7 * i) + i * 400) % (W + 900)) - 450
        g = cairo.RadialGradient(x, y + i * 40, 10, x, y + i * 40, 420)
        g.add_color_stop_rgba(0, 0.8, 0.85, 0.95, alpha)
        g.add_color_stop_rgba(1, 0.8, 0.85, 0.95, 0)
        c.set_source(g)
        c.paint()


def ship_deck(c, st, night=True):
    """Gus's ship: rocking bow deck and railing across the bottom of the frame."""
    roll = 0.022 * math.sin(st.T * 1.1)
    c.save()
    c.translate(W / 2, H)
    c.rotate(roll)
    c.translate(-W / 2, -H)
    c.move_to(-60, H * 0.80)
    c.line_to(W + 60, H * 0.77)
    c.line_to(W + 60, H + 60)
    c.line_to(-60, H + 60)
    c.close_path()
    g = cairo.LinearGradient(0, H * 0.76, 0, H)
    if night:
        g.add_color_stop_rgb(0, 0.30, 0.18, 0.10)
        g.add_color_stop_rgb(1, 0.13, 0.07, 0.04)
    else:
        g.add_color_stop_rgb(0, 0.62, 0.42, 0.24)
        g.add_color_stop_rgb(1, 0.38, 0.24, 0.12)
    c.set_source(g)
    c.fill()
    c.set_source_rgba(0, 0, 0, 0.3)
    c.set_line_width(3)
    for i in range(1, 6):
        y = H * 0.80 + i * 70
        c.move_to(-60, y)
        c.line_to(W + 60, y - 30)
    c.stroke()
    c.set_source_rgb(*((0.24, 0.14, 0.07) if night else (0.48, 0.30, 0.15)))
    c.set_line_width(14)
    c.move_to(-60, H * 0.725)
    c.line_to(W + 60, H * 0.695)
    c.stroke()
    c.set_line_width(9)
    for i in range(9):
        x = -20 + i * 140
        c.move_to(x, H * 0.725 - i * 3.3)
        c.line_to(x, H * 0.80 - i * 3.4)
    c.stroke()
    c.restore()


GUS_X, GUS_Y, GUS_S = W * 0.27, H * 0.62, 1.1        # Gus's spot on the deck, the same in every deck shot


def plate(c, x, y, s, alpha=1.0, size=30):
    """Small dark name plate under a tower."""
    if alpha > 0.01:
        pill(c, x, y, s, size=size, alpha=alpha)


# ------------------------------------------------------------------ 1. hook: four towers, four outfits

def hook(c, st):
    c.save()
    camera(c, st, push=0.10, cy=H * 0.42)
    sky(c, DAY_TOP, DAY_BOT, 0, H * 0.55)
    glow(c, W * 0.15, H * 0.10, 260, (1, 0.95, 0.7), 0.5)
    hy = H * 0.50
    coast(c, hy + 4, st.T, night=False, seed=2)
    for i, (_, _, pat) in enumerate(TOWERS):
        lighthouse(c, XS4[i], hy + 2, 380, pat, lamp=0, night=False)
    sea(c, hy + 10, st.T, night=False)
    for i in range(4):                     # a "?" pops over each tower as "dressed differently" is said
        q = back_out((st.since(0) - 1.2 - i * 0.22) / 0.3)
        if q > 0:
            text(c, "?", XS4[i], hy - 440, 100 * q, fill=YELLOW, sw=14)
        if st.at_sent(0, 1.2 + i * 0.22):
            st.cues.append((st.t, "pop"))
    c.restore()
    ship_deck(c, st, night=False)
    k = back_out((st.t - 0.25) / 0.45)
    if k > 0:
        gus(c, GUS_X, GUS_Y + (1 - k) * 400, GUS_S, talk=st.talk, t=st.T, look=0.7, arm="glass", prop="spyglass",
            brow=0.6 if st.sent == 0 else -0.4)
    if st.at(0.25):
        st.cues.append((st.t, "whoosh"))


# ------------------------------------------------------------------ 2. channel opener (video rule 18)

def _rays(c, st, cy):
    sky(c, (1.0, 0.86, 0.18), (1.0, 0.70, 0.12))
    c.save()
    c.translate(W / 2, cy)
    c.rotate(st.T * 0.18)
    for i in range(12):
        c.set_source_rgba(1, 1, 1, 0.16)
        c.move_to(0, 0)
        c.arc(0, 0, 1500, i * math.pi / 6, i * math.pi / 6 + math.pi / 12)
        c.close_path()
        c.fill()
    c.restore()


def opener(c, st):
    """Channel opener, the same in every Short (rule 18): sun rays, Gus waving, floating question marks."""
    _rays(c, st, H * 0.32)
    for i in range(7):                             # question marks drift up around the title, every episode
        ph = i * 0.9
        x = W * (0.10 + 0.13 * i)
        y = H * 0.97 - ((st.t * 90 + i * 130) % 480)   # below the title and pill only, never across them
        a = 0.55 * min(1, st.t / 0.4) * max(0, min(1, (y - H * 0.72) / 60))
        c.save()
        c.translate(x, y)
        c.rotate(0.25 * math.sin(st.T * 1.5 + ph))
        text(c, "?", 0, 0, 90 + 20 * (i % 3), fill=(1, 1, 1), stroke=INK, sw=10, alpha=a)
        c.restore()
    k = back_out(st.t / 0.45)
    gus(c, W / 2, H * 0.27 + (1 - k) * 300, 1.25, talk=st.talk, t=st.T, mood="smile", arm="up", wave=st.t, brow=0.6)
    if st.at(0.0):
        st.cues.append((st.t, "sting"))
    k2 = back_out((st.t - 0.3) / 0.4)
    if k2 > 0:
        c.save()
        c.translate(W / 2, H * 0.58)
        c.scale(k2, k2)
        text(c, "GUS ASKS WHY", 0, 0, 108, fill=(1, 1, 1), sw=18)
        c.restore()
    k3 = ease_out((st.t - 0.8) / 0.4)
    if k3 > 0:
        pill(c, W / 2, H * 0.65, "tiny questions, true answers", size=42, alpha=k3)


# ------------------------------------------------------------------ 3. map: the Graveyard of the Atlantic

OB = [(36.55, -75.87), (36.30, -75.80), (36.05, -75.68), (35.85, -75.57), (35.60, -75.47), (35.40, -75.49),
      (35.25, -75.52), (35.21, -75.70), (35.12, -75.95), (35.03, -76.10), (34.85, -76.30), (34.70, -76.45),
      (34.60, -76.53), (34.66, -76.70)]
MAINLAND = [(36.55, -76.05), (36.25, -75.98), (35.95, -75.85), (35.70, -75.85), (35.45, -76.05), (35.30, -76.35),
            (35.15, -76.55), (35.00, -76.65), (34.85, -76.75), (34.72, -76.95)]
PINS = [("CURRITUCK", (36.377, -75.830)), ("BODIE ISLAND", (35.818, -75.563)),
        ("HATTERAS", (35.251, -75.529)), ("LOOKOUT", (34.623, -76.524))]
WRECKS = [(35.12, -75.28), (35.42, -75.22), (34.92, -75.62), (35.68, -75.22), (36.05, -75.42), (34.78, -76.05)]


def _proj(lat, lon):
    return W * 0.40 + (lon + 76.0) * 420, H * 0.44 - (lat - 35.55) * 490


def map_scene(c, st):
    c.save()
    camera(c, st, push=0.06, cy=H * 0.45)
    sky(c, (0.05, 0.16, 0.30), (0.02, 0.07, 0.16))
    c.set_line_width(2)
    for j in range(26):
        y = 120 + j * 70
        c.set_source_rgba(1, 1, 1, 0.05)
        c.move_to(0, y)
        for x in range(0, W + 40, 40):
            c.line_to(x, y + 8 * math.sin(x / 90 + st.T * 0.8 + j))
        c.stroke()
    c.move_to(-200, -20)
    for lat, lon in MAINLAND:
        c.line_to(*_proj(lat, lon))
    c.line_to(-200, H + 20)
    c.close_path()
    c.set_source_rgb(0.20, 0.36, 0.25)
    c.fill()
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    for wdt, col in ((26, (0.95, 0.85, 0.6)), (12, (0.99, 0.93, 0.75))):
        c.move_to(*_proj(*OB[0]))
        for p in OB[1:]:
            c.line_to(*_proj(*p))
        c.set_line_width(wdt)
        c.set_source_rgb(*col)
        c.stroke()
    for i, (lat, lon) in enumerate(WRECKS):        # ships appear, tip over and sink, one after another
        t0 = 0.3 + i * 0.35
        k = back_out((st.t - t0) / 0.3)
        if k <= 0:
            continue
        sink = ease((st.t - t0 - 0.7) / 1.3)
        x, y = _proj(lat, lon)
        c.save()
        c.translate(x, y)
        c.rectangle(-70, -90, 140, 104)            # waterline: the hull disappears below it
        c.clip()
        c.translate(0, sink * 70)
        c.scale(k, k)
        c.rotate(-0.15 - 0.9 * sink)
        c.set_source_rgb(0.9, 0.9, 0.9)
        c.move_to(-30, 0)
        c.line_to(30, 0)
        c.line_to(18, 16)
        c.line_to(-18, 16)
        c.close_path()
        c.fill()
        c.set_line_width(4)
        c.move_to(0, 0)
        c.line_to(0, -40)
        c.stroke()
        c.move_to(0, -38)
        c.line_to(22, -14)
        c.line_to(0, -14)
        c.close_path()
        c.fill()
        c.restore()
        if st.at(t0 + 0.7):
            st.cues.append((st.t, "bubble"))
    for i, (name, (lat, lon)) in enumerate(PINS):  # lighthouse pins, names to the right in open water
        k = back_out((st.t - 0.1 - i * 0.12) / 0.4)
        if k <= 0:
            continue
        x, y = _proj(lat, lon)
        glow(c, x, y, 46, (1, 0.9, 0.5), 0.6 * k)
        c.set_source_rgb(*YELLOW)
        c.arc(x, y, 12 * k, 0, 2 * math.pi)
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.set_line_width(4)
        c.stroke()
        text(c, name, x + 32, y + 13, 36, fill=(1, 1, 1), sw=8, weight="ExtraBold", align="left", alpha=min(1, k))
    k = ease_out(st.since(1) / 0.45) if len(st.sstart) > 1 else 0
    if k > 0:
        c.save()
        c.translate(W * 0.47, H * 0.085)
        c.scale(0.9 + 0.1 * k, 0.9 + 0.1 * k)
        text(c, "GRAVEYARD", 0, 0, 112, fill=(1, 1, 1), sw=18, alpha=k)
        text(c, "OF THE ATLANTIC", 0, 96, 72, fill=YELLOW, sw=14, alpha=k)
        c.restore()
    c.restore()


# ------------------------------------------------------------------ 4. night, on deck: which one?

def night_deck(c, st):
    c.save()
    camera(c, st, push=0.09, cy=H * 0.45)
    sky(c, NIGHT_TOP, NIGHT_BOT, 0, H * 0.5)
    stars(c, st.T, 0.8)
    moon(c, W * 0.82, H * 0.10, 40)
    hy = H * 0.46
    coast(c, hy + 4, st.T, seed=9)
    tx = W * 0.66
    on = light_on("hatteras", st.t + 7.2)
    top = lighthouse(c, tx, hy + 2, 170, "plain", lamp=0.25 + 0.75 * on, glow_r=220)
    sweep = 0.35 * math.sin(st.T * 0.9)
    beam(c, tx, top, math.pi + sweep, 900, 0.35 + 0.65 * on)
    beam(c, tx, top, sweep, 600, 0.25 + 0.5 * on)
    sea(c, hy + 10, st.T, night=True, glints=[(tx, 0.3 + 0.7 * on)])
    fog(c, st.T, hy - 40, 0.12)
    c.restore()
    ship_deck(c, st, night=True)
    gus(c, GUS_X, GUS_Y, GUS_S, talk=st.talk, t=st.T, look=0.8, brow=-0.6 if st.sent >= 1 else 0.2,
        arm="glass" if st.sent < 1 else "shrug", prop="spyglass" if st.sent < 1 else None)
    s = st.since(1)
    for i, (dx, dy) in enumerate(((-80, -270), (0, -320), (80, -270))):
        k = back_out((s - i * 0.12) / 0.3)
        if k > 0:
            text(c, "?", GUS_X + dx * GUS_S, GUS_Y + dy * GUS_S, 120 * k, fill=YELLOW, sw=14)


# ------------------------------------------------------------------ 5. the blink codes

ROW = [("hatteras", "HATTERAS", "1 flash every 7.5 s"), ("lookout", "LOOKOUT", "1 flash every 15 s"),
       ("bodie", "BODIE ISLAND", "2 blinks, then dark")]
SPEED = 4.0          # the timeline below the towers runs 4x real time (labelled on screen)


def codes(c, st):
    focus = {k: i for i, k in enumerate(st.sc.get("code_lines", (2, 3, 4)))}.get(st.sent, -1)
    # each tower's code restarts when its line starts, so its first flash lands on its name
    tt = (st.since(st.sent) if focus >= 0 else st.t) * SPEED
    c.save()
    camera(c, st, push=0.03)
    sky(c, NIGHT_TOP, NIGHT_BOT, 0, H * 0.52)
    stars(c, st.T, 0.7)
    hy = H * 0.50
    coast(c, hy + 4, st.T, seed=5)
    xs = [W * 0.17, W * 0.46, W * 0.75]
    glints = []
    for i, (name, label, _) in enumerate(ROW):
        lit = focus == i
        on = light_on(name, tt) if lit else (0.3 if focus == -1 else 0.0)   # before the codes: all glow evenly
        top = lighthouse(c, xs[i], hy + 2, 420 if focus == i else 370, "plain", lamp=on, glow_r=260)
        beam(c, xs[i], top, math.pi, 520, on * 0.9)
        beam(c, xs[i], top, 0, 520, on * 0.9)
        glints.append((xs[i], on))
        prev = light_on(name, tt - SPEED / 30) if lit else 1.0
        if lit and on > 0.5 >= prev:
            st.cues.append((st.t, f"bell{i}"))
    sea(c, hy + 10, st.T, night=True, glints=glints)
    for i, (name, label, _) in enumerate(ROW):
        plate(c, xs[i], hy + 58, label, alpha=1.0 if focus in (-1, i) else 0.45, size=32)
    # code strips: 30 s of each light with a moving playhead; text on the left, right 15% kept clear
    x0, sw_, sh = 70, 800, 50
    top = H * 0.635
    c.set_source_rgba(0, 0, 0, 0.55)
    rrect(c, x0 - 30, top - 74, sw_ + 60, 3 * 112 + 50, 28)
    c.fill()
    for i, (name, label, note) in enumerate(ROW):
        y = top + i * 112
        dim = 1.0 if focus in (-1, i) else 0.6
        e = text(c, label, x0, y - 14, 38, fill=(1, 1, 1), stroke=None, sw=0, weight="ExtraBold", align="left",
                 alpha=dim)
        text(c, note, x0 + e.x_advance + 22, y - 14, 36, fill=YELLOW, stroke=None, sw=0, weight="SemiBold",
             align="left", alpha=dim)
        c.set_source_rgba(1, 1, 1, 0.10 * dim + 0.04)
        rrect(c, x0, y + 4, sw_, sh, 12)
        c.fill()
        period, ons = CODES[name]
        k = 0
        while k * period < 30:
            for a, b in ons:
                aa, bb = k * period + a, min(30, k * period + b)
                if aa < 30:
                    c.set_source_rgba(1, 0.86, 0.3, dim)
                    rrect(c, x0 + sw_ * aa / 30, y + 8, max(10, sw_ * (bb - aa) / 30), sh - 8, 6)
                    c.fill()
            k += 1
        if focus == i:
            px = x0 + sw_ * ((tt % 30) / 30)
            c.set_source_rgb(1, 1, 1)
            rrect(c, px - 3, y - 2, 6, sh + 12, 3)
            c.fill()
    pill(c, 190, 110, "4x SPEED", size=40, alpha=0.95)
    c.restore()


# ------------------------------------------------------------------ 6. time the gap, check the chart

def chart(c, st):
    c.save()
    camera(c, st, push=0.04)
    sky(c, NIGHT_TOP, NIGHT_BOT, 0, H * 0.62)
    stars(c, st.T, 0.6)
    coast(c, H * 0.62 + 4, st.T, seed=7)
    rate = 7.5 / 1.6                         # the stopwatch runs fast: 7.5 s of light-time in 1.6 s on screen
    gap_on = light_on("hatteras", st.t * rate) if st.t < 2.0 else 0.25   # the two flashes being timed
    top = lighthouse(c, W * 0.78, H * 0.62 + 2, 150, "plain", lamp=gap_on, glow_r=200)
    beam(c, W * 0.78, top, math.pi, 500, gap_on * 0.8)
    sea(c, H * 0.62 + 10, st.T, night=True, glints=[(W * 0.78, gap_on)])
    c.restore()
    ship_deck(c, st, night=True)
    cx, cy, cw, ch = W * 0.47, H * 0.25, 840, 520
    c.save()
    c.translate(cx, cy)
    c.rotate(-0.03)
    c.set_source_rgb(0.93, 0.88, 0.74)
    rrect(c, -cw / 2, -ch / 2, cw, ch, 26)
    c.fill_preserve()
    c.set_source_rgb(*INK)
    c.set_line_width(6)
    c.stroke()
    text(c, "LIGHT LIST", 0, -ch / 2 + 86, 56, fill=INK, stroke=None, sw=0)
    rows = [("Hatteras", "1 flash / 7.5 s"), ("Lookout", "1 flash / 15 s"), ("Bodie Island", "2 blinks, then dark")]
    for i, (a, b) in enumerate(rows):
        y = -ch / 2 + 190 + i * 105
        if i == 0 and st.since(1) > 0.2:
            k = ease_out((st.since(1) - 0.2) / 0.4)
            c.set_source_rgba(1, 0.85, 0.2, 0.8 * k)
            rrect(c, -cw / 2 + 30, y - 62, (cw - 60) * k, 86, 16)
            c.fill()
        text(c, a, -cw / 2 + 56, y, 44, fill=INK, stroke=None, sw=0, weight="ExtraBold", align="left")
        text(c, b, cw / 2 - 56, y, 38, fill=(0.35, 0.25, 0.15), stroke=None, sw=0, weight="SemiBold", align="right")
    c.restore()
    if st.at_sent(1, 0.2):
        st.cues.append((st.t, "pop"))
    s2 = st.since(2) if len(st.sstart) > 2 else -1
    gus(c, GUS_X, GUS_Y, GUS_S, talk=st.talk, t=st.T, look=0.8, arm="up" if s2 > 0 else "down", prop="stopwatch",
        mood="smile" if s2 > 0 else "neutral", brow=0.6 if s2 > 0 else 0)
    rx, ry = W * 0.58, H * 0.555               # the stopwatch count, then "it's Hatteras!", in one open spot
    if s2 <= 0:
        val = min(7.5, st.t * rate)
        k = 1 + 0.15 * math.sin(min(1, max(0, (st.t - 1.6) / 0.3)) * math.pi)
        c.save()
        c.translate(rx, ry)
        c.scale(k, k)
        text(c, f"{val:.1f} s", 0, 0, 120, fill=YELLOW if val >= 7.5 else (1, 1, 1), sw=16)
        c.restore()
        if st.at(1.6):
            st.cues.append((st.t, "bell0"))
    else:
        k = back_out(s2 / 0.4)
        c.save()
        c.translate(rx, ry - 60)
        c.scale(k, k)
        text(c, "IT'S", 0, -10, 60, fill=(1, 1, 1), sw=12)
        text(c, "HATTERAS!", 0, 80, 80, fill=YELLOW, sw=14)
        c.restore()
        if st.at_sent(2):
            st.cues.append((st.t, "pop"))


# ------------------------------------------------------------------ 7. by day: lights off, which one?

def daytime(c, st):
    c.save()
    camera(c, st, push=0.09, pan=30)
    k = ease((st.t + 0.25) / 0.35)           # already day when "By day" is on screen
    sky(c, lerp(NIGHT_TOP, DAY_TOP, k), lerp(NIGHT_BOT, DAY_BOT, k), 0, H * 0.55)
    stars(c, st.T, 1 - k)
    glow(c, W * 0.15, H * 0.10, 260, (1, 0.95, 0.7), 0.5 * k)
    hy = H * 0.50
    coast(c, hy + 4, st.T, night=k < 0.5, seed=2)
    for (name, _, pat), x in zip(TOWERS, XS4):   # Currituck was never painted: always brick
        lighthouse(c, x, hy + 2, 330, pat if name == "currituck" else "plain", lamp=(1 - k) * 0.8, night=k < 0.5,
                   glow_r=200)
    sea(c, hy + 10, st.T, night=k < 0.5)
    for i, x in enumerate(XS4):
        q = back_out((st.since(1) - i * 0.1) / 0.3)
        if q > 0:
            text(c, "?", x, hy - 390, 100 * q, fill=YELLOW, sw=14)
    c.restore()
    ship_deck(c, st, night=k < 0.5)
    gus(c, GUS_X, GUS_Y, GUS_S, talk=st.talk, t=st.T, look=0.7, arm="glass", prop="spyglass",
        brow=-0.6 if st.sent >= 1 else 0.2)


# ------------------------------------------------------------------ 8. paint jobs

PAINT_SENT = {"hatteras": 1, "lookout": 2, "bodie": 3, "currituck": 5}


def paint(c, st):
    c.save()
    camera(c, st, push=0.05)
    sky(c, DAY_TOP, DAY_BOT, 0, H * 0.6)
    glow(c, W * 0.15, H * 0.10, 260, (1, 0.95, 0.7), 0.45)
    hy = H * 0.55
    coast(c, hy + 4, st.T, night=False, seed=2)
    for i, (name, label, pat) in enumerate(TOWERS):
        x = XS4[i]
        s = st.since(PAINT_SENT[name])
        rv = ease_out(s / 0.9) if s > 0 else 0.0
        bounce = 1 + 0.06 * math.sin(min(1, s / 0.5) * math.pi) if 0 < s < 0.5 else 1
        c.save()
        c.translate(x, hy)
        c.scale(bounce, bounce)
        c.translate(-x, -hy)
        unpainted = name == "currituck"            # never painted: red brick from the first frame
        lighthouse(c, x, hy + 2, 380, pat if (rv > 0 or unpainted) else "plain", lamp=0, night=False,
                   reveal=1.0 if unpainted else rv)
        c.restore()
        if st.at_sent(PAINT_SENT[name]):
            st.cues.append((st.t, "paint"))
    sea(c, hy + 10, st.T, night=False)
    for i, (_, label, _) in enumerate(TOWERS):
        plate(c, XS4[i], hy + 62, label, size=28)
    c.restore()


# ------------------------------------------------------------------ 9. gag: they didn't paint it. Bold.

def gag(c, st):
    c.save()
    camera(c, st, push=0.07, cy=H * 0.4)
    sky(c, DAY_TOP, DAY_BOT, 0, H * 0.56)
    hy = H * 0.56
    coast(c, hy + 4, st.T, night=False, seed=4)
    lighthouse(c, W * 0.70, hy + 2, 560, "brick", lamp=0, night=False)
    sea(c, hy + 10, st.T, night=False)
    plate(c, W * 0.70, hy + 62, "CURRITUCK BEACH", size=30)
    c.restore()
    ship_deck(c, st, night=False)
    gus(c, GUS_X, GUS_Y, GUS_S, talk=st.talk, t=st.T, look=0.9, mood="flat", arm="shrug", brow=0.7)


# ------------------------------------------------------------------ 10. wrap: day paint + night blink = name tag

def wrap(c, st):
    c.save()
    camera(c, st, push=0.04)
    hy = H * 0.6
    c.save()
    c.rectangle(0, 0, W / 2, H)
    c.clip()
    sky(c, DAY_TOP, DAY_BOT, 0, H * 0.6)
    coast(c, hy + 4, st.T, night=False)
    lighthouse(c, W * 0.25, hy + 2, 520, "spiral", lamp=0, night=False)
    sea(c, hy + 10, st.T, night=False)
    c.restore()
    c.save()
    c.rectangle(W / 2, 0, W / 2, H)
    c.clip()
    sky(c, NIGHT_TOP, NIGHT_BOT, 0, H * 0.6)
    stars(c, st.T)
    coast(c, hy + 4, st.T)
    on = light_on("hatteras", st.t * 2.0 + 7.0)
    top = lighthouse(c, W * 0.75, hy + 2, 520, "spiral", lamp=on, night=True, glow_r=330)
    beam(c, W * 0.75, top, math.pi * 1.1, 400, on * 0.7)
    sea(c, hy + 10, st.T, night=True, glints=[(W * 0.75, on)])
    c.restore()
    c.set_source_rgb(*INK)
    c.rectangle(W / 2 - 4, 0, 8, H)
    c.fill()
    text(c, "DAY: PAINT", W * 0.25, 190, 58, fill=YELLOW, sw=12)
    text(c, "NIGHT: BLINK", W * 0.75, 190, 58, fill=YELLOW, sw=12)
    s = st.since(1) if len(st.sstart) > 1 else -1
    if s > 0:
        k = back_out(s / 0.35)
        for x in (W * 0.25, W * 0.75):
            c.save()
            c.translate(x, hy - 300)
            c.rotate(-0.08)
            c.scale(k, k)
            c.set_source_rgb(0.86, 0.15, 0.15)
            rrect(c, -150, -95, 300, 190, 20)
            c.fill()
            c.set_source_rgb(1, 1, 1)
            rrect(c, -136, -22, 272, 104, 10)
            c.fill()
            text(c, "HELLO", 0, -40, 44, fill=(1, 1, 1), stroke=None, sw=0)
            text(c, "my name is", 0, -2, 22, fill=(1, 1, 1), stroke=None, sw=0, weight="SemiBold")
            text(c, "HATTERAS", 0, 52, 40, fill=INK, stroke=None, sw=0, weight="ExtraBold")
            c.restore()
        if st.at_sent(1):
            st.cues.append((st.t, "slap"))
    c.restore()


# ------------------------------------------------------------------ 11. end: subscribe beat, next episode

def endcard(c, st):
    _rays(c, st, H * 0.26)
    gus(c, W / 2, H * 0.19, 1.2, talk=st.talk, t=st.T, mood="smile", arm="up", wave=st.t, brow=0.6)
    k = back_out(st.t / 0.4)
    c.save()
    c.translate(W / 2, H * 0.45)               # whole block above 55% height, clear of the Shorts buttons
    c.scale(k, k)
    text(c, "NEXT WHY:", 0, 0, 64, fill=INK, stroke=None, sw=0)
    for j, line in enumerate(st.sc.get("next", "PORT vs STARBOARD").split("\n")):
        size = min(84, 84 * W * 0.84 / max(1, text_size(c, line, 84).x_advance))
        text(c, line, 0, 100 + j * 92, size, fill=(1, 1, 1), sw=16)
    c.restore()


PAINTERS = {"hook": hook, "opener": opener, "map": map_scene, "deck": night_deck, "codes": codes, "chart": chart,
            "day": daytime, "paint": paint, "gag": gag, "wrap": wrap, "end": endcard}
