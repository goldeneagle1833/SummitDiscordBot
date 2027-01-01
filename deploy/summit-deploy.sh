#!/usr/bin/env bash
# summit-deploy: run release images on the production server and switch to a
# new release with no dropped requests. See deploy/README.md.
#
#   summit-deploy web <tag>     new site release (blue/green switch)
#   summit-deploy bot <tag>     new bot release (save queue, stop old, start new)
#   summit-deploy all <tag>     web, then bot
#   summit-deploy rollback      put the previous site release back
#   summit-deploy canary <tag> ["5 20 50"] [minutes]  roll out to 5%, 20%, 50%, then all
#   summit-deploy auto <tag>    what a merge to main does: canary the site (all
#                               at once if database statements changed), then
#                               the bot if its code changed
#   summit-deploy status        what is running
#   summit-deploy force-request run the Force deploy button's request (systemd)
#   summit-deploy cutover <tag> one time: stop the systemd services, start containers
#   summit-deploy uncutover     undo the cutover: back to the systemd services
#
# The site has two slots, blue and green. A deploy starts the new release in
# the idle slot next to the live one, waits until its health check passes,
# then flips two symlinks that nginx follows on every new connection:
#   $HOME/run/active  -> blue|green   (gunicorn sockets)
#   $HOME/current     -> releases/<tag> (React build + static files)
# Requests already in flight finish on the old slot, which is then stopped
# gracefully. If the new slot never gets healthy it is removed and the live
# slot is never touched.
set -euo pipefail

STATE="${SUMMIT_STATE:-/root/Summit/SummitDiscordBot}"   # live data (mounted at /state)
HOME_DIR="${SUMMIT_HOME:-/srv/summit}"                   # sockets, releases, caches
IMAGE_REPO="${SUMMIT_IMAGE_REPO:-ghcr.io/goldeneagle1833/summit-app}"
NGINX_SITE="${SUMMIT_NGINX_SITE:-/etc/nginx/sites-available/summit-web}"
HEALTH_TIMEOUT="${SUMMIT_HEALTH_TIMEOUT:-240}"   # seconds for a new slot to get healthy
KEEP_RELEASES="${SUMMIT_KEEP_RELEASES:-5}"
RUN="$HOME_DIR/run"
SLOT_LOG="${SUMMIT_SLOT_LOG:-/var/log/nginx/summit-slots.log}"   # per-visitor-bucket results
LOG="$HOME_DIR/deploy.log"

log() { echo "[$(date -u +%FT%TZ)] $*" | tee -a "$LOG" >&2; }
die() { LAST_ERROR="$*"; log "ERROR: $*"; exit 1; }

# --- Deploy status for Admin > Deploys -----------------------------------
# $STATUS_DIR is mounted read-only into the web containers. rollout.json is
# the current (or last) site deploy, updated while it runs; history.jsonl keeps
# the last 50 site deploys, one JSON object per line.
STATUS_DIR="$HOME_DIR/status"
DEPLOY_KIND=""; DEPLOY_TAG=""; DEPLOY_FROM=""; DEPLOY_STARTED=0; LAST_ERROR=""
STEPS_JSON=""; CANARY_PLAN=""; CANARY_MINUTES=""; CANARY_PCT=0; STEP_STARTED=0
FORCED_BY=""   # admin who pressed Force deploy on Admin > Deploys
jstr() { printf '"%s"' "$(printf '%s' "$1" | tr -d '\000-\037' | sed 's/\\/\\\\/g; s/"/\\"/g')"; }
stats_json() {  # stats_json "requests errors p95"
  local n e p; read -r n e p <<<"$1"
  printf '{"requests":%d,"errors":%d,"p95":%s}' "${n:-0}" "${e:-0}" "${p:-0}"
}
deploy_json() {  # deploy_json <state> [reason]
  local now cur=""
  now="$(date +%s)"
  if [ "$DEPLOY_KIND" = canary ] && [ "$STEP_STARTED" -gt 0 ] && [ "$1" = running ]; then
    cur="$(printf ',"current":{"percent":%d,"since":%d,"new":%s,"live":%s}' "$CANARY_PCT" "$STEP_STARTED" \
      "$(stats_json "$(slot_stats "$STEP_STARTED" canary)")" "$(stats_json "$(slot_stats "$STEP_STARTED" live)")")"
  fi
  printf '{"kind":%s,"tag":%s,"from":%s,"state":%s,"reason":%s,"started":%d,"updated":%d,"plan":%s,"minutes":%s,"percent":%d,"forced_by":%s,"steps":[%s]%s}' \
    "$(jstr "$DEPLOY_KIND")" "$(jstr "$DEPLOY_TAG")" "$(jstr "$DEPLOY_FROM")" "$(jstr "$1")" "$(jstr "${2:-}")" \
    "$DEPLOY_STARTED" "$now" "$(jstr "$CANARY_PLAN")" "${CANARY_MINUTES:-null}" "$CANARY_PCT" "$(jstr "$FORCED_BY")" "$STEPS_JSON" "$cur"
}
deploy_status() {  # deploy_status <state> [reason]: rewrite rollout.json
  mkdir -p "$STATUS_DIR" && chmod 755 "$STATUS_DIR"
  deploy_json "$@" > "$STATUS_DIR/rollout.json.tmp" && chmod 644 "$STATUS_DIR/rollout.json.tmp" \
    && mv "$STATUS_DIR/rollout.json.tmp" "$STATUS_DIR/rollout.json"
}
deploy_begin() {  # deploy_begin <kind> <tag>
  DEPLOY_KIND="$1"; DEPLOY_TAG="$2"; DEPLOY_STARTED="$(date +%s)"
  DEPLOY_FROM="$(cat "$HOME_DIR/web.release" 2>/dev/null || true)"
  deploy_status running
  trap deploy_end EXIT
}
deploy_end() {
  local rc=$? state=done
  [ "$rc" -eq 0 ] || state=failed
  if [ "$rc" -ne 0 ] && [ -z "$LAST_ERROR" ]; then   # died in a subshell
    LAST_ERROR="$(awk -v t="[$(date -u -d "@$DEPLOY_STARTED" +%FT%TZ)]" '$1 >= t && /ERROR: /' "$LOG" 2>/dev/null \
      | tail -n 1 | sed 's/.*ERROR: //')"
    [ -n "$LAST_ERROR" ] || LAST_ERROR="stopped with an error (see $LOG)"
  fi
  deploy_status "$state" "$LAST_ERROR" || true
  { deploy_json "$state" "$LAST_ERROR"; echo; } >> "$STATUS_DIR/history.jsonl" 2>/dev/null || true
  tail -n 50 "$STATUS_DIR/history.jsonl" > "$STATUS_DIR/history.jsonl.tmp" 2>/dev/null \
    && chmod 644 "$STATUS_DIR/history.jsonl.tmp" && mv "$STATUS_DIR/history.jsonl.tmp" "$STATUS_DIR/history.jsonl"
  exit "$rc"
}

image() { case "$1" in *:*) echo "$1" ;; *) echo "$IMAGE_REPO:$1" ;; esac; }
rel() { echo "${1##*:}"; }   # release folder name for a tag
active_color() { readlink "$RUN/active" 2>/dev/null || true; }
other() { [ "$1" = blue ] && echo green || echo blue; }
exists() { docker container inspect "$1" >/dev/null 2>&1; }
flip() {  # atomic symlink swap: flip <link> <target>
  ln -sfn "$2" "$1.new" && mv -T "$1.new" "$1"
}

# Settings every container shares. Host networking keeps today's addresses
# (bot API on 127.0.0.1:8765, MCP on :8790); --init passes signals through so
# `docker stop` is a graceful stop. Sets the array COMMON.
set_common() {
  COMMON=(--init --network host --restart unless-stopped -w /app/web-app
    --log-driver "${SUMMIT_LOG_DRIVER:-journald}"
    -v "$STATE:/state"
    -v "$STATE:$STATE"   # the server's config may name files by their full path
    -v "$RUN:$RUN"
    -v "$HOME_DIR/cache/web:/tmp/summit-web-cache"
    -v "$HOME_DIR/cache/event-jobs:/tmp/summit_event_jobs"
    -v /var/log/summit-web:/var/log/summit-web
    -v "$HOME_DIR/status:$HOME_DIR/status:ro"
    -e SUMMIT_STATE_DIR=/state
    -e "SUMMIT_DEPLOY_STATUS_DIR=$HOME_DIR/status"
    -e "WEB_APP_SOCKET=$RUN/active/web.sock"
    -e "SUMMIT_MCP_SITE_SOCKET=$RUN/active/web.sock"
    --label "summit.release=$1")
}

# The web app opens these by their real path in the state folder, so lock
# files it keeps next to them are shared by every container too.
S=/state
WEB_ENV=(
  -e "ELO_DB_PATH=$S/discord-bot/elo.db"
  -e "MATCH_RECORDS_DB_PATH=$S/discord-bot/match_records.db"
  -e "FART_SCORES_DB_PATH=$S/discord-bot/fart_scores.db"
  -e "COMMUNITY_DB_PATH=$S/discord-bot/community.db"
  -e "ANALYTICS_DB_PATH=$S/web-app/analytics.db"
  -e "EXPLORER_DB_PATH=$S/web-app/explorer.db"
  -e "RUMBLE_DB_PATH=$S/web-app/rumble.db"
  -e "SKILL_WAIT_DB_PATH=$S/web-app/skill_wait_estimates.db"
  -e "DECK_BUILDER_DB_PATH=$S/web-app/deck_builder.db"
  -e "FEEDBACK_DB_PATH=$S/web-app/feedback.db"
  -e "MONITORING_DB_PATH=$S/web-app/monitoring.db"
  -e "META_REPORTS_DB_PATH=$S/web-app/meta_reports.db"
  -e "CARD_SNAPSHOTS_DB_PATH=$S/web-app/card_snapshots.db"
  -e "ARTICLES_DB_PATH=$S/web-app/articles.db"
  -e "MCP_AUTH_DB_PATH=$S/web-app/mcp_auth.db"
  -e "YEAR_REVIEW_DB_PATH=$S/web-app/year_review.db"
  -e "GUILDS_DB_PATH=$S/web-app/guilds.db"
  -e "GUILD_PENDING_UPLOADS_DIR=$S/web-app/private_uploads/guilds"
  -e "STORE_DB_PATH=$S/web-app/store.db"
  -e "ARTICLE_UPLOADS_DIR=$S/web-app/private_uploads/articles"
  -e "SUMMIT_MCP_USAGE_DB=$S/web-app/mcp_usage.db"
)

gunicorn_cmd() {  # sets GUNICORN to the command for <config file> <socket>
  GUNICORN=(/opt/venv/web/bin/gunicorn --chdir /app/web-app --config "/app/web-app/$1"
    --bind "unix:$2" --pid "${2%.sock}.pid" app:app)
}

ensure_dirs() {
  mkdir -p "$RUN/blue" "$RUN/green" "$RUN/search" "$HOME_DIR/releases" \
    "$HOME_DIR/cache/web" "$HOME_DIR/cache/event-jobs" "$HOME_DIR/status" /var/log/summit-web
  chmod 755 "$HOME_DIR" "$RUN" "$RUN/blue" "$RUN/green" "$RUN/search" "$HOME_DIR/status"
}

pull() {
  local img; img="$(image "$1")"
  if ! docker image inspect "$img" >/dev/null 2>&1; then
    log "pulling $img"
    docker pull -q "$img" >/dev/null
  fi
}

# Copy the release's static files out of the image for nginx
# Visitors can move between two releases (a canary step, the switch itself, an
# open tab), so each release folder also gets the other's hashed build files.
share_assets() {  # share_assets <tag> <tag>
  local a b from to f
  a="$HOME_DIR/releases/$(rel "$1")"; b="$HOME_DIR/releases/$(rel "$2")"
  for from in "$a" "$b"; do
    if [ "$from" = "$a" ]; then to="$b"; else to="$a"; fi
    [ -f "$from/own-assets" ] && [ -d "$to/dist/assets" ] || continue
    while IFS= read -r f; do
      [ -e "$to/dist/assets/$f" ] || cp -a "$from/dist/assets/$f" "$to/dist/assets/$f" 2>/dev/null || true
    done < "$from/own-assets"
  done
}

unpack_release() {
  local tag="$1" dir tmp
  dir="$HOME_DIR/releases/$(rel "$1")"
  [ -d "$dir/dist" ] && return 0
  log "unpacking static files for $tag"
  tmp="$(docker create "$(image "$tag")" true)"
  mkdir -p "$dir.part"
  docker cp -q "$tmp:/app/web-app/frontend/dist" "$dir.part/dist"
  docker cp -q "$tmp:/app/web-app/static" "$dir.part/static"
  docker cp -q "$tmp:/app/web-app/templates/avatar_imgs" "$dir.part/avatar_imgs"
  docker rm -f "$tmp" >/dev/null
  ls "$dir.part/dist/assets" > "$dir.part/own-assets" 2>/dev/null || true
  # Uploads are live data: serve them from the state folder
  rm -rf "$dir.part/static/uploads"
  ln -s "$STATE/web-app/static/uploads" "$dir.part/static/uploads"
  mv -T "$dir.part" "$dir"
}

# Remember each release that went live (newest last), for image clean-up
note_release() {
  echo "$1" >> "$HOME_DIR/release-history"
  tail -n 50 "$HOME_DIR/release-history" > "$HOME_DIR/release-history.tmp" \
    && mv "$HOME_DIR/release-history.tmp" "$HOME_DIR/release-history"
}

# Keep the images of the last $KEEP_RELEASES releases (so a rollback needs no
# download) and anything a container still uses; delete the rest.
prune_images() {
  local keep img
  keep="$(tac "$HOME_DIR/release-history" 2>/dev/null | awk '!seen[$0]++' | head -n "$KEEP_RELEASES" \
          | while read -r t; do image "$t"; done)"
  keep="$keep"$'\n'"$(docker ps -a --format '{{.Image}}')"
  docker images --format '{{.Repository}}:{{.Tag}}' "${IMAGE_REPO}" | while read -r img; do
    grep -qxF "$img" <<<"$keep" || docker rmi "$img" >/dev/null 2>&1 || true
  done
  docker image prune -f >/dev/null 2>&1 || true
}

prune_releases() {
  local keep_a keep_b
  keep_a="$(basename "$(readlink "$HOME_DIR/current" 2>/dev/null || echo none)")"
  keep_b="$(basename "$(readlink "$HOME_DIR/previous" 2>/dev/null || echo none)")"
  ls -1t "$HOME_DIR/releases" | tail -n +$((KEEP_RELEASES + 1)) | while read -r r; do
    [ "$r" = "$keep_a" ] || [ "$r" = "$keep_b" ] || rm -rf "${HOME_DIR:?}/releases/$r"
  done
}

# nginx config = the repo's config with paths moved to the slot symlinks
nginx_from_image() {
  docker run --rm --entrypoint cat "$(image "$1")" /app/web-app/nginx/summit-web-cloudflare.conf \
    | sed -e "s#unix:/tmp/summit-web.sock#unix:$RUN/active/web.sock#g" \
          -e "s#unix:/tmp/summit-web-priority.sock#unix:$RUN/active/priority.sock#g" \
          -e "s#unix:/tmp/summit-web-search.sock#unix:$RUN/search/search.sock#g" \
          -e "s#/root/Summit/SummitDiscordBot/web-app/frontend/dist#$HOME_DIR/current/dist#g" \
          -e "s#/root/Summit/SummitDiscordBot/web-app/static/#$HOME_DIR/current/static/#g" \
          -e "s#/root/Summit/SummitDiscordBot/web-app/templates/avatar_imgs/#$HOME_DIR/current/avatar_imgs/#g" \
          -e "s#/root/Summit/SummitDiscordBot/web-app/card_images/#$STATE/web-app/card_images/#g" \
          -e "${SUMMIT_NGINX_SED:-}"
}

# install_nginx_file <new> <dest>: copy if changed (keeps <dest>.bak)
install_nginx_file() {
  if ! cmp -s "$1" "$2" 2>/dev/null; then
    [ -f "$2" ] && cp "$2" "$2.bak"
    cp "$1" "$2"
  fi
}

reload_nginx_or_restore() {
  if nginx -t 2>/dev/null; then
    nginx -s reload
  else
    [ -f "$1.bak" ] && cp "$1.bak" "$1"
    die "new nginx config $1 failed nginx -t; kept the old one"
  fi
}

# Main site config: the base config with the main pool and the React build
# picked per visitor, so a canary release can serve a share of visitors.
# $HOME_DIR/canary-percent says how many (0 or missing = everyone on live).
# Each visitor is hashed by IP + browser, so they stay on one version;
# admins (cookie summit_early) are on the new version from the first step.
main_nginx() {
  cat <<NGINX
# --- generated by summit-deploy: canary split --------------------------------
upstream summit_live_web   { server unix:$RUN/active/web.sock; }
upstream summit_canary_web { server unix:$RUN/canary/web.sock; server unix:$RUN/active/web.sock backup; }
split_clients "\${remote_addr}\${http_user_agent}" \$summit_bucket {
$(pct="$(canary_percent)"; [ "$pct" -gt 0 ] && echo "    $pct% canary;")
    * live;
}
# Admins (cookie summit_early=1, set by the web app) get the canary from step one
map \$cookie_summit_early \$summit_slot {
$(pct="$(canary_percent)"; [ "$pct" -gt 0 ] && echo '    "1" canary;')
    default \$summit_bucket;
}
map \$summit_slot \$summit_web_upstream { canary summit_canary_web; default summit_live_web; }
map \$summit_slot \$summit_root { canary $HOME_DIR/canary/dist; default $HOME_DIR/current/dist; }
log_format summit_slots '\$msec \$summit_slot \$status \$upstream_response_time "\$upstream_addr"';
# -----------------------------------------------------------------------------
NGINX
  nginx_from_image "$1" \
    | sed -e "s#proxy_pass http://unix:$RUN/active/web.sock;#proxy_pass http://\$summit_web_upstream;#g" \
          -e "s#^\(\s*\)root $HOME_DIR/current/dist;#\1root \$summit_root;\n\1access_log $SLOT_LOG summit_slots;#"
}

canary_percent() { cat "$HOME_DIR/canary-percent" 2>/dev/null || echo 0; }
set_split() {  # set_split <percent>: share of visitors on the canary (0 = none)
  mkdir -p "$HOME_DIR"; echo "${1:-0}" > "$HOME_DIR/canary-percent"
}

write_nginx() {
  local tmp; tmp="$(mktemp)"
  main_nginx "$1" > "$tmp"
  if ! cmp -s "$tmp" "$NGINX_SITE" 2>/dev/null; then
    install_nginx_file "$tmp" "$NGINX_SITE"
    reload_nginx_or_restore "$NGINX_SITE"
    log "nginx config updated and reloaded"
  fi
  rm -f "$tmp"
}

healthy() {  # healthy <socket>: /api/health answers 200 and is not "down"
  local body
  body="$(curl -fsS --max-time 10 --unix-socket "$1" http://localhost/api/health 2>/dev/null)" || return 1
  ! grep -q '"status": *"down"' <<<"$body"
}

wait_healthy() {  # wait_healthy <socket> <container>
  local sock="$1" name="$2" waited=0 ok=0
  while [ "$waited" -lt "$HEALTH_TIMEOUT" ]; do
    if ! docker container inspect -f '{{.State.Running}}' "$name" 2>/dev/null | grep -q true; then
      log "$name stopped while starting:"; docker logs --tail 30 "$name" >&2 || true
      return 1
    fi
    if healthy "$sock"; then
      ok=$((ok + 1))
      [ "$ok" -ge 3 ] && return 0   # three passes in a row
    else
      ok=0
    fi
    sleep 2; waited=$((waited + 2))
  done
  log "$name not healthy after ${HEALTH_TIMEOUT}s:"; docker logs --tail 30 "$name" >&2 || true
  return 1
}

start_web_slot() {  # start_web_slot <color> <tag>
  local color="$1" tag="$2" img
  img="$(image "$tag")"
  docker rm -f "summit-web-$color" "summit-priority-$color" >/dev/null 2>&1 || true
  rm -f "$RUN/$color/"*.sock
  # Main pool. It alone copies the image's git files into the mixed folders.
  set_common "$tag"; gunicorn_cmd gunicorn_config.py "$RUN/$color/web.sock"
  docker run -d --name "summit-web-$color" "${COMMON[@]}" "${WEB_ENV[@]}" \
    -e SUMMIT_SYNC_TRACKED=1 "$img" "${GUNICORN[@]}" >/dev/null
}

start_priority_slot() {  # LFG queue pool for the slot
  local color="$1" tag="$2"
  set_common "$tag"; gunicorn_cmd gunicorn_priority_config.py "$RUN/$color/priority.sock"
  docker run -d --name "summit-priority-$color" "${COMMON[@]}" "${WEB_ENV[@]}" \
    "$(image "$tag")" "${GUNICORN[@]}" >/dev/null
}

# Search pool and MCP server: not doubled during a switch (memory). Search
# falls back to the main pool in nginx while it restarts; MCP blips ~5 s.
restart_side_services() {
  local tag="$1" img
  img="$(image "$tag")"
  docker rm -f summit-search summit-mcp >/dev/null 2>&1 || true
  rm -f "$RUN/search/search.sock"
  set_common "$tag"; gunicorn_cmd gunicorn_search_config.py "$RUN/search/search.sock"
  docker run -d --name summit-search "${COMMON[@]}" "${WEB_ENV[@]}" \
    --memory 400m --memory-swap 400m --cpus 0.5 --cpu-shares 102 --oom-score-adj 800 \
    "$img" nice -n 15 "${GUNICORN[@]}" >/dev/null
  docker run -d --name summit-mcp "${COMMON[@]}" "${WEB_ENV[@]}" \
    --memory 300m --cpus 0.5 -w /app/web-app \
    -e SUMMIT_MCP_HOST=127.0.0.1 -e SUMMIT_MCP_PORT=8790 \
    "$img" /opt/venv/mcp/bin/python -m mcp_server.server >/dev/null
}

# Start <tag> in the idle slot and wait until it is healthy. Leaves it running
# (not live). Prints the slot color.
start_new_slot() {
  local tag="$1" live new
  [ ! -e "$RUN/canary" ] || die "a canary rollout of $(cat "$HOME_DIR/canary.release" 2>/dev/null) is running; wait for it to finish"
  ensure_dirs
  pull "$tag"
  unpack_release "$tag"
  [ ! -f "$HOME_DIR/web.release" ] || share_assets "$(cat "$HOME_DIR/web.release")" "$tag"
  live="$(active_color)"; live="${live:-blue}"
  new="$(other "$live")"
  exists "summit-web-$live" || new="$live"   # first deploy: nothing live yet
  log "web: starting $tag in $new (live: $(exists "summit-web-$live" && echo "$live" || echo none))"
  start_web_slot "$new" "$tag"
  if ! wait_healthy "$RUN/$new/web.sock" "summit-web-$new"; then
    docker rm -f "summit-web-$new" >/dev/null 2>&1 || true
    die "web: $tag never got healthy; the live site was not touched"
  fi
  echo "$new"
}

# Make the healthy slot <color> running <tag> the live site.
switch_live() {
  local new="$1" tag="$2" live
  live="$(active_color)"
  # Remember where we were, for rollback
  [ -L "$HOME_DIR/current" ] && flip "$HOME_DIR/previous" "$(readlink "$HOME_DIR/current")"
  flip "$HOME_DIR/current" "releases/$(rel "$tag")"
  flip "$RUN/active" "$new"
  set_split 0
  write_nginx "$tag"
  touch "$STATE/.last-deploy"
  log "web: switched to $new ($tag)"

  if [ -n "$live" ] && [ "$new" != "$live" ]; then
    # In-flight requests finish (gunicorn graceful_timeout), then it exits
    docker stop -t 45 "summit-priority-$live" "summit-web-$live" >/dev/null 2>&1 || true
    docker rm "summit-priority-$live" "summit-web-$live" >/dev/null 2>&1 || true
  fi
  # Until the new priority pool is up, nginx sends LFG calls to the main pool
  start_priority_slot "$new" "$tag"
  restart_side_services "$tag"
  if [ -f "$HOME_DIR/web.release" ] && [ "$(cat "$HOME_DIR/web.release")" != "$tag" ]; then
    cp "$HOME_DIR/web.release" "$HOME_DIR/web.previous"
  fi
  echo "$tag" > "$HOME_DIR/web.release"
  note_release "$tag"
  prune_releases
  prune_images
  log "web: done ($tag)"
}

deploy_web() {
  local tag="$1" new
  new="$(start_new_slot "$tag")"
  switch_live "$new" "$tag"
}

# Load the bot with the server's real config, without logging in to Discord.
# Catches "config.py needs a file or folder the image doesn't have" while the
# running bot is still untouched.
check_bot() {  # check_bot <tag>
  log "bot: checking that $1 loads with the server's config"
  set_common "$1"
  docker run --rm "${COMMON[@]:0:1}" --network host -w /app/discord-bot \
    -v "$STATE:/state" -v "$STATE:$STATE" -e SUMMIT_STATE_DIR=/state \
    "$(image "$1")" /opt/venv/bot/bin/python -c "import main" >&2 \
    || die "bot: $1 cannot load with the server's config (see above); nothing was stopped"
}

deploy_bot() {
  local tag="$1" img
  ensure_dirs
  pull "$tag"
  img="$(image "$tag")"
  check_bot "$tag"
  touch "$STATE/.last-deploy"
  # One Discord token = one running bot, so the bot cannot overlap. The image
  # is already pulled, so the gap is the bot's own start-up time. The old bot
  # saves the LFG queue when it is stopped and the new one loads it.
  if exists summit-bot; then
    log "bot: stopping $(docker inspect -f '{{index .Config.Labels "summit.release"}}' summit-bot)"
    docker stop -t 60 summit-bot >/dev/null || true
    docker rm summit-bot >/dev/null || true
  fi
  set_common "$tag"
  docker run -d --name summit-bot "${COMMON[@]}" -w /app/discord-bot \
    "$img" /opt/venv/bot/bin/python main.py >/dev/null
  # Still up, and not crash-looping, 15 s later
  sleep 15
  [ "$(docker container inspect -f '{{.State.Running}} {{.RestartCount}}' summit-bot)" = "true 0" ] \
    || { docker logs --tail 40 summit-bot >&2; die "bot: $tag did not stay up; run: summit-deploy bot <previous tag>"; }
  echo "$tag" > "$HOME_DIR/bot.release"
  note_release "$tag"
  prune_images
  log "bot: running $tag"
}

rollback() {
  local prev
  prev="$(cat "$HOME_DIR/web.previous" 2>/dev/null || true)"
  [ -n "$prev" ] || die "no previous release recorded"
  log "rollback: web back to $prev"
  deploy_web "$prev"
}

# --- Canary: give a share of visitors the new release, step by step --------
# canary <tag> [steps] [minutes]   e.g. canary v1.20261228 "5 20 50" 10
# After each step the new release is compared with the live one on the
# visitors each served. Worse -> everyone back on live, new slot stopped.
# All steps pass -> the new release goes live for everyone.
CANARY_MIN_REQUESTS="${SUMMIT_CANARY_MIN_REQUESTS:-20}"

slot_stats() {  # slot_stats <since epoch> <bucket>: "requests errors p95"
  awk -v since="$1" -v b="$2" '
    $1 >= since && $2 == b && $5 != "\"-\"" {
      n++; if ($3 >= 500) e++
      t = $4; sub(/,.*/, "", t); if (t != "-") times[++k] = t + 0
    }
    END {
      p95 = 0
      if (k > 0) {
        # simple sort for small samples
        for (i = 2; i <= k; i++) { v = times[i]; j = i - 1
          while (j > 0 && times[j] > v) { times[j+1] = times[j]; j-- } times[j+1] = v }
        p95 = times[int((k - 1) * 0.95) + 1]
      }
      printf "%d %d %.3f\n", n, e, p95
    }' "$SLOT_LOG" 2>/dev/null || echo "0 0 0"
}

# canary_ok <since>: 0 if the canary is no worse than live, else 1 (logs why)
canary_ok() {
  local since="$1" cn ce cp ln le lp verdict
  read -r cn ce cp <<<"$(slot_stats "$since" canary)"
  read -r ln le lp <<<"$(slot_stats "$since" live)"
  log "canary: new $cn requests, $ce errors, p95 ${cp}s | live $ln requests, $le errors, p95 ${lp}s"
  verdict="$(awk -v cn="$cn" -v ce="$ce" -v cp="$cp" -v ln="$ln" -v le="$le" -v lp="$lp" -v min="$CANARY_MIN_REQUESTS" '
    BEGIN {
      if (ce >= 3 && ce > cn / 2) { printf "bad %d of %d requests failed\n", ce, cn; exit }
      if (cn < min) { print "ok too few requests to judge (" cn "), carrying on"; exit }
      cr = ce / cn; lr = (ln > 0) ? le / ln : 0
      if (cr > 0.02 && cr > 2 * lr + 0.005) { printf "bad error rate %.1f%% vs live %.1f%%\n", cr*100, lr*100; exit }
      if (cp > 3 * lp + 1.0) { printf "bad slow: p95 %.2fs vs live %.2fs\n", cp, lp; exit }
      print "ok"
    }')"
  [ "$verdict" = ok ] || log "canary: ${verdict#* }"
  [ "${verdict%% *}" = ok ]
}

canary_abort() {
  local color="$1" why="$2"
  set_split 0; write_nginx "$(cat "$HOME_DIR/web.release")"
  docker stop -t 45 "summit-web-$color" >/dev/null 2>&1 || true
  docker rm "summit-web-$color" >/dev/null 2>&1 || true
  rm -f "$RUN/canary" "$HOME_DIR/canary" "$HOME_DIR/canary.release"
  die "canary: stopped ($why). Everyone is on the live release $(cat "$HOME_DIR/web.release" 2>/dev/null)"
}

# Database statements (CREATE/ALTER/DROP/RENAME) in a release's code, one per line.
schema_lines() {
  docker run --rm --entrypoint sh "$(image "$1")" -c \
    "cd /app && grep -rhoE --include='*.py' '(ALTER TABLE|CREATE TABLE|CREATE (UNIQUE )?INDEX|CREATE VIRTUAL TABLE|DROP TABLE|DROP INDEX|DROP COLUMN|RENAME (TO|COLUMN))[^\"'\'']*' discord-bot web-app | tr -s ' \t' ' ' | sort -u"
}

# A canary runs old and new code on the same databases at once, so it is only
# safe when the release changes no database statement. Otherwise: web.
canary_schema_check() {
  local live="$1" new="$2" changed
  docker pull -q "$(image "$new")" >/dev/null 2>&1 || true
  local old_sql new_sql
  old_sql="$(schema_lines "$live")" || die "canary: could not read the live release $live"
  new_sql="$(schema_lines "$new")" || die "canary: could not read the new release $new"
  changed="$(diff <(echo "$old_sql") <(echo "$new_sql") | grep '^[<>]' || true)"
  if [ -n "$changed" ]; then
    log "canary: $new changes database statements compared with $live:"
    echo "$changed" | head -20 | sed 's/^/    /' >&2
    return 1
  fi
  log "canary: no database statement changes since $live"
}

step_record() {  # step_record <pct> <since> <verdict>: add a finished step to STEPS_JSON
  local one
  one="$(printf '{"percent":%d,"since":%d,"ended":%d,"verdict":%s,"new":%s,"live":%s}' "$1" "$2" "$(date +%s)" "$(jstr "$3")" \
    "$(stats_json "$(slot_stats "$2" canary)")" "$(stats_json "$(slot_stats "$2" live)")")"
  STEPS_JSON="${STEPS_JSON:+$STEPS_JSON,}$one"
}

canary_web() {
  local tag="$1" steps="${2:-5 20 50}" minutes="${3:-10}" color pct since waited step_secs
  [ -n "$(active_color)" ] && exists "summit-web-$(active_color)" || die "no live release to compare with; use: summit-deploy web $tag"
  [ ! -e "$RUN/canary" ] || die "a canary is already running ($(cat "$HOME_DIR/canary.release" 2>/dev/null))"
  [ "${SUMMIT_CANARY_SKIP_SCHEMA_CHECK:-0}" = 1 ] || canary_schema_check "$(cat "$HOME_DIR/web.release")" "$tag" \
    || die "canary refused: old and new code would share a changed database. Use the web target (all at once) for this release"
  color="$(start_new_slot "$tag")"
  flip "$RUN/canary" "$color"
  flip "$HOME_DIR/canary" "releases/$(rel "$tag")"
  echo "$tag" > "$HOME_DIR/canary.release"
  trap 'canary_abort "$color" "the deploy was cancelled"' INT TERM HUP
  for pct in $steps; do
    set_split "$pct"
    ( write_nginx "$(cat "$HOME_DIR/web.release")" ) || canary_abort "$color" "nginx refused the split"
    since="$(date +%s)"; CANARY_PCT="$pct"; STEP_STARTED="$since"
    deploy_status running
    log "canary: $pct% of visitors on $tag for $minutes min"
    waited=0; step_secs="${SUMMIT_CANARY_STEP_SECONDS:-$((minutes * 60))}"
    while [ "$waited" -lt "$step_secs" ]; do
      sleep 5; waited=$((waited + 5))
      [ $((waited % 30)) -ne 0 ] || deploy_status running
      healthy "$RUN/$color/web.sock" || { step_record "$pct" "$since" failed; canary_abort "$color" "new release stopped answering its health check"; }
      # Force deploy on Admin > Deploys: skip the rest of the checks
      if [ -e "$FORCE_FILE" ]; then
        FORCED_BY="$(force_by)"; rm -f "$FORCE_FILE"
        step_record "$pct" "$since" skipped
        log "canary: $FORCED_BY forced $tag live; skipping the remaining steps"
        break 2
      fi
    done
    if canary_ok "$since"; then step_record "$pct" "$since" passed; else
      step_record "$pct" "$since" failed; canary_abort "$color" "worse than live at $pct%"; fi
  done
  CANARY_PCT=100
  trap - INT TERM HUP
  [ -n "$FORCED_BY" ] || log "canary: all steps passed; $tag goes live for everyone"
  switch_live "$color" "$tag"   # flips live, resets the split to everyone-live
  rm -f "$RUN/canary" "$HOME_DIR/canary" "$HOME_DIR/canary.release"
}

# The version written into an image (v1.YYYYMMDD[.N]), whatever tag named it.
release_version() { docker run --rm --entrypoint cat "$(image "$1")" /app/RELEASE; }

# One checksum for the bot's code, to tell whether a release changes the bot.
bot_code() {
  docker run --rm --entrypoint sh "$(image "$1")" -c \
    "cd /app && find discord-bot -type f ! -name '*.pyc' ! -path '*/__pycache__/*' | LC_ALL=C sort | xargs -d '\n' md5sum | md5sum"
}

# auto <tag> [steps] [minutes]: the deploy that follows every merge. The tag is
# recorded by the image's version, and a build older than what is live (a
# re-run, or builds finishing out of order) is left alone.
auto_deploy() {
  local tag="$1" steps="$2" minutes="$3" version live bot_live old_code new_code
  pull "$tag"
  version="$(release_version "$tag")"
  case "$version" in v[0-9]*) [ "$version" = "$tag" ] || { pull "$version"; tag="$version"; } ;; esac
  live="$(cat "$HOME_DIR/web.release" 2>/dev/null || true)"
  case "$live,$tag" in
    v[0-9]*,v[0-9]*)
      if [ "$live" != "$tag" ] && [ "$(printf '%s\n%s\n' "$live" "$tag" | sort -V | tail -n 1)" = "$live" ]; then
        log "auto: $tag is older than the live release $live; nothing to do"; return 0
      fi ;;
  esac
  if [ "$live" = "$tag" ]; then
    log "auto: the site already runs $tag"
  elif [ -n "$live" ] && canary_schema_check "$live" "$tag"; then
    CANARY_PLAN="$steps"; CANARY_MINUTES="$minutes"
    deploy_begin canary "$tag"; canary_web "$tag" "$steps" "$minutes"
  else
    log "auto: switching the site to $tag all at once"
    deploy_begin web "$tag"; deploy_web "$tag"
  fi
  bot_live="$(cat "$HOME_DIR/bot.release" 2>/dev/null || true)"
  if [ -n "$bot_live" ] && exists summit-bot; then
    old_code="$(bot_code "$bot_live")" || die "auto: could not read the running bot release $bot_live"
    new_code="$(bot_code "$tag")" || die "auto: could not read the new release $tag"
    if [ "$old_code" = "$new_code" ]; then log "auto: the bot's code is unchanged; not restarting it"; return 0; fi
  fi
  deploy_bot "$tag"
}

# --- Force deploy (button on Admin > Deploys) ---------------------------------
# The web app writes $FORCE_FILE (lines by=<admin>, bot=0|1) into the state
# folder. Two things read it:
#  - a canary that is rolling out checks every 5 s and goes live for everyone
#    straight away (skips the remaining steps);
#  - otherwise the summit-deploy-force.path systemd unit runs
#    `summit-deploy force-request`, which deploys all at once: the release whose
#    deploy just failed or was stopped (if it is newer than live), else the live
#    release again (picks up .env changes). Then the bot too if bot=1.
# Only releases already on the server can be forced; nothing is downloaded.
REQ_DIR="$STATE/deploy-requests"
FORCE_FILE="$REQ_DIR/force"
WATCH_UNIT=summit-deploy-force

force_by() {  # the admin's name from $FORCE_FILE, plain characters only
  local by
  by="$(sed -n 's/^by=//p' "$FORCE_FILE" 2>/dev/null | head -n 1 | tr -cd 'A-Za-z0-9 ._-' | cut -c1-40)"
  echo "${by:-an admin}"
}

# One deploy at a time: a forced deploy and one from GitHub wait for each other
take_lock() {
  exec 9>"$HOME_DIR/deploy.lock"
  flock -w "${SUMMIT_LOCK_WAIT:-7200}" 9
}

# What a forced deploy puts live: the newest site deploy's release if that
# deploy failed and the release is newer than live and on the server, else live.
force_tag() {
  local live last state kind tag
  live="$(cat "$HOME_DIR/web.release" 2>/dev/null || true)"
  last="$(tail -n 1 "$STATUS_DIR/history.jsonl" 2>/dev/null || true)"
  state="$(sed -n 's/.*"state":"\([^"]*\)".*/\1/p' <<<"$last")"
  kind="$(sed -n 's/^{"kind":"\([^"]*\)".*/\1/p' <<<"$last")"
  tag="$(sed -n 's/.*"tag":"\([^"]*\)".*/\1/p' <<<"$last" | head -n 1)"
  if [ "$state" = failed ] && { [ "$kind" = canary ] || [ "$kind" = web ]; } \
     && [[ "$tag" =~ ^(v[0-9][0-9.]*|sha-[0-9a-f]{7,40})$ ]] && [ "$tag" != "$live" ] \
     && docker image inspect "$(image "$tag")" >/dev/null 2>&1; then
    case "$live,$tag" in
      v[0-9]*,v[0-9]*) [ "$(printf '%s\n%s\n' "$live" "$tag" | sort -V | tail -n 1)" = "$tag" ] && { echo "$tag"; return; } ;;
      *) echo "$tag"; return ;;
    esac
  fi
  echo "$live"
}

force_request() {
  local tag bot=0
  [ -e "$FORCE_FILE" ] || return 0
  # A canary rolling out takes the request itself (checks every 5 s)
  while [ -e "$FORCE_FILE" ] && [ -e "$RUN/canary" ]; do sleep 5; done
  [ -e "$FORCE_FILE" ] || return 0
  if ! take_lock; then rm -f "$FORCE_FILE"; die "force: another deploy is still running"; fi
  [ -e "$FORCE_FILE" ] || return 0
  FORCED_BY="$(force_by)"
  grep -qx 'bot=1' "$FORCE_FILE" && bot=1
  rm -f "$FORCE_FILE"   # first, so the path unit doesn't fire again
  tag="$(force_tag)"
  [ -n "$tag" ] || die "force: no live release on this server"
  log "force: $FORCED_BY forced a deploy of $tag (bot too: $([ "$bot" = 1 ] && echo yes || echo no))"
  deploy_begin web "$tag"
  deploy_web "$tag"
  [ "$bot" = 0 ] || deploy_bot "$tag"
}

# Install (or refresh) the systemd unit that runs force-request when the web
# app asks. Each deploy refreshes it, so it follows this script's version.
install_force_watcher() {
  [ "${SUMMIT_NO_WATCHER:-0}" = 1 ] && return 0
  command -v systemctl >/dev/null && [ -d /etc/systemd/system ] || return 0
  mkdir -p "$REQ_DIR" "$STATUS_DIR"
  local dir=/etc/systemd/system path svc changed=0
  path="[Unit]
Description=Force deploy requests from Admin > Deploys

[Path]
PathExists=$FORCE_FILE

[Install]
WantedBy=multi-user.target"
  svc="[Unit]
Description=Force deploy (Admin > Deploys)

[Service]
Type=oneshot
ExecStart=/usr/local/bin/summit-deploy force-request
TimeoutStartSec=3h"
  [ "$(cat "$dir/$WATCH_UNIT.path" 2>/dev/null)" = "$path" ] || { echo "$path" > "$dir/$WATCH_UNIT.path"; changed=1; }
  [ "$(cat "$dir/$WATCH_UNIT.service" 2>/dev/null)" = "$svc" ] || { echo "$svc" > "$dir/$WATCH_UNIT.service"; changed=1; }
  if [ "$changed" = 1 ]; then
    systemctl daemon-reload && systemctl enable --now "$WATCH_UNIT.path" >/dev/null 2>&1 \
      && log "force: installed the $WATCH_UNIT watcher" || { log "force: could not start the $WATCH_UNIT watcher"; return 0; }
  fi
  systemctl is-active --quiet "$WATCH_UNIT.path" && date +%s > "$STATUS_DIR/force-ready" && chmod 644 "$STATUS_DIR/force-ready"
  return 0
}

status() {
  echo "live web slot: $(active_color || echo none)  release: $(cat "$HOME_DIR/web.release" 2>/dev/null || echo -)"
  echo "bot release:   $(cat "$HOME_DIR/bot.release" 2>/dev/null || echo -)"
  echo "previous web:  $(cat "$HOME_DIR/web.previous" 2>/dev/null || echo -)"
  echo "canary:        $(cat "$HOME_DIR/canary.release" 2>/dev/null || echo -) $(canary_percent)%"
  docker ps --filter name=summit- --format 'table {{.Names}}\t{{.Status}}\t{{.Label "summit.release"}}'
}

SYSTEMD_UNITS="summit-web summit-web-priority summit-web-search summit-mcp summit-bot"

cutover() {
  local tag="$1"
  command -v docker >/dev/null || die "install Docker first (see deploy/README.md)"
  ensure_dirs
  pull "$tag"
  unpack_release "$tag"
  check_bot "$tag"
  # Keep the pre-cutover nginx config, fresh each try (not one we generated)
  if [ -f "$NGINX_SITE" ] && ! grep -q 'generated by summit-deploy' "$NGINX_SITE"; then
    cp "$NGINX_SITE" "$NGINX_SITE.systemd"
  fi
  log "cutover: stopping systemd services"
  for u in $SYSTEMD_UNITS; do systemctl stop "$u" 2>/dev/null || true; done
  # A subshell with its own "set -e": inside "if ! ..." bash ignores set -e,
  # so a failed start would carry on and never reach the fallback.
  local rc=0
  set +e
  ( set -e; deploy_web "$tag"; deploy_bot "$tag" )
  rc=$?
  set -e
  if [ "$rc" -ne 0 ]; then
    log "cutover failed; going back to systemd"; uncutover; exit 1
  fi
  for u in $SYSTEMD_UNITS; do systemctl disable "$u" 2>/dev/null || true; done
  log "cutover: done. Undo with: summit-deploy uncutover"
}

uncutover() {
  log "uncutover: stopping containers, starting systemd services"
  docker rm -f summit-web-blue summit-web-green summit-priority-blue summit-priority-green \
    summit-search summit-mcp summit-bot >/dev/null 2>&1 || true
  [ -f "$NGINX_SITE.systemd" ] && cp "$NGINX_SITE.systemd" "$NGINX_SITE"
  for u in $SYSTEMD_UNITS; do systemctl enable "$u" 2>/dev/null || true; systemctl start "$u" || true; done
  nginx -t && nginx -s reload
  rm -f "$RUN/active"
  log "uncutover: done"
}

mkdir -p "$HOME_DIR"
cmd="${1:-status}"; shift || true
case "$cmd" in
  web|bot|all|rollback|canary|auto|cutover)
    take_lock || die "another deploy is still running"
    install_force_watcher ;;
  uncutover)
    take_lock || die "another deploy is still running" ;;
esac
case "$cmd" in
  force-request) force_request ;;
  web)       deploy_begin web "${1:?tag}"; deploy_web "$1" ;;
  bot)       deploy_bot "${1:?tag}" ;;
  all)       deploy_begin web "${1:?tag}"; deploy_web "$1"; deploy_bot "$1" ;;
  rollback)  deploy_begin rollback "$(cat "$HOME_DIR/web.previous" 2>/dev/null || echo -)"; rollback ;;
  canary)    CANARY_PLAN="${2:-5 20 50}"; CANARY_MINUTES="${3:-10}"
             deploy_begin canary "${1:?tag}"; canary_web "$1" "$CANARY_PLAN" "$CANARY_MINUTES" ;;
  auto)      auto_deploy "${1:?tag}" "${2:-5 20 50}" "${3:-10}" ;;
  status)    status ;;
  cutover)   cutover "${1:?tag}" ;;
  uncutover) uncutover ;;
  *) sed -n '2,16p' "$0"; exit 2 ;;
esac
