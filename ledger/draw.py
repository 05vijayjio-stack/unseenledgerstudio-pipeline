"""Code-drawn cartoon kit for vertical Shorts (pycairo, anti-aliased vector drawing, $0).

Everything here is drawn from code: skies, sea, lighthouses, the mascot (Gus), maps and captions.
Coordinates are for a 1080 x 1920 frame. Colours are (r, g, b) in 0..1.
"""

from __future__ import annotations

import math
import random

import cairo

W, H = 1080, 1920
FONT = "Inter"

INK = (0.07, 0.07, 0.09)
PAPER = (0.97, 0.95, 0.90)
NAVY = (0.12, 0.18, 0.34)
GOLD = (1.0, 0.82, 0.25)
YELLOW = (1.0, 0.86, 0.18)
RED_BRICK = (0.62, 0.22, 0.16)


def ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def ease_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def back_out(x: float, s: float = 1.6) -> float:
    x = min(1.0, max(0.0, x)) - 1
    return x * x * ((s + 1) * x + s) + 1


def lerp(a, b, t):
    if isinstance(a, tuple):
        return tuple(lerp(x, y, t) for x, y in zip(a, b))
    return a + (b - a) * t


def rrect(c, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    c.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    c.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    c.close_path()


def glow(c, x, y, r, col, a):
    """Soft round light: a radial gradient (used for lamps, moon, flashes)."""
    if a <= 0.003:
        return
    g = cairo.RadialGradient(x, y, 0, x, y, r)
    g.add_color_stop_rgba(0, *col, a)
    g.add_color_stop_rgba(0.25, *col, a * 0.45)
    g.add_color_stop_rgba(1, *col, 0)
    c.set_source(g)
    c.arc(x, y, r, 0, 2 * math.pi)
    c.fill()


# ----------------------------------------------------------------- backgrounds

def sky(c, top, bottom, y0=0, y1=H):
    g = cairo.LinearGradient(0, y0, 0, y1)
    g.add_color_stop_rgb(0, *top)
    g.add_color_stop_rgb(1, *bottom)
    c.set_source(g)
    c.rectangle(0, y0, W, y1 - y0)
    c.fill()


_STARS = [(random.Random(i).random() * W, random.Random(i + 999).random() * H * 0.55,
           0.8 + random.Random(i + 7).random() * 2.2, random.Random(i + 3).random() * 6.28) for i in range(140)]


def stars(c, t, alpha=1.0):
    for x, y, r, ph in _STARS:
        a = alpha * (0.45 + 0.4 * math.sin(t * 1.7 + ph))
        c.set_source_rgba(1, 1, 0.95, max(0, a))
        c.arc(x, y, r, 0, 2 * math.pi)
        c.fill()


def moon(c, x, y, r, alpha=1.0):
    glow(c, x, y, r * 4, (0.85, 0.9, 1.0), 0.18 * alpha)
    c.set_source_rgba(0.96, 0.95, 0.86, alpha)
    c.arc(x, y, r, 0, 2 * math.pi)
    c.fill()
    c.set_source_rgba(0.85, 0.84, 0.76, alpha * 0.6)
    for dx, dy, rr in ((-0.3, -0.2, 0.18), (0.25, 0.3, 0.13), (0.1, -0.35, 0.09)):
        c.arc(x + dx * r, y + dy * r, rr * r, 0, 2 * math.pi)
        c.fill()


def sea(c, y0, t, night=True, glints=None):
    """Layered, moving waves from the horizon (y0) down to the bottom of the frame."""
    if night:
        top, bot = (0.06, 0.12, 0.24), (0.02, 0.04, 0.10)
    else:
        top, bot = (0.30, 0.62, 0.80), (0.10, 0.34, 0.55)
    sky(c, top, bot, y0, H)
    rows = 9
    for i in range(rows):
        k = i / (rows - 1)
        y = y0 + (H - y0) * (k ** 1.6) * 0.98 + 6
        amp = 3 + 22 * k
        wl = 90 + 380 * k
        sp = 0.6 + 1.2 * k
        col = lerp(top, bot, k)
        col = tuple(min(1, v * (1.18 if night else 1.1)) for v in col)
        c.move_to(0, H)
        for x in range(0, W + 30, 30):
            yy = y + amp * math.sin(x / wl * 6.28 + t * sp + i * 1.3) + amp * 0.4 * math.sin(x / (wl * 0.47) - t * sp * 1.3)
            c.line_to(x, yy)
        c.line_to(W, H)
        c.close_path()
        c.set_source_rgb(*col)
        c.fill()
        # foam / highlight line
        c.set_line_width(1.5 + 2.5 * k)
        c.set_source_rgba(1, 1, 1, (0.08 if night else 0.22) * (0.5 + k))
        for x in range(0, W, 30):
            yy = y + amp * math.sin(x / wl * 6.28 + t * sp + i * 1.3) + amp * 0.4 * math.sin(x / (wl * 0.47) - t * sp * 1.3)
            if (x // 30 + i) % 5 == 0:
                c.move_to(x, yy)
                c.line_to(x + 18 + 20 * k, yy)
        c.stroke()
    if glints:   # light reflections on the water under each bright lamp: list of (x, strength)
        for gx, s in glints:
            if s <= 0.02:
                continue
            for j in range(14):
                yy = y0 + 12 + j * j * 4.2
                if yy > H:
                    break
                w = 18 + j * 9 * (0.6 + 0.4 * math.sin(t * 3 + j))
                c.set_source_rgba(1, 0.92, 0.6, s * 0.55 * (1 - j / 14))
                rrect(c, gx - w / 2 + 6 * math.sin(t * 2 + j), yy, w, 3 + j * 0.4, 2)
                c.fill()


def coast(c, y, t, night=True, seed=3):
    """A low dark strip of land/dunes on the horizon."""
    rng = random.Random(seed)
    pts = [(x, y - 10 - 18 * abs(math.sin(x / 140 + seed)) - rng.random() * 6) for x in range(-20, W + 60, 40)]
    c.move_to(-20, y + 30)
    for p in pts:
        c.line_to(*p)
    c.line_to(W + 60, y + 30)
    c.close_path()
    c.set_source_rgb(*((0.03, 0.05, 0.09) if night else (0.83, 0.75, 0.55)))
    c.fill()


# ----------------------------------------------------------------- lighthouse

def _tower_path(c, x, base, h, wb, wt):
    c.move_to(x - wb / 2, base)
    c.line_to(x - wt / 2, base - h)
    c.line_to(x + wt / 2, base - h)
    c.line_to(x + wb / 2, base)
    c.close_path()


def _pattern(c, kind, x, base, h, wb, reveal):
    """Paint pattern inside the clipped tower. reveal: 0..1 paints from the bottom up."""
    top = base - h
    ry = base - h * reveal
    c.save()
    c.rectangle(x - wb, ry, wb * 2, base - ry + 2)
    c.clip()
    if kind == "spiral":         # Cape Hatteras: black and white spiral stripes
        c.set_source_rgb(*INK)
        band = h / 7.2
        for i in range(-4, 12):
            y = base - i * band
            c.move_to(x - wb, y)
            c.line_to(x + wb, y - band * 0.9)
            c.line_to(x + wb, y - band * 0.9 - band / 2)
            c.line_to(x - wb, y - band / 2)
            c.close_path()
        c.fill()
    elif kind == "diamonds":     # Cape Lookout: black and white diamond checkers
        c.set_source_rgb(*INK)
        rows = 6
        dh = h / rows
        dw = wb * 0.55
        for r in range(rows + 1):
            y = base - r * dh
            for k in range(-3, 4):
                cx = x + k * dw + (dw / 2 if r % 2 else 0)
                c.move_to(cx, y - dh / 2)
                c.line_to(cx + dw / 2, y)
                c.line_to(cx, y + dh / 2)
                c.line_to(cx - dw / 2, y)
                c.close_path()
        c.fill()
    elif kind == "bands":        # Bodie Island: horizontal black and white bands
        c.set_source_rgb(*INK)
        n = 5
        bh = h / n
        for i in range(n):
            if i % 2 == 1:
                c.rectangle(x - wb, base - (i + 1) * bh, wb * 2, bh)
        c.fill()
    elif kind == "brick":        # Currituck Beach: left unpainted, red brick
        c.set_source_rgb(*RED_BRICK)
        c.rectangle(x - wb, top, wb * 2, h)
        c.fill()
        c.set_source_rgba(0.35, 0.10, 0.07, 0.55)
        c.set_line_width(1.2)
        rows = int(h / 11)
        for r in range(rows):
            y = base - r * 11
            c.move_to(x - wb, y)
            c.line_to(x + wb, y)
            for k in range(-6, 7):
                bx = x + k * 26 + (13 if r % 2 else 0)
                c.move_to(bx, y)
                c.line_to(bx, y - 11)
        c.stroke()
    c.restore()


def lighthouse(c, x, base, h, pattern="plain", lamp=0.0, night=True, reveal=1.0, glow_r=None, flare=True):
    """A lit, shaded (3D-looking) lighthouse tower. lamp: 0..1 brightness of the light."""
    wb, wt = h * 0.30, h * 0.19
    # base house
    c.set_source_rgb(*((0.16, 0.16, 0.2) if night else (0.92, 0.9, 0.86)))
    rrect(c, x - wb * 0.85, base - h * 0.06, wb * 1.7, h * 0.07, 6)
    c.fill()
    _tower_path(c, x, base, h, wb, wt)
    c.save()
    c.clip()
    c.set_source_rgb(*PAPER)
    c.paint()
    if pattern != "plain":
        _pattern(c, pattern, x, base, h, wb, reveal)
    # cylinder shading: dark left, light right, then a rim on the far right
    g = cairo.LinearGradient(x - wb / 2, 0, x + wb / 2, 0)
    if night:
        g.add_color_stop_rgba(0, 0.02, 0.03, 0.10, 0.82)
        g.add_color_stop_rgba(0.55, 0.02, 0.03, 0.10, 0.52)
        g.add_color_stop_rgba(0.85, 0.02, 0.03, 0.10, 0.62)
        g.add_color_stop_rgba(1, 0.02, 0.03, 0.10, 0.85)
    else:
        g.add_color_stop_rgba(0, 0, 0, 0, 0.30)
        g.add_color_stop_rgba(0.6, 1, 1, 1, 0.10)
        g.add_color_stop_rgba(0.78, 1, 1, 1, 0.22)
        g.add_color_stop_rgba(1, 0, 0, 0, 0.25)
    c.set_source(g)
    c.paint()
    c.restore()
    _tower_path(c, x, base, h, wb, wt)
    c.set_source_rgba(*INK, 0.9)
    c.set_line_width(3)
    c.stroke()
    # gallery, lantern room, cap
    top = base - h
    c.set_source_rgb(*INK)
    rrect(c, x - wt * 0.78, top - h * 0.025, wt * 1.56, h * 0.03, 3)
    c.fill()
    lw, lh = wt * 0.78, h * 0.085
    ly = top - h * 0.025 - lh
    c.rectangle(x - lw / 2, ly, lw, lh)
    c.set_source_rgb(*lerp((0.16, 0.2, 0.26), (1.0, 0.93, 0.62), lamp))
    c.fill_preserve()
    c.set_source_rgb(*INK)
    c.set_line_width(3)
    c.stroke()
    for k in (-1, 0, 1):
        c.move_to(x + k * lw / 3.2, ly)
        c.line_to(x + k * lw / 3.2, ly + lh)
    c.set_line_width(2)
    c.stroke()
    c.move_to(x - lw * 0.62, ly)
    c.curve_to(x - lw * 0.4, ly - lh * 0.9, x + lw * 0.4, ly - lh * 0.9, x + lw * 0.62, ly)
    c.close_path()
    c.set_source_rgb(*INK)
    c.fill()
    c.move_to(x, ly - lh * 0.65)
    c.line_to(x, ly - lh * 1.05)
    c.set_line_width(3)
    c.stroke()
    lamp_y = ly + lh / 2
    if lamp > 0.01:
        r = glow_r or h * 0.9
        glow(c, x, lamp_y, r, (1.0, 0.9, 0.55), 0.85 * lamp)
        glow(c, x, lamp_y, r * 0.25, (1, 1, 0.92), 1.0 * lamp)
        if flare:   # horizontal lens streak, like a flash seen head-on
            g = cairo.LinearGradient(x - r * 2.2, 0, x + r * 2.2, 0)
            g.add_color_stop_rgba(0, 1, 0.9, 0.6, 0)
            g.add_color_stop_rgba(0.5, 1, 0.97, 0.85, 0.75 * lamp)
            g.add_color_stop_rgba(1, 1, 0.9, 0.6, 0)
            c.set_source(g)
            rrect(c, x - r * 2.2, lamp_y - 3 - 4 * lamp, r * 4.4, 6 + 8 * lamp, 6)
            c.fill()
    return lamp_y


# ----------------------------------------------------------------- the mascot

def gus(c, x, y, s=1.0, talk=0.0, t=0.0, blink_seed=0.0, look=0.0, brow=0.0, hat=True,
        arm="down", prop=None, mood="neutral", wave=0.0):
    """Gus, the channel's mascot: a round-headed little sea captain. (x, y) is the centre of the head.

    talk: 0..1 mouth opening. look: -1..1 eye direction. brow: -1 (worried) .. 1 (raised).
    arm: "down" | "point" | "up" | "glass" | "shrug". prop: None | "spyglass" | "stopwatch" | "chart".
    """
    c.save()
    c.translate(x, y + math.sin(t * 2.2) * 3 * s)
    c.scale(s, s)
    R = 110
    lw = 7
    # body (coat)
    c.set_source_rgb(*NAVY)
    rrect(c, -78, R * 0.78, 156, 190, 46)
    c.fill_preserve()
    c.set_source_rgb(*INK)
    c.set_line_width(lw)
    c.stroke()
    # coat buttons
    c.set_source_rgb(*GOLD)
    for by in (R * 0.78 + 55, R * 0.78 + 105):
        c.arc(0, by, 8, 0, 2 * math.pi)
        c.fill()
    # legs
    c.set_source_rgb(*INK)
    c.set_line_width(lw + 3)
    for lx in (-34, 34):
        c.move_to(lx, R * 0.78 + 186)
        c.line_to(lx, R * 0.78 + 250)
    c.stroke()
    for lx in (-34, 34):
        rrect(c, lx - 26 + (8 if lx > 0 else -8), R * 0.78 + 238, 52, 22, 10)
        c.fill()

    def arm_line(side, angle, length=120):
        sx = side * 70
        sy = R * 0.78 + 45
        ex = sx + side * length * math.cos(angle)
        ey = sy + length * math.sin(angle)
        c.set_source_rgb(*INK)
        c.set_line_width(lw + 3)
        c.move_to(sx, sy)
        c.line_to(ex, ey)
        c.stroke()
        c.set_source_rgb(*PAPER)
        c.arc(ex, ey, 17, 0, 2 * math.pi)
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.set_line_width(5)
        c.stroke()
        return ex, ey

    left_a, right_a = 1.25, 1.25
    if arm == "point":
        right_a = -0.25
    elif arm == "up":
        right_a = -1.0 + 0.25 * math.sin(wave * 12)
    elif arm == "shrug":
        left_a = right_a = -0.35
    elif arm == "glass":
        right_a = -0.75
        left_a = -0.6
    lh = arm_line(-1, left_a)
    rh = arm_line(1, right_a)
    if prop == "spyglass":
        c.save()
        c.translate(rh[0] - 10, rh[1] - 10)
        c.rotate(-0.55)
        c.set_source_rgb(0.55, 0.38, 0.18)
        rrect(c, -10, -95, 30, 110, 8)
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.set_line_width(5)
        c.stroke()
        c.set_source_rgb(*GOLD)
        rrect(c, -14, -105, 38, 20, 6)
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.stroke()
        c.restore()
    elif prop == "stopwatch":
        cx, cy = rh[0] + 10, rh[1] - 40
        c.set_source_rgb(*PAPER)
        c.arc(cx, cy, 44, 0, 2 * math.pi)
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.set_line_width(6)
        c.stroke()
        c.rectangle(cx - 8, cy - 62, 16, 14)
        c.fill()
        a = t * 4.0 - math.pi / 2
        c.move_to(cx, cy)
        c.line_to(cx + 32 * math.cos(a), cy + 32 * math.sin(a))
        c.set_line_width(5)
        c.set_source_rgb(0.85, 0.15, 0.12)
        c.stroke()
    # head
    c.set_source_rgb(*PAPER)
    c.arc(0, 0, R, 0, 2 * math.pi)
    c.fill_preserve()
    c.set_source_rgb(*INK)
    c.set_line_width(lw)
    c.stroke()
    # cheek shade
    g = cairo.RadialGradient(-30, -30, 10, 0, 0, R)
    g.add_color_stop_rgba(0, 1, 1, 1, 0)
    g.add_color_stop_rgba(1, 0.55, 0.5, 0.45, 0.22)
    c.set_source(g)
    c.arc(0, 0, R - lw / 2, 0, 2 * math.pi)
    c.fill()
    # eyes (blink every few seconds)
    ph = (t + blink_seed) % 3.7
    open_ = 0.12 if ph < 0.12 else 1.0
    ex = 14 * look
    for sx in (-36, 36):
        c.save()
        c.translate(sx + ex, -12)
        c.scale(1, open_)
        c.set_source_rgb(*INK)
        c.arc(0, 0, 13, 0, 2 * math.pi)
        c.fill()
        c.set_source_rgb(1, 1, 1)
        c.arc(4, -5, 4, 0, 2 * math.pi)
        c.fill()
        c.restore()
    # brows
    c.set_source_rgb(*INK)
    c.set_line_width(7)
    for sx in (-36, 36):
        tilt = brow * 8 * (1 if sx > 0 else -1) if brow < 0 else 0
        c.move_to(sx - 18 + ex, -42 - 10 * max(0, brow) - tilt)
        c.line_to(sx + 18 + ex, -42 - 10 * max(0, brow) + tilt)
    c.stroke()
    # mouth
    my = 40
    if talk > 0.08:
        c.save()
        c.translate(ex * 0.5, my)
        c.scale(1, 0.25 + 0.75 * talk)
        c.arc(0, 0, 22, 0, 2 * math.pi)
        c.restore()
        c.set_source_rgb(0.32, 0.06, 0.08)
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.set_line_width(5)
        c.stroke()
    else:
        c.set_line_width(6)
        if mood == "smile":
            c.arc(ex * 0.5, my - 16, 26, 0.35, math.pi - 0.35)
        elif mood == "flat":
            c.move_to(-18 + ex * 0.5, my)
            c.line_to(18 + ex * 0.5, my)
        else:
            c.arc(ex * 0.5, my - 8, 16, 0.5, math.pi - 0.5)
        c.stroke()
    # captain's hat
    if hat:
        c.set_source_rgb(*NAVY)
        c.move_to(-98, -66)
        c.curve_to(-100, -150, 100, -150, 98, -66)
        c.close_path()
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.set_line_width(6)
        c.stroke()
        c.set_source_rgb(*PAPER)
        rrect(c, -104, -78, 208, 24, 10)
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.stroke()
        c.set_source_rgb(*GOLD)          # small anchor badge
        c.set_line_width(5)
        c.move_to(0, -132)
        c.line_to(0, -100)
        c.move_to(-12, -122)
        c.line_to(12, -122)
        c.stroke()
        c.arc(0, -104, 12, 0.2, math.pi - 0.2)
        c.stroke()
    c.restore()


# ----------------------------------------------------------------- text

def text_size(c, s, size, weight="Black"):
    c.select_font_face(f"{FONT} {weight}" if weight else FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    c.set_font_size(size)
    return c.text_extents(s)


def text(c, s, x, y, size, fill=(1, 1, 1), stroke=INK, sw=10, weight="Black", align="center", alpha=1.0):
    e = text_size(c, s, size, weight)
    if align == "center":
        tx = x - e.x_advance / 2
    elif align == "right":
        tx = x - e.x_advance
    else:
        tx = x
    c.move_to(tx, y)
    c.text_path(s)
    if stroke and sw:
        c.set_source_rgba(*stroke, alpha)
        c.set_line_width(sw)
        c.set_line_join(cairo.LINE_JOIN_ROUND)
        c.stroke_preserve()
    c.set_source_rgba(*fill, alpha)
    c.fill()
    c.new_path()
    return e


def caption(c, words, y, pop=1.0, size=96, hi=(), maxw=860, cx=W * 0.47):
    """Big Shorts captions: 1-3 words, white with a heavy outline; highlighted words in yellow."""
    s = " ".join(words)
    e = text_size(c, s, size)
    while e.x_advance > maxw and size > 50:
        size -= 6
        e = text_size(c, s, size)
    c.save()
    k = 0.82 + 0.18 * back_out(pop)
    c.translate(cx, y)
    c.scale(k, k)
    x = -e.x_advance / 2
    for i, w in enumerate(words):
        piece = w + (" " if i < len(words) - 1 else "")
        col = YELLOW if w.strip(".,!?;:'\"").lower() in hi else (1, 1, 1)
        ew = text_size(c, piece, size)
        c.move_to(x, 0)
        c.text_path(w)
        c.set_source_rgb(*INK)
        c.set_line_width(size * 0.2)
        c.set_line_join(cairo.LINE_JOIN_ROUND)
        c.stroke_preserve()
        c.set_source_rgb(*col)
        c.fill()
        x += ew.x_advance
    c.restore()


def pill(c, x, y, s, size=40, bg=(0.07, 0.07, 0.09), fg=(1, 1, 1), alpha=1.0, weight="ExtraBold"):
    e = text_size(c, s, size, weight)
    pw, ph = e.x_advance + size * 1.1, size * 1.6
    c.set_source_rgba(*bg, 0.82 * alpha)
    rrect(c, x - pw / 2, y - ph / 2, pw, ph, ph / 2)
    c.fill()
    text(c, s, x, y + size * 0.36, size, fill=fg, stroke=None, sw=0, weight=weight, alpha=alpha)
    return pw, ph
