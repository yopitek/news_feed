#!/usr/bin/env bash
#
# Open one `digest-alert` issue in yopitek/news_feed as the yopitek-news-feed-bot
# App (T-288 §1.7). GitHub emails Benny because the author is the App.
#
#   notify.sh <kind> <date> <step> [status]
#     kind  run-failed | not-published | test
#
# At most one issue per <kind>-<date>; a failed post is retried on the next
# call. The body has no log text, token or IP. The token stays in memory and
# reaches curl through a header file descriptor, not the command line.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib_ghapp.sh
. "$HERE/lib_ghapp.sh"

KIND="${1:?kind}" DAY="${2:?date}" STEP="${3:?step}" STATUS="${4:-}"
REPO="${NOTIFY_REPO:-yopitek/news_feed}"
APP_ENV="${APP_ENV:-$HOME/.config/news_feed_bot/app.env}"
STATE="${NOTIFY_STATE:-$HOME/.local/state/news_feed_digest}"
# shellcheck disable=SC1090
[ -f "$APP_ENV" ] && . "$APP_ENV" && export APP_ID APP_INSTALLATION_ID
mkdir -p "$STATE" && chmod 700 "$STATE"
SENT="$STATE/sent.keys"
touch "$SENT"
KEY="$KIND-$DAY"
grep -qx "$KEY" "$SENT" && exit 0

case "$KIND" in
  test)          TITLE="[news_feed] 通知測試" ;;
  not-published) TITLE="[news_feed] $DAY 日報尚未發布" ;;
  *)             TITLE="[news_feed] $DAY 日報失敗（$STEP）" ;;
esac
BODY="- 日期：$DAY
- 種類：$KIND
- 步驟：$STEP
- 狀態：${STATUS:-（無）}

在 GX10 查看：
\`\`\`
journalctl --user -u news_feed_digest -u news_feed_check --since today --no-pager | tail -n 40
\`\`\`
由 GX10 的 news_feed runner 自動開立。"

TOKEN=$(${TOKEN_CMD:-gh_app_token}) || { echo "notify: no App token; retry next run" >&2; exit 1; }
JSON=$(T="$TITLE" B="$BODY" python3 -c \
  'import os,json; print(json.dumps({"title":os.environ["T"],"body":os.environ["B"],"labels":["digest-alert"]}))')
printf '%s' "$JSON" | "${CURL:-curl}" -sS --fail -X POST \
  -H @<(printf 'Authorization: Bearer %s\nAccept: application/vnd.github+json\nX-GitHub-Api-Version: 2022-11-28\n' "$TOKEN") \
  --data-binary @- "https://api.github.com/repos/$REPO/issues" >/dev/null ||
  { echo "notify: issue for $KEY failed; retry next run" >&2; exit 1; }
echo "$KEY" >> "$SENT"
echo "notify: opened issue for $KEY"
