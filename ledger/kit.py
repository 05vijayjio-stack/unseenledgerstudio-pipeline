"""Shared building blocks for every Short's own scenes (shorts/topics/*.py).

Import what you need:  from kit import *
Everything draws on a 1080 x 1920 frame. Layout rules (render QC): keep important things out of the right 15%
between 55% and 85% of the height (Shorts buttons) and out of the bottom 20% (title bar); labels never overlap
each other, captions (the scene's cap_y band, about 110 px tall) or Gus.
"""

from __future__ import annotations

import math
import random

import cairo

from draw import (GOLD, H, INK, NAVY, PAPER, W, YELLOW, back_out, coast, ease, ease_out, glow, gus, lerp, moon,
                  pill, rrect, sea, sky, stars, text, text_size)
from scenes import DAY_BOT, DAY_TOP, NIGHT_BOT, NIGHT_TOP, beam, camera, fog, ship_deck, _rays

__all__ = ["GOLD", "H", "INK", "NAVY", "PAPER", "W", "YELLOW", "back_out", "coast", "ease", "ease_out", "glow", "gus",
           "lerp", "moon", "pill", "rrect", "sea", "sky", "stars", "text", "text_size", "DAY_BOT", "DAY_TOP",
           "NIGHT_BOT", "NIGHT_TOP", "beam", "camera", "fog", "ship_deck", "rays", "math", "cairo", "random",
           "sun", "clouds", "hills", "ground", "qmarks", "count_up", "stat_card", "label_tag", "arrow", "cue",
           "pop_in", "split", "shade", "poly", "circle", "stamp", "GUSX", "GUSY", "SKY_DUSK"]

SKY_DUSK = ((0.20, 0.18, 0.42), (0.98, 0.62, 0.40))
GUSX, GUSY = W * 0.24, H * 0.62          # Gus's usual spot (lower left), scale about 1.0


def rays(c, st, cy=H * 0.3):
    _rays(c, st, cy)


def shade(col, k):
    """Darken (k < 1) or lighten (k > 1) a colour."""
    if k <= 1:
        return tuple(v * k for v in col)
    return tuple(v + (1 - v) * (k - 1) for v in col)


def poly(c, pts, col=None, alpha=1.0, stroke=None, lw=6):
    c.move_to(*pts[0])
    for p in pts[1:]:
        c.line_to(*p)
    c.close_path()
    if col is not None:
        c.set_source_rgba(*col, alpha)
        c.fill_preserve() if stroke else c.fill()
    if stroke:
        c.set_source_rgba(*stroke, alpha)
        c.set_line_width(lw)
        c.stroke()


def circle(c, x, y, r, col, alpha=1.0, stroke=None, lw=6):
    c.arc(x, y, r, 0, 2 * math.pi)
    c.set_source_rgba(*col, alpha)
    if stroke:
        c.fill_preserve()
        c.set_source_rgba(*stroke, alpha)
        c.set_line_width(lw)
        c.stroke()
    else:
        c.fill()


def sun(c, x, y, r=70, t=0.0, alpha=1.0):
    glow(c, x, y, r * 4, (1, 0.95, 0.7), 0.5 * alpha)
    circle(c, x, y, r * (1 + 0.02 * math.sin(t * 2)), (1, 0.93, 0.55), alpha)


def clouds(c, t, y, n=4, alpha=0.9, speed=12, seed=1, scale=1.0, col=(1, 1, 1)):
    rng = random.Random(seed)
    for i in range(n):
        x0 = rng.random() * (W + 600) - 300
        yy = y + rng.random() * 140
        s = scale * (0.7 + 0.6 * rng.random())
        x = (x0 + t * speed * (0.6 + rng.random())) % (W + 600) - 300
        c.set_source_rgba(*col, alpha)
        for dx, dy, r in ((0, 0, 60), (55, -25, 70), (115, 0, 55), (60, 15, 60)):
            c.arc(x + dx * s, yy + dy * s, r * s, 0, 2 * math.pi)
            c.fill()


def hills(c, y, col, amp=60, wl=380, phase=0.0, y_bottom=H):
    c.move_to(-10, y_bottom)
    for x in range(-10, W + 40, 30):
        c.line_to(x, y - amp * (0.5 + 0.5 * math.sin(x / wl * 6.28 + phase)) - amp * 0.3 * math.sin(x / (wl * 0.37) + phase * 2))
    c.line_to(W + 40, y_bottom)
    c.close_path()
    c.set_source_rgb(*col)
    c.fill()


def ground(c, y, top, bot):
    sky(c, top, bot, y, H)


def qmarks(c, st, pts, start, step=0.18, size=110):
    """Pop a yellow '?' at each point, one after another, from scene time `start`."""
    for i, (x, y) in enumerate(pts):
        q = back_out((st.t - start - i * step) / 0.3)
        if q > 0:
            text(c, "?", x, y, size * q, fill=YELLOW, sw=14)
        if st.at(start + i * step):
            st.cues.append((st.t, "pop"))


def count_up(st, start, dur, value):
    return value * ease_out((st.t - start) / dur)


def pop_in(st, start, dur=0.35):
    return back_out((st.t - start) / dur)


def stat_card(c, x, y, big, small, k, w=None, big_size=120, col=(1, 1, 1), bg=INK, small_col=YELLOW):
    """A dark rounded card with a big number/word and a small line under it; k = 0..1 pop-in."""
    if k <= 0:
        return
    eb = text_size(c, big, big_size)
    es = text_size(c, small, 44, "ExtraBold")
    w = w or max(eb.x_advance, es.x_advance) + 110
    h = big_size + 120
    c.save()
    c.translate(x, y)
    c.scale(k, k)
    c.set_source_rgba(*bg, 0.88)
    rrect(c, -w / 2, -h / 2, w, h, 34)
    c.fill()
    text(c, big, 0, -h / 2 + big_size + 18, big_size, fill=col, stroke=None, sw=0)
    text(c, small, 0, h / 2 - 34, 44, fill=small_col, stroke=None, sw=0, weight="ExtraBold")
    c.restore()


def label_tag(c, x, y, s, k=1.0, size=40, bg=INK, fg=(1, 1, 1)):
    if k > 0:
        c.save()
        c.translate(x, y)
        c.scale(k, k)
        pill(c, 0, 0, s, size=size, bg=bg, fg=fg)
        c.restore()


def arrow(c, x0, y0, x1, y1, k=1.0, col=YELLOW, lw=14, head=36):
    """Arrow that grows from (x0, y0) toward (x1, y1); k = 0..1."""
    if k <= 0:
        return
    x1, y1 = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
    ang = math.atan2(y1 - y0, x1 - x0)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    for col_, w in ((INK, lw + 10), (col, lw)):
        c.set_source_rgb(*col_)
        c.set_line_width(w)
        c.move_to(x0, y0)
        c.line_to(x1 - math.cos(ang) * head * 0.6, y1 - math.sin(ang) * head * 0.6)
        c.stroke()
    pts = [(x1, y1), (x1 - head * math.cos(ang - 0.5), y1 - head * math.sin(ang - 0.5)),
           (x1 - head * math.cos(ang + 0.5), y1 - head * math.sin(ang + 0.5))]
    poly(c, pts, col, stroke=INK, lw=5)


def cue(st, when, name):
    if st.at(when):
        st.cues.append((st.t, name))


def split(c, x, w):
    c.rectangle(x, 0, w, H)
    c.clip()


def stamp(c, x, y, s, k, col=(0.85, 0.15, 0.15), size=90, rot=-0.12):
    """A rubber-stamp word that slams in (k 0..1)."""
    if k <= 0:
        return
    e = text_size(c, s, size)
    c.save()
    c.translate(x, y)
    c.rotate(rot)
    sc = 1 + 0.6 * (1 - min(1, k))
    c.scale(sc, sc)
    c.set_source_rgba(*col, min(1, k))
    c.set_line_width(10)
    rrect(c, -e.x_advance / 2 - 30, -size * 0.95, e.x_advance + 60, size * 1.35, 18)
    c.stroke()
    text(c, s, 0, size * 0.1, size, fill=col, stroke=None, sw=0, alpha=min(1, k))
    c.restore()
