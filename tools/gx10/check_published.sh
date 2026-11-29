#!/usr/bin/env bash
#
# 08:00 check (T-288 §1.7), run by news_feed_check.timer: if the data branch's
# docs/run_summary.json is not from today (Asia/Taipei), neither GX10 nor the
# 07:37 GitHub fallback published, so open a not-published issue.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="${NEWS_FEED_DIR:-$HOME/srv/news_feed}"
NOTIFY="${NOTIFY_CMD:-$HERE/notify.sh}"
DAY="$(TZ=Asia/Taipei date +%F)"

FOUND=""
if git -C "$DIR" fetch -q origin data 2>/dev/null; then
  FOUND=$(git -C "$DIR" show FETCH_HEAD:docs/run_summary.json 2>/dev/null | python3 -c \
    'import json,sys; d=json.load(sys.stdin); print(d.get("run_date","")+"/"+d.get("status",""))' 2>/dev/null)
fi
if [ "${FOUND%%/*}" = "$DAY" ]; then
  echo "check_published: $DAY published (${FOUND#*/})"
  exit 0
fi
echo "check_published: data branch has ${FOUND:-no run_summary}, not $DAY" >&2
"$NOTIFY" not-published "$DAY" check "${FOUND:-no-run-summary}"
exit 1
