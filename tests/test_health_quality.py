"""Pre-publish grade (ledger/quality.py) and heartbeat (ledger/health.py)."""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))
import health  # noqa: E402
import quality  # noqa: E402

GOOD = {"title": "Costco Loses Money on Hot Dogs. Why? #costco #business",
        "scenes": [{"painter": "l_hook", "tag": "$1.50", "stamp": "SINCE 1985", "hi": ["$1.50"],
                    "lines": ["Costco's $1.50 hot dog hasn't changed since 1985.", "So how does that make money?"]},
                   {"painter": "l_brand", "lines": ["This is Unseen Ledger, where we follow the money."]},
                   {"painter": "l_bars", "hi": ["members"], "lines": ["Costco earns most of its profit from members.",
                                                                       "Fees from 76 million members pay the bills.",
                                                                       "The hot dog keeps those members coming back."]},
                   {"painter": "l_payoff", "hi": ["fees"], "lines": ["Membership fees are the real business.",
                                                                     "The cheap hot dog is the advertisement.",
                                                                     "Every visit renews the habit, and the fee.",
                                                                     "Follow Unseen Ledger for more."]}]}


def test_good_script_passes():
    g = quality.grade(GOOD, taken=["McDonald's Is Secretly a Landlord"])
    assert g["pass"] and g["parts"]["hook"] == 25 and g["parts"]["reveal"] == 20, g


def test_giveaway_hook_and_copy_fail():
    bad = json.loads(json.dumps(GOOD))
    bad["scenes"][0]["lines"] = ["Costco keeps the hot dog cheap because members pay fees every single year to shop."]
    g = quality.grade(bad, taken=["Costco Loses Money on Hot Dogs. Why?"])
    assert g["parts"]["reveal"] == 0 and g["parts"]["hook"] == 0 and g["parts"]["novelty"] == 0 and not g["pass"]


def test_heartbeat(tmp_path, monkeypatch):
    up = tmp_path / "uploads"
    up.mkdir()
    monkeypatch.setattr(health, "UP", up)
    now = dt.datetime(2026, 12, 24, 12, 0, tzinfo=dt.timezone.utc)
    assert health.heartbeat(now)["state"] == "stale"
    (up / "ul040_x.json").write_text(json.dumps({"publish_at": "2026-12-24T17:00:00Z"}))
    assert health.heartbeat(now)["state"] == "ok"
    assert health.heartbeat(dt.datetime(2026, 12, 27, tzinfo=dt.timezone.utc))["state"] == "stale"
