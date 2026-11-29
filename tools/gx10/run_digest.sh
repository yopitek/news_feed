#!/usr/bin/env bash
#
# GX10 daily digest (T-288 §1.1), run by news_feed_digest.timer at 06:00.
#
#   1. update the dedicated clone to origin/main (it only holds code; local
#      changes there are overwritten)
#   2. collect PTT (§1.5); on failure the snapshot from main is kept
#   3. python -m src.main with the local vLLM summarizer (§1.2)
#   4. copy output/ into docs/ (same as daily_digest.yml)
#   5. push the digest's own files to data, and to main while dual-writing
#      (DUAL_WRITE_MAIN=1, §2.4), as the news_feed App
# A failure in 1, 3, 4 or 5 opens a digest-alert issue (notify.sh). Once a day
# has succeeded it is not run again; flock stops overlapping runs.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib_ghapp.sh
. "$HERE/lib_ghapp.sh"

DIR="${NEWS_FEED_DIR:-$HOME/srv/news_feed}"
STATE="${STATE_DIR:-$HOME/.local/state/news_feed_digest}"
APP_ENV="${APP_ENV:-$HOME/.config/news_feed_bot/app.env}"
PYTHON="${PYTHON:-$DIR/.venv/bin/python}"
PUBLISH="${PUBLISH_CMD:-$DIR/tools/publish_data.sh}"
NOTIFY="${NOTIFY_CMD:-$HERE/notify.sh}"
DAY="$(TZ=Asia/Taipei date +%F)"
FILES="docs/index.html docs/articles_data.json docs/run_summary.json docs/source_health.json data/ptt_latest.json"
# shellcheck disable=SC1090
[ -f "$APP_ENV" ] && . "$APP_ENV" && export APP_ID APP_INSTALLATION_ID

mkdir -p "$STATE" && chmod 700 "$STATE"
exec 9>"$STATE/lock"
flock -n 9 || { echo "run_digest: already running"; exit 0; }
[ -e "$STATE/done-$DAY" ] && { echo "run_digest: $DAY already published"; exit 0; }
cd "$DIR" || { "$NOTIFY" run-failed "$DAY" workdir ""; exit 1; }

fail() {  # step
  local status
  status=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status",""))' \
    output/run_summary.json 2>/dev/null)
  echo "run_digest: step $1 failed" >&2
  "$NOTIFY" run-failed "$DAY" "$1" "$status"
  exit 1
}

git fetch -q origin main && git checkout -q -f --detach FETCH_HEAD || fail update
"$PYTHON" tools/collect_ptt.py || echo "run_digest: collect_ptt.py failed; keeping main's PTT snapshot" >&2

LOCAL_LLM_BASE_URL="${LOCAL_LLM_BASE_URL:-http://127.0.0.1:8000/v1}" TZ=Asia/Taipei \
  "$PYTHON" -m src.main || fail digest

{ mkdir -p docs && cp output/web_digest.html docs/index.html &&
  for f in articles_data run_summary source_health; do cp "output/$f.json" "docs/$f.json" || exit 1; done
} || fail prepare

GH_PUSH_TOKEN=$(${TOKEN_CMD:-gh_app_token}) || fail token
export GH_PUSH_TOKEN
# shellcheck disable=SC2086
"$PUBLISH" data gx10-digest $FILES || fail publish-data
if [ "${DUAL_WRITE_MAIN:-1}" = "1" ]; then
  # shellcheck disable=SC2086
  "$PUBLISH" main gx10-digest $FILES || fail publish-main
fi
touch "$STATE/done-$DAY"
echo "run_digest: $DAY published"
