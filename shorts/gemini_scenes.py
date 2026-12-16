"""Make today's scenes with Gemini, no human (owner 2026-12-16).

Reads topics/NEXT.json, asks a Gemini image model for one 9:16 picture per scene (scene 1's
picture is passed back in as the character reference so Gus looks the same in every scene),
adds slow camera motion with ffmpeg, and writes inbox/scene1..N.mp4 + inbox/latest.json.
The existing daily run then checks, narrates, uploads and schedules.

Usage: python shorts/gemini_scenes.py [--probe]
  --probe  only list which image models this key can use (no image is made, no cost).
Key: GEMINI_API_KEY (or the first of GEMINI_API_KEYS) from repo secrets via ALL_SECRETS.
"""
from __future__ import annotations
import base64, json, os, shutil, subprocess, sys, time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
API = "https://generativelanguage.googleapis.com/v1beta"
PREFERRED = ["gemini-2.5-flash-image", "gemini-2.5-flash-image-preview",
             "gemini-2.0-flash-preview-image-generation", "gemini-2.0-flash-exp-image-generation"]
STYLE = ("Bright pastel cartoon for kids, Gus Asks Why style: Gus is a small friendly round "
         "cartoon kid with big curious eyes, the same face and outfit in every picture. Clean simple "
         "shapes, soft lighting, vertical 9:16 frame, subject centered with room at the top. "
         "Absolutely no words, letters, numbers or captions in the picture.")


def key() -> str:
    sec = json.loads(os.environ.get("ALL_SECRETS", "{}"))
    k = sec.get("GEMINI_API_KEY") or (sec.get("GEMINI_API_KEYS") or "").replace(",", " ").split()[:1]
    k = k[0] if isinstance(k, list) and k else k
    if not k:
        raise SystemExit("NO GEMINI KEY: add repo secret GEMINI_API_KEY")
    return k


def image_models(k: str) -> list[str]:
    r = requests.get(f"{API}/models", headers={"x-goog-api-key": k}, params={"pageSize": 1000}, timeout=30)
    r.raise_for_status()
    names = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", []) and "image" in m["name"]]
    return sorted(names, key=lambda n: PREFERRED.index(n) if n in PREFERRED else 99)


def draw(k: str, model: str, prompt: str, ref: bytes | None) -> bytes:
    parts = [{"text": prompt}]
    if ref:
        parts.append({"inline_data": {"mime_type": "image/png", "data": base64.b64encode(ref).decode()}})
    body = {"contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"],
                                 "imageConfig": {"aspectRatio": "9:16"}}}
    for attempt in range(4):
        r = requests.post(f"{API}/models/{model}:generateContent", headers={"x-goog-api-key": k},
                          json=body, timeout=180)
        if r.status_code == 400 and "imageConfig" in r.text:      # older models: no aspect option
            body["generationConfig"].pop("imageConfig", None); continue
        if r.status_code in (429, 500, 503) and attempt < 3:
            time.sleep(20 * (attempt + 1)); continue
        if r.status_code != 200:
            raise RuntimeError(f"{model}: HTTP {r.status_code} {r.text[:300]}")
        for c in r.json().get("candidates", []):
            for p in c.get("content", {}).get("parts", []):
                d = p.get("inline_data") or p.get("inlineData")
                if d and d.get("data"):
                    return base64.b64decode(d["data"])
        raise RuntimeError(f"{model}: no picture returned {r.text[:300]}")
    raise RuntimeError(f"{model}: gave up after retries")


def animate(png: Path, mp4: Path, seconds: float, i: int) -> None:
    frames = int(seconds * 30)
    zoom = "min(zoom+0.0009,1.18)" if i % 2 == 0 else "if(eq(on,0),1.18,max(zoom-0.0009,1.0))"
    vf = (f"scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,"
          f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(png), "-vf", vf,
                    "-t", f"{seconds}", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4)], check=True)


def main(argv: list[str]) -> int:
    k = key()
    models = image_models(k)
    print(f"image models on this key: {models}")
    if "--probe" in argv:
        return 0
    if not models:
        raise SystemExit("this Gemini key has no image model")
    spec = json.loads((ROOT / "topics" / "NEXT.json").read_text())
    if (ROOT / "inbox" / f"done-{spec['date']}.json").exists():
        print(f"{spec['date']} already done"); return 0
    work = ROOT / "daily" / "scenes"; work.mkdir(parents=True, exist_ok=True)
    last_err = None
    for model in models:
        try:
            ref = None
            for i, (sc, line) in enumerate(zip(spec["scenes"], spec["lines"])):
                prompt = (f"{STYLE}\nScene {i+1} of {len(spec['scenes'])} of a kids science Short. "
                          f"Draw exactly what this narration line says, clearly and literally: {line}")
                if ref:
                    prompt += "\nUse the attached picture only as the reference for Gus and the art style."
                png = work / f"scene{i+1}.png"
                png.write_bytes(draw(k, model, prompt, ref))
                ref = ref or png.read_bytes()
                animate(png, ROOT / "inbox" / sc["file"], 12, i)
                print(f"scene {i+1}: {model} ok")
            break
        except RuntimeError as e:
            last_err = e; print(f"model failed: {e}")
    else:
        raise SystemExit(f"NO SCENES: every image model failed; last error: {last_err}")
    for sc in spec["scenes"]:
        sc.pop("scene_prompt", None)
    (ROOT / "inbox" / "latest.json").write_text(json.dumps(spec, indent=1))
    shutil.copy(work / "scene1.png", ROOT / "inbox" / "scene1_ref.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
