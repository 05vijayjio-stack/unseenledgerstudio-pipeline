"""Upload a rendered Short to a named channel.

Uploads are PRIVATE unless RECORD_DIR/channel.json says {"privacy": "public"}, which records the owner's
standing choice for that channel (Unseen Ledger: owner said "Post public directly", 2026-12-18). The
workflow only reaches this after every render check passed, so a failed check never uploads. Blobby World keeps the owner's rule (pipeline/upload_policy.py):
private and made for kids. Other channels use the render's own made_for_kids flag.

Usage: python shorts/upload_short.py REQUEST_JSON RENDER_DIR RECORD_DIR
  REQUEST_JSON  channel/uploads/<name>.json  {"id": "s001", "channel": "Gus Asks Why"}
  RENDER_DIR    folder holding <id>/<id>.mp4 and <id>/metadata.json
  RECORD_DIR    folder where uploads/<name>.json records the result (skip if present)
Env: YT_TOKEN_JSON (Blobby World sign-in); ALL_SECRETS (the repo secrets as JSON,
holding YT_TOKEN_<CHANNEL> for every other channel, set by shorts/connect_channel.py).
"""
import json
import re
import os
import subprocess
import sys
import time
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

PRIVACY = "private"


BLOBBY = "blobbyworld"


def norm(s: str) -> str:
    return s.lower().replace(" ", "")


def status_block(made_for_kids: bool = True) -> dict:
    return {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": bool(made_for_kids),
            "containsSyntheticMedia": True}


def secret_name(channel: str) -> str:
    return "YT_TOKEN_" + "".join(ch if ch.isalnum() else "_" for ch in channel.upper())


def channel_creds(channel: str):
    """Blobby World uses YT_TOKEN_JSON; every other channel uses the repo secret
    YT_TOKEN_<CHANNEL> that shorts/connect_channel.py stored."""
    if BLOBBY in norm(channel):
        raw = os.environ.get("YT_TOKEN_JSON")
    else:
        raw = json.loads(os.environ.get("ALL_SECRETS", "{}")).get(secret_name(channel))
    if not raw:
        raise SystemExit(f"no upload access saved for {channel} ({secret_name(channel)})")
    return Credentials.from_authorized_user_info(json.loads(raw.lstrip("\ufeff")))


def channel_privacy(record_dir: str, channel: str) -> str:
    """'public' only when the channel's own policy file says so; Blobby World is always private."""
    if BLOBBY in norm(channel):
        return "private"
    f = Path(record_dir) / "channel.json"
    if f.exists():
        pol = json.loads(f.read_text())
        if norm(pol.get("channel", "")) == norm(channel) and pol.get("privacy") == "public":
            return "public"
    return "private"


def experiment_next(record_dir: str) -> dict:
    f = Path(record_dir) / "uploads" / "_experiment_next.json"
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        return {}


def publish_time(record_dir: str, channel: str, now=None):
    """UTC publishAt string when the channel's policy file sets "publish_et" (e.g. "12:00"): today at that US Eastern
    time, or None when that time is less than 15 minutes away or already past (then the video goes public at once).
    Unseen Ledger, 2026-12-24: build at 5 AM ET as before, go public at midday ET when more viewers scroll."""
    f = Path(record_dir) / "channel.json"
    if not f.exists():
        return None
    pol = json.loads(f.read_text())
    if norm(pol.get("channel", "")) != norm(channel) or not pol.get("publish_et"):
        return None
    nxt = experiment_next(record_dir)       # the slot being tested (ledger/experiments.py) wins over the default
    if re.fullmatch(r"\d{1,2}:\d{2}", str(nxt.get("publish_et", ""))):
        pol["publish_et"] = nxt["publish_et"]
    import datetime as dt
    from zoneinfo import ZoneInfo
    et = ZoneInfo("America/New_York")
    now = now or dt.datetime.now(dt.timezone.utc)
    h, m = (int(x) for x in str(pol["publish_et"]).split(":"))
    at = now.astimezone(et).replace(hour=h, minute=m, second=0, microsecond=0)
    if at - now < dt.timedelta(minutes=15):
        return None
    return at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def youtube(channel: str):
    creds = channel_creds(channel)
    if not creds.valid:
        creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def persist(path: Path, msg: str) -> None:
    """Commit and push a record the moment it exists (on GitHub). The workflow's own record step only runs when
    every step succeeds; on Dec 18 a run posted the Short, then failed a later check, never saved the record, and
    the next queued run posted the same Short again."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    run = lambda *a: subprocess.run(["git", *a], cwd=path.parent, check=False)
    run("config", "user.name", "unseenledger-pipeline")
    run("config", "user.email", "actions@github.com")
    run("add", str(path.resolve()))
    run("commit", "-q", "-m", f"{msg} [skip ci]")
    for _ in range(3):
        if run("push", "-q").returncode == 0:
            return
        run("pull", "-q", "--rebase")


def delete_video(yt, video_id: str) -> bool:
    """Delete a video; True when it is gone. 'Not found' means it is already gone. A successful delete can still
    show in a list call for a while, so a clean delete call counts as gone."""
    try:
        yt.videos().delete(id=video_id).execute()
    except HttpError as e:
        if getattr(e, "resp", None) is not None and e.resp.status == 404:
            return True
        raise
    return True


def cleanup(yt, record_dir: str) -> None:
    """One-time removals listed in RECORD_DIR/cleanup.json (e.g. a duplicate post). Never removes a video that an
    upload record keeps. Done ids go in uploads/_cleanup_done.json."""
    f = Path(record_dir) / "cleanup.json"
    if not f.exists():
        return
    done_f = Path(record_dir) / "uploads" / "_cleanup_done.json"
    done = json.loads(done_f.read_text()) if done_f.exists() else {}
    kept = {json.loads(r.read_text()).get("video_id") for r in (Path(record_dir) / "uploads").glob("*.json")
            if not r.name.startswith("_")}
    changed = False
    for vid, why in json.loads(f.read_text()).items():
        if vid in done or vid in kept:
            continue
        gone = delete_video(yt, vid)
        print(f"cleanup: removed {vid} ({why.get('why', '') if isinstance(why, dict) else why}): {gone}")
        if gone:
            done[vid] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            changed = True
    if changed:
        done_f.parent.mkdir(parents=True, exist_ok=True)
        done_f.write_text(json.dumps(done, indent=1))
        persist(done_f, "Unseen Ledger: record cleanup")


def channel_videos(yt) -> list[dict]:
    """Every video on the signed-in channel, newest first: [{id, title}]."""
    ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    pl = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    out, token = [], None
    for _ in range(20):                                   # up to 1,000 videos
        r = yt.playlistItems().list(part="snippet", playlistId=pl, maxResults=50, pageToken=token).execute()
        out += [{"id": i["snippet"]["resourceId"]["videoId"], "title": i["snippet"]["title"]}
                for i in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            break
    return out


def repeats_live(yt, record_dir: str, stem: str, title: str, old_id) -> bool:
    """Right before an upload, check the live channel for a video telling the same story (owner 2026-12-18: no
    duplicate videos). Saves the channel's list in RECORD_DIR/uploads/_channel_videos.json, which the queue and the
    refill check before anything is written or rendered. Only for record folders that carry dupes.py."""
    if not (Path(record_dir) / "dupes.py").exists():
        return False
    sys.path.insert(0, str(Path(record_dir).resolve()))
    import dupes
    try:
        vids = channel_videos(yt)
    except Exception as e:                                # noqa: BLE001 - the list is a check, not the upload
        print(f"channel list unavailable ({e}); using the saved list")
    else:
        snap = Path(record_dir) / "uploads" / "_channel_videos.json"
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "videos": vids},
                                   indent=1, ensure_ascii=False))
        persist(snap, "Unseen Ledger: save the channel's video list")
    skip_ids = dupes.cleaned_ids() | ({old_id} if old_id else set())
    hit = dupes.duplicate_of(title, dupes.taken(exclude_stem=stem, exclude_ids=skip_ids, queued=False), stem=stem)
    if not hit:
        return False
    import skip
    skip.mark(stem, f'duplicate: already {hit["where"]} as {hit["id"]} ("{hit["title"]}")')
    print(f"{stem}: not uploaded, the channel already has this story ({hit['id']})")
    return True


def main(req_path: str, render_dir: str, record_dir: str) -> int:
    req = json.loads(Path(req_path).read_text())
    vid_id = req["id"]
    want_channel = req.get("channel", "Blobby World")
    privacy = channel_privacy(record_dir, want_channel)
    stem = Path(req_path).stem
    record = Path(record_dir) / "uploads" / f"{stem}.json"
    repl_file = Path(record_dir) / "replace.json"
    repl = json.loads(repl_file.read_text()) if repl_file.exists() else {}
    old_id = None
    if record.exists() and stem in repl and json.loads(record.read_text()).get("video_id") == repl[stem]["old"]:
        old_id = repl[stem]["old"]                   # owner asked to replace this live video with the new render
        print(f"{vid_id}: replacing {old_id} with the corrected render")
    if record.exists() and not old_id:
        rec = json.loads(record.read_text())
        if privacy == "public" and rec.get("privacy") != "public" and not rec.get("publish_at"):
            # uploaded before the owner chose public posting: publish it now
            yt = youtube(want_channel)
            item = yt.videos().list(part="status", id=rec["video_id"]).execute()["items"][0]
            st = item["status"]
            yt.videos().update(part="status", body={"id": rec["video_id"], "status": {
                "privacyStatus": "public", "selfDeclaredMadeForKids": st.get("selfDeclaredMadeForKids", False),
                "containsSyntheticMedia": True}}).execute()
            rec["privacy"] = yt.videos().list(part="status", id=rec["video_id"]).execute()["items"][0]["status"]["privacyStatus"]
            record.write_text(json.dumps(rec, indent=1))
            print(json.dumps(rec, indent=1))
            return 0 if rec["privacy"] == "public" else 3
        print(f"{vid_id}: already uploaded ({rec.get('video_id')}), skipping")
        return 0

    if os.environ.get("GITHUB_ACTIONS") == "true" and BLOBBY not in norm(want_channel):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import token_health                          # dead key: one clear error, not an upload traceback
        if token_health.gate(want_channel):
            return 2
    video = Path(render_dir) / vid_id / f"{vid_id}.mp4"
    meta = json.loads((Path(render_dir) / vid_id / "metadata.json").read_text())
    if not video.exists():
        print(f"missing render {video}")
        return 1

    yt = youtube(want_channel)

    me = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    names = [c["snippet"]["title"] for c in me]
    print("signed-in channel(s):", names)
    if not any(norm(want_channel) in norm(n) for n in names):
        print(f"refusing: token is not for {want_channel}")
        return 2
    cleanup(yt, record_dir)
    if repeats_live(yt, record_dir, stem, meta.get("title", ""), old_id):
        return 0

    blobby = BLOBBY in norm(want_channel)
    mfk = True if blobby else bool(meta.get("made_for_kids", False))
    tag = req.get("hashtag") or "#" + "".join(w.capitalize() for w in want_channel.split())
    extra = " ".join("#" + "".join(w.capitalize() for w in t.split()) for t in meta.get("tags", [])[:3])
    desc = meta["description"].rstrip() + f"\n\n#Shorts {tag} {extra}".rstrip()
    body = {
        "snippet": {"title": meta["title"][:100], "description": desc,
                    "tags": meta.get("tags", []), "categoryId": "27"},
        "status": status_block(mfk),
    }
    body["status"]["privacyStatus"] = privacy
    when = publish_time(record_dir, want_channel) if privacy == "public" and not old_id else None
    if when:                                         # scheduled: private until publishAt, then public by itself
        body["status"]["privacyStatus"] = "private"
        body["status"]["publishAt"] = when
        print(f"{vid_id}: goes public at {when} (channel.json publish_et)")
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response["id"]

    got = yt.videos().list(part="status,snippet", id=video_id).execute()["items"][0]
    st = got["status"]
    out = {"id": vid_id, "video_id": video_id, "channel": names,
           "title": got["snippet"]["title"], "privacy": st.get("privacyStatus"),
           "made_for_kids": st.get("madeForKids"), "upload_status": st.get("uploadStatus")}
    if when:
        out["publish_at"] = st.get("publishAt") or when
    nxt = experiment_next(record_dir)
    if nxt:
        out["experiment"] = {k: nxt.get(k) for k in ("short", "test_factor", "want", "publish_et", "voice")}
    print(json.dumps(out, indent=1))
    if old_id:
        out["replaced"] = old_id
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(out, indent=1))
    persist(record, f"Unseen Ledger: record upload {vid_id}")
    if when and out["privacy"] == "private" and out.get("publish_at"):
        return 0                                     # scheduled as planned
    if out["privacy"] != privacy:
        print(f"YouTube set this video to {out['privacy']}, not {privacy} "
              "(an unverified Google API project keeps uploads private)")
        if old_id:
            print(f"kept the old video {old_id} because the new one is not {privacy}")
        return 3
    if old_id:                                       # only once the new one is up and public
        gone = delete_video(yt, old_id)
        out["old_deleted"] = gone
        record.write_text(json.dumps(out, indent=1))
        persist(record, f"Unseen Ledger: record replacement {vid_id}")
        print(f"old video {old_id} deleted: {gone}")
        if not gone:
            return 3
    return 0


def weekly(record_dir: str) -> None:
    """Unseen Ledger only: on Sunday (Monday catch-up) the week's Shorts become one long video (ledger/weekly.py).
    It checks the time left in the job itself. Never fails the upload."""
    script = Path(record_dir) / "weekly.py"
    if not script.exists():
        return
    try:
        subprocess.run([sys.executable, str(script)], timeout=40 * 60, check=False)
    except Exception as e:                            # noqa: BLE001
        print(f"weekly long video skipped: {e}")


def refill(record_dir: str) -> None:
    """Unseen Ledger only: top up the script queue from SEC filings (ledger/refill.py). Never fails the upload."""
    script = Path(record_dir) / "refill.py"
    if not script.exists():
        return
    try:
        subprocess.run([sys.executable, str(script)], timeout=25 * 60, check=False)
    except Exception as e:                            # noqa: BLE001
        print(f"refill skipped: {e}")


if __name__ == "__main__":
    try:
        rc = main(*sys.argv[1:4])
    finally:
        if len(sys.argv) > 3:
            refill(sys.argv[3])
            weekly(sys.argv[3])
    sys.exit(rc)
