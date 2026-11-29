#!/usr/bin/env bash
#
# Install the T-288 GX10 user units (no sudo). Copies them and reloads systemd;
# it does NOT enable the timers. Before enabling:
#   1. dedicated clone: git clone https://github.com/yopitek/news_feed.git ~/srv/news_feed
#      then: cd ~/srv/news_feed && uv venv && uv pip install -r requirements.txt
#   2. ~/.config/news_feed_bot/app.env and app.pem (600) for the news_feed App
#   3. ~/.config/news_feed_bot/runner.env (600) from runner.env.template
#   4. the digest-alert label exists in yopitek/news_feed
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="${SYSTEMD_USER_DIR:-$HOME/.config/systemd/user}"
mkdir -p "$DEST"
for u in news_feed_digest.service news_feed_digest.timer news_feed_check.service news_feed_check.timer; do
  install -m 644 "$HERE/$u" "$DEST/$u"
done
"${SYSTEMCTL:-systemctl}" --user daemon-reload
echo "installed units in $DEST (timers not enabled). To enable:"
echo "  systemctl --user enable --now news_feed_digest.timer news_feed_check.timer"
