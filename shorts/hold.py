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
    yt.videos().update(part="status", body={"id": video_id, "status": status}).execute()
    after = yt.videos().list(part="status", id=video_id).execute()["items"][0]["status"]
    print(f"after: {after}")
    if after.get("privacyStatus") != "private" or after.get("publishAt"):
        raise SystemExit("HOLD FAILED: video is still public or still scheduled")
    print(f"HELD {video_id}: private, no publish time")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
