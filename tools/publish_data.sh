#!/usr/bin/env bash
#
# Publish the generated site files to a branch (T-288 design §2).
#
#   tools/publish_data.sh <data|main> <label> [file ...]
#
# Run from a checkout that has just produced the files. The given files (all
# of FILES when none are given; each must be in FILES) that exist are copied; everything else on the branch is kept. `data`
# is created as an orphan branch the first time; `main` is only written while
# dual-writing (§2.4). One commit per run: "data: <label> <time>".
#
# Env: PUBLISH_REMOTE (default the GitHub repo), GH_PUSH_TOKEN (App
# installation token; read by the credential helper from the environment, so
# it never appears on a command line or in the output).
set -uo pipefail

BRANCH="${1:-}"
LABEL="${2:-manual}"
case "$BRANCH" in
  data|main) ;;
  *) echo "usage: publish_data.sh <data|main> <label> [file ...]" >&2; exit 2 ;;
esac
shift $(( $# < 2 ? $# : 2 ))

FILES="index.html docs/index.html docs/articles_data.json docs/feed_raw.json
docs/feed_health.json docs/run_summary.json docs/source_health.json
data/ptt_latest.json data/dcard_latest.json"
if [ "$#" -gt 0 ]; then
  for f in "$@"; do
    case " $(tr '\n' ' ' <<<"$FILES") " in
      *" $f "*) ;;
      *) echo "publish_data: $f is not a generated file" >&2; exit 2 ;;
    esac
  done
  FILES="$*"
fi
REMOTE="${PUBLISH_REMOTE:-https://github.com/yopitek/news_feed.git}"
RETRIES=3
SRC="$PWD"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

export GIT_TERMINAL_PROMPT=0
g() {
  git -C "$TMP" -c credential.helper= \
    -c 'credential.helper=!f() { echo username=x-access-token; echo "password=$GH_PUSH_TOKEN"; }; f' \
    -c user.name="${PUBLISH_GIT_NAME:-yopitek-news-feed-bot[bot]}" \
    -c user.email="${PUBLISH_GIT_EMAIL:-yopitek-news-feed-bot[bot]@users.noreply.github.com}" "$@"
}

build_commit() {  # fresh tree from the remote tip (or empty), plus our files
  rm -rf "$TMP" && mkdir -p "$TMP" && git init -q "$TMP" || return 1
  if g fetch -q --depth 1 "$REMOTE" "refs/heads/$BRANCH" 2>/dev/null; then
    g checkout -q -B "$BRANCH" FETCH_HEAD || return 1
  else
    g checkout -q --orphan "$BRANCH" || return 1
  fi
  local f
  for f in $FILES; do
    [ -f "$SRC/$f" ] || continue
    mkdir -p "$TMP/$(dirname "$f")" && cp "$SRC/$f" "$TMP/$f" && g add -- "$f" || return 1
  done
  if g diff --cached --quiet 2>/dev/null && g rev-parse -q --verify HEAD >/dev/null; then
    return 3
  fi
  g commit -q -m "data: $LABEL $(TZ=Asia/Taipei date '+%F %T')"
}

for attempt in $(seq 1 "$RETRIES"); do
  build_commit; rc=$?
  if [ "$rc" -eq 3 ]; then
    echo "publish_data: $BRANCH unchanged; nothing to push"; exit 0
  elif [ "$rc" -ne 0 ]; then
    echo "publish_data: could not prepare $BRANCH" >&2; exit 1
  fi
  if g push -q "$REMOTE" "HEAD:refs/heads/$BRANCH"; then
    echo "publish_data: pushed $BRANCH ($(g rev-parse --short HEAD))"; exit 0
  fi
  echo "publish_data: push to $BRANCH rejected (attempt $attempt/$RETRIES)" >&2
  sleep "${PUBLISH_RETRY_SLEEP:-5}"
done
echo "publish_data: push failed after $RETRIES attempts" >&2
exit 1
