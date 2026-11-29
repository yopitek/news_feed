#!/bin/bash
# GitHub App installation token for yopitek-news-feed-bot (T-288 §1.8; copied from
# yopitek/oracle_bot reporter/lib_ghapp.sh). Uses only openssl and curl.
#   gh_app_jwt    prints a 9-minute RS256 JWT signed with $APP_KEY
#   gh_app_token  exchanges the JWT for an installation token and prints it
# The JWT and the token stay in memory: nothing is written to disk or logs, and the JWT goes to
# curl on stdin, not on the command line. Callers: TOKEN=$(gh_app_token) && GH_TOKEN=$TOKEN gh ...
# Settings (from ~/.config/news_feed_bot/app.env): APP_ID, APP_INSTALLATION_ID; APP_KEY defaults to
# ~/.config/news_feed_bot/app.pem. GH_API and CURL can be overridden for tests.

b64url() { base64 -w0 | tr '+/' '-_' | tr -d '='; }

gh_app_jwt() {
  local key="${APP_KEY:-$HOME/.config/news_feed_bot/app.pem}" now head body sig
  [ -n "${APP_ID:-}" ] || { echo "gh_app_jwt: APP_ID is not set" >&2; return 1; }
  [ -r "$key" ] || { echo "gh_app_jwt: App key not readable" >&2; return 1; }
  now=$(date +%s)
  head=$(printf '{"alg":"RS256","typ":"JWT"}' | b64url)
  body=$(printf '{"iat":%d,"exp":%d,"iss":"%s"}' $((now - 60)) $((now + 540)) "$APP_ID" | b64url)
  sig=$(printf '%s.%s' "$head" "$body" | openssl dgst -sha256 -sign "$key" | b64url) || {
    echo "gh_app_jwt: signing failed" >&2; return 1; }
  [ -n "$sig" ] || { echo "gh_app_jwt: signing failed" >&2; return 1; }
  printf '%s.%s.%s\n' "$head" "$body" "$sig"
}

gh_app_token() {
  local jwt resp token
  [ -n "${APP_INSTALLATION_ID:-}" ] || { echo "gh_app_token: APP_INSTALLATION_ID is not set" >&2; return 1; }
  jwt=$(gh_app_jwt) || return 1
  resp=$(printf 'Authorization: Bearer %s\nAccept: application/vnd.github+json\nX-GitHub-Api-Version: 2022-11-28\n' "$jwt" |
    "${CURL:-curl}" -sS --fail -X POST -H @- \
      "${GH_API:-https://api.github.com}/app/installations/${APP_INSTALLATION_ID}/access_tokens" 2>/dev/null) || {
    echo "gh_app_token: token request failed" >&2; return 1; }
  token=$(printf '%s' "$resp" | python3 -c 'import sys,json
try: print(json.load(sys.stdin).get("token",""))
except Exception: print("")')
  [ -n "$token" ] || { echo "gh_app_token: no token in response" >&2; return 1; }
  printf '%s\n' "$token"
}
