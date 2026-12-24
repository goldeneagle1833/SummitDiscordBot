#!/usr/bin/env bash
# summit-deploy: run release images on the production server and switch to a
# new release with no dropped requests. See deploy/README.md.
#
#   summit-deploy web <tag>     new site release (blue/green switch)
#   summit-deploy bot <tag>     new bot release (save queue, stop old, start new)
#   summit-deploy all <tag>     web, then bot
#   summit-deploy rollback      put the previous site release back
#   summit-deploy status        what is running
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
LOG="$HOME_DIR/deploy.log"

log() { echo "[$(date -u +%FT%TZ)] $*" | tee -a "$LOG" >&2; }
die() { log "ERROR: $*"; exit 1; }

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
    -v "$RUN:$RUN"
    -v "$HOME_DIR/cache/web:/tmp/summit-web-cache"
    -v "$HOME_DIR/cache/event-jobs:/tmp/summit_event_jobs"
    -v /var/log/summit-web:/var/log/summit-web
    -e SUMMIT_STATE_DIR=/state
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
    "$HOME_DIR/cache/web" "$HOME_DIR/cache/event-jobs" /var/log/summit-web
  chmod 755 "$HOME_DIR" "$RUN" "$RUN/blue" "$RUN/green" "$RUN/search"
}

pull() {
  local img; img="$(image "$1")"
  if ! docker image inspect "$img" >/dev/null 2>&1; then
    log "pulling $img"
    docker pull -q "$img" >/dev/null
  fi
}

# Copy the release's static files out of the image for nginx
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
write_nginx() {
  local tag="$1" tmp
  tmp="$(mktemp)"
  docker run --rm --entrypoint cat "$(image "$tag")" /app/web-app/nginx/summit-web-cloudflare.conf \
    | sed -e "s#unix:/tmp/summit-web.sock#unix:$RUN/active/web.sock#g" \
          -e "s#unix:/tmp/summit-web-priority.sock#unix:$RUN/active/priority.sock#g" \
          -e "s#unix:/tmp/summit-web-search.sock#unix:$RUN/search/search.sock#g" \
          -e "s#/root/Summit/SummitDiscordBot/web-app/frontend/dist#$HOME_DIR/current/dist#g" \
          -e "s#/root/Summit/SummitDiscordBot/web-app/static/#$HOME_DIR/current/static/#g" \
          -e "s#/root/Summit/SummitDiscordBot/web-app/templates/avatar_imgs/#$HOME_DIR/current/avatar_imgs/#g" \
          -e "s#/root/Summit/SummitDiscordBot/web-app/card_images/#$STATE/web-app/card_images/#g" \
          -e "${SUMMIT_NGINX_SED:-}" \
    > "$tmp"
  if ! cmp -s "$tmp" "$NGINX_SITE" 2>/dev/null; then
    [ -f "$NGINX_SITE" ] && cp "$NGINX_SITE" "$NGINX_SITE.bak"
    cp "$tmp" "$NGINX_SITE"
    if nginx -t 2>/dev/null; then
      nginx -s reload
      log "nginx config updated and reloaded"
    else
      [ -f "$NGINX_SITE.bak" ] && cp "$NGINX_SITE.bak" "$NGINX_SITE"
      rm -f "$tmp"
      die "new nginx config failed nginx -t; kept the old one"
    fi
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

deploy_web() {
  local tag="$1" live new
  ensure_dirs
  pull "$tag"
  unpack_release "$tag"
  live="$(active_color)"; live="${live:-blue}"
  new="$(other "$live")"
  exists "summit-web-$live" || new="$live"   # first deploy: nothing live yet
  log "web: starting $tag in $new (live: $(exists "summit-web-$live" && echo "$live" || echo none))"

  start_web_slot "$new" "$tag"
  if ! wait_healthy "$RUN/$new/web.sock" "summit-web-$new"; then
    docker rm -f "summit-web-$new" >/dev/null 2>&1 || true
    die "web: $tag never got healthy; the live site was not touched"
  fi

  # Remember where we were, for rollback
  [ -L "$HOME_DIR/current" ] && flip "$HOME_DIR/previous" "$(readlink "$HOME_DIR/current")"
  flip "$HOME_DIR/current" "releases/$(rel "$tag")"
  flip "$RUN/active" "$new"
  write_nginx "$tag"
  touch "$STATE/.last-deploy"
  log "web: switched to $new ($tag)"

  if [ "$new" != "$live" ]; then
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

deploy_bot() {
  local tag="$1" img
  ensure_dirs
  pull "$tag"
  img="$(image "$tag")"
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

status() {
  echo "live web slot: $(active_color || echo none)  release: $(cat "$HOME_DIR/web.release" 2>/dev/null || echo -)"
  echo "bot release:   $(cat "$HOME_DIR/bot.release" 2>/dev/null || echo -)"
  echo "previous web:  $(cat "$HOME_DIR/web.previous" 2>/dev/null || echo -)"
  docker ps --filter name=summit- --format 'table {{.Names}}\t{{.Status}}\t{{.Label "summit.release"}}'
}

SYSTEMD_UNITS="summit-web summit-web-priority summit-web-search summit-mcp summit-bot"

cutover() {
  local tag="$1"
  command -v docker >/dev/null || die "install Docker first (see deploy/README.md)"
  ensure_dirs
  pull "$tag"
  unpack_release "$tag"
  [ -f "$NGINX_SITE" ] && cp -n "$NGINX_SITE" "$NGINX_SITE.systemd"
  log "cutover: stopping systemd services"
  for u in $SYSTEMD_UNITS; do systemctl stop "$u" 2>/dev/null || true; done
  if ! deploy_web "$tag"; then
    log "cutover failed; going back to systemd"; uncutover; exit 1
  fi
  deploy_bot "$tag"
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
  web)       deploy_web "${1:?tag}" ;;
  bot)       deploy_bot "${1:?tag}" ;;
  all)       deploy_web "${1:?tag}"; deploy_bot "$1" ;;
  rollback)  rollback ;;
  status)    status ;;
  cutover)   cutover "${1:?tag}" ;;
  uncutover) uncutover ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
