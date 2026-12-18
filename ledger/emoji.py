"""Twemoji illustrations for the generic Shorts scenes (Twemoji by Twitter/jdecked, graphics CC BY 4.0).

Credit every video that uses them in its description: "Emoji graphics: Twemoji, CC BY 4.0."

emoji_code("🧂")  -> "1f9c2"         (Twemoji file name: code points in hex joined by "-", FE0F dropped
                                      unless the emoji is a ZWJ sequence, exactly like twemoji.js)
fetch("🧂")       -> Path of the cached SVG, downloaded on demand into TWEMOJI_DIR (default ~/.cache/twemoji)
draw(c, "🧂", x, y, size, rot=0.0, alpha=1.0)   -> draws it centred on (x, y), size px wide, with a soft shadow

Fails closed: an emoji that can't be found or downloaded raises EmojiError; nothing is ever silently skipped.
Needs: pip install cairosvg pillow
"""

from __future__ import annotations

import io
import math
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import cairo

SOURCES = (
    "https://raw.githubusercontent.com/jdecked/twemoji/main/assets/svg/{}.svg",
    "https://cdn.jsdelivr.net/gh/jdecked/twemoji@latest/assets/svg/{}.svg",
)
BUCKETS = (48, 96, 160, 256, 384, 512, 768, 1024, 1400)   # raster sizes kept per process (picked >= need)
ZWJ, VS16 = 0x200D, 0xFE0F


class EmojiError(RuntimeError):
    pass


def cache_dir() -> Path:
    d = Path(os.environ.get("TWEMOJI_DIR") or Path.home() / ".cache" / "twemoji")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _hex(cps) -> str:
    return "-".join(f"{cp:x}" for cp in cps)


def candidates(ch: str) -> list[str]:
    """Twemoji file names to try, the twemoji.js rule first."""
    cps = [ord(x) for x in ch.strip()]
    if not cps:
        raise EmojiError("empty emoji")
    stripped = [cp for cp in cps if cp != VS16]
    first = cps if ZWJ in cps else stripped
    out = []
    for c in (first, stripped, cps):
        name = _hex(c)
        if name not in out:
            out.append(name)
    return out


def emoji_code(ch: str) -> str:
    return candidates(ch)[0]


def _download(url: str) -> bytes | None:
    """The SVG bytes, None on a clean 404, raises on anything else (network trouble)."""
    req = urllib.request.Request(url, headers={"User-Agent": "shorts-renderer/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def fetch(ch: str) -> Path:
    names = candidates(ch)
    d = cache_dir()
    for name in names:
        p = d / f"{name}.svg"
        if p.exists() and p.stat().st_size > 50:
            return p
    errors = []
    for src in SOURCES:                                 # main repo first, then the CDN mirror
        clean_404s = 0
        for name in names:
            url = src.format(name)
            try:
                data = _download(url)
            except Exception as e:                     # network trouble: remember why, try the mirror
                errors.append(f"{url}: {e}")
                break
            if data is None:
                clean_404s += 1
                continue
            if b"<svg" not in data[:400]:
                errors.append(f"{url}: not an SVG")
                break
            p = d / f"{name}.svg"
            fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")        # atomic: workers may fetch at once
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, p)
            return p
        if clean_404s == len(names):                   # the source answered: this emoji isn't in Twemoji
            errors.append(f"{src.split('/assets')[0]}: no such Twemoji")
            break
    raise EmojiError(f"Twemoji for {ch!r} (tried {', '.join(names)}) could not be fetched: " + "; ".join(errors))


_RASTER: dict = {}


def _surfaces(ch: str, px: int):
    """(emoji surface, shadow surface, shadow pad) rendered at px x px, cached per process."""
    key = (ch, px)
    if key in _RASTER:
        return _RASTER[key]
    import cairosvg
    from PIL import Image, ImageFilter
    png = cairosvg.svg2png(bytestring=fetch(ch).read_bytes(), output_width=px, output_height=px)
    surf = cairo.ImageSurface.create_from_png(io.BytesIO(png))
    im = Image.open(io.BytesIO(png)).convert("RGBA")
    pad = int(px * 0.12)
    a = Image.new("L", (px + 2 * pad, px + 2 * pad), 0)
    a.paste(im.getchannel("A"), (pad, pad))
    a = a.filter(ImageFilter.GaussianBlur(max(1.0, px * 0.035)))
    sh = Image.new("RGBA", a.size, (20, 18, 30, 0))
    sh.putalpha(a.point(lambda v: int(v * 0.42)))
    buf = io.BytesIO()
    sh.save(buf, "PNG")
    shadow = cairo.ImageSurface.create_from_png(io.BytesIO(buf.getvalue()))
    _RASTER[key] = (surf, shadow, pad)
    if len(_RASTER) > 160:                             # keep memory bounded in long renders
        _RASTER.pop(next(iter(_RASTER)))
    return _RASTER[key]


def _device_scale(c) -> float:
    m = c.get_matrix()
    return math.sqrt(abs(m.xx * m.yy - m.xy * m.yx)) or 1.0


def draw(c, ch: str, x: float, y: float, size: float, rot: float = 0.0, alpha: float = 1.0, shadow: bool = True,
         flip: bool = False, squash: float = 1.0):
    """Draw emoji `ch` centred on (x, y), `size` px wide in user space. squash < 1 flattens it (landing)."""
    if size <= 0.5 or alpha <= 0.003:
        return
    need = size * _device_scale(c) * max(1.0, 1 / max(squash, 0.3))
    px = next((b for b in BUCKETS if b >= need), BUCKETS[-1])
    surf, sh, pad = _surfaces(ch, px)
    k = size / px
    if shadow:
        c.save()
        c.translate(x + size * 0.035, y + size * 0.06)
        c.rotate(rot)
        c.scale(k * (-1 if flip else 1), k * squash)
        c.translate(0, px * (1 - squash) / 2 / max(squash, 0.05))
        c.set_source_surface(sh, -px / 2 - pad, -px / 2 - pad)
        c.get_source().set_filter(cairo.FILTER_GOOD)
        c.paint_with_alpha(alpha)
        c.restore()
    c.save()
    c.translate(x, y)
    c.rotate(rot)
    c.scale(k * (-1 if flip else 1), k * squash)
    c.translate(0, px * (1 - squash) / 2 / max(squash, 0.05))      # squash toward the bottom edge
    c.set_source_surface(surf, -px / 2, -px / 2)
    c.get_source().set_filter(cairo.FILTER_GOOD)
    c.paint_with_alpha(alpha)
    c.restore()


def prefetch(chars) -> None:
    for ch in chars:
        fetch(ch)
