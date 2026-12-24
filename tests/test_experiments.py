"""Unseen Ledger self-testing (ledger/experiments.py): arms, 1-in-5 tests, retiring, queue preference, slot override."""
import datetime as dt
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))
import experiments as e  # noqa: E402


def test_arms():
    assert e.hook_arm("American Express paid Delta $8.2 billion last year.") == "number first"
    assert e.hook_arm("Why does Costco never raise this price?") == "question"
    assert e.hook_arm("McDonald's biggest profit isn't burgers.") == "statement"
    assert e.title_arm("McDonald's Is Secretly a Landlord #mcdonalds #business") == "secretly"
    assert e.title_arm("Why Rolex Makes Fewer Watches on Purpose #rolex") == "why"
    assert e.length_arm(85) == "short" and e.length_arm(120) == "long"
    assert e.slot_of({"publish_at": "2026-12-24T17:00:00Z"}) == "12:00"
    assert e.slot_of({}) == "05:00"


def test_exploit_then_rotating_tests():
    rows = [{"score": s, "features": {"hook": "statement", "slot": "12:00"}} for s in (1.0, 1.2)]
    tab = e.arm_table(rows)
    plans = [e.plan(tab, n) for n in range(10)]
    assert [p["short"] for p in plans if p["test_factor"]] == [5, 10]
    assert plans[0]["want"]["hook"] == "statement" and plans[0]["publish_et"] == "12:00"
    assert plans[4]["test_factor"] != plans[9]["test_factor"]
    slot_test = next(e.plan(tab, n) for n in range(200) if e.plan(tab, n)["test_factor"] == "slot")
    assert slot_test["publish_et"] in ("08:00", "17:00")


def test_loser_retired():
    rows = ([{"score": s, "features": {"hook": "statement"}} for s in (1.0, 1.1)]
            + [{"score": s, "features": {"hook": "question"}} for s in (0.2, 0.3, 0.2, 0.4)])
    tab = e.arm_table(rows)
    assert tab["hook"]["question"]["status"] == "retired"
    assert all(e.plan(tab, n)["want"].get("hook") != "question" for n in range(60))


def test_prefer_puts_best_match_first(tmp_path, monkeypatch):
    nxt = tmp_path / "next.json"
    nxt.write_text(json.dumps({"want": {"type": "less on purpose"}}))
    monkeypatch.setattr(e, "NEXT", nxt)
    order = ["ul009_visa_network", "ul010_hermes_birkin", "ul011_movie_popcorn"]
    assert e.prefer(order)[0] == "ul010_hermes_birkin"
    assert sorted(e.prefer(order)) == sorted(order)


def test_publish_time_uses_tested_slot(tmp_path):
    for m in ["google", "google.oauth2", "google.oauth2.credentials", "google.auth", "google.auth.transport",
              "google.auth.transport.requests", "googleapiclient", "googleapiclient.discovery",
              "googleapiclient.errors", "googleapiclient.http"]:
        sys.modules.setdefault(m, types.ModuleType(m))
    sys.modules["google.oauth2.credentials"].Credentials = object
    sys.modules["google.auth.transport.requests"].Request = object
    sys.modules["googleapiclient.discovery"].build = None
    sys.modules["googleapiclient.errors"].HttpError = Exception
    sys.modules["googleapiclient.http"].MediaFileUpload = object
    sys.path.insert(0, str(ROOT))
    from shorts.upload_short import publish_time
    (tmp_path / "uploads").mkdir()
    (tmp_path / "channel.json").write_text(json.dumps({"channel": "Unseen Ledger", "publish_et": "12:00"}))
    now = dt.datetime(2026, 12, 24, 10, 5, tzinfo=dt.timezone.utc)
    assert publish_time(str(tmp_path), "Unseen Ledger", now) == "2026-12-24T17:00:00Z"
    (tmp_path / "uploads" / "_experiment_next.json").write_text(json.dumps({"publish_et": "17:00"}))
    assert publish_time(str(tmp_path), "Unseen Ledger", now) == "2026-12-24T22:00:00Z"
    assert publish_time(str(tmp_path), "Blobby World", now) is None
