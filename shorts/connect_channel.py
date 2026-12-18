"""One-time: give the pipeline upload access to a YouTube channel (free, run on your own computer).

  python -m pip install google-auth-oauthlib google-api-python-client
  python shorts/connect_channel.py --channel "Unseen Ledger" --client <client_secret.json or an existing token.json>

A browser opens: sign in with the Google account that owns the channel and pick the channel itself (not
your personal profile). The script checks the signed-in channel's name, then stores the key as the repo
secret YT_TOKEN_<CHANNEL> with the GitHub CLI, so the key never lands in a file or a message.
--client takes either a Desktop OAuth client file from Google Cloud, or any token.json made earlier for
another channel (its client id and secret are reused).
"""
import argparse, json, re, subprocess, sys
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/youtube"]


def client_config(path: str) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if "installed" in d or "web" in d:
        return d
    if d.get("client_id") and d.get("client_secret"):
        return {"installed": {"client_id": d["client_id"], "client_secret": d["client_secret"],
                              "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                              "token_uri": "https://oauth2.googleapis.com/token",
                              "redirect_uris": ["http://localhost"]}}
    raise SystemExit(f"{path} is neither an OAuth client file nor a token with client_id/client_secret")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", required=True)
    ap.add_argument("--client", required=True)
    ap.add_argument("--repo", default="unseenledgerhq-blip/unseenledgerstudio-pipeline")
    a = ap.parse_args()
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    creds = InstalledAppFlow.from_client_config(client_config(a.client), SCOPES).run_local_server(
        port=0, prompt="consent", access_type="offline")
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    got = items[0]["snippet"]["title"] if items else ""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if norm(got) != norm(a.channel):
        raise SystemExit(f"Signed in as channel '{got}', not '{a.channel}'. Run again and pick the {a.channel} channel.")
    name = "YT_TOKEN_" + re.sub(r"[^A-Z0-9]", "_", a.channel.upper())
    subprocess.run(["gh", "secret", "set", name, "-R", a.repo], input=creds.to_json(), text=True, check=True)
    print(f"Saved {name} on {a.repo} for channel '{got}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
