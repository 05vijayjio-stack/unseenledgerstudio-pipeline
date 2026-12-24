"""The upload-key check tells a dead key (fail the run, with the reason) from a network hiccup (never fail)."""
import io
import json
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shorts"))
import token_health as th  # noqa: E402

KEY = {"refresh_token": "r", "client_id": "c", "client_secret": "s",
       "scopes": ["https://www.googleapis.com/auth/youtube"]}


class _R(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def _ok(scope):
    return lambda req, timeout: _R(json.dumps({"access_token": "a", "scope": scope}).encode())


def _refused(req, timeout):
    raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(
        b'{"error":"invalid_grant","error_description":"Token has been expired or revoked."}'))


def _offline(req, timeout):
    raise urllib.error.URLError("no route")


def test_working_key():
    r = th.check("X", KEY, _ok("https://www.googleapis.com/auth/youtube"))
    assert r["state"] == "ok" and r["retention"] is False


def test_retention_scope_seen():
    r = th.check("X", KEY, _ok("https://www.googleapis.com/auth/youtube https://www.googleapis.com/auth/yt-analytics.readonly"))
    assert r["state"] == "ok" and r["retention"] is True


def test_expired_key_is_dead():
    r = th.check("X", KEY, _refused)
    assert r["state"] == "dead" and "invalid_grant" in r["reason"]


def test_network_error_is_not_dead():
    assert th.check("X", KEY, _offline)["state"] == "unknown"


def test_missing_key(monkeypatch):
    monkeypatch.setenv("ALL_SECRETS", "{}")
    assert th.check("Unseen Ledger")["state"] == "missing"
    assert th.gate("Unseen Ledger") == 1
