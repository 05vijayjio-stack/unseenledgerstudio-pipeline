"""Is a channel's YouTube upload key still working? Stdlib only (runs before any pip install). Free, no Claude.

Refreshes the key once against Google's token endpoint:
- ok:      Google gave a fresh access token. Also says whether the key can read retention (yt-analytics.readonly).
- dead:    Google refused the key ("invalid_grant": expired or revoked, e.g. a Google Cloud app left in "Testing"
           mode, whose keys die after 7 days, a changed Google password, or access removed). Uploads will fail
           until the key is re-made with shorts/connect_channel.py.
- unknown: Google could not be reached; never treated as dead.
Usage: python shorts/token_health.py "Unseen Ledger"   (exit 1 only when the key is dead)"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ANALYTICS = "https://www.googleapis.com/auth/yt-analytics.readonly"
UPLOAD = ("https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube")


def secret_name(channel: str) -> str:
    return "YT_TOKEN_" + re.sub(r"[^A-Z0-9]", "_", channel.upper())


def key_for(channel: str) -> dict | None:
    if "blobby" in channel.lower():
        raw = os.environ.get("YT_TOKEN_JSON")
    else:
        raw = json.loads(os.environ.get("ALL_SECRETS", "{}") or "{}").get(secret_name(channel))
    return json.loads(raw.lstrip("\ufeff")) if raw else None


def check(channel: str, key: dict | None = None, opener=urllib.request.urlopen) -> dict:
    """{"state": ok|dead|missing|unknown, "reason": plain words, "retention": bool}"""
    key = key if key is not None else key_for(channel)
    if not key:
        return {"state": "missing", "reason": f"no upload key saved for {channel} ({secret_name(channel)})",
                "retention": False}
    scopes = set(key.get("scopes") or [])
    if isinstance(key.get("scopes"), str):
        scopes = set(key["scopes"].split())
    if not all(key.get(k) for k in ("refresh_token", "client_id", "client_secret")):
        return {"state": "dead", "reason": "the saved key has no refresh token or client id/secret", "retention": False}
    body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": key["refresh_token"],
                                   "client_id": key["client_id"], "client_secret": key["client_secret"]}).encode()
    req = urllib.request.Request(key.get("token_uri") or "https://oauth2.googleapis.com/token", data=body,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with opener(req, timeout=30) as r:
            got = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode())
        except Exception:                                       # noqa: BLE001
            err = {}
        code, desc = err.get("error", f"HTTP {e.code}"), err.get("error_description", "")
        if code in ("invalid_grant", "invalid_client", "unauthorized_client", "deleted_client"):
            return {"state": "dead", "retention": False,
                    "reason": f"Google refused the {channel} upload key ({code}: {desc or 'expired or revoked'}). "
                              "Common causes: the Google Cloud app is in Testing mode (keys die after 7 days), "
                              "the Google password changed, or access was removed."}
        return {"state": "unknown", "reason": f"Google answered {code} {desc}".strip(), "retention": False}
    except Exception as e:                                      # noqa: BLE001 - network: not the key's fault
        return {"state": "unknown", "reason": f"could not reach Google: {e}", "retention": False}
    scopes |= set((got.get("scope") or "").split())
    can_upload = not scopes or any(s in scopes for s in UPLOAD)
    if not can_upload:
        return {"state": "dead", "reason": f"the {channel} key works but has no upload permission", "retention": False}
    return {"state": "ok", "reason": "key works", "retention": (ANALYTICS in scopes) if scopes else False}


def gate(channel: str) -> int:
    """For the daily run: print a clear GitHub error and return 1 when the key is dead; 0 otherwise."""
    r = check(channel)
    if r["state"] in ("dead", "missing"):
        print(f"::error title=YouTube upload key not working ({channel})::{r['reason']} "
              "Nothing can post until the key is re-made with shorts/connect_channel.py.", flush=True)
        return 1
    if r["state"] == "unknown":
        print(f"::warning title=YouTube key check skipped ({channel})::{r['reason']}", flush=True)
    else:
        print(f"YouTube key for {channel}: ok, retention {'on' if r['retention'] else 'off'}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(gate(sys.argv[1] if len(sys.argv) > 1 else "Unseen Ledger"))
