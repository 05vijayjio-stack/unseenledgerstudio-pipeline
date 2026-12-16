"""GitHub-max / Claude-min pipeline (owner, 2026-12-14).

Muse's ONLY daily job: generate 2 logical animation scenes (rule 23) + script JSON,
push them to inbox/ in this repo, trigger the workflow. GitHub Actions does everything
else: narration (Kokoro 0.92), captions, stitching, upload, schedule 6:30 p.m. ET,
record, analytics. Old code-drawn emoji pipeline stays kill-switched in run_daily.py.

inbox/latest.json: {id, date, title, description, tags, lines:[...],
  scenes:[{file, seconds, caption}], publish_time_et:"18:30"}
Scene files live beside it in inbox/. Exactly one Short per date: record file
inbox/done-<date>.json blocks re-upload.
"""
from __future__ import annotations
import datetime as dt, json, subprocess, sys
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tts import say  # noqa: E402
import numpy as np, soundfile as sf  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
INBOX = ROOT / "inbox"


def excitement_gate(spec):
    """HARD GATE (owner 2026-12-14): excitement meter >=9/10 or do not upload.
    Hook question /2, build-up /2, BOOM reveal /2, adventure words /2,
    learned-greatness+loop /2. Same Gus face reference required in scene prompts (context)."""
    lines = spec["lines"]; text = " ".join(lines).lower(); score = 0; why = []
    if "?" in lines[0] and any(w in text for w in ("do you know", "why", "how")): score += 2
    else: why.append("hook must pose a question")
    if "..." in text or "pushes" in text or "wait" in text: score += 2
    else: why.append("no build-up tension before reveal")
    if any(w in text for w in ("boom", "pop!", "burst")): score += 2
    else: why.append("no BOOM reveal")
    if any(w in text for w in ("explosion", "hiding", "secret", "magic", "tiny bomb", "adventure")): score += 2
    else: why.append("no adventure/wow words")
    if any(w in text for w in ("now you know", "secret", "you are eating", "tell")): score += 2
    else: why.append("no learned-greatness payoff")
    print(f"excitement meter: {score}/10 {why}")
    if score < 9:
        raise SystemExit(f"EXCITEMENT GATE FAILED {score}/10: {why} — rewrite, do not upload")
    return score

def topic_gate(spec):
    """HARD GATE (owner 2026-12-16): rare, high-view topics only. The topic must be on
    topics/topic_bank.json 'approved' and must not match an already-posted or weak topic."""
    bank = json.loads((ROOT / "topics" / "topic_bank.json").read_text())
    text = (spec.get("id", "") + " " + spec["title"]).lower()
    hit = [b for b in bank["blocked"] if b in text]
    if hit:
        raise SystemExit(f"TOPIC GATE FAILED: already posted or weak topic {hit} - pick from topics/topic_bank.json")
    if not any(t["id"] in spec.get("id", "") for t in bank["approved"]):
        raise SystemExit("TOPIC GATE FAILED: topic not on topics/topic_bank.json approved list")
    print("topic gate: ok")

def main() -> int:
    spec = json.loads((INBOX / "latest.json").read_text())
    excitement_gate(spec)
    topic_gate(spec)
    date = spec["date"]; record = INBOX / f"done-{date}.json"
    if record.exists():
        print(f"{date} already done, one Short/day — skipping"); return 0
    work = ROOT / "daily" / date; work.mkdir(parents=True, exist_ok=True)
    # narration (GitHub load)
    parts, spans, t = [], [], 0.0
    for line in spec["lines"]:
        a = say(line, voice="af_heart", speed=0.92)
        spans.append((t, t + len(a) / 24000)); t += len(a) / 24000 + 0.3
        parts.append(np.concatenate([a, np.zeros(int(0.3 * 24000), dtype=a.dtype)]))
    sf.write(work / "narration.wav", np.concatenate(parts), 24000)
    total = t - 0.3
    # stitch scenes + captions (GitHub load)
    inputs, filt = [], []
    # Each scene lasts exactly as long as its narration line (loops if the clip is short),
    # so the picture always matches what Gus is saying and never runs out early.
    if len(spec["scenes"]) != len(spans):
        raise SystemExit(f"need one scene per narration line: {len(spec['scenes'])} scenes, {len(spans)} lines")
    for i, (sc, (a, b)) in enumerate(zip(spec["scenes"], spans)):
        dur = (spans[i + 1][0] - a) if i + 1 < len(spans) else (b - a)
        inputs += ["-stream_loop", "-1", "-i", str(INBOX / sc["file"])]
        filt.append(f"[{i}:v]trim=0:{dur:.2f},setpts=PTS-STARTPTS,scale=1080:1920,fps=30[v{i}]")
    concat = "".join(f"[v{i}]" for i in range(len(spec["scenes"])))
    caps = ""
    for sc, (a, b) in zip(spec["scenes"], spans):
        txt = sc["caption"].replace("'", "").replace(":", " -")
        caps += (f",drawtext=text='{txt}':fontsize=66:fontcolor=white:borderw=6:bordercolor=black"
                 f":x=(w-text_w)/2:y=180:enable='between(t\\,{a:.2f}\\,{b:.2f})'")
    filt.append(f"{concat}concat=n={len(spec['scenes'])}:v=1:a=0{caps}[v]")
    out = work / "final.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-i", str(work / "narration.wav"),
                    "-filter_complex", ";".join(filt), "-map", "[v]", "-map",
                    f"{len(spec['scenes'])}:a", "-t", f"{total:.2f}", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], check=True)
    # upload + schedule (GitHub load), reusing channel token plumbing
    from upload_short import channel_creds
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    creds = channel_creds("Gus Asks Why")
    if not creds.valid: creds.refresh(Request())
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    hh, mm = map(int, spec.get("publish_time_et", "18:30").split(":"))
    when = dt.datetime.fromisoformat(date).replace(hour=hh, minute=mm, tzinfo=ZoneInfo("America/New_York"))
    body = {"snippet": {"title": spec["title"][:100], "description": spec["description"],
                        "tags": spec.get("tags", []), "categoryId": "27"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": True,
                       "publishAt": when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(out), mimetype="video/mp4", resumable=True))
    resp = None
    while resp is None: _, resp = req.next_chunk()
    # Cross-post everywhere (owner 2026-12-14): Facebook + Instagram via Meta,
    # X + Pinterest (+Threads) via Buffer. Secrets in this repo's GitHub Secrets.
    try:
        import os as _os
        _os.environ["CROSSPOST_ENABLED"] = "1"
        from crosspost import main as _xpost
        _rec = work / "record.json"
        _rec.write_text(json.dumps({"video_id": resp["id"], "title": spec["title"], "privacy": "public"}))
        _xpost([str(out), str(_rec)])
    except Exception as e:
        print(f"crosspost failed (YouTube schedule kept): {e}")
    record.write_text(json.dumps({"date": date, "video_id": resp["id"],
                                  "publish_at_et": when.isoformat()}, indent=1))
    print(f"scheduled https://youtube.com/shorts/{resp['id']} at {when.isoformat()}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
