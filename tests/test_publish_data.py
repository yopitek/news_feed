"""
T-288 §2: tools/publish_data.sh pushes the generated files to a branch
(data, or main while dual-writing). Uses a throwaway bare repo as the remote.
"""
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "publish_data.sh"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def env(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    (seed / "src").mkdir()
    (seed / "src" / "main.py").write_text("code\n")
    (seed / "docs").mkdir()
    (seed / "docs" / "feed_raw.json").write_text('{"old": true}\n')
    git(seed, "add", "-A")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "seed")
    git(seed, "push", "-q", str(remote), "main")

    work = tmp_path / "work"
    (work / "docs").mkdir(parents=True)
    (work / "data").mkdir()
    (work / "index.html").write_text("<html>today</html>\n")
    (work / "docs" / "index.html").write_text("<html>docs</html>\n")
    (work / "docs" / "feed_raw.json").write_text('{"new": true}\n')
    (work / "docs" / "run_summary.json").write_text('{"run_date": "2026-11-30"}\n')
    (work / "data" / "ptt_latest.json").write_text("{}\n")
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update(PUBLISH_REMOTE=str(remote), HOME=str(tmp_path))
    return {"remote": remote, "work": work, "env": e, "tmp": tmp_path}


def publish(env, branch, label="gx10", extra=None):
    e = dict(env["env"], **(extra or {}))
    return subprocess.run(["bash", str(SCRIPT), branch, label], cwd=env["work"], env=e,
                          capture_output=True, text=True)


def files_on(remote, branch):
    return sorted(git(remote, "ls-tree", "-r", "--name-only", branch).splitlines())


def test_creates_orphan_data_branch_with_only_generated_files(env):
    r = publish(env, "data")
    assert r.returncode == 0, r.stderr
    assert files_on(env["remote"], "data") == [
        "data/ptt_latest.json", "docs/feed_raw.json", "docs/index.html",
        "docs/run_summary.json", "index.html"]
    # Orphan: no parent, so main's history and code are not on data.
    assert git(env["remote"], "rev-list", "--count", "data") == "1"
    assert git(env["remote"], "log", "-1", "--format=%s", "data").startswith("data: gx10 ")


def test_existing_branch_gets_one_commit_on_top(env):
    assert publish(env, "data").returncode == 0
    old = git(env["remote"], "rev-parse", "data")
    (env["work"] / "docs" / "feed_raw.json").write_text('{"newer": true}\n')
    assert publish(env, "data").returncode == 0
    assert git(env["remote"], "rev-parse", "data^") == old
    assert git(env["remote"], "show", "data:docs/feed_raw.json") == '{"newer": true}'


def test_unchanged_files_make_no_commit(env):
    assert publish(env, "data").returncode == 0
    old = git(env["remote"], "rev-parse", "data")
    r = publish(env, "data")
    assert r.returncode == 0
    assert "unchanged" in r.stdout
    assert git(env["remote"], "rev-parse", "data") == old


def test_main_keeps_code_and_updates_generated_files(env):
    old = git(env["remote"], "rev-parse", "main")
    assert publish(env, "main").returncode == 0
    assert git(env["remote"], "rev-parse", "main^") == old
    assert "src/main.py" in files_on(env["remote"], "main")
    assert git(env["remote"], "show", "main:docs/feed_raw.json") == '{"new": true}'


def test_retries_when_remote_moves_during_push(env):
    hook = env["remote"] / "hooks" / "pre-receive"
    flag = env["tmp"] / "rejected-once"
    hook.write_text(f"#!/bin/sh\n[ -e {flag} ] && exit 0\ntouch {flag}\nexit 1\n")
    hook.chmod(0o755)
    r = publish(env, "data", extra={"PUBLISH_RETRY_SLEEP": "0"})
    assert r.returncode == 0, r.stderr
    assert flag.exists()
    assert "docs/feed_raw.json" in files_on(env["remote"], "data")


def test_gives_up_after_retries(env):
    hook = env["remote"] / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    r = publish(env, "data", extra={"PUBLISH_RETRY_SLEEP": "0"})
    assert r.returncode != 0
    assert "push failed" in r.stderr


def test_token_never_printed(env):
    r = publish(env, "data", extra={"GH_PUSH_TOKEN": "ghs_SECRETTOKENVALUE"})
    assert r.returncode == 0, r.stderr
    assert "SECRETTOKENVALUE" not in r.stdout + r.stderr


def test_rejects_unknown_branch(env):
    r = publish(env, "gh-pages")
    assert r.returncode == 2


def test_explicit_file_list_publishes_only_those(env):
    assert publish(env, "data").returncode == 0
    # Another writer (fetch_raw) updates feed_raw.json on data meanwhile.
    (env["work"] / "docs" / "feed_raw.json").write_text('{"stale-local": true}\n')
    (env["work"] / "docs" / "run_summary.json").write_text('{"run_date": "2026-12-01"}\n')
    e = dict(env["env"])
    r = subprocess.run(["bash", str(SCRIPT), "data", "gx10", "docs/run_summary.json"],
                       cwd=env["work"], env=e, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert git(env["remote"], "show", "data:docs/feed_raw.json") == '{"new": true}'
    assert git(env["remote"], "show", "data:docs/run_summary.json") == '{"run_date": "2026-12-01"}'


def test_explicit_file_must_be_in_allowed_list(env):
    r = subprocess.run(["bash", str(SCRIPT), "data", "gx10", "src/main.py"],
                       cwd=env["work"], env=env["env"], capture_output=True, text=True)
    assert r.returncode == 2


def test_missing_label_still_publishes_everything(env):
    r = subprocess.run(["bash", str(SCRIPT), "data"], cwd=env["work"], env=env["env"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert git(env["remote"], "log", "-1", "--format=%s", "data").startswith("data: manual ")
