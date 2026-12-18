"""Generic, data-driven scenes for the daily Shorts (script "module": "generic"; see channel/DAILY_PIPELINE.md).

An LLM writes only the script JSON; these painters render any such script. Every scene:
  * draws the script's theme backdrop (sky, ocean, desert, forest, night, lab, city, snow) with ambient motion,
  * keeps a slow camera move going and pops things in on sentence starts (timings adapt to any narration),
  * has Gus reacting in most scenes,
  * registers every text and emoji box with shorts/layout.py, which fails the render on overlap, off-frame,
    Shorts-UI-zone or caption-band problems.
Illustrations are Twemoji (CC BY 4.0) via shorts/emoji.py.

Stage (1080 x 1920): captions sit at cap_y 0.15 (band about y 176-330). Art lives between y 350 and 1150 across
the frame, plus x 400-905 down to y 1530; Gus stands lower left (x < 400, y > 1180).
"""

from __future__ import annotations

from contextlib import contextmanager

import emoji as EM
import layout as LY
from kit import *  # noqa: F401,F403

WHITE = (1.0, 1.0, 1.0)
RED = (0.86, 0.17, 0.15)
GREEN = (0.20, 0.66, 0.34)
GX, GY, GS = W * 0.19, H * 0.685, 0.8          # Gus's spot in most scenes
SAFE_R = W * 0.85 - 12                          # right edge for anything below 55% height (Shorts buttons)
THEMES = ("sky", "ocean", "desert", "forest", "night", "lab", "city", "snow", "reef")


# =================================================================== small helpers

def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def frac(x):
    return x - math.floor(x)


def bounce_out(x):
    x = clamp(x)
    n, d = 7.5625, 2.75
    if x < 1 / d:
        return n * x * x
    if x < 2 / d:
        x -= 1.5 / d
        return n * x * x + 0.75
    if x < 2.5 / d:
        x -= 2.25 / d
        return n * x * x + 0.9375
    x -= 2.625 / d
    return n * x * x + 0.984375


def beats(st, n, delay=0.3):
    """n appear-times spread over the scene's sentences (item i lands proportionally through the narration)."""
    ss = st.sstart
    sd = st.sc.get("sdur") or [1.5] * len(ss)
    m = len(ss)
    out = []
    for i in range(n):
        u = i * m / n
        j = min(m - 1, int(u))
        out.append(ss[j] + (u - j) * sd[j] + delay)
    return out


SYNC_LOG: list = []          # filled by make_short's dry pass; sync.check() reads it (rule 23)


def cue(st, text, t_default):
    """When an on-screen text may appear: its planned time, but never more than sync.WORD_LEAD before the
    narration says it (rule 23, owner Dec 3 2026: pictures land with their words, never ahead of them)."""
    import sync
    sc = st.sc
    words = sc.get("_words")
    if words is None:
        words = sync.word_times(sc.get("lines", []), st.sstart, sc.get("sdur") or [1.5] * len(st.sstart))
        sc["_words"] = words
    hit = sync.spoken_at(text, words)
    t = t_default if hit is None else max(t_default, hit[0] - sync.WORD_LEAD)
    if sc.get("_k") is not None and sync.keys(text):
        SYNC_LOG.append({"scene": sc["_k"], "painter": sc.get("painter"), "text": str(text),
                         "shown_at": round(t, 2), "word_at": None if hit is None else round(hit[0], 2),
                         "word": None if hit is None else hit[1]})
    return t


def sent_end(st, i):
    sd = st.sc.get("sdur") or [1.5] * len(st.sstart)
    return st.sstart[i] + sd[i]


def cue_at(st, when, name):
    if st.at(when):
        st.cues.append((st.t, name))


def fit_size(c, s, size, max_w, weight="Black", min_size=24, pad=0.0):
    """Largest font size <= size whose advance (+ pad * size) fits max_w."""
    for _ in range(6):
        e = text_size(c, s, size, weight)
        w = e.x_advance + pad * size
        if w <= max_w or size <= min_size:
            break
        size = max(min_size, size * max_w / w - 0.5)
    return size


def wrap2(c, s, size, max_w, weight="Black", min_size=30):
    """One line if it fits at >= 85% of size, else two balanced lines. Returns (lines, size)."""
    one = fit_size(c, s, size, max_w, weight, min_size)
    words = s.split()
    if one >= size * 0.85 or len(words) < 2:
        return [s], one
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        sz = min(fit_size(c, a, size, max_w, weight, min_size), fit_size(c, b, size, max_w, weight, min_size))
        bal = abs(len(a) - len(b))
        if best is None or (sz, -bal) > (best[1], -best[2]):
            best = ([a, b], sz, bal)
    return (best[0], best[1]) if best[1] > one else ([s], one)


def text_box(c, s, x, y, size, weight="Black", align="center", sw=0.0):
    e = text_size(c, s, size, weight)
    tx = x - e.x_advance / 2 if align == "center" else (x - e.x_advance if align == "right" else x)
    return (tx + e.x_bearing - sw / 2, y + e.y_bearing - sw / 2,
            tx + e.x_bearing + e.width + sw / 2, y + e.y_bearing + e.height + sw / 2)


def ttext(c, s, x, y, size, max_w, name, group=None, vis=1.0, fill=WHITE, stroke=INK, sw=None, weight="Black",
          align="center", alpha=1.0, min_size=24, reg=True):
    """Auto-fitted text (shrinks to max_w), drawn and registered."""
    size = fit_size(c, s, size, max_w, weight, min_size)
    sw = size * 0.17 if (sw is None and stroke) else (sw or 0)
    text(c, s, x, y, size, fill=fill, stroke=stroke, sw=sw, weight=weight, align=align, alpha=alpha)
    if reg:
        LY.add(c, name, "text", *text_box(c, s, x, y, size, weight, align, sw), vis=vis, group=group)
    return size


def pop_pill(c, x, y, s, p, name, group=None, size=50, max_w=440, bg=INK, fg=WHITE, weight="ExtraBold"):
    """A rounded label that pops in (p: 0..1 linear progress). Registered at its resting size."""
    if p <= 0:
        return None
    size = fit_size(c, s, size, max_w, weight, 24, pad=1.1)
    e = text_size(c, s, size, weight)
    pw, ph = e.x_advance + size * 1.1, size * 1.6
    c.save()
    c.translate(x, y)
    LY.add(c, name, "text", -pw / 2, -ph / 2, pw / 2, ph / 2, vis=p, group=group)
    k = back_out(p)
    c.scale(k, k)
    pill(c, 0, 0, s, size=size, bg=bg, fg=fg, alpha=min(1, p * 2), weight=weight)
    c.restore()
    return pw, ph


def emo(c, ch, x, y, size, p=1.0, rot=0.0, name=None, group=None, alpha=1.0, squash=1.0, reg=True, vis=None,
        kind="emoji"):
    """Twemoji centred on (x, y), popping in with p; registered (90% box, Twemoji art has a little padding)."""
    if p <= 0 or alpha <= 0:
        return
    if reg:
        r = size * 0.45
        LY.add(c, name or f"emoji {ch}", kind, x - r, y - r, x + r, y + r, vis=p if vis is None else vis,
               group=group)
    EM.draw(c, ch, x, y, size * back_out(p) if p < 1 else size, rot=rot, alpha=alpha, squash=squash)


def ray_exit(ux, uy, hw, hh):
    """Distance from a box centre along unit (ux, uy) to the box edge."""
    tx = hw / abs(ux) if abs(ux) > 1e-6 else 1e9
    ty = hh / abs(uy) if abs(uy) > 1e-6 else 1e9
    return min(tx, ty)


def burst(c, x, y, t, alpha, n=12, col=WHITE, r=900):
    if alpha <= 0.01:
        return
    c.save()
    c.translate(x, y)
    c.rotate(t * 0.25)
    for i in range(n):
        a0 = i * 2 * math.pi / n
        c.move_to(0, 0)
        c.arc(0, 0, r, a0, a0 + math.pi / n)
        c.close_path()
    g = cairo.RadialGradient(0, 0, 40, 0, 0, r)
    g.add_color_stop_rgba(0, *col, alpha)
    g.add_color_stop_rgba(1, *col, 0)
    c.set_source(g)
    c.fill()
    c.restore()


def star(c, x, y, r, col, alpha=1.0, rot=0.0):
    pts = []
    for i in range(10):
        a = rot - math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((x + rr * math.cos(a), y + rr * math.sin(a)))
    poly(c, pts, col, alpha=alpha, stroke=INK, lw=max(2, r * 0.18))


def sparkles(c, x, y, t, start, rx, ry, n=10, grow=110, col=YELLOW):
    """Little stars flying out from the edge of an rx x ry ellipse round (x, y) at scene time `start`."""
    u = (t - start) / 0.8
    if not 0 < u < 1:
        return
    for i in range(n):
        a = i * 2 * math.pi / n + 0.3
        g = grow * ease_out(u)
        star(c, x + (rx + g) * math.cos(a), y + (ry + g) * math.sin(a), 18 * (1 - u) + 4, col, alpha=1 - u,
             rot=u * 3)


def confetti(c, t, start, n=46, seed=5):
    u = t - start
    if u <= 0:
        return
    rng = random.Random(seed)
    cols = [(0.95, 0.30, 0.30), (1, 0.82, 0.2), (0.3, 0.75, 0.95), (0.4, 0.85, 0.45), (0.85, 0.45, 0.95)]
    for i in range(n):
        x0 = rng.random() * W
        sp = 260 + 260 * rng.random()
        y = -40 + (u * sp + rng.random() * 300) % (H * 0.85)
        x = x0 + 40 * math.sin(u * 2 + i)
        c.save()
        c.translate(x, y)
        c.rotate(u * (3 + 4 * rng.random()) + i)
        c.scale(1, 0.35 + 0.65 * abs(math.sin(u * 5 + i)))
        c.set_source_rgba(*cols[i % len(cols)], min(1, u * 3) * 0.95)
        c.rectangle(-11, -6, 22, 12)
        c.fill()
        c.restore()


def G(c, st, x=GX, y=GY, s=GS, slide=False, **kw):
    """Gus, registered (head + body). slide: rise in from below (hook); otherwise a small hop on the cut."""
    vis = 1.0
    if slide:
        k = back_out((st.t - 0.12) / 0.45)
        y = y + (1 - k) * 560 if k < 1 else y
        vis = 1.0 if st.t > 0.6 else 0.0
    else:
        y -= 34 * math.sin(math.pi * clamp(st.t / 0.42))
    kw.setdefault("talk", st.talk)
    kw.setdefault("t", st.T)
    kw.setdefault("mood", "smile")
    gus(c, x, y, s, **kw)
    if st.sc.get("_theme") == "reef":
        dive_helmet(c, x, y, s, kw.get("t", st.T))
    LY.add(c, "Gus", "gus", x - 112 * s, y - 150 * s, x + 112 * s, y + 276 * s, vis=vis, group="gus")
    return y


# =================================================================== theme backdrops (ambient motion)

def birds(c, T, y, n=3, col=INK, alpha=0.7, seed=2):
    c.set_line_width(4)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    for i in range(n):
        x = (T * (55 + 12 * i) + i * 380 + seed * 97) % (W + 300) - 150
        yy = y + 40 * math.sin(i * 2.1 + seed) + 8 * math.sin(T * 0.8 + i)
        f = 10 * math.sin(T * 9 + i * 1.7)
        c.set_source_rgba(*col, alpha)
        c.move_to(x - 22, yy - f)
        c.curve_to(x - 12, yy - 10, x - 4, yy - 4, x, yy + 2)
        c.curve_to(x + 4, yy - 4, x + 12, yy - 10, x + 22, yy - f)
        c.stroke()


def pines(c, y, col, spacing, h, seed, drift, snow=False):
    n = int(W / spacing) + 3
    period = n * spacing
    for i in range(n):
        x = (i * spacing + drift) % period - spacing
        hh = h * (0.7 + 0.6 * frac(math.sin(i * 12.9898 + seed) * 43758.5453))
        base = y + 10 * math.sin(i * 1.3 + seed)
        c.set_source_rgb(*shade(col, 0.7))
        c.rectangle(x - hh * 0.04, base - hh * 0.12, hh * 0.08, hh * 0.14)
        c.fill()
        for k_ in range(3):
            w_ = hh * (0.42 - 0.1 * k_)
            ty = base - hh * (0.1 + 0.27 * k_)
            pts = [(x - w_, ty), (x + w_, ty), (x, ty - hh * 0.42)]
            poly(c, pts, col)
            if snow:
                poly(c, [(x - w_ * 0.35, ty - hh * 0.27), (x + w_ * 0.35, ty - hh * 0.27), (x, ty - hh * 0.42)],
                     (0.97, 0.98, 1.0))


def drift_particles(c, T, n, seed, y0, y1, fall, sway, draw_one):
    for i in range(n):
        a = frac(math.sin(i * 78.233 + seed) * 43758.5453)
        b = frac(math.sin(i * 12.989 + seed * 3) * 24634.6345)
        span = y1 - y0
        y = y0 + (b * span + T * fall * (0.6 + 0.8 * a)) % span
        x = (a * W + sway * math.sin(T * (0.6 + a) + i)) % W
        draw_one(c, x, y, a, b, i)


def bg_sky(c, st):
    T = st.T
    sky(c, (0.33, 0.60, 0.92), (0.80, 0.91, 0.99))
    sun(c, W * 0.86, H * 0.07, r=60, t=T)
    clouds(c, T, H * 0.02, n=3, alpha=0.85, speed=12, seed=3, scale=0.75)
    clouds(c, T, H * 0.40, n=3, alpha=0.45, speed=20, seed=8, scale=1.0)
    birds(c, T, H * 0.36)
    hills(c, H * 0.72, (0.56, 0.79, 0.46), amp=80, wl=460, phase=0.4 + T * 0.03)
    hills(c, H * 0.77, (0.42, 0.68, 0.37), amp=50, wl=320, phase=2.1 + T * 0.06)
    ground(c, H * 0.80, (0.42, 0.68, 0.37), (0.30, 0.52, 0.28))


def bg_ocean(c, st):
    T = st.T
    sky(c, (0.30, 0.60, 0.93), (0.86, 0.94, 0.99))
    sun(c, W * 0.86, H * 0.07, r=60, t=T)
    clouds(c, T, H * 0.02, n=3, alpha=0.85, speed=12, seed=4, scale=0.75)
    clouds(c, T, H * 0.36, n=3, alpha=0.5, speed=18, seed=11, scale=0.9)
    birds(c, T, H * 0.33, col=WHITE, alpha=0.9, seed=5)
    sea(c, H * 0.58, T, night=False)
    bx = (T * 14 + W * 0.65) % (W + 240) - 120                  # a far sailboat crossing
    by = H * 0.585 + 4 * math.sin(T * 1.3)
    poly(c, [(bx - 40, by), (bx + 40, by), (bx + 28, by + 16), (bx - 28, by + 16)], (0.55, 0.30, 0.20))
    poly(c, [(bx, by - 2), (bx, by - 80), (bx + 42, by - 8)], WHITE, alpha=0.95)
    ship_deck(c, st, night=False)


def bg_desert(c, st):
    T = st.T
    sky(c, (0.40, 0.62, 0.90), (0.99, 0.86, 0.64))
    sun(c, W * 0.84, H * 0.075, r=70, t=T)
    glow(c, W * 0.84, H * 0.075, 420, (1, 0.85, 0.5), 0.25)
    clouds(c, T, H * 0.03, n=2, alpha=0.5, speed=9, seed=6, scale=0.7)
    hills(c, H * 0.66, (0.93, 0.75, 0.50), amp=95, wl=520, phase=0.6 + T * 0.012)
    hills(c, H * 0.72, (0.89, 0.66, 0.42), amp=70, wl=380, phase=2.0 + T * 0.025)
    hills(c, H * 0.78, (0.82, 0.58, 0.36), amp=40, wl=300, phase=4.0 + T * 0.045)
    c.set_line_width(3)                                         # heat shimmer
    for j in range(5):
        y = H * (0.60 + 0.035 * j)
        c.set_source_rgba(1, 1, 1, 0.10)
        c.move_to(0, y)
        for x in range(0, W + 30, 30):
            c.line_to(x, y + 5 * math.sin(x / 50 + T * 3 + j))
        c.stroke()
    for i, cx in enumerate((W * 0.06, W * 0.93)):               # saguaro silhouettes
        cy = H * (0.80 + 0.01 * i)
        col = (0.36, 0.52, 0.30)
        c.set_source_rgb(*col)
        rrect(c, cx - 18, cy - 190, 36, 200, 18)
        rrect(c, cx - 62, cy - 130, 22, 70, 11)
        rrect(c, cx - 62, cy - 82, 50, 22, 11)
        rrect(c, cx + 40, cy - 160, 22, 80, 11)
        rrect(c, cx + 12, cy - 102, 50, 22, 11)
        c.fill()
    u = (T * 0.18) % 1.6                                        # tumbleweed rolls through now and then
    if u < 1:
        x = -120 + u * (W + 240)
        y = H * 0.79 - 36 - abs(math.sin(u * 18)) * 40
        c.save()
        c.translate(x, y)
        c.rotate(u * 20)
        c.set_source_rgba(0.55, 0.38, 0.20, 0.9)
        c.set_line_width(4)
        for k_ in range(7):
            c.arc(0, 0, 34 - k_ * 3, k_, k_ + 4.2)
            c.new_sub_path()
        c.stroke()
        c.restore()

    def grain(c, x, y, a, b, i):
        c.set_source_rgba(0.95, 0.85, 0.65, 0.5)
        c.arc(x, y, 2 + 2 * a, 0, 2 * math.pi)
        c.fill()
    for i in range(24):                                          # blowing sand
        a = frac(math.sin(i * 78.233) * 43758.5453)
        x = (a * W + T * (160 + 120 * a)) % (W + 40) - 20
        y = H * (0.60 + 0.25 * frac(i * 0.618)) + 10 * math.sin(T * 2 + i)
        grain(c, x, y, a, 0, i)


def bg_forest(c, st):
    T = st.T
    sky(c, (0.42, 0.70, 0.95), (0.86, 0.95, 0.92))
    sun(c, W * 0.86, H * 0.07, r=56, t=T)
    clouds(c, T, H * 0.02, n=3, alpha=0.8, speed=11, seed=7, scale=0.75)
    birds(c, T, H * 0.40, seed=9)
    hills(c, H * 0.62, (0.48, 0.70, 0.55), amp=110, wl=520, phase=1.0)
    pines(c, H * 0.67, (0.28, 0.52, 0.40), 90, 260, 3, T * 4)
    pines(c, H * 0.75, (0.18, 0.40, 0.28), 130, 360, 7, T * 9)
    ground(c, H * 0.77, (0.30, 0.55, 0.30), (0.20, 0.40, 0.22))
    cols = [(0.93, 0.55, 0.20), (0.85, 0.35, 0.18), (0.55, 0.75, 0.30)]

    def leaf(c, x, y, a, b, i):
        c.save()
        c.translate(x, y)
        c.rotate(st.T * (1 + a) + i)
        c.scale(1, 0.5 + 0.5 * math.sin(st.T * 3 + i))
        c.set_source_rgba(*cols[i % 3], 0.85)
        c.arc(0, 0, 11, 0, 2 * math.pi)
        c.fill()
        c.restore()
    drift_particles(c, T, 16, 4, 0, H * 0.82, 90, 60, leaf)


def bg_night(c, st):
    T = st.T
    sky(c, NIGHT_TOP, NIGHT_BOT)
    stars(c, T)
    moon(c, W * 0.84, H * 0.075, 52)
    u = (T * 0.16) % 1.0                                         # shooting star
    if u < 0.22:
        k = u / 0.22
        x0, y0 = W * 0.15 + k * W * 0.55, H * 0.06 + k * H * 0.10
        g = cairo.LinearGradient(x0, y0, x0 - 160, y0 - 30)
        g.add_color_stop_rgba(0, 1, 1, 1, 0.9 * (1 - k))
        g.add_color_stop_rgba(1, 1, 1, 1, 0)
        c.set_source(g)
        c.set_line_width(4)
        c.move_to(x0, y0)
        c.line_to(x0 - 160, y0 - 30)
        c.stroke()
    hills(c, H * 0.70, (0.10, 0.15, 0.30), amp=110, wl=480, phase=0.8 + T * 0.02)
    hills(c, H * 0.77, (0.06, 0.09, 0.20), amp=60, wl=330, phase=2.4 + T * 0.04)
    ground(c, H * 0.80, (0.06, 0.09, 0.20), (0.03, 0.05, 0.12))
    for i in range(16):                                          # fireflies
        a = frac(math.sin(i * 91.7) * 43758.5)
        b = frac(math.sin(i * 47.3) * 24634.6)
        x = a * W + 50 * math.sin(T * 0.5 + i)
        y = H * (0.42 + 0.40 * b) + 40 * math.sin(T * 0.7 + i * 2)
        on = 0.5 + 0.5 * math.sin(T * 2.5 + i * 1.9)
        glow(c, x, y, 26, (0.85, 1.0, 0.5), 0.7 * on)


def molecule(c, x, y, r, rot, alpha=0.35):
    pts = [(x + r * math.cos(rot + k * 2.1), y + r * math.sin(rot + k * 2.1) * 0.7) for k in range(3)]
    c.set_line_width(6)
    c.set_source_rgba(1, 1, 1, alpha)
    for p in pts:
        c.move_to(x, y)
        c.line_to(*p)
    c.stroke()
    circle(c, x, y, r * 0.32, (0.95, 0.40, 0.40), alpha + 0.2)
    for p in pts:
        circle(c, *p, r * 0.2, (0.95, 0.95, 1.0), alpha + 0.2)


def bg_lab(c, st):
    T = st.T
    sky(c, (0.14, 0.24, 0.38), (0.10, 0.16, 0.28), 0, H * 0.79)
    c.set_source_rgba(1, 1, 1, 0.05)                             # wall tiles
    c.set_line_width(2)
    for y in range(0, int(H * 0.79), 120):
        c.move_to(0, y)
        c.line_to(W, y)
    for x in range(0, W + 1, 120):
        c.move_to(x, 0)
        c.line_to(x, H * 0.79)
    c.stroke()
    glow(c, W * 0.5, H * 0.35, 700, (0.4, 0.8, 1.0), 0.10)
    molecule(c, W * 0.10, H * 0.43, 60, T * 0.4)
    molecule(c, W * 0.91, H * 0.40, 50, -T * 0.5 + 1)
    molecule(c, W * 0.12, H * 0.10, 44, T * 0.3 + 2, alpha=0.25)
    sky(c, (0.24, 0.30, 0.42), (0.12, 0.15, 0.24), H * 0.79, H)   # floor
    c.set_source_rgba(1, 1, 1, 0.06)
    for k_ in range(-8, 9):
        c.move_to(W / 2 + k_ * 70, H * 0.79)
        c.line_to(W / 2 + k_ * 260, H)
    c.stroke()
    for i, (fx, col) in enumerate(((W * 0.62, (0.4, 0.95, 0.6)), (W * 0.74, (0.95, 0.5, 0.9)),
                                   (W * 0.86, (0.4, 0.8, 1.0)))):     # glowing flasks on the floor
        fy = H * 0.86
        glow(c, fx, fy, 70, col, 0.25 + 0.1 * math.sin(T * 2 + i))
        poly(c, [(fx - 14, fy - 70), (fx + 14, fy - 70), (fx + 14, fy - 40), (fx + 40, fy + 20), (fx - 40, fy + 20),
                 (fx - 14, fy - 40)], (0.85, 0.93, 1.0), alpha=0.5, stroke=INK, lw=4)
        poly(c, [(fx - 26, fy - 5), (fx + 26, fy - 5), (fx + 38, fy + 17), (fx - 38, fy + 17)], col, alpha=0.85)

    def bubble(c, x, y, a, b, i):
        r = 7 + 14 * b
        c.set_source_rgba(0.8, 0.95, 1.0, 0.35)
        c.set_line_width(3)
        c.arc(x, y, r, 0, 2 * math.pi)
        c.stroke()
        c.set_source_rgba(1, 1, 1, 0.5)
        c.arc(x - r * 0.35, y - r * 0.35, r * 0.25, 0, 2 * math.pi)
        c.fill()
    drift_particles(c, -T, 22, 6, 0, H * 0.79, 70, 25, bubble)


def bg_city(c, st):
    T = st.T
    sky(c, (0.30, 0.50, 0.86), (0.99, 0.78, 0.62))
    sun(c, W * 0.80, H * 0.08, r=60, t=T)
    clouds(c, T, H * 0.03, n=3, alpha=0.7, speed=12, seed=12, scale=0.75)
    px = (T * 40) % (W + 400) - 200                              # a small plane
    py = H * 0.38 + 10 * math.sin(T * 0.4)
    c.set_source_rgba(1, 1, 1, 0.9)
    rrect(c, px - 34, py - 6, 68, 12, 6)
    poly(c, [(px - 6, py), (px + 12, py), (px - 10, py + 22)], WHITE, 0.9)
    poly(c, [(px - 30, py - 4), (px - 22, py - 4), (px - 34, py - 18)], WHITE, 0.9)
    for layer, (base, col, wmin, hmin, hvar, sp, seed) in enumerate((
            (H * 0.72, (0.52, 0.56, 0.72), 70, 120, 260, 6, 1), (H * 0.80, (0.22, 0.25, 0.38), 90, 160, 330, 12, 2))):
        n = 16
        period = n * 110
        for i in range(n):
            r1 = frac(math.sin(i * 12.9898 + seed) * 43758.5453)
            r2 = frac(math.sin(i * 78.233 + seed) * 24634.6345)
            x = (i * 110 + T * sp) % period - 110
            bw, bh = wmin + 50 * r1, hmin + hvar * r2
            c.set_source_rgb(*col)
            c.rectangle(x, base - bh, bw, bh + 10)
            c.fill()
            if layer == 1:
                for wy in range(int(base - bh + 22), int(base - 10), 34):
                    for wx in range(int(x + 14), int(x + bw - 14), 26):
                        on = frac(math.sin(wx * 3.1 + wy * 1.7) * 999)
                        if on > 0.55:
                            tw = 0.55 + 0.45 * math.sin(T * 1.5 + wx + wy)
                            c.set_source_rgba(1, 0.88, 0.5, 0.75 * tw)
                            c.rectangle(wx, wy, 12, 16)
                            c.fill()
    sky(c, (0.24, 0.24, 0.28), (0.14, 0.14, 0.17), H * 0.80, H)  # street
    c.set_source_rgba(1, 0.9, 0.4, 0.8)
    for k_ in range(9):
        x = (k_ * 160 - T * 220) % (W + 160) - 80
        rrect(c, x, H * 0.88, 80, 12, 6)
        c.fill()


def bg_snow(c, st):
    T = st.T
    sky(c, (0.58, 0.73, 0.92), (0.92, 0.95, 0.99))
    sun(c, W * 0.85, H * 0.07, r=52, t=T, alpha=0.8)
    clouds(c, T, H * 0.02, n=3, alpha=0.8, speed=10, seed=2, scale=0.75)
    hills(c, H * 0.64, (0.86, 0.91, 0.98), amp=130, wl=520, phase=0.5)
    pines(c, H * 0.70, (0.30, 0.48, 0.52), 110, 250, 5, T * 4, snow=True)
    hills(c, H * 0.76, (0.95, 0.97, 1.0), amp=50, wl=360, phase=2.0 + T * 0.03)
    ground(c, H * 0.79, (0.95, 0.97, 1.0), (0.84, 0.89, 0.96))

    def flake(c, x, y, a, b, i):
        c.set_source_rgba(1, 1, 1, 0.85)
        c.arc(x, y, 3 + 5 * a, 0, 2 * math.pi)
        c.fill()
    drift_particles(c, T, 70, 8, -20, H, 110, 40, flake)


def bg_reef(c, st):
    """Under the sea: sunlit water, light rays, a sandy floor with sea grass, and bubbles rising (sea-floor animals)."""
    T = st.T
    sky(c, (0.36, 0.74, 0.88), (0.06, 0.34, 0.52))
    c.save()                                                    # slow light rays from the surface
    for j in range(5):
        x0 = W * (0.08 + 0.22 * j) + 40 * math.sin(T * 0.3 + j)
        g = cairo.LinearGradient(0, 0, 0, H * 0.8)
        g.add_color_stop_rgba(0, 1, 1, 1, 0.20)
        g.add_color_stop_rgba(1, 1, 1, 1, 0.0)
        c.set_source(g)
        c.move_to(x0 - 30, 0)
        c.line_to(x0 + 50, 0)
        c.line_to(x0 + 170, H * 0.8)
        c.line_to(x0 + 60, H * 0.8)
        c.close_path()
        c.fill()
    c.restore()
    c.set_line_width(3)                                         # surface ripple at the very top
    c.set_source_rgba(1, 1, 1, 0.35)
    c.move_to(0, 18)
    for x in range(0, W + 30, 30):
        c.line_to(x, 18 + 6 * math.sin(x / 70 + T * 1.6))
    c.stroke()
    fy = H * 0.80                                               # sandy floor
    c.move_to(-20, fy)
    for x in range(-20, W + 40, 40):
        c.line_to(x, fy + 14 * math.sin(x / 160 + 0.7))
    c.line_to(W + 20, H)
    c.line_to(-20, H)
    c.close_path()
    g = cairo.LinearGradient(0, fy, 0, H)
    g.add_color_stop_rgb(0, 0.93, 0.83, 0.60)
    g.add_color_stop_rgb(1, 0.76, 0.62, 0.40)
    c.set_source(g)
    c.fill()
    c.set_source_rgba(0.55, 0.42, 0.25, 0.35)                   # pebbles
    for i in range(14):
        a = frac(math.sin(i * 41.3) * 9134.7)
        b = frac(math.sin(i * 17.9) * 5521.3)
        c.save()
        c.translate(a * W, fy + 40 + b * (H - fy - 60))
        c.scale(1, 0.5)
        c.arc(0, 0, 8 + 10 * b, 0, 2 * math.pi)
        c.restore()
        c.fill()
    c.set_line_width(12)                                        # sea grass swaying at the edges
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    for i, bx in enumerate((W * 0.04, W * 0.09, W * 0.90, W * 0.955)):
        c.set_source_rgb(*((0.20, 0.55, 0.35) if i % 2 else (0.26, 0.63, 0.40)))
        h = 200 + 60 * (i % 2)
        c.move_to(bx, fy + 20)
        sw = 26 * math.sin(T * 1.2 + i)
        c.curve_to(bx + sw, fy - h * 0.35, bx - sw, fy - h * 0.7, bx + sw * 1.4, fy - h)
        c.stroke()

    def bubble(c, x, y, a, b, i):
        r = 5 + 9 * a
        c.set_source_rgba(1, 1, 1, 0.45)
        c.set_line_width(2.5)
        c.arc(x, y, r, 0, 2 * math.pi)
        c.stroke()
        c.arc(x - r * 0.35, y - r * 0.35, r * 0.25, 0, 2 * math.pi)
        c.fill()
    drift_particles(c, T, 16, 5, -40, fy, -45, 20, bubble)


def dive_helmet(c, x, y, s, t):
    """A clear bubble helmet over Gus's head (centre x, y), so he can stand on the sea floor."""
    y = y + math.sin(t * 2.2) * 3 * s
    r = 150 * s
    cy = y - 14 * s
    c.save()
    c.set_source_rgba(0.85, 0.95, 1.0, 0.16)
    c.arc(x, cy, r, 0, 2 * math.pi)
    c.fill_preserve()
    c.set_source_rgba(1, 1, 1, 0.75)
    c.set_line_width(6 * s)
    c.stroke()
    c.set_source_rgba(1, 1, 1, 0.55)
    c.set_line_width(10 * s)
    c.arc(x, cy, r * 0.78, math.pi * 1.12, math.pi * 1.42)
    c.stroke()
    c.set_source_rgb(0.55, 0.60, 0.66)                          # the collar ring
    rrect(c, x - 92 * s, cy + r * 0.80, 184 * s, 26 * s, 12 * s)
    c.fill()
    c.restore()


BACKDROPS = {"sky": bg_sky, "ocean": bg_ocean, "desert": bg_desert, "forest": bg_forest, "night": bg_night,
             "lab": bg_lab, "city": bg_city, "snow": bg_snow,
             "reef": bg_reef}


@contextmanager
def world(c, st, push=0.06, cy=H * 0.5, pan=None):
    """Theme backdrop + everything drawn inside, under a slow camera push (pan direction alternates by scene)."""
    c.save()
    i = st.sc.get("_i", 0)
    camera(c, st, push=push, cy=cy, pan=(12 if i % 2 else -12) if pan is None else pan)
    BACKDROPS[st.sc.get("_theme", "sky")](c, st)
    yield
    c.restore()


def stat_text(pre: str, num: str, suf: str) -> str:
    """'UP TO' + '100' + 'CUBES' -> 'UP TO 100 CUBES'; '>' + '20' + 'MILES' -> '>20 MILES'; '$' '5' -> '$5';
    '40' '%' -> '40%'. A word gets a space next to the number, a symbol does not."""
    out = num
    if pre:
        out = (pre + " " if pre[-1].isalnum() else pre) + out
    if suf:
        out = out + (" " + suf if suf[0].isalnum() else suf)
    return out


def checked(fn):
    """Wrap a painter with the per-frame layout check (raises layout.LayoutError)."""
    def painter(c, st):
        LY.begin(f"{st.sc.get('_i', '?')}:{st.sc['painter']}", st, None if st.sc.get("nocap") else
                 st.sc.get("cap_y", 0.66))
        fn(c, st)
        LY.end()
    painter.__name__ = fn.__name__
    return painter


# =================================================================== scenes

@checked
def g_hook(c, st):
    """{"emoji", "question"}: the subject drops in and bounces; the question pops over it; Gus wonders."""
    sc = st.sc
    ch, q = sc["emoji"], sc.get("question", "")
    n = len(st.sstart)
    tq = st.sstart[-1] + 0.25 if n > 1 else st.sstart[0] + 0.8
    tq = cue(st, q, tq) if q else tq
    EX, EY, ES = 560, 790, 420
    two = bool(q) and len(wrap2(c, q, 112, 900, min_size=40)[0]) > 1
    if two:                       # a two-line question needs the room above the subject: smaller, lower subject
        EY, ES = 840, 350
    with world(c, st, push=0.07, cy=H * 0.36):
        burst(c, EX, EY, st.T, 0.28 * ease((st.t - 0.4) / 0.6))
        p = (st.t - 0.15) / 0.75
        hop = 70 * math.sin(math.pi * clamp((st.t - tq) / 0.45))
        if p < 1:
            y = lerp(EY - 330.0, EY, bounce_out(p))
            squash = 1.0
        else:
            y = EY + 10 * math.sin(st.T * 2.4) - hop
            squash = 1 - 0.10 * max(0, math.sin(math.pi * clamp((st.t - tq - 0.45) / 0.25)))
        if p > 0:
            emo(c, ch, EX, y, ES * back_out(clamp(p * 3)), rot=0.06 * math.sin(st.T * 1.7), squash=squash,
                name="hook subject", vis=1.0 if p >= 1 else 0.0)
        cue_at(st, 0.15 + 0.75 * 0.36, "pop")
        if q:
            pq = (st.t - tq) / 0.35
            if pq > 0:
                c.save()
                lines, qs = wrap2(c, q, 112, 900, min_size=40)
                if len(lines) > 1:
                    qs = min(qs, 70)
                c.translate(W / 2, 470 if len(lines) > 1 else 490)
                k = back_out(pq)
                c.scale(k, k)
                for j, ln in enumerate(lines):
                    ttext(c, ln, 0, (j - (len(lines) - 1) / 2) * qs * 1.08 + (0 if len(lines) == 1 else 8), qs,
                          900, "question", group="question", vis=pq, fill=YELLOW, sw=qs * 0.18)
                c.restore()
            cue_at(st, tq, "slap")
        for i, (qx, qy) in enumerate(((880, 660), (230, 720), (820, 990))):
            pk = (st.t - tq - 0.35 - 0.18 * i) / 0.3
            if pk > 0:
                c.save()
                c.translate(qx, qy)
                c.rotate(0.25 * math.sin(st.T * 2 + i))
                kk = back_out(pk)
                c.scale(kk, kk)
                ttext(c, "?", 0, 35, 100, 200, f"question mark {i + 1}", vis=pk, fill=WHITE, sw=14)
                c.restore()
            cue_at(st, tq + 0.35 + 0.18 * i, "pop")
    G(c, st, slide=True, look=0.7, brow=0.6 if st.t < tq else -0.4, arm="shrug" if st.t > tq else "down",
      mood="neutral")
    cue_at(st, 0.12, "whoosh")


LABEL_SLOTS = {1: [(420, 465, 720)], 2: [(420, 465, 720), (590, 1105, 460)],
               3: [(295, 465, 450), (785, 465, 450), (590, 1105, 460)]}       # x, y, max pill width (the bottom
#                                                         slot keeps its right edge clear of the Shorts buttons)


@checked
def g_labels(c, st):
    """{"emoji", "labels": [2-3]}: subject in the centre, labels pop in one by one with leader lines."""
    sc = st.sc
    labels = sc["labels"]
    slots = LABEL_SLOTS[len(labels)]
    EX, EY, ES = 560, 785, 370
    times = beats(st, len(labels), 0.4)
    times = [cue(st, lb.get("label", lb) if isinstance(lb, dict) else lb, t) for lb, t in zip(labels, times)]
    with world(c, st, push=0.06):
        for r_ in range(3):                                     # soft rings pulse out from the subject
            u = frac(st.T * 0.45 + r_ / 3)
            c.set_source_rgba(1, 1, 1, 0.35 * (1 - u))
            c.set_line_width(6)
            c.arc(EX, EY, ES * 0.52 + u * 220, 0, 2 * math.pi)
            c.stroke()
        glow(c, EX, EY, ES * 0.9, (1, 1, 1), 0.35)
        pe = (st.t - 0.05) / 0.4
        y = EY + 8 * math.sin(st.T * 2.0)
        emo(c, sc["emoji"], EX, y, ES, p=pe, rot=0.05 * math.sin(st.T * 1.3), name="labels subject")
        sizes = []
        common = min(fit_size(c, lab, 56, mw, "ExtraBold", 24, pad=1.1) for lab, (_, _, mw) in zip(labels, slots))
        for i, (lab, (lx, ly, mw)) in enumerate(zip(labels, slots)):     # leader lines first (under the pills)
            size = common
            e = text_size(c, lab, size, "ExtraBold")
            pw, ph = e.x_advance + size * 1.1, size * 1.6
            sizes.append((pw, ph))
            p = (st.t - times[i]) / 0.35
            if p <= 0:
                continue
            dx, dy = EX - lx, EY - ly
            dist = math.hypot(dx, dy)
            ux, uy = dx / dist, dy / dist
            a = ray_exit(ux, uy, pw / 2, ph / 2) + 4
            b = dist - ES * 0.50
            k = ease(p * 1.2)
            x0, y0 = lx + ux * a, ly + uy * a
            x1, y1 = lx + ux * (a + (b - a) * k), ly + uy * (a + (b - a) * k)
            c.set_line_cap(cairo.LINE_CAP_ROUND)
            for col, lw in ((INK, 12), (WHITE, 6)):
                c.set_source_rgb(*col)
                c.set_line_width(lw)
                c.move_to(x0, y0)
                c.line_to(x1, y1)
                c.stroke()
            if k >= 1:
                circle(c, x1, y1, 12 + 2 * math.sin(st.T * 5 + i), YELLOW, stroke=INK, lw=4)
        for i, (lab, (lx, ly, mw)) in enumerate(zip(labels, slots)):
            p = (st.t - times[i]) / 0.35
            bob = 5 * math.sin(st.T * 1.8 + i * 1.3)
            pop_pill(c, lx, ly + bob, lab, p, f"label {lab!r}", size=common, max_w=mw)
            cue_at(st, times[i], "pop")
    G(c, st, arm="point", look=1.0, brow=0.4)


def fmt_value(v, dec):
    return f"{v:,.{dec}f}"


@checked
def g_stat(c, st):
    """{"emoji", "value", "prefix", "suffix", "label"}: a number pops up on a card as a bar fills; the subject reacts."""
    sc = st.sc
    v = sc["value"]
    dec = 0 if float(v).is_integer() else min(2, len(repr(float(v)).split(".")[1]))
    pre, suf, lab = sc.get("prefix", ""), sc.get("suffix", ""), sc.get("label", "")
    final = stat_text(pre, fmt_value(v, dec), suf)
    t0 = cue(st, str(v), st.sstart[0] + 0.3)
    tc0, tcd = t0 + 0.25, 1.3
    done = tc0 + tcd
    CX, CY = 540, 545
    with world(c, st, push=0.06):
        p = (st.t - t0) / 0.4
        big = fit_size(c, final, 150, 820)
        small = fit_size(c, lab, 46, 820, "ExtraBold") if lab else 0
        w = min(960, max(text_size(c, final, big).x_advance, text_size(c, lab, small, "ExtraBold").x_advance
                         if lab else 0) + 130)
        h = big + (150 if lab else 90)
        if p > 0:
            c.save()
            c.translate(CX, CY + 6 * math.sin(st.T * 1.6))
            LY.add(c, "stat card", "text", -w / 2, -h / 2, w / 2, h / 2, vis=p)
            k = back_out(p)
            c.scale(k, k)
            c.set_source_rgba(*INK, 0.9)
            rrect(c, -w / 2, -h / 2, w, h, 36)
            c.fill()
            u = ease_out((st.t - tc0) / tcd)
            # the number is always the true one: a count-up shows wrong numbers mid-way, and a frame
            # caught mid-count reads as a claim that disagrees with the narration. The bar does the filling.
            text(c, final, 0, -h / 2 + big + 14, big, fill=WHITE, stroke=None, sw=0)
            if lab:
                text(c, lab, 0, -h / 2 + big + 82, small, fill=YELLOW, stroke=None, sw=0, weight="ExtraBold")
            bw = w - 120                                        # a bar fills as it counts
            by = h / 2 - 34
            c.set_source_rgba(1, 1, 1, 0.15)
            rrect(c, -bw / 2, by, bw, 12, 6)
            c.fill()
            c.set_source_rgb(*YELLOW)
            rrect(c, -bw / 2, by, max(12, bw * u), 12, 6)
            c.fill()
            c.restore()
        sparkles(c, CX, CY, st.t, done, w / 2 + 30, h / 2 + 30)
        cue_at(st, t0, "pop")
        cue_at(st, done, "slap")
        hop = 50 * math.sin(math.pi * clamp((st.t - done) / 0.4))
        for j in range(1, len(st.sstart)):
            hop += 35 * math.sin(math.pi * clamp((st.t - st.sstart[j]) / 0.4))
        pe = (st.t - max(0.1, t0 - 0.2)) / 0.4                   # the picture comes with its number
        emo(c, sc["emoji"], 650, 930 + 8 * math.sin(st.T * 2.2) - hop, 290, p=pe,
            rot=0.07 * math.sin(st.T * 1.5), name="stat emoji")
    G(c, st, arm="point", look=0.8, brow=0.9 if st.t > done else 0.2)


@checked
def g_compare(c, st):
    """{"left": {"emoji","label"}, "right": {"emoji","label"}, "verdict"}: two panels slide in, VS, verdict."""
    sc = st.sc
    sides = [sc["left"], sc["right"]]
    n = len(st.sstart)
    times = beats(st, 2, 0.3)
    times = [cue(st, sides[0]["label"], times[0]), cue(st, sides[1]["label"], times[1])]
    times[1] = max(times[1], times[0] + 0.3)
    verdict = sc.get("verdict", "")
    tv = st.sstart[-1] + 0.4 if n >= 3 else max(times[1] + 1.4, st.sstart[-1] + 0.5 * (sent_end(st, n - 1) -
                                                                                          st.sstart[-1]))
    tv = cue(st, verdict, max(tv, times[1] + 0.5)) if verdict else tv
    PY, PW, PH = 690, 400, 500
    with world(c, st, push=0.05):
        for i, side in enumerate(sides):
            p = (st.t - times[i]) / 0.5
            if p <= 0:
                continue
            rest = 265 if i == 0 else 815
            start = -320 if i == 0 else W + 320
            x = lerp(start, rest, ease_out(p))
            pop = 30 * math.sin(math.pi * clamp((st.t - tv) / 0.4))
            c.save()
            c.translate(x, PY + 6 * math.sin(st.T * 1.5 + i * 2) - pop)
            c.rotate(0.025 * math.sin(st.T * 1.1 + i * 2.5))
            LY.add(c, f"{'left' if i == 0 else 'right'} panel", "text", -PW / 2, -PH / 2, PW / 2, PH / 2, vis=p)
            c.set_source_rgba(0, 0, 0, 0.18)
            rrect(c, -PW / 2 + 10, -PH / 2 + 14, PW, PH, 40)
            c.fill()
            c.set_source_rgba(*PAPER, 0.96)
            rrect(c, -PW / 2, -PH / 2, PW, PH, 40)
            c.fill_preserve()
            c.set_source_rgb(*INK)
            c.set_line_width(7)
            c.stroke()
            c.set_source_rgb(*((0.95, 0.45, 0.30) if i == 0 else (0.30, 0.60, 0.95)))
            rrect(c, -PW / 2 + 22, -PH / 2 + 22, PW - 44, 16, 8)
            c.fill()
            EM.draw(c, side["emoji"], 0, -50 + 6 * math.sin(st.T * 2 + i), 250, rot=0.05 * math.sin(st.T * 1.6 + i))
            lines, size = wrap2(c, side["label"], 54, PW - 50, min_size=30)
            for j, ln in enumerate(lines):
                text(c, ln, 0, PH / 2 - 52 - (len(lines) - 1 - j) * size * 1.1, size, fill=INK, stroke=None, sw=0)
            c.restore()
            cue_at(st, times[i], "whoosh")
        pv = (st.t - times[1] - 0.45) / 0.35
        if pv > 0:
            c.save()
            c.translate(540, PY)
            c.rotate(0.15 * math.sin(st.T * 2))
            LY.add(c, "VS badge", "text", -50, -50, 50, 50, vis=pv)
            k = back_out(pv)
            c.scale(k, k)
            circle(c, 0, 0, 50, RED, stroke=INK, lw=7)
            text(c, "VS", 0, 18, 48, fill=WHITE, stroke=None, sw=0)
            c.restore()
            cue_at(st, times[1] + 0.45, "pop")
        if verdict:
            pop_pill(c, 540, 1040, verdict, (st.t - tv) / 0.4, "verdict", size=58, max_w=720, bg=YELLOW, fg=INK,
                     weight="Black")
            cue_at(st, tv, "slap")
    last = 1 if st.t > times[1] else 0
    G(c, st, look=-0.4 if last == 0 else 0.9, arm="shrug" if st.t > tv else "point", brow=0.6)


CHAIN_SLOTS = {2: [(290, 640), (790, 640)], 3: [(270, 540), (810, 540), (560, 1000)],
               4: [(280, 520), (800, 520), (700, 950), (265, 950)]}
BADGE_R = {2: 150, 3: 130, 4: 112}                  # badge radius by step count


@checked
def g_chain(c, st):
    """{"steps": [2-4 {"emoji","label"}]}: cause -> effect steps appear one by one, joined by growing arrows."""
    steps = st.sc["steps"]
    n = len(steps)
    slots = CHAIN_SLOTS[n]
    R = BADGE_R[n]
    times = [cue(st, s_["label"], t) for s_, t in zip(steps, beats(st, n, 0.25))]
    for i in range(1, n):
        times[i] = max(times[i], times[i - 1] + 0.9)
    times = [times[0]] + [t + 0.35 for t in times[1:]]                 # arrow first, then the step

    def max_w_of(i):
        x, y = slots[i]
        right = SAFE_R if y + R + 70 > H * 0.55 else W - 60
        return min(380 if n == 4 else 440, 2 * min(x - 60, right - x))

    common = min(fit_size(c, s_["label"], 48 if n == 4 else 54, max_w_of(i)) for i, s_ in enumerate(steps))

    def label_geom(i):
        x, y = slots[i]
        return x, y + R + 62, common, max_w_of(i)

    def box(i):
        x, y = slots[i]
        _, ly, size, _ = label_geom(i)
        lw = text_size(c, steps[i]["label"], size).x_advance / 2 + 8
        return (min(x - R, x - lw), y - R, max(x + R, x + lw), ly + 14)

    with world(c, st, push=0.05):
        for i in range(1, n):                                        # arrows
            (ax, ay), (bx, by) = slots[i - 1], slots[i]
            b0, b1 = box(i - 1), box(i)
            dx, dy = bx - ax, by - ay
            d = math.hypot(dx, dy)
            ux, uy = dx / d, dy / d
            if uy > 0.5:                                             # heading down: start below the label
                c0 = ((b0[0] + b0[2]) / 2, (b0[1] + b0[3]) / 2)
                s0 = ray_exit(ux, uy, (b0[2] - b0[0]) / 2, (b0[3] - b0[1]) / 2) + 16
            else:                                                    # sideways: start at the badge's rim
                c0, s0 = (ax, ay), R + 22
            x0, y0 = c0[0] + ux * s0, c0[1] + uy * s0
            x1, y1 = bx - ux * (R + 22), by - uy * (R + 22)
            ta = times[i] - 0.4
            k = ease((st.t - ta) / 0.35)
            if k > 0:
                arrow(c, x0, y0, x1, y1, k, lw=14, head=38)
                if k >= 1:                                            # a pulse keeps flowing along it
                    u = frac(st.T * 0.9 + i * 0.3)
                    glow(c, x0 + (x1 - x0) * u, y0 + (y1 - y0) * u, 34, (1, 1, 1), 0.8 * math.sin(math.pi * u))
            cue_at(st, ta, "whoosh")
        for i, stp in enumerate(steps):
            p = (st.t - times[i]) / 0.4
            if p <= 0:
                continue
            x, y = slots[i]
            bob = 6 * math.sin(st.T * 1.8 + i * 1.4)
            c.save()
            c.translate(x, y + bob)
            LY.add(c, f"step {i + 1} badge", "emoji", -R, -R, R, R, vis=p, group=f"step{i}")
            k = back_out(p)
            c.scale(k, k)
            glow(c, 0, 0, R * 1.6, (1, 1, 1), 0.35)
            circle(c, 0, 0, R, PAPER, stroke=INK, lw=7)
            EM.draw(c, stp["emoji"], 0, 2, R * 1.47, rot=0.06 * math.sin(st.T * 1.5 + i))
            circle(c, -R * 0.74, -R * 0.74, 30, YELLOW, stroke=INK, lw=5)
            text(c, str(i + 1), -R * 0.74, -R * 0.74 + 12, 34, fill=INK, stroke=None, sw=0)
            c.restore()
            lx, ly, size, max_w = label_geom(i)
            pl = (st.t - times[i] - 0.15) / 0.35
            if pl > 0:
                c.save()
                c.translate(0, bob + 20 * (1 - ease_out(pl)))
                ttext(c, stp["label"], lx, ly, size, max_w, f"step {i + 1} label {stp['label']!r}", group=f"step{i}",
                      vis=pl, alpha=clamp(pl * 2))
                c.restore()
            cue_at(st, times[i], "pop")
    cur = max([i for i in range(n) if st.t >= times[i]] or [0])
    G(c, st, arm="point", look=-0.3 if slots[cur][0] < 400 else 0.9, brow=0.5)


@checked
def g_myth(c, st):
    """{"myth", "fact", "emoji"}: the myth card gets stamped NOPE, then the fact card slides in."""
    sc = st.sc
    n = len(st.sstart)
    t_myth = cue(st, sc["myth"], st.sstart[0] + 0.2)
    ts = st.sstart[0] + max(1.0, 0.8 * (sent_end(st, 0) - st.sstart[0])) if n > 1 else \
        st.sstart[0] + 0.5 * (sent_end(st, 0) - st.sstart[0])
    tf = max(st.sstart[1] + 0.2, ts + 0.6) if n > 1 else ts + 0.9
    tf = cue(st, sc["fact"], tf)
    CW, CH = 940, 230

    def card(cy, msg, icon, tag, tag_col, p, name, dim=0.0, strike=0.0, slide=False):
        if p <= 0:
            return
        c.save()
        if slide:
            c.translate(540, cy + 420 * (1 - ease_out(p)))
        else:
            c.translate(540, cy)
        c.rotate(0.01 * math.sin(st.T * 1.2 + cy))
        LY.add(c, name, "text", -CW / 2, -CH / 2 - 30, CW / 2, CH / 2, vis=p, group=name)
        if not slide:
            k = back_out(p)
            c.scale(k, k)
        c.set_source_rgba(*INK, 0.9 - 0.25 * dim)
        rrect(c, -CW / 2, -CH / 2, CW, CH, 34)
        c.fill()
        EM.draw(c, icon, -CW / 2 + 105, 0, 140, rot=0.06 * math.sin(st.T * 1.7), alpha=1 - 0.4 * dim)
        lines, size = wrap2(c, msg, 62, CW - 260)
        lh = size * 1.1
        y0 = -(len(lines) - 1) * lh / 2 + size * 0.36
        for j, ln in enumerate(lines):
            text(c, ln, 95, y0 + j * lh, size, fill=WHITE, stroke=None, sw=0, alpha=1 - 0.35 * dim)
        if strike > 0:
            c.set_source_rgba(*RED, 0.9)
            c.set_line_width(10)
            c.set_line_cap(cairo.LINE_CAP_ROUND)
            for j, ln in enumerate(lines):
                wl = text_size(c, ln, size).x_advance
                yy = y0 + j * lh - size * 0.36
                c.move_to(95 - wl / 2, yy)
                c.line_to(95 - wl / 2 + wl * ease(strike), yy)
            c.stroke()
        pill(c, -CW / 2 + 110, -CH / 2, tag, size=34, bg=tag_col)
        c.restore()

    with world(c, st, push=0.05):
        pm = (st.t - t_myth) / 0.4
        stamped = (st.t - ts) / 0.3
        card(585, sc["myth"], "💭", "MYTH", (0.45, 0.45, 0.52), pm, "myth card", dim=clamp(stamped),
             strike=clamp((st.t - ts - 0.15) / 0.4))
        if stamped > 0:
            c.save()
            shake = 6 * math.exp(-max(0, st.t - ts) * 8) * math.sin(st.t * 80)
            word = sc.get("stamp", "NOPE")
            size = fit_size(c, word, 84, 380)
            e = text_size(c, word, size)
            c.translate(810 + shake, 462)
            c.rotate(-0.12)
            LY.add(c, "NOPE stamp", "text", -e.x_advance / 2 - 30, -size * 0.95, e.x_advance / 2 + 30, size * 0.4,
                   vis=stamped, group="myth card")
            c.restore()
            c.set_source_rgba(1, 1, 1, 0.85 * clamp(stamped))
            c.save()
            c.translate(810 + shake, 462)
            c.rotate(-0.12)
            rrect(c, -e.x_advance / 2 - 40, -size * 1.05, e.x_advance + 80, size * 1.55, 24)
            c.restore()
            c.fill()
            stamp(c, 810 + shake, 462, word, clamp(stamped), size=size, rot=-0.12)
        cue_at(st, ts, "slap")
        pf = (st.t - tf) / 0.5
        card(905, sc["fact"], sc["emoji"], "FACT", GREEN, pf, "fact card", slide=True)
        if pf > 0:
            sparkles(c, 540, 905, st.t, tf + 0.5, CW / 2 + 20, CH / 2 + 30)
        cue_at(st, tf, "whoosh")
    if st.t < ts:
        G(c, st, look=0.6, brow=-0.2, mood="neutral")
    elif st.t < tf:
        G(c, st, look=0.8 * math.sin(st.T * 14) if st.t < ts + 0.7 else 0.4, brow=-0.7, mood="flat", arm="shrug")
    else:
        G(c, st, look=0.8, brow=0.6, arm="point")


@checked
def g_timeline(c, st):
    """{"events": [2-4 {"year","emoji","label"}]}: a line draws down; each event slides in on its beat."""
    ev = st.sc["events"]
    n = len(ev)
    ys = {2: [520, 930], 3: [480, 720, 960], 4: [460, 640, 820, 1000]}[n]
    big = n <= 2
    ysz, lsz, rh, esz = (86, 50, 200, 172) if big else (70, 42, 164, 132)
    ysz = min(fit_size(c, str(e["year"]), ysz, 480) for e in ev)
    lsz = min(fit_size(c, e["label"], lsz, 480, "ExtraBold") for e in ev)
    LX, TOP = 165, 395
    times = [cue(st, str(e["year"]), t) for e, t in zip(ev, beats(st, n, 0.3))]
    for i in range(1, n):
        times[i] = max(times[i], times[i - 1] + 0.7)
    with world(c, st, push=0.05, cy=H * 0.42):
        shown = [i for i in range(n) if st.t >= times[i]]
        end_y = TOP
        if shown:
            j = shown[-1]
            prev = TOP if j == 0 else ys[j - 1]
            end_y = lerp(prev, ys[j], ease((st.t - times[j] + 0.25) / 0.35))
        elif st.t > 0.1:
            end_y = TOP + 40 * ease(st.t / 0.4)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        for col, lw in ((INK, 20), (WHITE, 10)):
            c.set_source_rgb(*col)
            c.set_line_width(lw)
            c.move_to(LX, TOP)
            c.line_to(LX, end_y)
            c.stroke()
        for i, e in enumerate(ev):
            p = (st.t - times[i]) / 0.45
            if p <= 0:
                continue
            y = ys[i] + 4 * math.sin(st.T * 1.6 + i)
            dx = 620 * (1 - ease_out(p))
            pulse = 1 + 0.12 * math.sin(st.T * 4 + i)
            circle(c, LX, ys[i], 22 * back_out(p) * pulse, YELLOW, stroke=INK, lw=6)
            c.save()
            c.translate(dx, 0)
            c.set_source_rgba(*INK, 0.55 * clamp(p * 2))
            rrect(c, 205, y - rh / 2, 720, rh, 30)
            c.fill()
            ttext(c, str(e["year"]), 240, y - rh * 0.06, ysz, 480, f"year {e['year']}", group=f"ev{i}", vis=p, fill=YELLOW,
                  sw=12, align="left")
            ttext(c, e["label"], 240, y + rh * 0.34, lsz, 480, f"event label {e['label']!r}", group=f"ev{i}", vis=p,
                  stroke=None, sw=0, weight="ExtraBold", align="left")
            emo(c, e["emoji"], 830, y, esz, rot=0.07 * math.sin(st.T * 1.4 + i), name=f"event emoji {i + 1}",
                vis=p)
            c.restore()
            cue_at(st, times[i], "pop")
    G(c, st, arm="point", look=0.7, brow=0.5)


@checked
def g_scale(c, st):
    """{"small": {"emoji","label"}, "big": {"emoji","label"}, "note"}: start on the small thing, zoom out to the big."""
    sc = st.sc
    sm, bg_ = sc["small"], sc["big"]
    n = len(st.sstart)
    tz = st.sstart[1] + 0.15 if n >= 2 else st.sstart[0] + 0.45 * (sent_end(st, 0) - st.sstart[0])
    tz = cue(st, bg_["label"], tz)
    ZD = 1.4
    tnote = st.sstart[2] + 0.3 if n >= 3 else tz + ZD + 0.9
    tnote = cue(st, sc["note"], max(tnote, tz + ZD)) if sc.get("note") else tnote
    SMALL, SS = (285, 892), 80
    BIG, BS = (640, 690), 500
    A0, Z0 = (560, 700), 300 / SS
    e = ease((st.t - tz) / ZD)
    Z = math.exp(math.log(Z0) * (1 - e))
    ax, ay = lerp(A0[0], SMALL[0], e), lerp(A0[1], SMALL[1], e)
    with world(c, st, push=0.04, cy=H * 0.40):
        if e > 0:
            burst(c, *BIG, st.T, 0.22 * e, col=(1, 1, 0.9))
        c.save()
        c.translate(ax, ay)
        c.scale(Z, Z)
        c.translate(-SMALL[0], -SMALL[1])
        if e > 0:
            emo(c, bg_["emoji"], BIG[0], BIG[1] + 6 * math.sin(st.T * 1.3), BS, rot=0.02 * math.sin(st.T),
                alpha=clamp(e * 1.6), name="big emoji", vis=1.0 if e >= 1 else 0.0)
        if e <= 0:                                               # a dashed lens ring circles the small thing
            c.save()
            c.translate(*SMALL)
            c.rotate(st.T * 0.8)
            c.set_dash([14 / Z, 10 / Z])
            c.set_line_width(5 / Z)
            c.set_source_rgba(1, 1, 1, 0.8)
            c.arc(0, 0, SS * 0.78, 0, 2 * math.pi)
            c.stroke()
            c.restore()
        hop = 0 if e > 0 else 6 * math.sin(st.T * 2.4) / Z
        emo(c, sm["emoji"], SMALL[0], SMALL[1] + hop, SS, p=(st.t - 0.1) / 0.4, rot=0.06 * math.sin(st.T * 1.8),
            name="small emoji")
        c.restore()
        p_sl = (st.t - st.sstart[0] - 0.5) / 0.35
        if e < 0.3 and p_sl > 0:                                 # the small thing's name while we're close up
            a_ = clamp(1 - e / 0.3)
            pop_pill(c, 560, 945, sm["label"], p_sl * a_ if a_ < 1 else p_sl, "small label (close)", size=52,
                     max_w=760)
        cue_at(st, st.sstart[0] + 0.5, "pop")
        if e >= 1:
            pop_pill(c, SMALL[0], 1002, sm["label"], (st.t - tz - ZD) / 0.35, "small label", size=40, max_w=330)
        pop_pill(c, BIG[0], 402, bg_["label"], (st.t - tz - ZD + 0.2) / 0.35, "big label", size=52, max_w=760,
                 bg=(0.80, 0.20, 0.17))
        cue_at(st, tz, "whoosh")
        cue_at(st, tz + ZD - 0.2, "pop")
        if sc.get("note"):
            pop_pill(c, 600, 1112, sc["note"], (st.t - tnote) / 0.35, "note", size=42, max_w=560, bg=YELLOW,
                     fg=INK)
            cue_at(st, tnote, "pop")
    G(c, st, look=0.7, brow=1.0 if e > 0.5 else 0.3, mood="smile", arm="up" if 0 < e < 1 else "point",
      wave=st.t)


@checked
def g_gag(c, st):
    """{"emoji", "stamp"}: a light gag. The subject drops on Gus's head, boings, and a stamp slams in."""
    sc = st.sc
    n = len(st.sstart)
    t0, fall = 0.3, 0.45
    tl = t0 + fall
    ts = st.sstart[-1] + 0.3 if n >= 2 else st.sstart[0] + 0.55 * (sent_end(st, 0) - st.sstart[0])
    ts = cue(st, sc["stamp"], ts) if sc.get("stamp") else ts
    gx, gy, gsz = 540, 1085, 1.1
    head_top = gy - 150 * gsz
    ES = 210
    rest = head_top - ES * 0.45 - 2
    shake = 0.0
    for when, amp in ((tl, 14), (ts, 18)):
        if st.t > when:
            shake += amp * math.exp(-(st.t - when) * 9) * math.sin((st.t - when) * 70)
    with world(c, st, push=0.05, cy=H * 0.5):
        c.translate(shake, 0)
        word = sc.get("stamp", "")
        ps = (st.t - ts) / 0.3
        if word and ps > 0:
            size = fit_size(c, word, 108, 760)
            e_ = text_size(c, word, size)
            c.save()
            c.translate(540, 560)
            c.rotate(-0.10)
            LY.add(c, f"stamp {word!r}", "text", -e_.x_advance / 2 - 30, -size * 0.95, e_.x_advance / 2 + 30,
                   size * 0.4, vis=ps)
            c.restore()
            c.set_source_rgba(1, 1, 1, 0.75 * clamp(ps))
            rrect(c, 540 - e_.x_advance / 2 - 60, 560 - size * 1.15, e_.x_advance + 120, size * 1.75, 30)
            c.fill()
            stamp(c, 540, 560, word, clamp(ps), size=size, rot=-0.10)
        cue_at(st, ts, "slap")
        if st.t > t0:
            u = (st.t - t0) / fall
            if u < 1:
                y = lerp(420.0, rest, u * u)
                sq = 1.0
                vis = 0.0
            else:
                a = st.t - tl
                amp = 90 * math.exp(-a * 1.6) + 14
                y = rest - amp * abs(math.sin(a * 3.6))
                sq = 1 - 0.2 * math.exp(-a * 4) * (1 - abs(math.sin(a * 3.6)))
                vis = 1.0
            emo(c, sc["emoji"], gx, y, ES, rot=0.25 * math.sin(st.T * 3), squash=sq, name="gag emoji", vis=vis,
                alpha=clamp(u * 4))
        cue_at(st, tl, "slap")
        cue_at(st, t0, "whoosh")
    hit = st.t > tl
    gy2 = gy + (12 * math.exp(-(st.t - tl) * 6) if hit else 0)
    gus(c, gx + shake * 0.5, gy2, gsz, talk=st.talk, t=st.T, look=0.25 * math.sin(st.T * 3) if hit else 0.0,
        brow=-0.8 if hit else 0.6, mood="flat" if hit else "neutral", arm="shrug" if hit else "down")
    LY.add(c, "Gus", "gus", gx - 112 * gsz, gy2 - 150 * gsz, gx + 112 * gsz, gy2 + 276 * gsz, group="gus")
    if hit:                                                      # dizzy stars round his head
        for k_ in range(3):
            a = st.T * 3 + k_ * 2.09
            star(c, gx + 150 * math.cos(a), gy2 - 40 + 40 * math.sin(a), 20, YELLOW, alpha=0.95, rot=st.T * 4)


def _payoff_loop(c, st, ex, ey, k):
    """A small loop with a 3-car train going round, in the payoff emoji's place (used by coaster payoffs)."""
    a, b, f = 215, 300, 0.47
    sc_ = f * k
    ey -= 30                                                     # keep clear of a two-line answer card
    LY.add(c, "payoff emoji", "emoji", ex - (a + 30) * f, ey - (b + 30) * f, ex + (a + 30) * f,
           ey + (b + 30) * f)
    if sc_ <= 0.01:
        return
    c.save()
    c.translate(ex, ey)
    c.scale(sc_, sc_)
    _track(c, [(-a - 140, b), (0, b)])
    _track(c, _loop_pts(0, 0, a, b))
    _track(c, [(0, b), (a + 140, b)])
    u = frac(st.t / st.sc.get("lap", 2.6) + 0.35)
    for j in range(3):
        x, y, ang, _ = _loop_lap(frac(u - j * 0.035), 0, 0, a, b, -a - 160, a + 160)
        _car(c, x, y, ang, 0.95, st.T + j)
    c.restore()


@checked
def g_payoff(c, st):
    """{"emoji", "answer"}: the answer in one short line on a card; Gus gives a thumbs up; confetti."""
    sc = st.sc
    ta = cue(st, sc.get("answer", ""), st.sstart[0] + 0.35) if sc.get("answer") else st.sstart[0] + 0.35
    te = ta - 0.25                                    # the answer's picture pops just ahead of its card
    EX, EY, ES = 560, 575, 320
    CW_MAX = 960
    with world(c, st, push=0.06):
        burst(c, EX, EY, st.T, 0.30 * ease(st.t / 0.6), col=(1, 0.97, 0.8))
        confetti(c, st.t, ta + 0.2)
        pe = (st.t - te) / 0.5
        if pe > 0:
            rot = -0.8 * (1 - back_out(pe)) + 0.06 * math.sin(st.T * 1.7)
            if sc.get("loop"):                                       # drawn coaster still looping behind the answer
                _payoff_loop(c, st, EX, EY + 9 * math.sin(st.T * 2.1), min(1.0, back_out(pe)))
            else:
                emo(c, sc["emoji"], EX, EY + 9 * math.sin(st.T * 2.1), ES, p=pe, rot=rot, name="payoff emoji")
        cue_at(st, te, "pop")
        p = (st.t - ta) / 0.4
        lines, size = wrap2(c, sc["answer"], 70, CW_MAX - 110)
        lh = size * 1.12
        cw = min(CW_MAX, max(text_size(c, ln, size).x_advance for ln in lines) + 110)
        ch_ = len(lines) * lh + 90
        cy = 1030 - ch_ / 2
        if p > 0:
            c.save()
            c.translate(540, cy + 5 * math.sin(st.T * 1.5))
            LY.add(c, "answer card", "text", -cw / 2, -ch_ / 2 - 28, cw / 2, ch_ / 2, vis=p)
            k = back_out(p)
            c.scale(k, k)
            c.set_source_rgba(*INK, 0.92)
            rrect(c, -cw / 2, -ch_ / 2, cw, ch_, 38)
            c.fill()
            y0 = -(len(lines) - 1) * lh / 2 + size * 0.36
            for j, ln in enumerate(lines):
                text(c, ln, 0, y0 + j * lh, size, fill=WHITE, stroke=None, sw=0)
            pill(c, 0, -ch_ / 2, "THE ANSWER", size=34, bg=YELLOW, fg=INK)
            c.restore()
            sparkles(c, 540, cy, st.t, ta + 0.35, cw / 2 + 50, ch_ / 2 + 60, n=12)
        cue_at(st, ta, "bell0")
    y = G(c, st, arm="up", look=0.6, brow=0.7, wave=0.0)
    bob = math.sin(st.T * 2.2) * 3 * GS
    hx = GX + (70 + 120 * math.cos(-1.0)) * GS
    hy = y + bob + (86 + 120 * math.sin(-1.0)) * GS
    pt = (st.t - ta - 0.2) / 0.35
    if pt > 0:
        emo(c, "👍", hx + 6, hy - 30, 120, p=pt, rot=0.15 * math.sin(st.T * 3), name="thumbs up", kind="gus",
            group="gus")


# =================================================================== drawn subjects (when no single emoji shows the line)
# g_loop draws the real thing with code: a roller coaster (or any looping ride/orbit-style track) as a moving
# diagram. Modes: "ride" (a train going round a loop, upside down at the top), "seat" (close-up of an upside-down
# car with riders pressed into their seats), "wheels" (rail cross-section: road, side and up-stop wheels),
# "compare" (an old circular loop beside a tall oval one). "labels": up to 2 short pills popping in on the beats.

STEEL, STEEL_D = (0.62, 0.66, 0.72), (0.30, 0.33, 0.38)
CAR_RED, SKIN, HAIR = (0.86, 0.20, 0.18), (0.96, 0.78, 0.62), (0.25, 0.16, 0.10)


def _oval(cx, cy, a, b, phi):
    """Point and heading on a vertical oval; phi = 0 at the bottom, increasing up the right side."""
    x, y = cx + a * math.sin(phi), cy + b * math.cos(phi)
    return x, y, math.atan2(-b * math.sin(phi), a * math.cos(phi))


def _track(c, pts, lw=16):
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    for col, w in ((INK, lw + 10), (STEEL_D, lw), (STEEL, lw * 0.45)):
        c.set_source_rgb(*col)
        c.set_line_width(w)
        c.move_to(*pts[0])
        for q in pts[1:]:
            c.line_to(*q)
        c.stroke()


def _rider(c, x, y, r, t, k, arms=True):
    """A rider's head (and raised arms) in the car's local frame; local up is toward the loop's centre."""
    if arms:
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        for sx in (-1, 1):
            for col, w in ((INK, r * 0.55), (SKIN, r * 0.32)):
                c.set_source_rgb(*col)
                c.set_line_width(w)
                c.move_to(x + sx * r * 0.6, y + r * 0.6)
                c.line_to(x + sx * r * (1.3 + 0.15 * math.sin(t * 9 + k)), y - r * 1.7)
                c.stroke()
    circle(c, x, y, r, SKIN, stroke=INK, lw=r * 0.18)
    c.set_source_rgb(*HAIR)
    c.arc(x, y - r * 0.2, r * 0.92, math.pi * 1.05, math.pi * 1.95)
    c.close_path()
    c.fill()
    for sx in (-0.35, 0.35):                                      # wide eyes
        circle(c, x + sx * r, y + r * 0.1, r * 0.17, WHITE, stroke=INK, lw=r * 0.08)
        circle(c, x + sx * r, y + r * 0.12, r * 0.07, INK)
    c.set_source_rgb(*INK)
    c.arc(x, y + r * 0.45, r * 0.22, 0, 2 * math.pi)              # "whoa" mouth
    c.fill()


def _car(c, x, y, ang, s, t, riders=True):
    """A coaster car riding on the track at (x, y) with heading ang; body and riders on the inside (local -y)."""
    c.save()
    c.translate(x, y)
    c.rotate(ang)
    c.scale(s, s)
    if riders:
        for k, rx in enumerate((-26, 26)):
            _rider(c, rx, -66, 17, t, k)
    c.set_source_rgb(*CAR_RED)
    rrect(c, -62, -54, 124, 44, 14)
    c.fill_preserve()
    c.set_source_rgb(*INK)
    c.set_line_width(5)
    c.stroke()
    c.set_source_rgba(1, 1, 1, 0.35)
    rrect(c, -50, -48, 100, 9, 4)
    c.fill()
    for wx in (-38, 38):
        circle(c, wx, -6, 11, STEEL_D, stroke=INK, lw=4)
    c.restore()


def _loop_lap(u, cx, cy, a, b, x_in, x_out):
    """Position on one lap: in along the bottom, round the loop (slower over the top), out to the right."""
    if u < 0.2:
        x = lerp(x_in, cx, u / 0.2)
        return x, cy + b, 0.0, False
    if u < 0.8:
        v = (u - 0.2) / 0.6
        phi = 2 * math.pi * v + 0.45 * math.sin(2 * math.pi * v)
        x, y, ang = _oval(cx, cy, a, b, phi)
        return x, y, ang, abs(phi - math.pi) < 0.5
    return lerp(cx, x_out, (u - 0.8) / 0.2), cy + b, 0.0, False


def _loop_pts(cx, cy, a, b, n=90):
    return [_oval(cx, cy, a, b, 2 * math.pi * i / n)[:2] for i in range(n + 1)]


def _supports(c, cx, cy, a, b, ground):
    c.set_source_rgba(*STEEL_D, 0.85)
    c.set_line_width(8)
    for x in (cx - a * 0.55, cx, cx + a * 0.55):
        c.move_to(x, cy + b * (0.85 if x != cx else 1.0))
        c.line_to(x, ground)
        c.stroke()


def _labels(c, st, slots):
    labs = st.sc.get("labels") or []
    ts = beats(st, max(1, len(labs)), delay=0.45)
    for k, (lab, (x, y, mw)) in enumerate(zip(labs, slots)):
        bg = YELLOW if k == len(labs) - 1 and len(labs) > 1 else INK
        pop_pill(c, x, y, lab, (st.t - ts[k]) / 0.35, f"label {lab}", size=50, max_w=mw, bg=bg,
                 fg=INK if bg == YELLOW else WHITE)
        cue_at(st, ts[k], "pop")


def _loop_ride(c, st):
    cx, cy, a, b = 600, 790, 215, 300
    lap = st.sc.get("lap", 3.2)
    with world(c, st, push=0.05, cy=H * 0.42):
        LY.add(c, "coaster loop", "emoji", cx - a - 30, cy - b - 30, cx + a + 30, cy + b + 30)
        _supports(c, cx, cy, a, b, 1240)
        _track(c, [(-40, cy + b), (cx, cy + b)])
        _track(c, _loop_pts(cx, cy, a, b))
        _track(c, [(cx, cy + b), (1140, cy + b)])
        if st.sc.get("hold_top"):                                    # reach the top mid first line and crawl there
            sd = st.sc.get("sdur") or [2.0]
            x_ = (st.t - (st.sstart[0] + 0.5 * sd[0])) / lap
            u = frac(0.5 + x_ - 0.9 * math.sin(2 * math.pi * x_) / (2 * math.pi))
        else:
            u = frac(st.t / lap + 0.35)
        for k in range(3):                                           # a 3-car train
            x, y, ang, _ = _loop_lap(frac(u - k * 0.035), cx, cy, a, b, -120, 1220)
            _car(c, x, y, ang, 0.95, st.T + k)
        _labels(c, st, [(cx, 410, 760), (cx, 1185, 560)])
    G(c, st, look=0.6, brow=1.0, mood="neutral", arm="up")


def _loop_seat(c, st):
    sway = 0.05 * math.sin(st.T * 2.2)
    with world(c, st, push=0.04, cy=H * 0.40):
        for i in range(7):                                           # speed streaks
            y = 470 + i * 95
            x = 1080 - frac(st.T * 1.6 + i * 0.37) * 1300
            c.set_source_rgba(1, 1, 1, 0.45)
            c.set_line_width(6)
            c.move_to(x, y)
            c.line_to(x + 160, y)
            c.stroke()
        _track(c, [(80 + 520 * (1 - math.cos(k / 30 * math.pi)) * 0.0 + k * 31, 520 + 0.0016 * (k * 31 - 470) ** 2)
                    for k in range(31)], lw=22)
        LY.add(c, "upside-down car", "emoji", 330, 520, 870, 1000)
        c.save()
        c.translate(600, 560)
        c.rotate(sway)
        _car(c, 0, -8, math.pi, 2.6, st.T)                           # upside down: riders hang toward the centre
        c.restore()
        ta = st.sstart[min(1, len(st.sstart) - 1)] + 0.3
        k = clamp((st.t - ta) / 0.5)
        for x in (532, 668):                                         # pressed up into the seat
            arrow(c, x, 1000, x, 820, k=k, col=YELLOW, lw=16, head=42)
        cue_at(st, ta, "whoosh")
        _labels(c, st, [(600, 415, 700), (600, 1095, 620)])
    G(c, st, look=0.5, brow=0.8, mood="smile", arm="point")


def _loop_wheels(c, st):
    rx, ry, rr = 520, 790, 58
    ts = beats(st, 3, delay=0.35)
    lift = 0.0
    tl = ts[2] + 0.9
    if st.t > tl:
        lift = -22 * abs(math.sin((st.t - tl) * 5)) * math.exp(-(st.t - tl) * 1.2)
    with world(c, st, push=0.04, cy=H * 0.42):
        LY.add(c, "wheel diagram", "emoji", 365, 470, 680, 960)
        c.save()
        c.translate(0, lift)
        c.set_source_rgb(*CAR_RED)                                   # car body above, bracket round the rail
        rrect(c, rx - 140, 480, 280, 90, 18)
        c.fill_preserve()
        c.set_source_rgb(*INK)
        c.set_line_width(6)
        c.stroke()
        c.set_source_rgb(*STEEL_D)
        c.set_line_width(26)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        c.move_to(rx, 570)
        c.line_to(rx, 640)
        c.move_to(rx, 640)
        c.line_to(rx - 130, 640)
        c.line_to(rx - 130, 935)
        c.line_to(rx, 935)
        c.stroke()
        wheels = [((rx, ry - rr - 46, 46), ts[0]), ((rx - rr - 40, ry, 40), ts[1]), ((rx, ry + rr + 46, 46), ts[2])]
        for (x, y, r), tw in wheels:
            p = clamp((st.t - tw) / 0.35)
            if p > 0:
                rr_ = r * back_out(p)
                circle(c, x, y, rr_, (0.20, 0.22, 0.25), stroke=INK, lw=6)
                circle(c, x, y, rr_ * 0.38, STEEL, stroke=INK, lw=4)
                c.set_source_rgb(*INK)
                c.set_line_width(5)
                a_ = st.T * 6
                c.move_to(x, y)
                c.line_to(x + rr_ * 0.8 * math.cos(a_), y + rr_ * 0.8 * math.sin(a_))
                c.stroke()
            cue_at(st, tw, "pop")
        c.restore()
        circle(c, rx, ry, rr, STEEL, stroke=INK, lw=8)               # the rail (a steel tube, end on)
        circle(c, rx - 14, ry - 14, rr * 0.35, (0.85, 0.88, 0.92))
        if st.t > tl:                                                # up-stop wheel stops the lift: a flash ring
            g = clamp(1 - (st.t - tl) / 1.2)
            c.set_source_rgba(1, 0.85, 0.2, 0.8 * g)
            c.set_line_width(10)
            c.arc(rx, ry + rr + 46, 60 + 50 * (1 - g), 0, 2 * math.pi)
            c.stroke()
        labs = st.sc.get("labels") or ["ROAD WHEEL", "SIDE WHEEL", "UP-STOP WHEEL"]
        slots = [(880, 640, 360), (330, 1060, 380), (880, 940, 360)]
        for k, (lab, (x, y, mw)) in enumerate(zip(labs, slots)):
            last = k == 2
            pop_pill(c, x, y, lab, (st.t - ts[k] - 0.15) / 0.35, f"label {lab}", size=46, max_w=mw,
                     bg=YELLOW if last else INK, fg=INK if last else WHITE)
    G(c, st, look=0.5, brow=0.6, mood="smile", arm="point")


def _loop_compare(c, st):
    lap = 2.6
    ts = beats(st, 2, delay=0.3)
    with world(c, st, push=0.04, cy=H * 0.42):
        L = (290, 790, 165, 165)
        R = (790, 770, 120, 215)
        for k, (cx, cy, a, b) in enumerate((L, R)):
            p = clamp((st.t - (0.1 if k == 0 else ts[1])) / 0.4)
            if p <= 0:
                continue
            LY.add(c, f"loop {k}", "emoji", cx - a - 25, cy - b - 25, cx + a + 25, cy + b + 25, vis=p)
            c.save()
            c.translate(cx, cy + b)
            c.scale(back_out(p), back_out(p))
            c.translate(-cx, -cy - b)
            _supports(c, cx, cy, a, b, 1100)
            _track(c, _loop_pts(cx, cy, a, b), lw=13)
            v = frac(st.t / lap + 0.3 * k)
            phi = 2 * math.pi * v
            x, y, ang = _oval(cx, cy, a, b, phi)
            _car(c, x, y, ang, 0.6, st.T, riders=True)
            c.restore()
        bad = clamp((st.t - ts[0] - 0.8) / 0.3)
        if bad > 0:                                                  # a red X under the circle, a check under the oval
            c.set_source_rgb(*RED)
            c.set_line_width(18)
            c.set_line_cap(cairo.LINE_CAP_ROUND)
            for s_ in (1, -1):
                c.move_to(290 - 40 * bad, 1035 - 40 * bad * s_)
                c.line_to(290 + 40 * bad, 1035 + 40 * bad * s_)
            c.stroke()
        good = clamp((st.t - ts[1] - 0.8) / 0.3)
        if good > 0:
            c.set_source_rgb(*GREEN)
            c.set_line_width(18)
            c.move_to(750, 1040)
            c.line_to(750 + 25 * min(1, good * 2), 1040 + 25 * min(1, good * 2))
            if good > 0.5:
                c.line_to(775 + 60 * (good - 0.5) * 2, 1065 - 70 * (good - 0.5) * 2)
            c.stroke()
        labs = (st.sc.get("labels") or ["OLD: CIRCLE", "NOW: OVAL"])[:2]
        for k, (lab, x) in enumerate(zip(labs, (290, 790))):
            pop_pill(c, x, 450 if k == 0 else 420, lab, (st.t - ts[k] - 0.2) / 0.35, f"label {lab}", size=44,
                     max_w=440, bg=RED if k == 0 else GREEN)
    G(c, st, look=0.6, brow=0.7, mood="smile", arm="down")


LOOP_MODES = {"ride": _loop_ride, "seat": _loop_seat, "wheels": _loop_wheels, "compare": _loop_compare}


@checked
def g_loop(c, st):
    """{"mode": ride|seat|wheels|compare, "labels": [..]}: a drawn, moving roller coaster diagram."""
    LOOP_MODES[st.sc.get("mode", "ride")](c, st)


PAINTERS = {"g_hook": g_hook, "g_labels": g_labels, "g_stat": g_stat, "g_compare": g_compare, "g_chain": g_chain,
            "g_myth": g_myth, "g_timeline": g_timeline, "g_scale": g_scale, "g_gag": g_gag, "g_payoff": g_payoff,
            "g_loop": g_loop}


# =================================================================== script preparation (called by make_short)

REQUIRED = {
    "g_hook": ("emoji", "question"), "g_labels": ("emoji", "labels"), "g_stat": ("emoji", "value"),
    "g_compare": ("left", "right"), "g_chain": ("steps",), "g_myth": ("myth", "fact", "emoji"),
    "g_timeline": ("events",), "g_scale": ("small", "big"), "g_gag": ("emoji", "stamp"),
    "g_payoff": ("emoji", "answer"), "g_loop": ("mode",),
}
COUNTS = {"g_labels": ("labels", 1, 3), "g_chain": ("steps", 2, 4), "g_timeline": ("events", 2, 4)}


def _emojis(sc) -> list:
    out = []
    for k in ("emoji",):
        if sc.get(k):
            out.append(sc[k])
    for k in ("left", "right", "small", "big"):
        if isinstance(sc.get(k), dict):
            out.append(sc[k]["emoji"])
    for k in ("steps", "events"):
        for it in sc.get(k) or []:
            out.append(it["emoji"])
    for ev in sc.get("beats") or []:
        if ev.get("do") == "enter" and not ev["emoji"].startswith("draw:"):   # draw: animals are drawn with code
            out.append(ev["emoji"])
    return out


def prepare(script: dict) -> None:
    """Validate a generic script, fill per-scene defaults, and fetch every emoji up front (fails closed)."""
    theme = script.get("theme", "sky")
    if theme not in THEMES:
        raise ValueError(f"generic: unknown theme {theme!r} (use one of {', '.join(THEMES)})")
    need = {"👍", "💭"}
    story_i = 0
    for idx, sc in enumerate(script["scenes"]):
        p = sc.get("painter", "")
        if not p.startswith("g_"):
            continue
        if p not in PAINTERS:
            raise ValueError(f"generic: scene {idx} has unknown painter {p!r}")
        for key in REQUIRED[p]:
            if key not in sc or sc[key] in (None, "", []):
                raise ValueError(f"generic: scene {idx} ({p}) needs {key!r}")
        if p in COUNTS:
            key, lo, hi = COUNTS[p]
            if not lo <= len(sc[key]) <= hi:
                raise ValueError(f"generic: scene {idx} ({p}) needs {lo}-{hi} {key}, got {len(sc[key])}")
        if p == "g_stat" and not isinstance(sc["value"], (int, float)):
            raise ValueError(f"generic: scene {idx} g_stat value must be a number")
        if not sc.get("lines"):
            raise ValueError(f"generic: scene {idx} ({p}) has no narration lines")
        sc.setdefault("cap_y", 0.15)
        sc["_theme"] = theme
        sc["_i"] = story_i
        if theme == "ocean":
            sc.setdefault("sea", 0.55)
        story_i += 1
        need.update(_emojis(sc))
    _stage.link(script)
    EM.prefetch(sorted(need))


# =================================================================== the one growing scene (animal-story format)

from topics import stage as _stage  # noqa: E402  (stage.py imports helpers from this module)

PAINTERS.update(_stage.PAINTERS)
REQUIRED.update(_stage.REQUIRED)
