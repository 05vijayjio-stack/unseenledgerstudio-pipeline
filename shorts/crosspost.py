"""Cross-post a published Gus Asks Why Short to the channel's own Facebook Page and Instagram account, through
Meta's official Graph API only (no browser automation, no posting into groups, no fake engagement).

ACTIVE in `.github/workflows/publish_video.yml` (`CROSSPOST_ENABLED=1`). Requires:
  - env `CROSSPOST_ENABLED=1`
  - `ALL_SECRETS` holding `META_PAGE_ID` and `META_PAGE_TOKEN` (`META_IG_USER_ID` is auto-resolved if omitted)
  - the Short is already public on YouTube (its record says so)

  python shorts/crosspost.py VIDEO.mp4 RECORD.json     -> posts one Short as a Facebook Reel and an Instagram Reel

X is not wired: posting through X's API needs a developer account and may cost money, so it waits for the owner.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import requests

GRAPH = "https://graph.facebook.com/v21.0"
STATE_FILE = Path(__file__).resolve().parent / "instagram_posted.json"
MAX_REELS_PER_DAY = 1  # rule 22: one a day everywhere, no burst dilution


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"posted_video_ids": [], "daily_counts": {}}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def can_post_instagram(video_id: str) -> tuple[bool, str]:
    state = load_state()
    if video_id and video_id in state.get("posted_video_ids", []):
        return False, f"already posted {video_id} (dedup)"
    today = time.strftime("%Y-%m-%d", time.gmtime())
    count = state.get("daily_counts", {}).get(today, 0)
    if count >= MAX_REELS_PER_DAY:
        return False, f"daily Instagram cap reached ({count}/{MAX_REELS_PER_DAY})"
    return True, ""


def record_instagram_post(video_id: str) -> None:
    state = load_state()
    if video_id and video_id not in state.setdefault("posted_video_ids", []):
        state["posted_video_ids"].append(video_id)
    today = time.strftime("%Y-%m-%d", time.gmtime())
    counts = state.setdefault("daily_counts", {})
    counts[today] = counts.get(today, 0) + 1
    save_state(state)


def secrets() -> dict:
    return json.loads(os.environ.get("ALL_SECRETS", "{}"))


def enabled(sec: dict) -> tuple[bool, str]:
    if os.environ.get("CROSSPOST_ENABLED") != "1":
        return False, "cross-posting is switched off"
    has_meta = bool(sec.get("META_PAGE_ID") and sec.get("META_PAGE_TOKEN"))
    has_buf = bool(sec.get("BUFFER_ACCOUNT_1_TOKEN") or sec.get("BUFFER_ACCOUNT_2_TOKEN") or sec.get("BUFFER_GUS_TOKEN"))
    if not (has_meta or has_buf):
        return False, "no Meta or Buffer credentials set"
    return True, ""


def caption(rec: dict) -> str:
    title = rec.get("title", "")
    url = f"https://youtube.com/shorts/{rec['video_id']}" if rec.get("video_id") else ""
    return (f"{title}\n\nWhat should Gus ask next? Comment your question!\n{url}\n"
            f"#GusAsksWhy #shorts #scienceforkids #didyouknow #facts").strip()


def facebook_reel(sec: dict, video: Path, text: str) -> str:
    page, tok = sec["META_PAGE_ID"], sec["META_PAGE_TOKEN"]
    start = requests.post(f"{GRAPH}/{page}/video_reels", data={"upload_phase": "start", "access_token": tok},
                          timeout=60).json()
    if "video_id" not in start:
        raise RuntimeError(f"Facebook reel start failed: {str(start)[:300]}")
    vid = start["video_id"]
    requests.post(start["upload_url"], headers={"Authorization": f"OAuth {tok}", "offset": "0",
                                                "file_size": str(video.stat().st_size)},
                  data=video.read_bytes(), timeout=600).raise_for_status()
    done = requests.post(f"{GRAPH}/{page}/video_reels",
                         data={"upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
                               "description": text, "access_token": tok}, timeout=60).json()
    if not done.get("success"):
        raise RuntimeError(f"Facebook reel not published: {done}")
    return vid


def resolve_ig_user_id(sec: dict) -> str:
    if sec.get("META_IG_USER_ID"):
        return sec["META_IG_USER_ID"]
    page, tok = sec.get("META_PAGE_ID"), sec.get("META_PAGE_TOKEN")
    if not (page and tok):
        return ""
    try:
        r = requests.get(
            f"{GRAPH}/{page}",
            params={"fields": "instagram_business_account", "access_token": tok},
            timeout=15,
        ).json()
        return (r.get("instagram_business_account") or {}).get("id", "")
    except Exception:
        return ""


def instagram_reel(sec: dict, video: Path, text: str, ig_user_id: str | None = None) -> str:
    ig, tok = ig_user_id or resolve_ig_user_id(sec), sec["META_PAGE_TOKEN"]
    c = requests.post(f"{GRAPH}/{ig}/media", data={"media_type": "REELS", "upload_type": "resumable",
                                                   "caption": text, "share_to_feed": "true", "access_token": tok},
                      timeout=60).json()
    if "id" not in c or "uri" not in c:
        raise RuntimeError(f"Instagram container failed for ig {ig}: {str(c)[:300]}")
    cid = c["id"]
    requests.post(c["uri"], headers={"Authorization": f"OAuth {tok}", "offset": "0",
                                     "file_size": str(video.stat().st_size)},
                  data=video.read_bytes(), timeout=600).raise_for_status()
    for _ in range(40):                                   # Instagram processes the video before it can publish
        st = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code", "access_token": tok}, timeout=60).json()
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            raise RuntimeError(f"Instagram could not process the video: {st}")
        time.sleep(15)
    pub = requests.post(f"{GRAPH}/{ig}/media_publish", data={"creation_id": cid, "access_token": tok},
                        timeout=60).json()
    if "id" not in pub:
        raise RuntimeError(f"Instagram reel not published: {pub}")
    return pub["id"]


# Buffer GraphQL endpoint is https://api.buffer.com (no /graphql path), and it
# takes a personal API key from publish.buffer.com/settings/api as Bearer auth.
# Legacy REST OAuth access tokens are rejected here as "Access token is not valid".
BUFFER_GQL = "https://api.buffer.com"


def buffer_post(sec: dict, rec: dict, text: str) -> dict[str, str]:
    """Queue the Short on connected Buffer channels (X/Twitter, Threads, Pinterest)."""
    vid = rec.get("video_id", "")
    thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else ""
    posted: dict[str, str] = {}
    q_org = "{ account { organizations { id } } }"
    q_ch = "query($orgId: OrganizationId!){ channels(input:{organizationId:$orgId}){ id service name } }"
    mut = (
        "mutation($input: CreatePostInput!){ createPost(input:$input){ "
        "... on PostActionSuccess{ post{ id } } ... on MutationError{ message } } }"
    )
    for k in ("BUFFER_GUS_TOKEN", "BUFFER_ACCOUNT_1_TOKEN", "BUFFER_ACCOUNT_2_TOKEN"):
        tok = sec.get(k)
        if not tok:
            continue
        hdr = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
        try:
            orgs = requests.post(BUFFER_GQL, json={"query": q_org}, headers=hdr, timeout=15).json()["data"]["account"]["organizations"]
            for org in orgs:
                chs = requests.post(BUFFER_GQL, json={"query": q_ch, "variables": {"orgId": org["id"]}}, headers=hdr, timeout=15).json()["data"]["channels"]
                for ch in chs:
                    svc = ch.get("service", "")
                    if svc not in ("twitter", "threads", "pinterest", "instagram"):
                        continue
                    msg = text[:265] if svc == "twitter" else text
                    inp: dict = {"channelId": ch["id"], "text": msg, "mode": "addToQueue", "schedulingType": "automatic", "assets": []}
                    if svc in ("pinterest", "instagram") and thumb:
                        inp["assets"] = [{"image": {"url": thumb}}]
                    res = requests.post(BUFFER_GQL, json={"query": mut, "variables": {"input": inp}}, headers=hdr, timeout=20).json()
                    pid = (((res.get("data") or {}).get("createPost") or {}).get("post") or {}).get("id")
                    if pid:
                        posted[f"buffer_{svc}"] = pid
        except Exception as e:
            # Name the secret (never its value) so a dead token is diagnosable.
            print(f"buffer {k} failed: {e}")
            continue
    return posted


def main(argv: list[str]) -> int:
    video, rec = Path(argv[0]), json.loads(Path(argv[1]).read_text())
    sec = secrets()
    ok, why = enabled(sec)
    if not ok:
        print(f"skip cross-post: {why}")
        return 0
    if rec.get("privacy") != "public":
        print("skip cross-post: the Short is not public on YouTube yet")
        return 0
    text = caption(rec)
    out: dict = {}
    if sec.get("META_PAGE_ID") and sec.get("META_PAGE_TOKEN"):
        try:
            out["facebook"] = facebook_reel(sec, video, text)
        except Exception as e:
            print(f"facebook failed: {e}")
        try:
            ig_id = resolve_ig_user_id(sec)
            if ig_id:
                vid = rec.get("video_id", "")
                ok_ig, why_ig = can_post_instagram(vid)
                if ok_ig:
                    out["instagram"] = instagram_reel(sec, video, text, ig_user_id=ig_id)
                    record_instagram_post(vid)
                else:
                    print(f"skip instagram: {why_ig}")
            else:
                print("skip instagram: no IG user id resolved")
        except Exception as e:
            print(f"instagram failed: {e}")
    if sec.get("BUFFER_GUS_TOKEN") or sec.get("BUFFER_ACCOUNT_1_TOKEN") or sec.get("BUFFER_ACCOUNT_2_TOKEN"):
        try:
            out.update(buffer_post(sec, rec, text))
        except Exception as e:
            print(f"buffer failed: {e}")
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
