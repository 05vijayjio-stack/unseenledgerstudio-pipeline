"""Locator maps for VIDEO_RULES.md rule 21: start wide, drop a pin with the place's name, zoom in.

Map data: Natural Earth 1:50m countries and US states (public domain), simplified into data/geo.json.
A view is (lat, lon, span): the centre and how many degrees of longitude-at-the-equator fit across the frame.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

import cairo

from draw import H, INK, W, YELLOW, back_out, ease, ease_out, glow, rrect, sky, text

OCEAN_TOP, OCEAN_BOT = (0.06, 0.20, 0.36), (0.02, 0.08, 0.18)
LAND = (0.30, 0.47, 0.36)
LAND_FAR = (0.24, 0.38, 0.30)
BORDER = (0.75, 0.85, 0.78)
HILITE = (1.0, 0.80, 0.22)
PIN = (0.90, 0.20, 0.18)


@lru_cache(maxsize=1)
def data():
    d = json.loads((Path(__file__).resolve().parent / "data" / "geo.json").read_text())
    out = {}
    for group in ("countries", "us_states"):
        g = {}
        for name, rings in d[group].items():
            rr = []
            for ring in rings:
                xs = [p[0] for p in ring]
                ys = [p[1] for p in ring]
                rr.append((ring, (min(xs), min(ys), max(xs), max(ys))))
            g[name] = rr
        out[group] = g
    return out


class View:
    def __init__(self, lat, lon, span, cy=H * 0.42):
        self.lat, self.lon, self.span, self.cy = lat, lon, span, cy
        self.k = W / span
        self.cl = math.cos(math.radians(max(-70, min(70, lat))))

    def xy(self, lat, lon):
        return W / 2 + (lon - self.lon) * self.cl * self.k, self.cy - (lat - self.lat) * self.k

    def bbox(self):
        half_lon = (W / 2) / (self.cl * self.k) + 2
        up = self.cy / self.k + 2
        down = (H - self.cy) / self.k + 2
        return self.lon - half_lon, self.lat - down, self.lon + half_lon, self.lat + up


def lerp_view(a, b, x):
    x = ease(x)
    lat = a[0] + (b[0] - a[0]) * x
    lon = a[1] + (b[1] - a[1]) * x
    span = math.exp(math.log(a[2]) + (math.log(b[2]) - math.log(a[2])) * x)
    return lat, lon, span


def _ring_path(c, v, ring):
    first = True
    for lon, lat in ring:
        x, y = v.xy(lat, lon)
        if first:
            c.move_to(x, y)
            first = False
        else:
            c.line_to(x, y)
    c.close_path()


def _visible(bb, vb):
    return not (bb[2] < vb[0] or bb[0] > vb[2] or bb[3] < vb[1] or bb[1] > vb[3])


def draw_map(c, v: View, hl_countries=(), hl_states=(), hl_a=1.0, states=True, t=0.0, focus_country=None):
    sky(c, OCEAN_TOP, OCEAN_BOT)
    c.set_line_width(2)                                # slow ocean swell lines
    for j in range(24):
        y = 60 + j * 80
        c.set_source_rgba(1, 1, 1, 0.035)
        c.move_to(0, y)
        for x in range(0, W + 40, 40):
            c.line_to(x, y + 7 * math.sin(x / 95 + t * 0.7 + j))
        c.stroke()
    d = data()
    vb = v.bbox()
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    for name, rings in d["countries"].items():       # land, with a soft drop shadow for depth
        col = LAND if (focus_country is None or name == focus_country) else LAND_FAR
        for ring, bb in rings:
            if not _visible(bb, vb):
                continue
            c.save()
            c.translate(5, 8)
            _ring_path(c, v, ring)
            c.set_source_rgba(0, 0, 0, 0.30)
            c.fill()
            c.restore()
            _ring_path(c, v, ring)
            c.set_source_rgb(*col)
            c.fill_preserve()
            c.set_source_rgba(*BORDER, 0.55)
            c.set_line_width(1.6)
            c.stroke()
    if states:
        for name, rings in d["us_states"].items():
            for ring, bb in rings:
                if _visible(bb, vb):
                    _ring_path(c, v, ring)
                    c.set_source_rgba(*BORDER, 0.35)
                    c.set_line_width(1.3)
                    c.stroke()
    for group, names in (("countries", hl_countries), ("us_states", hl_states)):
        for name in names:
            for ring, bb in d[group].get(name, []):
                if not _visible(bb, vb):
                    continue
                _ring_path(c, v, ring)
                c.set_source_rgba(*HILITE, 0.85 * hl_a)
                c.fill_preserve()
                c.set_source_rgba(1, 1, 1, 0.9 * hl_a)
                c.set_line_width(3)
                c.stroke()


def pin(c, x, y, k, label=None, sub=None, t=0.0, label_side=None):
    """Map pin dropped from above (k: 0..1 drop progress), with its name above it."""
    if k <= 0:
        return
    drop = (1 - back_out(min(1, k * 1.25))) * -260
    glow(c, x, y, 70, (1, 0.9, 0.6), 0.55 * min(1, k) * (0.8 + 0.2 * math.sin(t * 4)))
    c.set_source_rgba(0, 0, 0, 0.35 * min(1, k))
    c.save()
    c.translate(x, y + 4)
    c.scale(1, 0.35)
    c.arc(0, 0, 18, 0, 2 * math.pi)
    c.restore()
    c.fill()
    c.save()
    c.translate(x, y + drop)
    c.move_to(0, 0)
    c.curve_to(-14, -26, -34, -40, -34, -66)
    c.arc(0, -66, 34, math.pi, 0)
    c.curve_to(34, -40, 14, -26, 0, 0)
    c.close_path()
    c.set_source_rgb(*PIN)
    c.fill_preserve()
    c.set_source_rgb(*INK)
    c.set_line_width(6)
    c.stroke()
    c.set_source_rgb(1, 1, 1)
    c.arc(0, -66, 13, 0, 2 * math.pi)
    c.fill()
    c.restore()
    a = ease_out((k - 0.55) / 0.35)
    if label and a > 0:
        ly = y - 130
        e_w = max(len(label) * 34, len(sub or "") * 20) + 70
        lx = x if label_side is None else x + label_side * (e_w / 2 + 30)
        lx = max(e_w / 2 + 30, min(W * 0.84 - e_w / 2, lx))
        c.save()
        c.translate(lx, ly)
        s = 0.85 + 0.15 * back_out(a)
        c.scale(s, s)
        hh = 104 if sub else 76
        c.set_source_rgba(*INK, 0.86 * a)
        rrect(c, -e_w / 2, -hh / 2 - 10, e_w, hh, 22)
        c.fill()
        text(c, label, 0, (-8 if sub else 14), 54, fill=(1, 1, 1), stroke=None, sw=0, alpha=a)
        if sub:
            text(c, sub, 0, 36, 32, fill=YELLOW, stroke=None, sw=0, weight="ExtraBold", alpha=a)
        c.restore()


def locator(c, st):
    """Scene painter. Scene keys: "map": {"views": [[lat, lon, span], ...] (wide first), "pin": [lat, lon],
    "label": "SAN FRANCISCO", "sub": "CALIFORNIA, USA", "states": [...], "countries": [...],
    "focus": country name to keep bright, "pin_at": seconds (default 0.7), "us_lines": true}.
    Timeline: hold the widest view, light up the region, drop the pin with its name, then zoom through the views."""
    m = st.sc["map"]
    views = [tuple(x) for x in m["views"]]
    pin_at = m.get("pin_at", 0.7)
    zoom0 = pin_at + 0.9
    zoom1 = max(zoom0 + 1.6, st.dur - 0.5)
    if len(views) == 1:
        vw = views[0]
    else:
        x = (st.t - zoom0) / (zoom1 - zoom0)
        seg = min(len(views) - 2, max(0, int(x * (len(views) - 1)))) if x > 0 else 0
        local = x * (len(views) - 1) - seg if x > 0 else 0
        vw = lerp_view(views[seg], views[seg + 1], min(1, max(0, local)))
    cy = H * m.get("cy", 0.40)
    v = View(*vw, cy=cy)
    if len(views) > 1:
        # keep the pin on screen: its screen position moves smoothly from where it sits in the first view to
        # where it sits in the last, and the map centre follows from that (no pin drifting off the edge)
        a, b = View(*views[0], cy=cy).xy(*m["pin"]), View(*views[-1], cy=cy).xy(*m["pin"])
        e = ease(min(1, max(0, (st.t - zoom0) / (zoom1 - zoom0))))
        sx, sy = a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e
        lat_c = m["pin"][0] + (sy - cy) / v.k
        v2 = View(lat_c, vw[1], vw[2], cy=cy)
        lon_c = m["pin"][1] - (sx - W / 2) / (v2.cl * v2.k)
        v = View(lat_c, lon_c, vw[2], cy=cy)
    hl_a = ease_out((st.t - 0.2) / 0.5) * (0.85 + 0.15 * math.sin(st.T * 3))
    draw_map(c, v, m.get("countries", ()), m.get("states", ()), hl_a, states=m.get("us_lines", True), t=st.T,
             focus_country=m.get("focus"))
    px, py = v.xy(*m["pin"])
    pin(c, px, py, (st.t - pin_at) / 0.6, m.get("label"), m.get("sub"), t=st.T, label_side=m.get("label_side"))
    if st.at(pin_at):
        st.cues.append((st.t, "pop"))
    if st.at(zoom0) and len(views) > 1:
        st.cues.append((st.t, "whoosh"))
    for i, (lab, lat, lon) in enumerate(m.get("marks", [])):     # small context labels (other cities, oceans)
        a = ease_out((st.t - 0.3 - 0.1 * i) / 0.4)
        x, y = v.xy(lat, lon)
        a *= min(1.0, max(0.0, (math.hypot(x - px, y - py) - 170) / 60))   # never sit on the pin or its label
        if a > 0 and -50 < x < W + 50 and 0 < y < H:
            text(c, lab, x, y, 34, fill=(0.85, 0.92, 1.0), stroke=INK, sw=6, weight="ExtraBold", alpha=a * 0.9)
