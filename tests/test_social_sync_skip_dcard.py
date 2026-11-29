"""
T-288 §1.9: SOCIAL_SYNC_SKIP_DCARD=1 makes tools/daily_social_sync.sh skip the
Dcard collector (no Brave) without counting it as a failure.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "daily_social_sync.sh"


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "tools").mkdir(parents=True)
    (root / "data").mkdir()
    shutil.copy(SCRIPT, root / "tools" / "daily_social_sync.sh")
    for name in ("dcard_latest.json", "ptt_latest.json"):
        (root / "data" / name).write_text("{}\n")
    py = root / ".venv" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    # Records which collector ran; leaves the snapshots unchanged.
    py.write_text('#!/bin/bash\necho "$(basename "$1")" >> "$CALLS"\n')
    py.chmod(0o755)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "seed"], check=True)
    return root


def run(repo, tmp_path, **extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update(CALLS=str(tmp_path / "calls"), HOME=str(tmp_path), **extra)
    r = subprocess.run(["bash", str(repo / "tools" / "daily_social_sync.sh")], env=e,
                       capture_output=True, text=True)
    called = (tmp_path / "calls").read_text().split() if (tmp_path / "calls").exists() else []
    log = (repo / "logs" / "social_sync.log").read_text()
    return r.returncode, called, log


def test_default_runs_both_collectors(repo, tmp_path):
    rc, called, _ = run(repo, tmp_path)
    assert rc == 0
    assert called == ["collect_ptt.py", "collect_dcard.py"]


def test_skip_dcard(repo, tmp_path):
    rc, called, log = run(repo, tmp_path, SOCIAL_SYNC_SKIP_DCARD="1")
    assert rc == 0
    assert called == ["collect_ptt.py"]
    assert "collect_dcard.py skipped (SOCIAL_SYNC_SKIP_DCARD=1)" in log
    assert "collect_ptt.py ok" in log
