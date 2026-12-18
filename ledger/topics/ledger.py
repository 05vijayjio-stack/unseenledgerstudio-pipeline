"""Unseen Ledger scenes: business explainer Shorts drawn with code (free; same engine as Gus Asks Why).

Look: a dark ledger page (faint ruled lines, a red margin rule), gold numbers, cards with depth, Twemoji icons.
No mascot. Every on-screen text waits for its spoken word (generic.cue, rule 23) and registers its box with
the layout check (overlaps, Shorts UI zones, caption band), so a bad frame stops the render.

Painters (script "painter" -> fields):
  l_hook   {"emoji", "tag", "pill", "stamp"}        subject drops in, price tag swings, a quote slams in
  l_brand  {}                                         channel opener: ledger, "UNSEEN LEDGER", tagline (nocap)
  l_bars   {"header"?, "left"/"right": {"value","label","num","emoji"}}   two bars rise to scale
  l_cards  {"header", "cards": [2-3 {"emoji","label"}]}                     cards slide in on their words
  l_flip   {"emoji", "stamp", "pill", "card"}         subject stamped, then flips into a member card
  l_stats  {"count": {"value","label"}, "ring": {"value","label","pct"}}   a big number and a filling ring
  l_split  {"part"/"whole": {"value","label","num"}, "verdict"}            part-of-whole money bars
  l_payoff {"emoji", "card", "answer", "follow"}       subject -> card, the answer, a follow line
"""

from __future__ import annotations

import math
import random
from contextlib import contextmanager

import cairo

import emoji as EM
import layout as LY
import sync
from draw import FONT, H, INK, W, back_out, ease, ease_out, lerp, rrect, text, text_size
from scenes import camera
from topics import generic as g

GOLD = (0.98, 0.78, 0.30)
GOLD_D = (0.78, 0.55, 0.12)
CREAM = (0.97, 0.95, 0.90)
GREEN = (0.30, 0.85, 0.55)
RED = (0.93, 0.30, 0.27)
CARD = (0.11, 0.15, 0.25)
CARD_EDGE = (0.98, 0.78, 0.30)
BG_TOP, BG_BOT = (0.030, 0.045, 0.085), (0.075, 0.105, 0.180)
WHITE = (1.0, 1.0, 1.0)
clamp = g.clamp


# ------------------------------------------------------------------ backdrop

def backdrop(c, st):
    grad = cairo.LinearGradient(0, -200, 0, H + 200)
    grad.add_color_stop_rgb(0, *BG_TOP)
    grad.add_color_stop_rgb(1, *BG_BOT)
    c.set_source(grad)
    c.rectangle(-200, -200, W + 400, H + 400)
    c.fill()
    glow = cairo.RadialGradient(W * 0.5, H * 0.30, 40, W * 0.5, H * 0.30, 900)
    glow.add_color_stop_rgba(0, *GOLD, 0.10)
    glow.add_color_stop_rgba(1, *GOLD, 0.0)
    c.set_source(glow)
    c.rectangle(-200, -200, W + 400, H + 400)
    c.fill()
    gap = 74.0
    off = (st.T * 9.0) % gap                       # the page drifts up slowly: the frame is never still
    c.set_line_width(2)
    c.set_source_rgba(0.45, 0.80, 0.90, 0.07)
    y = -200 - off
    while y < H + 200:
        c.move_to(-200, y)
        c.line_to(W + 200, y)
        y += gap
    c.stroke()
    c.set_source_rgba(*RED, 0.13)
    c.set_line_width(3)
    for x in (128, 136):
        c.move_to(x, -200)
        c.line_to(x, H + 200)
    c.stroke()
    vig = cairo.RadialGradient(W / 2, H / 2, 500, W / 2, H / 2, 1300)
    vig.add_color_stop_rgba(0, 0, 0, 0, 0)
    vig.add_color_stop_rgba(1, 0, 0, 0, 0.55)
    c.set_source(vig)
    c.rectangle(-200, -200, W + 400, H + 400)
    c.fill()


@contextmanager
def stage(c, st, push=0.05, cy=H * 0.42):
    c.save()
    i = st.sc.get("_i", 0)
    camera(c, st, push=push, cy=cy, pan=(10 if i % 2 else -10))
    backdrop(c, st)
    yield
    c.restore()


# ------------------------------------------------------------------ pieces

def card(c, x, y, w, h, r=34, fill=CARD, edge=CARD_EDGE, edge_a=0.55, alpha=1.0):
    """A card with a soft drop shadow and a thin gold rim (reads as a raised slab, not a flat box)."""
    c.set_source_rgba(0, 0, 0, 0.35 * alpha)
    rrect(c, x - w / 2 + 12, y - h / 2 + 18, w, h, r)
    c.fill()
    grad = cairo.LinearGradient(0, y - h / 2, 0, y + h / 2)
    grad.add_color_stop_rgba(0, *[min(1, v * 1.35) for v in fill], alpha)
    grad.add_color_stop_rgba(1, *fill, alpha)
    c.set_source(grad)
    rrect(c, x - w / 2, y - h / 2, w, h, r)
    c.fill_preserve()
    c.set_source_rgba(*edge, edge_a * alpha)
    c.set_line_width(3)
    c.stroke()


def tag_shape(c, w, h):
    """Price-tag outline centred on (0, 0): pointed left end with a hole."""
    n = h * 0.45
    x0, x1, y0, y1 = -w / 2, w / 2, -h / 2, h / 2
    c.move_to(x0 + n, y0)
    c.line_to(x1 - 14, y0)
    c.arc(x1 - 14, y0 + 14, 14, -math.pi / 2, 0)
    c.line_to(x1, y1 - 14)
    c.arc(x1 - 14, y1 - 14, 14, 0, math.pi / 2)
    c.line_to(x0 + n, y1)
    c.line_to(x0, 0)
    c.close_path()


def price_tag(c, x, y, s, p, name, size=96, rot=-0.16, swing=0.0):
    """A gold price tag that pops in (p 0..1) and swings on its string."""
    if p <= 0:
        return
    e = text_size(c, s, size)
    w, h = e.x_advance + size * 1.2, size * 1.45
    c.save()
    c.translate(x, y)
    c.rotate(rot + swing)
    LY.add(c, name, "text", -w / 2, -h / 2, w / 2, h / 2, vis=p)
    k = back_out(p)
    c.scale(k, k)
    c.set_source_rgba(0, 0, 0, 0.35)
    c.save()
    c.translate(10, 14)
    tag_shape(c, w, h)
    c.fill()
    c.restore()
    grad = cairo.LinearGradient(0, -h / 2, 0, h / 2)
    grad.add_color_stop_rgb(0, *[min(1, v * 1.08) for v in GOLD])
    grad.add_color_stop_rgb(1, *GOLD_D)
    c.set_source(grad)
    tag_shape(c, w, h)
    c.fill_preserve()
    c.set_source_rgb(*INK)
    c.set_line_width(5)
    c.stroke()
    c.arc(-w / 2 + h * 0.32, 0, h * 0.09, 0, 2 * math.pi)
    c.set_source_rgb(*INK)
    c.fill()
    text(c, s, size * 0.22, size * 0.36, size, fill=INK, stroke=None, sw=0)
    c.restore()


def slam(c, x, y, s, p, name, col=RED, size=96, max_w=660, rot=-0.07, alpha=1.0, group=None):
    """A rubber-stamp quote that slams in (p 0..1 linear); wraps to two lines when long."""
    if p <= 0 or alpha <= 0:
        return
    lines, sz = g.wrap2(c, s, size, max_w, min_size=40)
    lh = sz * 1.08
    w = max(text_size(c, ln, sz).x_advance for ln in lines) + 70
    h = len(lines) * lh + sz * 0.55
    c.save()
    c.translate(x, y)
    c.rotate(rot)
    LY.add(c, name, "text", -w / 2, -h / 2, w / 2, h / 2, vis=min(p * 3, alpha), group=group)
    k = 1 + 0.7 * (1 - ease_out(min(1, p)))
    c.scale(k, k)
    a = min(1, p * 2) * alpha
    c.set_source_rgba(*CREAM, 0.94 * a)
    rrect(c, -w / 2, -h / 2, w, h, 20)
    c.fill_preserve()
    c.set_source_rgba(*col, a)
    c.set_line_width(9)
    c.stroke()
    y0 = -(len(lines) - 1) * lh / 2 + sz * 0.36
    for j, ln in enumerate(lines):
        text(c, ln, 0, y0 + j * lh, sz, fill=col, stroke=None, sw=0, alpha=a)
    c.restore()


def coin(c, x, y, r, spin, alpha=1.0):
    """A gold coin turning on its axis (decoration; not a registered item)."""
    sx = max(0.08, abs(math.cos(spin)))
    c.save()
    c.translate(x, y)
    c.scale(sx, 1)
    c.arc(0, 0, r, 0, 2 * math.pi)
    grad = cairo.RadialGradient(-r * 0.3, -r * 0.3, r * 0.1, 0, 0, r)
    grad.add_color_stop_rgba(0, 1, 0.93, 0.6, alpha)
    grad.add_color_stop_rgba(1, *GOLD_D, alpha)
    c.set_source(grad)
    c.fill_preserve()
    c.set_source_rgba(*INK, 0.6 * alpha)
    c.set_line_width(4)
    c.stroke()
    if sx > 0.35:
        c.select_font_face(f"{FONT} Black", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        c.set_font_size(r * 1.1)
        e = c.text_extents("$")
        c.move_to(-e.x_advance / 2, r * 0.38)
        c.set_source_rgba(*GOLD_D, alpha * 0.9)
        c.show_text("$")
    c.restore()


def member_card(c, x, y, w, kx, p, name, label="MEMBERSHIP", group=None, vis=None):
    """A drawn membership card (no real brand), kx = horizontal flip scale 0..1, p = pop progress."""
    if p <= 0 or kx <= 0.01:
        return
    h = w * 0.62
    c.save()
    c.translate(x, y)
    LY.add(c, name, "text", -w / 2, -h / 2, w / 2, h / 2, vis=p if vis is None else vis, group=group)
    k = back_out(min(1, p))
    c.scale(k * kx, k)
    c.rotate(-0.05)
    c.set_source_rgba(0, 0, 0, 0.4)
    rrect(c, -w / 2 + 14, -h / 2 + 20, w, h, 30)
    c.fill()
    grad = cairo.LinearGradient(-w / 2, -h / 2, w / 2, h / 2)
    grad.add_color_stop_rgb(0, 0.16, 0.36, 0.78)
    grad.add_color_stop_rgb(1, 0.07, 0.16, 0.42)
    c.set_source(grad)
    rrect(c, -w / 2, -h / 2, w, h, 30)
    c.fill_preserve()
    c.set_source_rgba(*GOLD, 0.8)
    c.set_line_width(4)
    c.stroke()
    c.set_source_rgba(1, 1, 1, 0.10)                      # sheen
    c.move_to(-w / 2 + w * 0.55, -h / 2)
    c.line_to(-w / 2 + w * 0.75, -h / 2)
    c.line_to(-w / 2 + w * 0.40, h / 2)
    c.line_to(-w / 2 + w * 0.20, h / 2)
    c.close_path()
    c.fill()
    c.set_source_rgb(*GOLD)                               # chip
    rrect(c, -w / 2 + w * 0.09, -h / 2 + h * 0.22, w * 0.16, h * 0.22, 10)
    c.fill()
    c.set_source_rgba(*GOLD_D, 0.9)
    c.set_line_width(2)
    for f in (0.33, 0.66):
        c.move_to(-w / 2 + w * 0.09, -h / 2 + h * (0.22 + 0.22 * f))
        c.line_to(-w / 2 + w * 0.25, -h / 2 + h * (0.22 + 0.22 * f))
    c.stroke()
    sz = g.fit_size(c, label, w * 0.13, w * 0.82)
    text(c, label, -w / 2 + w * 0.09, h / 2 - h * 0.16, sz, fill=WHITE, stroke=None, sw=0, align="left")
    c.set_source_rgba(1, 1, 1, 0.55)
    for i in range(4):                                    # a fake number row, all dots (no real data)
        for j in range(4):
            c.arc(-w / 2 + w * (0.09 + i * 0.13 + j * 0.025), h * 0.08, w * 0.008, 0, 2 * math.pi)
            c.fill()
    c.restore()


def bar(c, x0, y0, w, h, col, alpha=1.0, r=18, vertical=True):
    """A bar with a lit face and a darker side strip, so it reads as a 3D block."""
    if w <= 1 or h <= 1:
        return
    d = 18
    c.set_source_rgba(*[v * 0.55 for v in col], alpha)
    if vertical:
        c.move_to(x0 + w, y0 + 6)
        c.line_to(x0 + w + d, y0 - d + 6)
        c.line_to(x0 + w + d, y0 + h - d)
        c.line_to(x0 + w, y0 + h)
    else:
        c.move_to(x0 + 6, y0)
        c.line_to(x0 + d + 6, y0 - d)
        c.line_to(x0 + w + d, y0 - d)
        c.line_to(x0 + w, y0)
    c.close_path()
    c.fill()
    grad = cairo.LinearGradient(x0, 0, x0 + w, 0) if vertical else cairo.LinearGradient(0, y0, 0, y0 + h)
    grad.add_color_stop_rgba(0, *[min(1, v * 1.15) for v in col], alpha)
    grad.add_color_stop_rgba(1, *[v * 0.85 for v in col], alpha)
    c.set_source(grad)
    rrect(c, x0, y0, w, h, min(r, w / 2, h / 2))
    c.fill()


def label_text(c, s, x, y, size, name, vis, fill=WHITE, align="center", max_w=860, weight="ExtraBold", group=None,
               stroke=None):
    """Plain label text (no outline unless asked), auto-fitted and registered."""
    if vis <= 0:
        return 0
    return g.ttext(c, s, x, y, size, max_w, name, group=group, vis=vis, fill=fill, stroke=stroke,
                   sw=0 if stroke is None else None, weight=weight, align=align, alpha=min(1, vis))


def header(c, st, s, y=250, col=GOLD):
    """A header pill that waits for its word."""
    t0 = g.cue(st, s, st.sstart[0] + 0.2)
    g.pop_pill(c, 540, y, s, (st.t - t0) / 0.35, "header", size=50, max_w=820, bg=col, fg=INK, weight="Black")
    g.cue_at(st, t0, "pop")
    return t0


# ------------------------------------------------------------------ scenes

@g.checked
def l_hook(c, st):
    sc = st.sc
    n = len(st.sstart)
    t_tag = g.cue(st, sc["tag"], st.sstart[0] + 0.5)
    t_pill = g.cue(st, sc["pill"], st.sstart[0] + 1.0) if sc.get("pill") else None
    t_stamp = g.cue(st, sc["stamp"], st.sstart[min(1, n - 1)] + 0.4)
    t_stamp = max(t_stamp, (t_pill or 0) + 0.6)
    shake = 14 * math.sin(st.t * 70) * max(0.0, 1 - (st.t - t_stamp) / 0.3) if st.t > t_stamp else 0.0
    with stage(c, st, push=0.07):
        c.translate(shake, 0)
        EX, EY, ES = 540, 660, 370
        p = (st.t - 0.1) / 0.7
        if p > 0:
            y = lerp(EY - 380.0, EY, g.bounce_out(clamp(p))) if p < 1 else EY + 8 * math.sin(st.T * 2.3)
            g.emo(c, sc["emoji"], EX, y, ES, p=clamp(p * 3), rot=0.05 * math.sin(st.T * 1.6), name="hook subject",
                  vis=1.0 if p >= 1 else 0.0)
        g.cue_at(st, 0.1 + 0.7 * 0.36, "pop")
        price_tag(c, 800, 290, sc["tag"], (st.t - t_tag) / 0.35, "price tag", swing=0.06 * math.sin(st.T * 2.6))
        g.cue_at(st, t_tag, "pop")
        if t_pill is not None:
            fade = 1 - clamp((st.t - t_stamp + 0.25) / 0.25)
            pp = (st.t - t_pill) / 0.35
            if pp > 0 and fade > 0:
                c.save()
                c.translate(540, 940)
                c.scale(1, 1)
                g.pop_pill(c, 0, 0, sc["pill"], min(pp, fade), "quote one", size=52, max_w=860, bg=RED, fg=WHITE,
                           weight="Black")
                c.restore()
            g.cue_at(st, t_pill, "pop")
        slam(c, 540, 995, sc["stamp"], (st.t - t_stamp) / 0.3, "quote two", size=88, max_w=720)
        g.cue_at(st, t_stamp, "slap")


@g.checked
def l_brand(c, st):
    """Channel opener (every Short): ledger icon, UNSEEN LEDGER typed in, gold rule, tagline."""
    sc = st.sc
    title, tagline = sc.get("title", "UNSEEN LEDGER"), sc.get("tagline", "THE MONEY YOU NEVER SEE")
    t_title = g.cue(st, title, 0.15)
    t_tag = g.cue(st, tagline, st.sstart[-1] + 0.3)
    with stage(c, st, push=0.04):
        for i, (cx, cy, r, sp) in enumerate(((210, 420, 46, 2.1), (880, 520, 38, 2.7), (250, 1120, 34, 1.8),
                                             (850, 1150, 42, 2.4))):
            a = clamp((st.t - 0.2 - 0.1 * i) / 0.4)
            coin(c, cx, cy + 14 * math.sin(st.T * 1.5 + i), r, st.T * sp + i, alpha=a)
        pe = (st.t - 0.05) / 0.45
        g.emo(c, sc.get("emoji", "📒"), 540, 560 + 8 * math.sin(st.T * 2), 300, p=clamp(pe),
              rot=0.05 * math.sin(st.T * 1.4), name="brand icon")
        g.cue_at(st, 0.05, "sting")
        u = clamp((st.t - t_title) / 0.55)
        if u > 0:
            size = g.fit_size(c, title, 128, 900)
            e = text_size(c, title, size)
            x0 = 540 - e.x_advance / 2
            LY.add(c, "brand title", "text", x0, 900 - size * 0.75, x0 + e.x_advance, 900 + 6, vis=u)
            c.save()
            c.rectangle(x0 - 20, 700, (e.x_advance + 40) * ease_out(u), 260)
            c.clip()
            text(c, title, 540, 900, size, fill=GOLD, stroke=INK, sw=10)
            c.restore()
            w = e.x_advance * ease_out(clamp((st.t - t_title - 0.3) / 0.5))
            c.set_source_rgb(*GOLD)
            rrect(c, 540 - w / 2, 935, w, 10, 5)
            c.fill()
        label_text(c, tagline, 540, 1030, 52, "brand tagline", clamp((st.t - t_tag) / 0.4), fill=CREAM,
                   max_w=860)
        g.cue_at(st, t_tag, "pop")


@g.checked
def l_bars(c, st):
    sc = st.sc
    L, R = sc["left"], sc["right"]
    tl_v = g.cue(st, L["value"], st.sstart[0] + 0.4)
    tl_l = g.cue(st, L["label"], st.sstart[0] + 0.2)
    tr_l = g.cue(st, R["label"], st.sstart[-1] + 0.3)
    tr_v = g.cue(st, R["value"], tr_l + 0.4)
    base, maxh, bw = 1110, 520, 250
    top = max(L["num"], R["num"])
    with stage(c, st, push=0.05):
        if sc.get("header"):
            header(c, st, sc["header"], y=225)
        c.set_source_rgba(*CREAM, 0.35)
        c.set_line_width(4)
        c.move_to(150, base)
        c.line_to(930, base)
        c.stroke()
        for side, x, t_lab, t_val, col in ((L, 310, tl_l, tl_v, GOLD), (R, 720, tr_l, tr_v, RED)):
            grow = ease_out((st.t - t_lab) / 0.8)
            hgt = maxh * side["num"] / top * grow
            bar(c, x - bw / 2, base - hgt, bw, hgt, col)
            label_text(c, side["label"], x, base + 62, 40, f"{side['label']} label", clamp((st.t - t_lab) / 0.3),
                       fill=CREAM, max_w=380)
            ytop = base - maxh * side["num"] / top
            pv = (st.t - t_val) / 0.35
            if pv > 0:
                c.save()
                c.translate(x, ytop - 40)
                k = back_out(pv)
                c.scale(k, k)
                g.ttext(c, side["value"], 0, 0, 110, 380, f"{side['label']} value", vis=pv, fill=WHITE, sw=12)
                c.restore()
            g.cue_at(st, t_val, "pop")
            if side.get("emoji"):
                g.emo(c, side["emoji"], x, ytop - 220 + 6 * math.sin(st.T * 2 + x), 140, p=pv,
                      name=f"{side['label']} icon")


@g.checked
def l_cards(c, st):
    sc = st.sc
    cards = sc["cards"]
    ys = {2: (585, 885), 3: (520, 760, 1000)}[len(cards)]
    ch = 230 if len(cards) == 2 else 200
    times = g.beats(st, len(cards), 0.3)
    times = [g.cue(st, cd["label"], max(times[i], st.sstart[min(i + 1, len(st.sstart) - 1)])) for i, cd in
             enumerate(cards)]
    with stage(c, st, push=0.05):
        header(c, st, sc["header"], y=300)
        for i, (cd, y) in enumerate(zip(cards, ys)):
            p = (st.t - times[i]) / 0.5
            if p <= 0:
                continue
            x = lerp(W + 520, 540, ease_out(clamp(p)))
            yy = y + 5 * math.sin(st.T * 1.6 + i * 2)
            c.save()
            c.translate(x, yy)
            LY.add(c, f"card {i + 1}", "text", -440, -ch / 2, 440, ch / 2, vis=clamp(p), group=f"card {i + 1}")
            card(c, 0, 0, 880, ch)
            g.emo(c, cd["emoji"], -440 + 125, 0, 150, p=clamp(p * 1.5), rot=0.06 * math.sin(st.T * 1.5 + i),
                  name=f"card {i + 1} icon", group=f"card {i + 1}")
            lines, size = g.wrap2(c, cd["label"], 62, 600, min_size=34)
            lh = size * 1.12
            y0 = -(len(lines) - 1) * lh / 2 + size * 0.36
            for j, ln in enumerate(lines):
                text(c, ln, -440 + 235, y0 + j * lh, size, fill=WHITE, stroke=None, sw=0, align="left")
            c.restore()
            g.cue_at(st, times[i], "whoosh")


@g.checked
def l_flip(c, st):
    sc = st.sc
    n = len(st.sstart)
    t_stamp = g.cue(st, sc["stamp"], st.sstart[0] + 0.6)
    t_pill = g.cue(st, sc["pill"], st.sstart[min(1, n - 1)] + 0.3)
    t_pill = max(t_pill, st.sstart[min(1, n - 1)] + 0.3)
    t_flip = g.cue(st, sc["card"], t_pill + 0.4)
    EX, EY = 540, 620
    with stage(c, st, push=0.05):
        u = (st.t - t_flip) / 0.5
        kx_a = 1.0 if u <= 0 else max(0.0, 1 - u * 2)                 # first half: subject turns away
        kx_b = 0.0 if u <= 0.5 else min(1.0, (u - 0.5) * 2)           # second half: the card turns in
        if kx_a > 0.01:
            pe = (st.t - 0.05) / 0.4
            c.save()
            c.translate(EX, EY)
            c.scale(kx_a, 1)
            g.emo(c, sc["emoji"], 0, 8 * math.sin(st.T * 2.2), 380, p=clamp(pe), name="flip subject",
                  vis=clamp(pe) if u <= 0 else 0.0)
            c.restore()
        member_card(c, EX, EY, 640, kx_b, 1.0 if kx_b > 0 else 0, "member card", label=sc["card"],
                    vis=kx_b)
        g.cue_at(st, t_flip, "whoosh")
        g.cue_at(st, t_flip + 0.5, "bell0")
        fade = 1 - clamp((st.t - st.sstart[min(1, n - 1)]) / 0.25) if n > 1 else 1.0
        slam(c, 540, 990, sc["stamp"], (st.t - t_stamp) / 0.3, "flip stamp", col=RED, size=84, max_w=660, alpha=fade)
        g.cue_at(st, t_stamp, "slap")
        g.pop_pill(c, 540, 1000, sc["pill"], (st.t - t_pill) / 0.35, "flip pill", size=54, max_w=820, bg=GOLD,
                   fg=INK, weight="Black")
        g.cue_at(st, t_pill, "pop")
        if u > 1:
            g.sparkles(c, EX, EY, st.t, t_flip + 0.5, 330, 210, n=12, col=GOLD)


def people_row(c, x0, y, n, filled, size=28, col=GOLD):
    for i in range(n):
        a = clamp(filled * n - i)
        if a <= 0:
            break
        x = x0 + i * size * 2.2
        c.set_source_rgba(*col, a)
        c.arc(x, y - size * 0.9, size * 0.42, 0, 2 * math.pi)
        c.fill()
        c.move_to(x - size * 0.7, y + size * 0.55)
        c.curve_to(x - size * 0.7, y - size * 0.4, x + size * 0.7, y - size * 0.4, x + size * 0.7, y + size * 0.55)
        c.close_path()
        c.fill()


@g.checked
def l_stats(c, st):
    sc = st.sc
    A, B = sc["count"], sc["ring"]
    n = len(st.sstart)
    t_a = g.cue(st, A["value"], st.sstart[0] + 0.3)
    t_al = g.cue(st, A["label"], t_a + 0.2)
    t_b = g.cue(st, B["value"], st.sstart[min(1, n - 1)] + 0.3)
    t_bl = g.cue(st, B["label"], t_b + 0.3)
    with stage(c, st, push=0.05):
        p = (st.t - t_a) / 0.4
        if p > 0:
            c.save()
            c.translate(540, 450 + 5 * math.sin(st.T * 1.5))
            LY.add(c, "count card", "text", -430, -175, 430, 175, vis=clamp(p), group="count")
            k = back_out(clamp(p))
            c.scale(k, k)
            card(c, 0, 0, 860, 350)
            sz = g.fit_size(c, A["value"], 150, 760)
            text(c, A["value"], 0, -10, sz, fill=GOLD, stroke=None, sw=0)
            if st.t > t_al:
                sl = g.fit_size(c, A["label"], 50, 760, "ExtraBold")
                text(c, A["label"], 0, 62, sl, fill=CREAM, stroke=None, sw=0, weight="ExtraBold",
                     alpha=clamp((st.t - t_al) / 0.3))
            people_row(c, -330, 130, 11, ease_out((st.t - t_a) / 1.4), size=24)
            c.restore()
        g.cue_at(st, t_a, "pop")
        pb = (st.t - t_b) / 0.4
        RX, RY, RR = 540, 900, 150
        if pb > 0:
            c.save()
            c.translate(RX, RY)
            k = back_out(clamp(pb))
            c.scale(k, k)
            LY.add(c, "ring value", "text", -RR + 30, -60, RR - 30, 50, vis=clamp(pb), group="ring")
            c.set_line_width(34)
            c.set_source_rgba(1, 1, 1, 0.12)
            c.arc(0, 0, RR, 0, 2 * math.pi)
            c.stroke()
            fill = B["pct"] / 100 * ease_out((st.t - t_b) / 1.0)
            c.set_source_rgb(*GREEN)
            c.set_line_cap(cairo.LINE_CAP_ROUND)
            c.arc(0, 0, RR, -math.pi / 2, -math.pi / 2 + 2 * math.pi * max(0.001, fill))
            c.stroke()
            sz = g.fit_size(c, B["value"], 100, RR * 1.6)
            text(c, B["value"], 0, sz * 0.36, sz, fill=WHITE, stroke=None, sw=0)
            c.restore()
        g.cue_at(st, t_b, "pop")
        label_text(c, B["label"], 540, 1145, 52, "ring label", clamp((st.t - t_bl) / 0.35), fill=GREEN,
                   max_w=860, weight="Black")


@g.checked
def l_split(c, st):
    sc = st.sc
    P, Wh = sc["part"], sc["whole"]
    n = len(st.sstart)
    t_pl = g.cue(st, P["label"], st.sstart[0] + 0.2)
    t_pv = g.cue(st, P["value"], t_pl + 0.4)
    t_wl = g.cue(st, Wh["label"], st.sstart[min(1, n - 1)] + 0.2)
    t_wv = g.cue(st, Wh["value"], t_wl + 0.4)
    t_v = g.cue(st, sc["verdict"], st.sstart[-1] + 0.4) if sc.get("verdict") else None
    X0, FULL = 150, 760
    with stage(c, st, push=0.04):
        # part (fees)
        label_text(c, P["label"], X0, 455, 46, "part label", clamp((st.t - t_pl) / 0.3), fill=GOLD, align="left",
                   max_w=700, weight="Black")
        wp = FULL * P["num"] / Wh["num"] * ease_out((st.t - t_pl) / 0.9)
        bar(c, X0, 490, wp, 110, GOLD, vertical=False)
        pv = (st.t - t_pv) / 0.35
        if pv > 0:
            c.save()
            c.translate(X0 + FULL * P["num"] / Wh["num"] + 40, 580)
            k = back_out(pv)
            c.scale(k, k)
            g.ttext(c, P["value"], 0, 0, 90, 300, "part value", vis=pv, fill=WHITE, sw=10, align="left")
            c.restore()
        g.cue_at(st, t_pv, "pop")
        # whole (profit)
        label_text(c, Wh["label"], X0, 725, 46, "whole label", clamp((st.t - t_wl) / 0.3), fill=CREAM,
                   align="left", max_w=480, weight="Black")
        ww = FULL * ease_out((st.t - t_wl) / 0.9)
        bar(c, X0, 760, ww, 110, (0.55, 0.62, 0.78), vertical=False)
        pw = (st.t - t_wv) / 0.35
        if pw > 0:
            c.save()
            c.translate(X0 + FULL + 10, 725)
            k = back_out(pw)
            c.scale(k, k)
            g.ttext(c, Wh["value"], 0, 0, 80, 300, "whole value", vis=pw, fill=WHITE, sw=10, align="right")
            c.restore()
        g.cue_at(st, t_wv, "pop")
        if t_v is not None:
            u = ease_out((st.t - t_v) / 0.6)
            if u > 0:                                           # the fee share, marked on the profit bar
                xe = X0 + FULL * P["num"] / Wh["num"]
                c.set_source_rgba(*GOLD, 0.55 * u)
                rrect(c, X0, 760, (xe - X0) * u, 110, 18)
                c.fill()
                c.set_source_rgba(*GOLD, u)
                c.set_line_width(5)
                c.set_dash([16, 12])
                c.move_to(xe, 600)
                c.line_to(xe, 600 + 270 * u)
                c.stroke()
                c.set_dash([])
            g.pop_pill(c, 540, 1000, sc["verdict"], (st.t - t_v) / 0.4, "verdict", size=58, max_w=820, bg=GOLD,
                       fg=INK, weight="Black")
            g.cue_at(st, t_v, "slap")


@g.checked
def l_payoff(c, st):
    sc = st.sc
    n = len(st.sstart)
    t_card = g.cue(st, sc["card"], st.sstart[min(1, n - 1)] + 0.2)
    ta = g.cue(st, sc["answer"], st.sstart[min(1, n - 1)] + 0.5)
    ta = max(ta, t_card + 0.3)
    tf = g.cue(st, sc["follow"], st.sstart[-1] + 0.2) if sc.get("follow") else None
    with stage(c, st, push=0.05):
        for i in range(14):                                     # a slow shower of coins behind everything
            rng = random.Random(i * 7 + 3)
            u = st.t - ta - rng.random() * 1.2
            if u > 0:
                y = -80 + (u * (220 + 160 * rng.random())) % (H * 0.75)
                coin(c, 160 + rng.random() * 760, y, 22 + 14 * rng.random(), st.T * (2 + rng.random() * 2) + i,
                     alpha=0.55)
        pe = (st.t - 0.05) / 0.4
        g.emo(c, sc["emoji"], 290, 560 + 8 * math.sin(st.T * 2.1), 250, p=clamp(pe), name="payoff subject",
              rot=0.05 * math.sin(st.T * 1.7))
        pa = ease_out((st.t - t_card + 0.3) / 0.4)
        if pa > 0:
            c.save()
            c.set_source_rgba(*GOLD, 1)
            c.set_line_width(14)
            c.set_line_cap(cairo.LINE_CAP_ROUND)
            x1 = 440 + 120 * pa
            c.move_to(440, 560)
            c.line_to(x1, 560)
            c.stroke()
            c.move_to(x1 + 18, 560)
            c.line_to(x1 - 14, 535)
            c.line_to(x1 - 14, 585)
            c.close_path()
            c.fill()
            c.restore()
        member_card(c, 770, 560, 360, 1.0, (st.t - t_card) / 0.45, "payoff card", label=sc["card"])
        g.cue_at(st, t_card, "whoosh")
        p = (st.t - ta) / 0.4
        lines, size = g.wrap2(c, sc["answer"], 72, 820)
        lh = size * 1.12
        cw = min(940, max(text_size(c, ln, size).x_advance for ln in lines) + 110)
        chh = len(lines) * lh + 90
        cy = 915
        if p > 0:
            c.save()
            c.translate(540, cy + 4 * math.sin(st.T * 1.5))
            LY.add(c, "answer card", "text", -cw / 2, -chh / 2 - 28, cw / 2, chh / 2, vis=clamp(p))
            k = back_out(clamp(p))
            c.scale(k, k)
            card(c, 0, 0, cw, chh, fill=(0.07, 0.09, 0.15))
            y0 = -(len(lines) - 1) * lh / 2 + size * 0.36
            for j, ln in enumerate(lines):
                text(c, ln, 0, y0 + j * lh, size, fill=WHITE, stroke=None, sw=0)
            from draw import pill
            pill(c, 0, -chh / 2, "THE ANSWER", size=34, bg=GOLD, fg=INK)
            c.restore()
            g.sparkles(c, 540, cy, st.t, ta + 0.35, cw / 2 + 40, chh / 2 + 50, n=12, col=GOLD)
        g.cue_at(st, ta, "bell0")
        if tf is not None:
            g.pop_pill(c, 540, 1150, sc["follow"], (st.t - tf) / 0.35, "follow", size=44, max_w=860, bg=RED,
                       fg=WHITE, weight="Black")
            g.cue_at(st, tf, "pop")


PAINTERS = {"l_hook": l_hook, "l_brand": l_brand, "l_bars": l_bars, "l_cards": l_cards, "l_flip": l_flip,
            "l_stats": l_stats, "l_split": l_split, "l_payoff": l_payoff}
sync.TIMED_PAINTERS.update(PAINTERS)          # every ledger text is timed against its word (rule 23)

REQUIRED = {"l_hook": ("emoji", "tag", "stamp"), "l_brand": (), "l_bars": ("left", "right"),
            "l_cards": ("header", "cards"), "l_flip": ("emoji", "stamp", "pill", "card"),
            "l_stats": ("count", "ring"), "l_split": ("part", "whole"), "l_payoff": ("emoji", "card", "answer")}


def visual_texts(sc: dict) -> list[str]:
    p = sc.get("painter")
    f = {"l_hook": lambda: [sc["tag"], sc.get("pill"), sc["stamp"]],
         "l_brand": lambda: [sc.get("title", "UNSEEN LEDGER"), sc.get("tagline", "THE MONEY YOU NEVER SEE")],
         "l_bars": lambda: [sc.get("header"), sc["left"]["value"], sc["left"]["label"], sc["right"]["value"],
                            sc["right"]["label"]],
         "l_cards": lambda: [sc["header"]] + [cd["label"] for cd in sc["cards"]],
         "l_flip": lambda: [sc["stamp"], sc["pill"], sc["card"]],
         "l_stats": lambda: [sc["count"]["value"], sc["count"]["label"], sc["ring"]["value"], sc["ring"]["label"]],
         "l_split": lambda: [sc["part"]["label"], sc["part"]["value"], sc["whole"]["label"], sc["whole"]["value"],
                             sc.get("verdict")],
         "l_payoff": lambda: [sc["card"], sc["answer"], sc.get("follow")]}.get(p)
    return [x for x in f()] if f else []


_old_visual_texts = sync.visual_texts


def _visual_texts(sc):
    return [x for x in visual_texts(sc) if x] if str(sc.get("painter", "")).startswith("l_") else _old_visual_texts(sc)


sync.visual_texts = _visual_texts


def prepare(script: dict) -> None:
    """Validate a ledger script, fill defaults, fetch every emoji up front, and refuse a script that shows a word
    its own scene never says (rule 23)."""
    need = set()
    for idx, sc in enumerate(script["scenes"]):
        p = sc.get("painter", "")
        if p not in PAINTERS:
            raise ValueError(f"ledger: scene {idx} has unknown painter {p!r}")
        for key in REQUIRED[p]:
            if key not in sc or sc[key] in (None, "", []):
                raise ValueError(f"ledger: scene {idx} ({p}) needs {key!r}")
        if not sc.get("lines"):
            raise ValueError(f"ledger: scene {idx} ({p}) has no narration lines")
        sc.setdefault("cap_y", 0.70)
        if p == "l_brand":
            sc["nocap"] = True
        sc["_i"] = idx
        for k in ("emoji",):
            if sc.get(k):
                need.add(sc[k])
        for side in ("left", "right"):
            if isinstance(sc.get(side), dict) and sc[side].get("emoji"):
                need.add(sc[side]["emoji"])
        for cd in sc.get("cards") or []:
            need.add(cd["emoji"])
        if p == "l_brand":
            need.add(sc.get("emoji", "📒"))
    probs = sync.script_problems(script)
    if probs:
        raise ValueError("rule 23: " + "; ".join(probs))
    EM.prefetch(sorted(need))
