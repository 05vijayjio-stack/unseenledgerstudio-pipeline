"""Hold a scheduled Gus Asks Why Short: keep it private and clear its publish time.
The video itself is kept. Usage: python shorts/hold.py <video_id>"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from upload_short import channel_creds
from google.auth.transport.requests import Request
from googleapiclient.discovery import build


def main(video_id: str) -> int:
    creds = channel_creds("Gus Asks Why")
    if not creds.valid:
        creds.refresh(Request())
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    got = yt.videos().list(part="status", id=video_id).execute().get("items", [])
    if not got:
        raise SystemExit(f"{video_id}: not found on the Gus Asks Why channel")
    before = got[0]["status"]
    print(f"before: {before}")
    status = {"privacyStatus": "private",
              "selfDeclaredMadeForKids": before.get("selfDeclaredMadeForKids", False),
              "embeddable": before.get("embeddable", True),
              "license": before.get("license", "youtube"),
              "publicStatsViewable": before.get("publicStatsViewable", True)}
    if "containsSyntheticMedia" in before:
        status["containsSyntheticMedia"] = before["containsSyntheticMedia"]
    def push(extra):
        yt.videos().update(part="status", body={"id": video_id, "status": {**status, **extra}}).execute()
        got = yt.videos().list(part="status", id=video_id).execute()["items"][0]["status"]
        print(f"after {extra}: {got}")
        return got
    # Leaving publishAt out does not clear it, so send null first.
    after = push({"publishAt": None})
    if after.get("privacyStatus") == "private" and not after.get("publishAt"):
        print(f"HELD {video_id}: private, no publish time"); return 0
    # Fallback: keep it private and push its publish time far out, so it never goes live by itself.
    after = push({"publishAt": "2030-01-01T00:00:00Z"})
    if after.get("privacyStatus") == "private" and after.get("publishAt", "").startswith("2030"):
        print(f"HELD {video_id}: private, publish time moved to 2030"); return 0
    raise SystemExit("HOLD FAILED: video is still scheduled for its old time")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
