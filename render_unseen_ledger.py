#!/usr/bin/env python3
"""
Unseen Ledger v2 Short Renderer ($0 API cost):
  - Cohesive 6-scene forensic business story (Hook -> Mechanism -> Proof -> Payoff)
  - 30fps animated rising bar/metric graphics + yellow callout arrows
  - razvanpb_proof_pill white rounded pill-box (#FFFFFF) with bold black text (#000000)
  - Natural neural edge-tts (en-US-AndrewMultilingualNeural) + -14 LUFS audio
"""

import asyncio
import subprocess
from pathlib import Path
import edge_tts
from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path("inbox")
OUT_DIR.mkdir(parents=True, exist_ok=True)
FPS = 30

SCENES = [
    (
        "Costco has sold the exact same $1.50 hotdog combo since 1985.",
        "1. $1.50 since 1985",
        "COSTCO FOOD COURT",
        "$1.50 (40 YEARS)",
        [0.2, 0.2, 0.2, 0.2, 0.2],
    ),
    (
        "Adjusted for inflation, it should cost over $4.50 today — so Costco loses money on every single one.",
        "2. They lose money on every hotdog",
        "INFLATION-ADJUSTED PRICE",
        "$4.50+ (LOSS LEADER)",
        [0.2, 0.35, 0.5, 0.7, 0.9],
    ),
    (
        "Here's the hidden trick: you can't even walk into the food court without a paid membership.",
        "3. Membership required to enter",
        "PAID MEMBERSHIPS",
        "130M+ CARDHOLDERS",
        [0.3, 0.45, 0.6, 0.78, 0.95],
    ),
    (
        "Those memberships generate $4.8 billion a year in pure, high-margin profit.",
        "4. $4.8B pure membership profit",
        "ANNUAL MEMBERSHIP REVENUE",
        "$4.8 BILLION / YR",
        [0.35, 0.52, 0.68, 0.84, 1.0],
    ),
    (
        "Even better: 92.7% of members renew every single year because the value feels unbeatable.",
        "5. 92.7% renew every year",
        "RENEWAL RATE (US & CA)",
        "92.7% RETENTION",
        [0.6, 0.72, 0.82, 0.9, 0.93],
    ),
    (
        "The hotdog isn't food — it's the cheapest customer-acquisition engine in retail. Follow Unseen Ledger.",
        "6. Follow @unseenledgerstudio",
        "UNSEEN LEDGER",
        "HIDDEN EMPIRES DECODED",
        [0.4, 0.55, 0.72, 0.88, 1.0],
    ),
]


def get_duration(mp3: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(mp3)],
        text=True,
    ).strip()
    return max(float(out), 1.5)


def render_frame(pill: str, title: str, val: str, bars: list[float], progress: float) -> Image.Image:
    w, h = 1080, 1920
    img = Image.new("RGB", (w, h), (14, 18, 24))
    draw = ImageDraw.Draw(img)

    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 56)
        font_md = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 30)
    except Exception:
        font_lg = font_md = font_sm = ImageFont.load_default()

    # Header badge
    draw.rounded_rectangle([90, 220, 520, 290], radius=24, fill=(30, 41, 59))
    draw.text((120, 238), "UNSEEN LEDGER", fill=(250, 204, 21), font=font_sm)

    # Analytics card
    draw.rounded_rectangle([90, 340, 990, 1060], radius=36, fill=(24, 30, 40), outline=(65, 80, 100), width=3)
    draw.text((140, 400), title, fill=(148, 163, 184), font=font_sm)
    draw.text((140, 470), val, fill=(74, 222, 128), font=font_lg)

    # Animated rising bars
    ease = min(1.0, progress * 1.8)
    for idx, target in enumerate(bars):
        bh = int(380 * target * ease)
        bx = 160 + idx * 155
        by = 960 - bh
        color = (250, 204, 21) if idx == len(bars) - 1 else (59, 130, 246)
        draw.rounded_rectangle([bx, by, bx + 95, 960], radius=14, fill=color)

    # Yellow callout arrow
    draw.line([(650, 470), (830, 530)], fill=(250, 204, 21), width=10)

    # razvanpb_proof_pill white rounded pill-box
    pill_y = 1320
    draw.rounded_rectangle([80, pill_y, 1000, pill_y + 180], radius=40, fill=(255, 255, 255))
    draw.text((120, pill_y + 62), pill[:44], fill=(0, 0, 0), font=font_md)
    return img


def main() -> None:
    clips = []
    for idx, (spoken, pill, title, val, bars) in enumerate(SCENES, start=1):
        mp3 = OUT_DIR / f"v2_scene_{idx}.mp3"
        asyncio.run(edge_tts.Communicate(spoken, "en-US-AndrewMultilingualNeural").save(str(mp3)))
        dur = get_duration(mp3)
        n_frames = int(dur * FPS)
        frame_dir = OUT_DIR / f"frames_{idx}"
        frame_dir.mkdir(exist_ok=True)
        for f_i in range(n_frames):
            img = render_frame(pill, title, val, bars, f_i / max(n_frames - 1, 1))
            img.save(frame_dir / f"f_{f_i:04d}.png")

        mp4 = OUT_DIR / f"v2_scene_{idx}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-framerate", str(FPS), "-i", str(frame_dir / "f_%04d.png"),
                "-i", str(mp3), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-shortest", str(mp4),
            ],
            check=True,
        )
        clips.append(mp4)

    concat_txt = OUT_DIR / "concat_v2.txt"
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
    print(f"Rendered v2: {final_mp4}")


if __name__ == "__main__":
    main()
