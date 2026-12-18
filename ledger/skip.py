"""Hands-off queue (owner 2026-12-18: "I need a hands-off approach").

A script that fails its render or the quality gate is set aside in ledger/failed/<id>.json, so the next daily
run moves on to the next script instead of failing on the same one every day. On GitHub the mark is committed
and pushed at once ([skip ci]), because the workflow stops at the failed step and never reaches its own commit.
Delete the file to try that script again after fixing it."""
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FAILED = ROOT / "failed"


def is_failed(stem: str) -> bool:
    return (FAILED / f"{stem}.json").exists()


def mark(stem: str, reason: str) -> None:
    FAILED.mkdir(exist_ok=True)
    f = FAILED / f"{stem}.json"
    f.write_text(json.dumps({"id": stem, "reason": str(reason)[:2000],
                             "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=1))
    print(f"set aside {stem}: {reason}", flush=True)
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    run = lambda *a: subprocess.run(["git", *a], cwd=ROOT, check=False)
    run("config", "user.name", "unseenledger-pipeline")
    run("config", "user.email", "actions@github.com")
    run("add", str(f))
    run("commit", "-q", "-m", f"Unseen Ledger: set aside {stem} after a failed check [skip ci]")
    for _ in range(3):
        if run("push", "-q").returncode == 0:
            break
        run("pull", "-q", "--rebase")
