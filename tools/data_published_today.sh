#!/usr/bin/env bash
#
# Has today's digest (Asia/Taipei) been published to the data branch?
# (T-288 design §1.6: the 07:37 GitHub fallback exits early when GX10 already
# published.)
#
#   tools/data_published_today.sh [remote]
#
# Prints `published=true` or `published=false` on stdout (GitHub step-output
# format) and the reason on stderr. Always exits 0 so a read error just means
# "run the fallback". Remote defaults to the GitHub repo; it is public, so no
# token is needed.
set -uo pipefail

REMOTE="${1:-https://github.com/yopitek/news_feed.git}"
DAY="$(TZ=Asia/Taipei date +%F)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

FOUND=""
if git init -q "$TMP" && git -C "$TMP" fetch -q --depth 1 "$REMOTE" refs/heads/data 2>/dev/null; then
  FOUND=$(git -C "$TMP" show FETCH_HEAD:docs/run_summary.json 2>/dev/null | python3 -c \
    'import json,sys; d=json.load(sys.stdin); print(d.get("run_date","")+"/"+d.get("status",""))' 2>/dev/null)
fi

if [ "$FOUND" = "$DAY/success" ]; then
  echo "data branch already has a successful digest for $DAY (GX10 already published)" >&2
  echo "published=true"
else
  echo "data branch has ${FOUND:-no run_summary}; not a successful $DAY digest" >&2
  echo "published=false"
fi
