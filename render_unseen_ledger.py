#!/usr/bin/env python3
"""
Unseen Ledger v3 Short Renderer ($0 API cost):
  - Real-world B-roll photos (Costco, hotdog, retail, finance) with 30fps Ken Burns camera zoom/pan
  - Translucent dark analytics card + animated rising bars + yellow callout arrow
  - razvanpb_proof_pill white rounded pill-box (#FFFFFF) with bold black text (#000000)
  - Natural neural edge-tts (en-US-AndrewMultilingualNeural) + -14 LUFS audio
"""

import asyncio
import subprocess
import urllib.request
from pathlib import Path
import edge_tts
from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path("inbox")
OUT_DIR.mkdir(parents=True, exist_ok=True)
FPS = 30
HEADERS = {"User-Agent": "Mozilla/5.0"}

SCENES = [
    (
        "Costco has sold the exact same $1.50 hotdog combo since 1985.",
        "1. $1.50 since 1985",
        "COSTCO FOOD COURT",
        "$1.50 (40 YEARS)",
        [0.2, 0.2, 0.2, 0.2, 0.2],
        "https://upload.wikimedia.org/wikipedia/commons/thumb/3/3a/Costco_hot_dog_and_soda.jpg/960px-Costco_hot_dog_and_soda.jpg",
        "zoom_in",
    ),
    (
        "Adjusted for inflation, it should cost over $4.50 today — so Costco loses money on every single one.",
        "2. They lose money on every hotdog",
        "INFLATION-ADJUSTED PRICE",
        "$4.50+ (LOSS LEADER)",
        [0.2, 0.35, 0.5, 0.7, 0.9],
        "https://upload.wikimedia.org/wikipedia/commons/thumb/b/b1/Hot_dog_with_mustard.png/960px-Hot_dog_with_mustard.png",
        "pan_right",
    ),
    (
        "Here's the hidden trick: you can't even walk into the food court without a paid membership.",
        "3. Membership required to enter",
        "PAID MEMBERSHIPS",
        "130M+ CARDHOLDERS",
        [0.3, 0.45, 0.6, 0.78, 0.95],
        "https://upload.wikimedia.org/wikipedia/commons/thumb/5/59/Costco_Warehouse_exterior.jpg/960px-Costco_Warehouse_exterior.jpg",
        "zoom_in",
    ),
    (
        "Those memberships generate $4.8 billion a year in pure, high-margin profit.",
        "4. $4.8B pure membership profit",
        "ANNUAL MEMBERSHIP REVENUE",
        "$4.8 BILLION / YR",
        [0.35, 0.52, 0.68, 0.84, 1.0],
        "https://upload.wikimedia.org/wikipedia/commons/thumb/7/7b/United_States_one_hundred-dollar_bill%2C_obverse.jpg/960px-United_States_one_hundred-dollar_bill%2C_obverse.jpg",
        "pan_left",
    ),
    (
        "Even better: 92.7% of members renew every single year because the value feels unbeatable.",
        "5. 92.7% renew every year",
        "RENEWAL RATE (US & CA)",
        "92.7% RETENTION",
        [0.6, 0.72, 0.82, 0.9, 0.93],
        "https://upload.wikimedia.org/wikipedia/commons/thumb/5/59/Costco_Warehouse_exterior.jpg/960px-Costco_Warehouse_exterior.jpg",
        "pan_right",
    ),
    (
        "The hotdog isn't food — it's the cheapest customer-acquisition engine in retail. Follow Unseen Ledger.",
        "6. Follow @unseenledgerstudio",
        "UNSEEN LEDGER",
        "HIDDEN EMPIRES DECODED",
        [0.4, 0.55, 0.72, 0.88, 1.0],
        "https://upload.wikimedia.org/wikipedia/commons/thumb/3/3a/Costco_hot_dog_and_soda.jpg/960px-Costco_hot_dog_and_soda.jpg",
        "zoom_in",
    ),
]


def fetch_broll(url: str, dest: Path) -> Image.Image:
    if not dest.exists():
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=15) as r:
                dest.write_bytes(r.read())
        except Exception:
            return Image.new("RGB", (1400, 2400), (18, 24, 34))
    try:
        img = Image.open(dest).convert("RGB")
        # Scale up to cover 1400x2400 for smooth Ken Burns pan/zoom
        scale = max(1400 / img.width, 2400 / img.height)
        return img.resize((int(img.width * scale), int(img.height * scale)), Image.Resampling.LANCZOS)
    except Exception:
        return Image.new("RGB", (1400, 2400), (18, 24, 34))


def get_duration(mp3: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(mp3)],
        text=True,
    ).strip()
    return max(float(out), 1.5)


def render_frame(bg: Image.Image, motion: str, pill: str, title: str, val: str, bars: list[float], progress: float) -> Image.Image:
    w, h = 1080, 1920
    # Ken Burns camera crop
    if motion == "zoom_in":
        zoom = 1.0 + 0.12 * progress
        cw, ch = int(w / zoom), int(h / zoom)
        x0 = (bg.width - cw) // 2
        y0 = (bg.height - ch) // 2
    elif motion == "pan_right":
        cw, ch = w, h
        x0 = int((bg.width - w) * progress)
        y0 = (bg.height - h) // 2
    else:  # pan_left
        cw, ch = w, h
        x0 = int((bg.width - w) * (1.0 - progress))
        y0 = (bg.height - h) // 2

    frame = bg.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.Resampling.BILINEAR).convert("RGBA")
    # Darken background slightly for contrast
    overlay = Image.new("RGBA", (w, h), (10, 14, 20, 115))
    frame = Image.alpha_composite(frame, overlay)
    draw = ImageDraw.Draw(frame)

    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 54)
        font_md = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 30)
    except Exception:
        font_lg = font_md = font_sm = ImageFont.load_default()

    # Header badge
    draw.rounded_rectangle([90, 180, 520, 250], radius=24, fill=(20, 28, 40, 220))
    draw.text((120, 198), "UNSEEN LEDGER", fill=(250, 204, 21, 255), font=font_sm)

    # Translucent analytics card
    draw.rounded_rectangle([90, 290, 990, 760], radius=32, fill=(18, 24, 34, 205), outline=(90, 110, 135, 220), width=3)
    draw.text((140, 330), title, fill=(180, 195, 215, 255), font=font_sm)
    draw.text((140, 385), val, fill=(74, 222, 128, 255), font=font_lg)

    ease = min(1.0, progress * 1.8)
    for idx, target in enumerate(bars):
        bh = int(210 * target * ease)
        bx = 160 + idx * 155
        by = 710 - bh
        color = (250, 204, 21, 240) if idx == len(bars) - 1 else (59, 130, 246, 230)
        draw.rounded_rectangle([bx, by, bx + 95, 710], radius=12, fill=color)

    draw.line([(650, 390), (830, 440)], fill=(250, 204, 21, 255), width=9)

    # razvanpb_proof_pill white rounded pill-box
    pill_y = 1360
    draw.rounded_rectangle([80, pill_y, 1000, pill_y + 175], radius=40, fill=(255, 255, 255, 255))
    draw.text((120, pill_y + 60), pill[:44], fill=(0, 0, 0, 255), font=font_md)
    return frame.convert("RGB")


def main() -> None:
    clips = []
    for idx, (spoken, pill, title, val, bars, img_url, motion) in enumerate(SCENES, start=1):
        bg = fetch_broll(img_url, OUT_DIR / f"broll_{idx}.jpg")
        mp3 = OUT_DIR / f"v3_scene_{idx}.mp3"
        asyncio.run(edge_tts.Communicate(spoken, "en-US-AndrewMultilingualNeural").save(str(mp3)))
        dur = get_duration(mp3)
        n_frames = int(dur * FPS)
        frame_dir = OUT_DIR / f"v3_frames_{idx}"
        frame_dir.mkdir(exist_ok=True)
        for f_i in range(n_frames):
            img = render_frame(bg, motion, pill, title, val, bars, f_i / max(n_frames - 1, 1))
            img.save(frame_dir / f"f_{f_i:04d}.png")

        mp4 = OUT_DIR / f"v3_scene_{idx}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-framerate", str(FPS), "-i", str(frame_dir / "f_%04d.png"),
                "-i", str(mp3), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-shortest", str(mp4),
            ],
            check=True,
        )
        clips.append(mp4)

    concat_txt = OUT_DIR / "concat_v3.txt"
    concat_txt.write_text("\n".join(f"file '{c.name}'" for c in clips), encoding="utf-8")
    final_mp4 = OUT_DIR / "unseenledger_short.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-af", "loudnorm=I=-14:TP=-1.0:LRA=11", "-c:v", "copy", "-c:a", "aac",
            str(final_mp4),
        ],
        check=True,
    )
    print(f"Rendered v3: {final_mp4}")


if __name__ == "__main__":
    main()
