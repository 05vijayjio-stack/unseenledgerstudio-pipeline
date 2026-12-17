#!/usr/bin/env python3
"""
Zero-cost ($0 API) Unseen Ledger Short Renderer (razvanpb_proof_pill style).
Generates a 1080x1920 MP4 with:
  - Authentic dark analytics/proof cards + yellow callout arrows
  - White rounded pill-box (#FFFFFF) with bold black text (#000000)
  - gTTS voiceover + ffmpeg -14 LUFS loudness normalization
"""

import asyncio
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import edge_tts

OUT_DIR = Path("inbox")
OUT_DIR.mkdir(parents=True, exist_ok=True)

SCENES = [
    (
        "1. Costco loses money on every $1.50 hotdog.",
        "COSTCO HOTDOG COMBO",
        "$1.50 (UNCHANGED SINCE 1985)",
    ),
    (
        "2. That single loss-leader drives 130M+ memberships.",
        "MEMBERSHIP REVENUE",
        "$4.8 BILLION / YEAR",
    ),
    (
        "3. 92% of members renew every single year.",
        "RENEWAL RATE",
        "92.7% US & CANADA",
    ),
    (
        "4. Follow @unseenledgerstudio for more hidden empires.",
        "UNSEEN LEDGER",
        "DAILY FORENSIC BUSINESS",
    ),
]


def render_card(idx: int, pill_text: str, metric_title: str, metric_val: str) -> Path:
    w, h = 1080, 1920
    img = Image.new("RGB", (w, h), (18, 22, 28))
    draw = ImageDraw.Draw(img)

    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 54)
        font_md = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 32)
    except Exception:
        font_lg = font_md = font_sm = ImageFont.load_default()

    # Analytics card
    draw.rounded_rectangle([90, 380, 990, 1020], radius=36, fill=(30, 36, 46), outline=(70, 82, 100), width=3)
    draw.text((140, 440), metric_title, fill=(160, 175, 195), font=font_sm)
    draw.text((140, 520), metric_val, fill=(80, 220, 140), font=font_lg)

    # Simple rising bar chart + yellow callout arrow
    bars = [120, 180, 230, 310, 390]
    for b_i, bh in enumerate(bars):
        bx = 160 + b_i * 155
        by = 920 - bh
        color = (250, 204, 21) if b_i == len(bars) - 1 else (59, 130, 246)
        draw.rounded_rectangle([bx, by, bx + 95, 920], radius=12, fill=color)
    draw.line([(650, 490), (820, 530)], fill=(250, 204, 21), width=10)

    # White rounded pill-box (#FFFFFF) with bold black text (#000000)
    pill_y = 1320
    draw.rounded_rectangle([80, pill_y, 1000, pill_y + 180], radius=40, fill=(255, 255, 255))
    draw.text((120, pill_y + 62), pill_text[:44], fill=(0, 0, 0), font=font_md)

    out_png = OUT_DIR / f"scene_{idx}.png"
    img.save(out_png)
    return out_png


def main() -> None:
    clips = []
    for idx, (pill, title, val) in enumerate(SCENES, start=1):
        png = render_card(idx, pill, title, val)
        mp3 = OUT_DIR / f"scene_{idx}.mp3"
        mp4 = OUT_DIR / f"scene_{idx}.mp4"
        asyncio.run(edge_tts.Communicate(pill, "en-US-AndrewMultilingualNeural").save(str(mp3)))
        subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-i", str(png), "-i", str(mp3),
                "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-shortest", str(mp4),
            ],
            check=True,
        )
        clips.append(mp4)

    concat_txt = OUT_DIR / "concat.txt"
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
    print(f"Rendered: {final_mp4}")


if __name__ == "__main__":
    main()
