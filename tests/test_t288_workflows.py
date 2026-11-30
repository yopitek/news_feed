"""
T-288 slice 4 (design §1.6, §2.3, §2.4): workflows for the 07:37 fallback,
the data-branch dual write and the data-triggered blog sync.

Writes to the data branch are gated on the repository variable
DATA_BRANCH_WRITE == 'true', so merging this changes nothing until the DUAL
step turns it on.
"""
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
GUARD = ROOT / "tools" / "data_published_today.sh"
GATE = "vars.DATA_BRANCH_WRITE == 'true'"
TODAY = datetime.now(ZoneInfo("Asia/Taipei")).strftime("%Y-%m-%d")


def load(name):
    wf = yaml.safe_load((WF / name).read_text(encoding="utf-8"))
    wf["on"] = wf.pop(True, wf.get("on"))  # PyYAML reads the `on:` key as True
    return wf


def steps(job):
    return job.get("steps", [])


def step_named(job, fragment):
    found = [s for s in steps(job) if fragment in s.get("name", "")]
    assert found, f"no step containing {fragment!r}"
    return found[0]


# ------------------------------------------------------------ daily_digest

def test_daily_runs_at_0737_taipei():
    assert load("daily_digest.yml")["on"]["schedule"] == [{"cron": "37 23 * * *"}]


def test_daily_guard_job_checks_data_branch_first():
    wf = load("daily_digest.yml")
    guard = wf["jobs"]["guard"]
    assert "published" in guard["outputs"]
    run = "\n".join(s.get("run", "") for s in steps(guard))
    assert "tools/data_published_today.sh" in run


def test_daily_digest_job_skips_when_gx10_published():
    job = load("daily_digest.yml")["jobs"]["generate-digest"]
    assert job["needs"] == "guard"
    assert "needs.guard.outputs.published != 'true'" in job["if"]
    assert "inputs.force" in job["if"]


def test_daily_dispatch_has_force_input():
    inputs = load("daily_digest.yml")["on"]["workflow_dispatch"]["inputs"]
    assert inputs["force"]["type"] == "boolean"
    assert inputs["force"]["default"] is False


def test_daily_publishes_its_own_files_to_data_behind_gate():
    job = load("daily_digest.yml")["jobs"]["generate-digest"]
    s = step_named(job, "data branch")
    assert GATE in s["if"]
    assert "tools/publish_data.sh data github-digest" in s["run"]
    for f in ("docs/index.html", "docs/articles_data.json",
              "docs/run_summary.json", "docs/source_health.json"):
        assert f in s["run"]
    assert "feed_raw.json" not in s["run"]
    assert s["env"]["GH_PUSH_TOKEN"] == "${{ github.token }}"


def test_daily_still_writes_main_during_dual_write():
    job = load("daily_digest.yml")["jobs"]["generate-digest"]
    assert "git push" in step_named(job, "Deploy to GitHub Pages")["run"]


# --------------------------------------------------------------- fetch_raw

def test_fetch_raw_dual_writes_feed_files_behind_gate():
    job = load("fetch_raw.yml")["jobs"]["fetch"]
    s = step_named(job, "data branch")
    assert GATE in s["if"]
    assert "tools/publish_data.sh data github-fetch-raw docs/feed_raw.json docs/feed_health.json" in s["run"]
    assert s["env"]["GH_PUSH_TOKEN"] == "${{ github.token }}"
    # main is still written first (dual write).
    names = [x.get("name", "") for x in steps(job)]
    assert names.index("Commit") < names.index(s["name"])


# ------------------------------------------------------------ sync-to-blog

def test_sync_triggers_on_data_push_and_keeps_fallbacks():
    on = load("sync-to-blog.yml")["on"]
    assert on["push"]["branches"] == ["data"]
    # Pushes made with GITHUB_TOKEN start no workflows, so the GitHub fallback
    # digest still needs workflow_run until main stops being written.
    assert on["workflow_run"]["workflows"] == ["Daily Multilingual News Digest"]
    assert "workflow_dispatch" in on


def test_sync_reads_data_branch_when_it_exists():
    job = load("sync-to-blog.yml")["jobs"]["sync-to-blog"]
    pick = step_named(job, "source branch")
    assert "refs/heads/data" in pick["run"]
    checkout = [s for s in steps(job) if s.get("with", {}).get("path") == "news_feed"][0]
    assert checkout["with"]["ref"] == "${{ steps.src.outputs.ref }}"
    assert "github.event_name == 'push'" in job["if"]


def test_sync_runs_one_at_a_time():
    assert load("sync-to-blog.yml")["concurrency"]["cancel-in-progress"] is False


# ------------------------------------------------- data_published_today.sh

def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def remote(tmp_path):
    r = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(r)], check=True)
    return r


def push_data(tmp_path, remote, summary):
    w = tmp_path / "w"
    subprocess.run(["git", "init", "-q", "-b", "data", str(w)], check=True)
    (w / "docs").mkdir()
    (w / "docs" / "run_summary.json").write_text(json.dumps(summary))
    git(w, "add", "-A")
    git(w, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "d")
    git(w, "push", "-q", str(remote), "data")


def guard(remote, tmp_path):
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e["HOME"] = str(tmp_path)
    return subprocess.run(["bash", str(GUARD), str(remote)], env=e,
                          capture_output=True, text=True)


def test_guard_true_when_data_has_today(remote, tmp_path):
    push_data(tmp_path, remote, {"run_date": TODAY, "status": "success"})
    r = guard(remote, tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "published=true"


def test_guard_false_when_data_is_old(remote, tmp_path):
    push_data(tmp_path, remote, {"run_date": "2026-01-01", "status": "success"})
    r = guard(remote, tmp_path)
    assert r.returncode == 0
    assert r.stdout.strip() == "published=false"
    assert "2026-01-01" in r.stderr


def test_guard_false_when_today_failed(remote, tmp_path):
    push_data(tmp_path, remote, {"run_date": TODAY, "status": "failed"})
    assert guard(remote, tmp_path).stdout.strip() == "published=false"


def test_guard_false_when_no_data_branch(remote, tmp_path):
    r = guard(remote, tmp_path)
    assert r.returncode == 0
    assert r.stdout.strip() == "published=false"
