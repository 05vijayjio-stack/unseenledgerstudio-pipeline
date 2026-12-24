"""Weekly long video (ledger/weekly.py + shorts/longform.py): when it runs, what goes in, time limits, a real build."""
import datetime as dt
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))
sys.path.insert(0, str(ROOT / "shorts"))
import longform  # noqa: E402
import weekly  # noqa: E402

FF = shutil.which("ffmpeg") is not None


def test_due_on_sunday_and_monday_only(tmp_path, monkeypatch):
    monkeypatch.setattr(weekly, "UP", tmp_path)
    sun = dt.date(2026, 12, 27)
    assert weekly.due(sun) == sun and weekly.due(sun + dt.timedelta(days=1)) == sun
    assert weekly.due(sun + dt.timedelta(days=3)) is None
    (tmp_path / f"_weekly_{sun}.json").write_text(json.dumps({"video_id": "x"}))
    assert weekly.due(sun) is None
    (tmp_path / f"_weekly_{sun}.json").write_text(json.dumps({"tries": 2, "status": "failed"}))
    assert weekly.due(sun) is None


def test_pick_uses_the_weeks_public_shorts_best_first(tmp_path):
    up, sc = tmp_path / "uploads", tmp_path / "scripts"
    up.mkdir(); sc.mkdir()
    for stem, at, vid in [("a", "2026-12-22T17:00:00Z", "va"), ("b", "2026-12-27T17:00:00Z", "vb"),
                          ("c", "2026-12-19T17:00:00Z", "vc"), ("d", None, "vd")]:
        (up / f"{stem}.json").write_text(json.dumps({"video_id": vid, "title": f"{stem} title #tag", "publish_at": at}))
        (sc / f"{stem}.json").write_text(json.dumps({"id": stem, "scenes": []}))
    (up / "_stats.json").write_text(json.dumps({"videos": {"va": {"views": 5, "privacy": "public"},
                                                           "vb": {"views": 50, "privacy": "public"},
                                                           "vd": {"views": 9, "published": "2026-12-23", "privacy": "public"}}}))
    got = weekly.pick(dt.date(2026, 12, 27), up, sc)
    assert [c["video_id"] for c in got] == ["vb", "vd", "va"]        # c is from last week
    assert got[0]["title"] == "b title"                              # hashtags dropped


def test_time_guard_and_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(weekly, "UP", tmp_path)
    assert weekly.run(today=dt.date(2026, 12, 27), budget_s=120) is None   # not enough time left: try next run
    assert weekly.answer_of({"scenes": [{"answer": "DELTA SELLS LOYALTY"}]}) == "Delta sells loyalty."
    now = dt.datetime(2026, 12, 27, 10, 0, tzinfo=dt.timezone.utc)
    assert weekly.publish_time(now) == "2026-12-27T17:00:00Z"        # noon ET
    lines = longform.chapter_lines([(0, "Intro"), (5, "A"), (30, "B"), (61, "C")]).splitlines()
    assert lines == ["0:00 Intro", "0:30 B", "1:01 C"]


def _clip(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30", "-f", "lavfi",
                    "-i", "sine=frequency=330:sample_rate=48000", "-t", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(path)], check=True)
    return path


@pytest.mark.skipif(not FF, reason="needs ffmpeg")
def test_run_builds_uploads_and_records(tmp_path, monkeypatch):
    import numpy as np
    monkeypatch.setattr(weekly, "UP", tmp_path)
    monkeypatch.setattr(weekly, "ROOT", tmp_path / "ledger")
    chs = [{"video_id": f"v{i}", "stem": f"s{i}", "script": None, "title": f"Company {i} secret", "views": 9 - i,
            "spec": {"id": f"s{i}", "tags": ["business"], "scenes": [{"answer": f"answer {i}"}]}} for i in range(4)]
    monkeypatch.setattr(weekly, "pick", lambda sun: chs)
    monkeypatch.setattr(weekly, "extras", lambda c: {"intro": "Four companies.", "outro": "Bye.", "source": "test",
                                                     "takeaway": {"v0": "Loyalty is the product, not the seat."}})
    monkeypatch.setattr(weekly, "tts_say", lambda t: (np.zeros(12000, np.float32), 24000))
    http = types.ModuleType("googleapiclient.http")
    http.MediaFileUpload = lambda *a, **k: a[0]
    monkeypatch.setitem(sys.modules, "googleapiclient", types.ModuleType("googleapiclient"))
    monkeypatch.setitem(sys.modules, "googleapiclient.http", http)
    sent = {}

    class Req:
        def next_chunk(self):
            return None, {"id": "UL1"}

        def execute(self):
            return {}

    class YT:
        def videos(self):
            return types.SimpleNamespace(insert=lambda **k: sent.update(k) or Req())

        def thumbnails(self):
            return types.SimpleNamespace(set=lambda **k: Req())

    now = dt.datetime(2026, 12, 27, 10, 0, tzinfo=dt.timezone.utc)
    rec = weekly.run(YT(), now=now, budget_s=1800, render_fn=lambda c, w, t: _clip(w / f"{c['stem']}.mp4"))
    assert rec["video_id"] == "UL1" and rec["thumbnail"] == "set", rec
    st = sent["body"]["status"]
    assert st["selfDeclaredMadeForKids"] is False and st["publishAt"] == "2026-12-27T17:00:00Z"
    assert "0:00 Intro" in sent["body"]["snippet"]["description"]
    assert json.loads((tmp_path / "_weekly_2026-12-27.json").read_text())["video_id"] == "UL1"
    assert weekly.run(YT(), now=now, budget_s=1800) is None


def test_upload_step_runs_it_after_refill():
    src = (ROOT / "shorts" / "upload_short.py").read_text()
    assert "refill(sys.argv[3])\n            weekly(sys.argv[3])" in src
