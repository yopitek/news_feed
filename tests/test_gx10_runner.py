"""
T-288 §1: GX10 runner scripts in tools/gx10/. External effects (python,
publish, App token, GitHub API) are replaced by stubs; git uses local repos.
"""
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

GX10 = Path(__file__).resolve().parent.parent / "tools" / "gx10"
TODAY = datetime.now(ZoneInfo("Asia/Taipei")).strftime("%Y-%m-%d")


def sh(path, body):
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)
    return path


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def base_env(tmp):
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update(HOME=str(tmp), LOG=str(tmp / "calls.log"))
    return e


def calls(tmp):
    p = tmp / "calls.log"
    return p.read_text().splitlines() if p.exists() else []


# ---------------------------------------------------------------- notify.sh

@pytest.fixture
def notify_env(tmp_path):
    e = base_env(tmp_path)
    sh(tmp_path / "curl", 'echo "curl $*" >> "$LOG"; cat > "$LOG.body"; '
       '[ -n "$CURL_FAIL" ] && exit 22; exit 0\n')
    sh(tmp_path / "token", "echo ghs_SECRETTOKEN\n")
    e.update(CURL=str(tmp_path / "curl"), TOKEN_CMD=str(tmp_path / "token"),
             NOTIFY_STATE=str(tmp_path / "state"))
    return e


def notify(e, *args):
    return subprocess.run(["bash", str(GX10 / "notify.sh"), *args], env=e,
                          capture_output=True, text=True)


def test_notify_opens_one_issue_per_kind_and_date(notify_env, tmp_path):
    r = notify(notify_env, "run-failed", "2026-11-30", "digest", "failed")
    assert r.returncode == 0, r.stderr
    body = json.loads((tmp_path / "calls.log.body").read_text())
    assert body["labels"] == ["digest-alert"]
    assert "2026-11-30" in body["title"]
    assert "digest" in body["body"] and "failed" in body["body"]
    assert "repos/yopitek/news_feed/issues" in calls(tmp_path)[0]

    assert notify(notify_env, "run-failed", "2026-11-30", "digest", "failed").returncode == 0
    assert len(calls(tmp_path)) == 1
    assert notify(notify_env, "not-published", "2026-11-30", "check", "").returncode == 0
    assert len(calls(tmp_path)) == 2


def test_notify_token_not_on_command_line(notify_env, tmp_path):
    notify(notify_env, "run-failed", "2026-11-30", "digest", "failed")
    assert "SECRETTOKEN" not in calls(tmp_path)[0]


def test_notify_failure_is_retried_next_time(notify_env, tmp_path):
    e = dict(notify_env, CURL_FAIL="1")
    assert notify(e, "run-failed", "2026-11-30", "digest", "x").returncode == 1
    assert notify(notify_env, "run-failed", "2026-11-30", "digest", "x").returncode == 0
    assert len(calls(tmp_path)) == 2


def test_notify_test_kind_uses_test_title(notify_env, tmp_path):
    assert notify(notify_env, "test", "2026-11-30", "manual", "TEST").returncode == 0
    body = json.loads((tmp_path / "calls.log.body").read_text())
    assert body["title"] == "[news_feed] 通知測試"


# ------------------------------------------------------------ run_digest.sh

@pytest.fixture
def runner(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    clone = tmp_path / "news_feed"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True,
                   capture_output=True)
    (clone / "data").mkdir()
    (clone / "data" / "ptt_latest.json").write_text('{"from": "main"}\n')
    (clone / "src.txt").write_text("v1\n")
    git(clone, "add", "-A")
    git(clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c1")
    git(clone, "push", "-q", "origin", "HEAD:main")

    sh(tmp_path / "python", r'''
echo "python $* LOCAL=$LOCAL_LLM_BASE_URL" >> "$LOG"
if [ "$1" = "-m" ]; then
  [ -n "$FAIL_MAIN" ] && exit 1
  mkdir -p output
  echo html > output/web_digest.html
  echo '{"status":"success"}' > output/run_summary.json
  echo '{}' > output/articles_data.json; echo '{}' > output/source_health.json
else
  [ -n "$FAIL_PTT" ] && exit 1
  echo '{"from": "gx10"}' > data/ptt_latest.json
fi
''')
    sh(tmp_path / "publish", 'echo "publish $* token=${GH_PUSH_TOKEN:+set} '
       'ptt=$(cat data/ptt_latest.json) idx=$(cat docs/index.html)" >> "$LOG"; '
       '[ -n "$FAIL_PUBLISH" ] && exit 1; exit 0\n')
    sh(tmp_path / "notify", 'echo "notify $*" >> "$LOG"\n')
    sh(tmp_path / "token", '[ -n "$FAIL_TOKEN" ] && exit 1; echo ghs_x\n')
    e = base_env(tmp_path)
    e.update(NEWS_FEED_DIR=str(clone), STATE_DIR=str(tmp_path / "state"),
             PYTHON=str(tmp_path / "python"), PUBLISH_CMD=str(tmp_path / "publish"),
             NOTIFY_CMD=str(tmp_path / "notify"), TOKEN_CMD=str(tmp_path / "token"),
             APP_ENV=str(tmp_path / "none.env"))
    return {"env": e, "tmp": tmp_path, "clone": clone, "remote": remote}


def run_digest(r, **extra):
    return subprocess.run(["bash", str(GX10 / "run_digest.sh")], env=dict(r["env"], **extra),
                          capture_output=True, text=True)


DIGEST_FILES = ("docs/index.html docs/articles_data.json docs/run_summary.json "
                "docs/source_health.json data/ptt_latest.json")


def test_digest_success_publishes_data_and_main(runner):
    res = run_digest(runner)
    assert res.returncode == 0, res.stderr
    log = calls(runner["tmp"])
    assert log[0].startswith("python ") and "collect_ptt.py" in log[0]
    assert log[1].startswith("python -m src.main LOCAL=http://127.0.0.1:8000/v1")
    pub = [line for line in log if line.startswith("publish ")]
    assert len(pub) == 2
    assert pub[0].startswith(f"publish data gx10-digest {DIGEST_FILES} token=set")
    assert pub[1].startswith(f"publish main gx10-digest {DIGEST_FILES} token=set")
    # PTT collected on GX10 survives the code update, and docs/ was prepared.
    assert 'ptt={"from": "gx10"}' in pub[0] and "idx=html" in pub[0]
    assert not any(line.startswith("notify") for line in log)
    assert (runner["tmp"] / "state" / f"done-{TODAY}").exists()


def test_digest_updates_code_from_origin_main(runner):
    other = runner["tmp"] / "other"
    subprocess.run(["git", "clone", "-q", str(runner["remote"]), str(other)], check=True,
                   capture_output=True)
    (other / "src.txt").write_text("v2\n")
    git(other, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "c2")
    git(other, "push", "-q", "origin", "HEAD:main")
    assert run_digest(runner).returncode == 0
    assert (runner["clone"] / "src.txt").read_text() == "v2\n"


def test_digest_skips_when_done_today(runner):
    (runner["tmp"] / "state").mkdir()
    (runner["tmp"] / "state" / f"done-{TODAY}").touch()
    res = run_digest(runner)
    assert res.returncode == 0
    assert calls(runner["tmp"]) == []


def test_digest_without_dual_write_only_publishes_data(runner):
    assert run_digest(runner, DUAL_WRITE_MAIN="0").returncode == 0
    pub = [line for line in calls(runner["tmp"]) if line.startswith("publish ")]
    assert len(pub) == 1 and pub[0].startswith("publish data ")


def test_ptt_failure_does_not_stop_digest(runner):
    res = run_digest(runner, FAIL_PTT="1")
    assert res.returncode == 0, res.stderr
    pub = [line for line in calls(runner["tmp"]) if line.startswith("publish data")]
    assert 'ptt={"from": "main"}' in pub[0]


@pytest.mark.parametrize("fail,step", [("FAIL_MAIN", "digest"), ("FAIL_TOKEN", "token"),
                                       ("FAIL_PUBLISH", "publish-data")])
def test_failures_notify_and_leave_no_done_file(runner, fail, step):
    res = run_digest(runner, **{fail: "1"})
    assert res.returncode == 1
    log = calls(runner["tmp"])
    assert f"notify run-failed {TODAY} {step}" in "\n".join(log)
    assert not (runner["tmp"] / "state" / f"done-{TODAY}").exists()
    if fail == "FAIL_MAIN":
        assert not any(line.startswith("publish") for line in log)


def test_digest_lock_prevents_second_run(runner):
    state = runner["tmp"] / "state"
    state.mkdir()
    holder = subprocess.Popen(["flock", str(state / "lock"), "sleep", "5"])
    try:
        import time
        time.sleep(0.2)
        res = run_digest(runner)
    finally:
        holder.kill()
    assert res.returncode == 0
    assert "already running" in res.stdout
    assert calls(runner["tmp"]) == []


# ------------------------------------------------------- check_published.sh

def push_data(r, run_date):
    w = r["tmp"] / "dataw"
    subprocess.run(["git", "init", "-q", "-b", "data", str(w)], check=True)
    (w / "docs").mkdir()
    (w / "docs" / "run_summary.json").write_text(json.dumps(
        {"run_date": run_date, "status": "success"}))
    git(w, "add", "-A")
    git(w, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "d")
    git(w, "push", "-q", "-f", str(r["remote"]), "data")


def check(r):
    return subprocess.run(["bash", str(GX10 / "check_published.sh")], env=r["env"],
                          capture_output=True, text=True)


def test_check_quiet_when_published_today(runner):
    push_data(runner, TODAY)
    res = check(runner)
    assert res.returncode == 0, res.stderr
    assert calls(runner["tmp"]) == []


def test_check_notifies_when_stale(runner):
    push_data(runner, "2026-01-01")
    res = check(runner)
    assert res.returncode == 1
    assert calls(runner["tmp"]) == [f"notify not-published {TODAY} check 2026-01-01/success"]


def test_check_notifies_when_data_branch_missing(runner):
    res = check(runner)
    assert res.returncode == 1
    assert calls(runner["tmp"])[0].startswith(f"notify not-published {TODAY} check")


# ---------------------------------------------------------- units, install

def test_timers_match_design():
    assert "OnCalendar=*-*-* 06:00:00 Asia/Taipei" in (GX10 / "news_feed_digest.timer").read_text()
    assert "OnCalendar=*-*-* 08:00:00 Asia/Taipei" in (GX10 / "news_feed_check.timer").read_text()
    for t in ("news_feed_digest.timer", "news_feed_check.timer"):
        assert "Persistent=true" in (GX10 / t).read_text()
    assert "run_digest.sh" in (GX10 / "news_feed_digest.service").read_text()
    assert "check_published.sh" in (GX10 / "news_feed_check.service").read_text()


def test_install_copies_units_but_does_not_enable(tmp_path):
    sh(tmp_path / "systemctl", 'echo "systemctl $*" >> "$LOG"\n')
    e = base_env(tmp_path)
    e.update(SYSTEMD_USER_DIR=str(tmp_path / "units"), SYSTEMCTL=str(tmp_path / "systemctl"))
    res = subprocess.run(["bash", str(GX10 / "install.sh")], env=e, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert sorted(p.name for p in (tmp_path / "units").iterdir()) == [
        "news_feed_check.service", "news_feed_check.timer",
        "news_feed_digest.service", "news_feed_digest.timer"]
    assert calls(tmp_path) == ["systemctl --user daemon-reload"]
    assert "systemctl --user enable --now news_feed_digest.timer" in res.stdout


# ------------------------------------------------------------- lib_ghapp.sh

def test_gh_app_jwt_is_signed_with_the_app_key(tmp_path):
    key = tmp_path / "app.pem"
    subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"], check=True,
                   capture_output=True)
    e = base_env(tmp_path)
    e.update(APP_ID="5975539", APP_KEY=str(key))
    out = subprocess.run(["bash", "-c", f". {GX10 / 'lib_ghapp.sh'} && gh_app_jwt"], env=e,
                         capture_output=True, text=True, check=True).stdout.strip()
    head, body, sig = out.split(".")
    import base64
    pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
    claims = json.loads(base64.urlsafe_b64decode(pad(body)))
    assert claims["iss"] == "5975539" and claims["exp"] - claims["iat"] == 600
    pub = tmp_path / "pub.pem"
    subprocess.run(["openssl", "rsa", "-in", str(key), "-pubout", "-out", str(pub)],
                   check=True, capture_output=True)
    (tmp_path / "sig").write_bytes(base64.urlsafe_b64decode(pad(sig)))
    v = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature",
                        str(tmp_path / "sig")], input=f"{head}.{body}".encode(),
                       capture_output=True)
    assert v.returncode == 0


def test_gh_app_token_defaults_to_news_feed_key_path(tmp_path):
    e = base_env(tmp_path)
    e.update(APP_ID="1", APP_INSTALLATION_ID="2")
    r = subprocess.run(["bash", "-c", f". {GX10 / 'lib_ghapp.sh'} && gh_app_token"], env=e,
                       capture_output=True, text=True)
    assert r.returncode == 1
    assert "App key not readable" in r.stderr


def test_gh_app_token_exchanges_jwt(tmp_path):
    key = tmp_path / ".config" / "news_feed_bot" / "app.pem"
    key.parent.mkdir(parents=True)
    subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"], check=True,
                   capture_output=True)
    sh(tmp_path / "curl", 'echo "$*" >> "$LOG"; echo \'{"token":"ghs_abc"}\'\n')
    e = base_env(tmp_path)
    e.update(APP_ID="1", APP_INSTALLATION_ID="187056363", CURL=str(tmp_path / "curl"))
    r = subprocess.run(["bash", "-c", f". {GX10 / 'lib_ghapp.sh'} && gh_app_token"], env=e,
                       capture_output=True, text=True)
    assert r.stdout.strip() == "ghs_abc", r.stderr
    assert "app/installations/187056363/access_tokens" in calls(tmp_path)[0]
