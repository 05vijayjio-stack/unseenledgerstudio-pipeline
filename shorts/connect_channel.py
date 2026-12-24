"""One-time: give the pipeline access to a YouTube channel: upload + read stats + read retention.

  python -m pip install google-auth-oauthlib google-api-python-client
  python shorts/connect_channel.py --channel "Unseen Ledger"

A browser opens: sign in with the Google account that owns the channel and pick the channel itself (not
your personal profile). The script checks the signed-in channel's name, then stores the key as the repo
secret YT_TOKEN_<CHANNEL> with the GitHub CLI, so the key never lands in a file or a message.
The key includes yt-analytics.readonly, so the daily stats can read retention (average % watched).
--client: a Desktop OAuth client file from Google Cloud, or any token.json made earlier (its client id and
secret are reused). Left out, the script looks for client_secret*.json / client_secrets.json / token*.json
in this folder, blobby_pipeline\\, Downloads and your home folder (4 levels deep).
If the stats later say "YouTube Analytics API ... not been used / disabled", turn on "YouTube Analytics
API" once in the same Google Cloud project as the client file (APIs & Services > Library).
"""
import argparse, json, os, re, subprocess, sys
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/youtube", "https://www.googleapis.com/auth/yt-analytics.readonly"]
DEFAULT_REPO = "unseenledgerhq-blip/unseenledgerstudio-pipeline"
CLIENT = re.compile(r"^client_secrets?.*\.json$", re.I)
TOKEN = re.compile(r"^token.*\.json$", re.I)
SKIP = {"node_modules", ".git", "AppData", "Library", ".cache", "venv", ".venv", "site-packages"}


def client_config(path: str):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return None
    if "installed" in d or "web" in d:
        return d
    if isinstance(d, dict) and d.get("client_id") and d.get("client_secret"):
        return {"installed": {"client_id": d["client_id"], "client_secret": d["client_secret"],
                              "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                              "token_uri": "https://oauth2.googleapis.com/token",
                              "redirect_uris": ["http://localhost"]}}
    return None


def find_client() -> str:
    """An OAuth client file first (client_secret*.json), a saved token*.json only if none exists."""
    home = Path.home()
    first = [Path.cwd(), Path.cwd() / "blobby_pipeline", home / "Downloads", home / "BlobbyWorld" / "blobby_pipeline",
             home / "BlobbyWorld", home / "Projects", home]
    for pat in (CLIENT, TOKEN):
        for d in first:
            for p in sorted(d.glob("*.json")) if d.is_dir() else []:
                if pat.match(p.name) and client_config(str(p)):
                    return str(p)
        for root, dirs, files in os.walk(home):
            depth = len(Path(root).relative_to(home).parts)
            dirs[:] = [] if depth >= 4 else [x for x in dirs if x not in SKIP and not x.startswith(".")]
            for f in sorted(files):
                if pat.match(f) and client_config(os.path.join(root, f)):
                    return os.path.join(root, f)
    raise SystemExit("No Google OAuth client file found. Pass --client <client_secret.json or a token.json>.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", required=True)
    ap.add_argument("--client", default="")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    a = ap.parse_args()
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    path = a.client or find_client()
    cfg = client_config(path)
    if not cfg:
        raise SystemExit(f"{path} is neither an OAuth client file nor a token with client_id/client_secret")
    print(f"Using the Google client in {path}")
    creds = InstalledAppFlow.from_client_config(cfg, SCOPES).run_local_server(
        port=0, prompt="consent", access_type="offline")
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    got = items[0]["snippet"]["title"] if items else ""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if norm(a.channel) not in norm(got):          # "Unseen Ledger" matches the renamed "Unseen Ledger Studio"
        raise SystemExit(f"Signed in as channel '{got}', not '{a.channel}'. Run again and pick the {a.channel} channel.")
    name = "YT_TOKEN_" + re.sub(r"[^A-Z0-9]", "_", a.channel.upper())
    subprocess.run(["gh", "secret", "set", name, "-R", a.repo], input=creds.to_json(), text=True, check=True)
    print(f"Saved {name} on {a.repo} for channel '{got}' (upload, stats and retention).")
    try:   # check retention can be read right away
        ya = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
        ya.reports().query(ids="channel==MINE", startDate="2026-01-01", endDate="2026-12-31", metrics="views").execute()
        print("Retention check: OK")
    except Exception as e:
        print(f"Retention check failed: {str(e)[:300]}\nTurn on 'YouTube Analytics API' in this client's Google Cloud project.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
