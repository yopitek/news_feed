"""T-288 P0-1: tools/gx10_digest_guard.sh, run with a fake gh and a fake run_summary.json."""
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parent.parent / "tools" / "gx10_digest_guard.sh"


@pytest.fixture
def env(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/bash\n"
        f'echo "$*" >> "{tmp_path}/gh_calls"\n'
        'if [ "$1 $2" = "run list" ]; then cat "' + str(tmp_path) + '/runs.json"; exit 0; fi\n'
        f'if [ "$1 $2" = "workflow run" ] && [ -f "{tmp_path}/gh_fail" ]; then exit 1; fi\n'
        "exit 0\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "runs.json").write_text("[]")
    summary = tmp_path / "run_summary.json"
    e = dict(os.environ)
    e.update({
        "GH": str(gh),
        "RUN_SUMMARY_URL": summary.as_uri(),
        "STATE_DIR": str(tmp_path / "state"),
        "LOG": str(tmp_path / "guard.log"),
        "TODAY": "2026-11-29",
    })
    return tmp_path, e, summary


def run(e):
    return subprocess.run(["bash", str(GUARD)], env=e, capture_output=True, text=True)


def triggers(tmp_path):
    p = tmp_path / "gh_calls"
    return sum(1 for l in p.read_text().splitlines() if l.startswith("workflow run")) if p.exists() else 0


def test_today_digest_present_does_nothing(env):
    tmp, e, summary = env
    summary.write_text(json.dumps({"run_date": "2026-11-29"}))
    assert run(e).returncode == 0
    assert triggers(tmp) == 0


def test_missing_today_triggers_once(env):
    tmp, e, summary = env
    summary.write_text(json.dumps({"run_date": "2026-11-28"}))
    assert run(e).returncode == 0
    assert triggers(tmp) == 1
    calls = (tmp / "gh_calls").read_text()
    assert "workflow run daily_digest.yml -R yopitek/news_feed" in calls


def test_second_run_same_day_does_not_trigger_again(env):
    tmp, e, summary = env
    summary.write_text(json.dumps({"run_date": "2026-11-28"}))
    run(e)
    run(e)
    assert triggers(tmp) == 1


def test_next_day_can_trigger_again(env):
    tmp, e, summary = env
    summary.write_text(json.dumps({"run_date": "2026-11-28"}))
    run(e)
    e["TODAY"] = "2026-11-30"
    run(e)
    assert triggers(tmp) == 2


def test_run_already_in_progress_does_not_trigger(env):
    tmp, e, summary = env
    summary.write_text(json.dumps({"run_date": "2026-11-28"}))
    (tmp / "runs.json").write_text(json.dumps([{"status": "in_progress"}]))
    assert run(e).returncode == 0
    assert triggers(tmp) == 0


def test_unreadable_summary_never_triggers(env):
    tmp, e, summary = env  # summary file not written
    assert run(e).returncode != 0
    assert triggers(tmp) == 0


def test_failed_trigger_is_reported_and_not_locked(env):
    tmp, e, summary = env
    summary.write_text(json.dumps({"run_date": "2026-11-28"}))
    (tmp / "gh_fail").touch()
    assert run(e).returncode != 0
    (tmp / "gh_fail").unlink()
    assert run(e).returncode == 0
    assert triggers(tmp) == 2


def test_dry_run_never_triggers(env):
    tmp, e, summary = env
    summary.write_text(json.dumps({"run_date": "2026-11-28"}))
    e["DRY_RUN"] = "1"
    assert run(e).returncode == 0
    assert triggers(tmp) == 0
    assert "DRY_RUN" in (tmp / "guard.log").read_text()


def test_daily_digest_cron_is_off_the_hour():
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "daily_digest.yml").read_text()
    assert "- cron: '37 21 * * *'" in wf
    assert "workflow_dispatch:" in wf
