#!/usr/bin/env bash
# gx10_digest_guard.sh — backup trigger for yopitek/news_feed "Daily Multilingual News Digest" (T-288 P0-1).
# GitHub starts scheduled runs hours late; workflow_dispatch is not delayed. Run at 07:15 Asia/Taipei
# (tools/systemd/news_feed_digest_guard.timer): if docs/run_summary.json on Pages does not have today's
# run_date, trigger daily_digest.yml once. The digest's summary step uses API quota, so:
#   - at most ONE trigger per Taipei day (a day lock is written only after a successful trigger);
#   - never trigger while a daily_digest.yml run is queued or in progress;
#   - never trigger when run_summary.json cannot be read;
#   - flock prevents two guards running at once.
# Uses the gh login of this user (no new token). DRY_RUN=1: decide and log, never trigger.
set -euo pipefail

REPO="${REPO:-yopitek/news_feed}"
WORKFLOW="daily_digest.yml"
RUN_SUMMARY_URL="${RUN_SUMMARY_URL:-https://yopitek.github.io/news_feed/docs/run_summary.json}"
GH="${GH:-/home/yopitek/.local/bin/gh}"
LOG="${LOG:-${HOME}/logs/news_feed_digest_guard.log}"
STATE_DIR="${STATE_DIR:-${HOME}/.local/state/news_feed_digest_guard}"
TODAY="${TODAY:-$(TZ=Asia/Taipei date +%F)}"
DRY_RUN="${DRY_RUN:-0}"

mkdir -p "$(dirname "$LOG")" "$STATE_DIR"
log() { printf '%s %s\n' "$(TZ=Asia/Taipei date '+%F %T')" "$*" >> "$LOG"; }

exec 9> "$STATE_DIR/lock"
flock -n 9 || { log "another guard is running; skip"; exit 0; }

case "$RUN_SUMMARY_URL" in
  file://*) SUMMARY=$(cat "${RUN_SUMMARY_URL#file://}" 2>/dev/null) || SUMMARY="" ;;
  *)        SUMMARY=$(curl -fsS -m 30 "${RUN_SUMMARY_URL}?t=$(date +%s)" 2>/dev/null) || SUMMARY="" ;;
esac
RUN_DATE=$(printf '%s' "$SUMMARY" | python3 -c 'import sys,json
try: print(json.load(sys.stdin).get("run_date",""))
except Exception: print("")')
if [ -z "$RUN_DATE" ]; then
  log "cannot read run_date from run_summary.json; not triggering"
  exit 1
fi
if [ "$RUN_DATE" = "$TODAY" ]; then
  log "run_date=$RUN_DATE is today; nothing to do"
  exit 0
fi
if [ -e "$STATE_DIR/triggered-$TODAY" ]; then
  log "run_date=$RUN_DATE; already triggered today; not triggering again"
  exit 0
fi
ACTIVE=$("$GH" run list -R "$REPO" --workflow "$WORKFLOW" --limit 5 --json status 2>/dev/null |
  python3 -c 'import sys,json
try: print(sum(1 for r in json.load(sys.stdin) if r.get("status") in ("queued","in_progress","waiting","pending","requested")))
except Exception: print(-1)')
if [ "$ACTIVE" != "0" ]; then
  log "run_date=$RUN_DATE; a $WORKFLOW run is active or status unknown ($ACTIVE); not triggering"
  exit 0
fi
if [ "$DRY_RUN" = "1" ]; then
  log "DRY_RUN: run_date=$RUN_DATE != $TODAY; would trigger $WORKFLOW"
  exit 0
fi
if "$GH" workflow run "$WORKFLOW" -R "$REPO" >/dev/null 2>&1; then
  touch "$STATE_DIR/triggered-$TODAY"
  log "run_date=$RUN_DATE != $TODAY; triggered $WORKFLOW"
else
  log "run_date=$RUN_DATE != $TODAY; gh workflow run FAILED (no lock written)"
  exit 1
fi
