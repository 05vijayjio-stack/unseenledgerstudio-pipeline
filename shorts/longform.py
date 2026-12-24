"""Weekly long video built from a channel's own Shorts: an edited original, not a plain stitch. Free (ffmpeg, PIL).

YouTube does not pay for "generic or repetitive" mass-produced content (Partner Program policy, clarified
July 2026). So each long video adds its own work on top of the week's Shorts:
  - a narrated intro card that says what is coming,
  - one chapter per Short, shown in a 16:9 frame beside its chapter number and title,
  - after each chapter, a narrated bonus fact or recap card the Short itself never said,
  - fades between every part, a narrated outro that recaps every chapter,
  - its own title, description with chapter timestamps (YouTube makes these into chapters) and thumbnail.
Long videos count toward watch hours, the other way into the Partner Program (8,000 hours a year from
2027-02-01, per YouTube's Dec 2026 update), which Shorts views alone are far from.

build(chapters, intro, outro, out_dir, say, style) -> {"mp4", "thumb", "chapters": [(seconds, title)], "seconds"}
  chapters: [{"title", "video" (a rendered Short), "card_label", "card_text", "card_say"}]
  say(text) -> (float32 mono samples, sample rate)
"""
from __future__ import annotations

import json
import subprocess
import textwrap
from pathlib import Path

W, H, FPS = 1920, 1080, 30
FADE = 0.4


def _font(path: str | None, size: int):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(path, size) if path else ImageFont.load_default(size)
    except OSError:
        return ImageFont.load_default(size)


def _wrap(draw, text: str, font, width: int) -> list[str]:
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def card(path: Path, title: str, body: list[str], style: dict, label: str = "", size=(W, H), left_pad=140,
         area_w=None) -> Path:
    """A plain, readable card: brand background, a small label, a big title, body lines."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", size, style.get("bg", (20, 24, 40)))
    d = ImageDraw.Draw(img)
    sw, sh = size
    aw = area_w or sw - 2 * left_pad
    fb, fm = style.get("font_bold"), style.get("font_body")
    y = int(sh * 0.16)
    if label:
        f = _font(fb, int(sh * 0.045))
        tw = d.textlength(label, font=f)
        d.rounded_rectangle([left_pad, y, left_pad + tw + 40, y + int(sh * 0.07)], 18, fill=style.get("accent", (255, 196, 0)))
        d.text((left_pad + 20, y + int(sh * 0.012)), label, font=f, fill=style.get("bg", (20, 24, 40)))
        y += int(sh * 0.11)
    ft = _font(fb, int(sh * 0.085))
    for ln in _wrap(d, title, ft, aw)[:4]:
        d.text((left_pad, y), ln, font=ft, fill=style.get("fg", (255, 255, 255)))
        y += int(sh * 0.1)
    y += int(sh * 0.03)
    fbd = _font(fm, int(sh * 0.05))
    for para in body:
        for ln in _wrap(d, para, fbd, aw)[:6]:
            d.text((left_pad, y), ln, font=fbd, fill=style.get("muted", (210, 215, 230)))
            y += int(sh * 0.065)
        y += int(sh * 0.02)
    img.save(path)
    return path


def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def seconds(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def _wav(path: Path, samples, sr: int) -> Path:
    import numpy as np
    import soundfile as sf
    a = np.asarray(samples, dtype=np.float32).reshape(-1)
    sf.write(path, a if a.size else np.zeros(sr // 2, np.float32), sr)
    return path


def still(png: Path, text: str, out: Path, say, min_s: float = 3.5) -> float:
    """A card held while its narration plays, with fades. Returns its length."""
    a, sr = say(text) if text else ([], 24000)
    wav = _wav(out.with_suffix(".wav"), a, sr)
    dur = max(min_s, len(a) / sr + 0.8)
    _run(["ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(png), "-i", str(wav), "-filter_complex",
          f"[0:v]fade=t=in:st=0:d={FADE},fade=t=out:st={dur - FADE:.3f}:d={FADE},format=yuv420p[v];"
          f"[1:a]apad,atrim=0:{dur:.3f},aresample=48000,aformat=channel_layouts=stereo[a]",
          "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "20", "-c:a", "aac", "-b:a", "160k", str(out)])
    return dur


def clip(video: Path, side: Path, out: Path) -> float:
    """The Short, unchanged, standing in a 16:9 frame beside its chapter card."""
    dur = seconds(video)
    _run(["ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(side), "-i", str(video), "-filter_complex",
          f"[1:v]scale=-2:{H - 80},setsar=1[s];[0:v][s]overlay=x=W-w-120:y=40,"
          f"fade=t=in:st=0:d={FADE},fade=t=out:st={dur - FADE:.3f}:d={FADE},format=yuv420p[v];"
          f"[1:a]aresample=48000,aformat=channel_layouts=stereo[a]",
          "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "20", "-c:a", "aac", "-b:a", "160k", str(out)])
    return dur


def thumbnail(path: Path, title: str, frame_from: Path | None, style: dict) -> Path:
    """1280x720: a frame of the best chapter on the right, the title on the left."""
    from PIL import Image
    card(path, title, [], style, label=style.get("thumb_label", ""), size=(1280, 720), left_pad=60, area_w=640)
    if frame_from and frame_from.exists():
        fr = path.with_name("_frame.png")
        try:
            _run(["ffmpeg", "-y", "-ss", "1.5", "-i", str(frame_from), "-frames:v", "1", str(fr)])
            im, f = Image.open(path), Image.open(fr)
            f = f.resize((int(f.width * 680 / f.height), 680))
            im.paste(f, (1280 - f.width - 30, 20))
            im.save(path)
        except (subprocess.CalledProcessError, OSError):
            pass
    return path


def build(chapters: list[dict], intro: str, outro: str, title: str, out_dir: Path, say, style: dict) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    segs, marks, t = [], [], 0.0
    p = card(out_dir / "intro.png", title, [intro], style, label=style.get("intro_label", "THIS WEEK"))
    segs.append(out_dir / "s000.mp4")
    t += still(p, intro, segs[-1], say, min_s=10)   # YouTube chapters need 10 s each
    marks.append((0, "Intro"))
    for i, ch in enumerate(chapters, 1):
        side = card(out_dir / f"side{i:02d}.png", ch["title"], [], style, label=f"CHAPTER {i}", area_w=900)
        segs.append(out_dir / f"s{i:02d}a.mp4")
        marks.append((int(t), ch["title"]))
        t += clip(Path(ch["video"]), side, segs[-1])
        if ch.get("card_text"):
            p = card(out_dir / f"card{i:02d}.png", ch["card_text"], [], style, label=ch.get("card_label", "BONUS FACT"))
            segs.append(out_dir / f"s{i:02d}b.mp4")
            t += still(p, ch.get("card_say") or ch["card_text"], segs[-1], say)
    recap = [f"{i}. {c['title']}" for i, c in enumerate(chapters, 1)][:8]
    p = card(out_dir / "outro.png", style.get("outro_title", "That's the week"), recap, style, label="RECAP")
    segs.append(out_dir / "s999.mp4")
    marks.append((int(t), "Recap"))
    t += still(p, outro, segs[-1], say, min_s=10)
    lst = out_dir / "list.txt"
    lst.write_text("".join(f"file '{s.resolve()}'\n" for s in segs))
    mp4 = out_dir / "long.mp4"
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(mp4)])
    thumb = thumbnail(out_dir / "thumb.png", style.get("thumb_title", title), Path(chapters[0]["video"]) if chapters else None,
                      style)
    return {"mp4": str(mp4), "thumb": str(thumb), "chapters": marks, "seconds": round(seconds(mp4), 1)}


def stamp(sec: int) -> str:
    return f"{sec // 60}:{sec % 60:02d}" if sec < 3600 else f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def chapter_lines(marks: list[tuple[int, str]]) -> str:
    """YouTube makes chapters from timestamps starting at 0:00, 3+ of them, each 10 s or more apart."""
    out, last = [], -99
    for sec, name in marks:
        if sec - last >= 10 or sec == 0:
            out.append(f"{stamp(sec)} {name}")
            last = sec
    return "\n".join(out)


def upload(yt, mp4: str, thumb: str, title: str, description: str, tags: list[str], publish_at: str | None,
           privacy: str = "public", made_for_kids: bool = False) -> dict:
    """Upload the long video (scheduled when publish_at is set) and try its thumbnail
    (custom thumbnails need a verified channel; a refusal is reported, not fatal)."""
    from googleapiclient.http import MediaFileUpload
    status = {"privacyStatus": "private" if publish_at else privacy, "selfDeclaredMadeForKids": made_for_kids,
              "containsSyntheticMedia": True}
    if publish_at:
        status["publishAt"] = publish_at
    body = {"snippet": {"title": title[:100], "description": description[:4900], "tags": tags[:15], "categoryId": "27"},
            "status": status}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(mp4, mimetype="video/mp4", resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    out = {"video_id": resp["id"], "title": title[:100], "publish_at": publish_at, "thumbnail": "not set"}
    try:
        yt.thumbnails().set(videoId=resp["id"], media_body=MediaFileUpload(thumb, mimetype="image/png")).execute()
        out["thumbnail"] = "set"
    except Exception as e:                                       # noqa: BLE001
        out["thumbnail"] = f"not set: {str(e)[:160]}"
    return out


if __name__ == "__main__":
    print(json.dumps({"W": W, "H": H}))
