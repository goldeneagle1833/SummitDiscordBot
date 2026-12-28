#!/usr/bin/env bash
# Container entrypoint: point the image's run-time data paths at the server's
# state folder, then run the container's command.
#
#   SUMMIT_STATE_DIR      state folder inside the container (default /state)
#   SUMMIT_SYNC_TRACKED   1 = copy the image's git files into "mixed" folders
#                         (set on the main web container only, so several
#                         containers starting together don't all copy)
set -euo pipefail

STATE="${SUMMIT_STATE_DIR:-/state}"
APP=/app
MANIFEST="$APP/deploy/state-paths.txt"

if [ ! -d "$STATE" ]; then
  echo "link-state: $STATE is not mounted; running with the image's own files" >&2
  exec "$@"
fi

while read -r kind rel _; do
  case "$kind" in ''|'#'*) continue ;; esac
  src="$APP/$rel"
  dst="$STATE/$rel"
  case "$kind" in
    file)
      mkdir -p "$(dirname "$dst")" "$(dirname "$src")"
      rm -rf "$src"
      ln -s "$dst" "$src"
      ;;
    dir)
      mkdir -p "$dst" "$(dirname "$src")"
      rm -rf "$src"
      ln -s "$dst" "$src"
      ;;
    mixed)
      mkdir -p "$dst" "$(dirname "$src")"
      if [ "${SUMMIT_SYNC_TRACKED:-0}" = "1" ] && [ -d "$src" ] && [ ! -L "$src" ]; then
        cp -a "$src/." "$dst/"
      fi
      rm -rf "$src"
      ln -s "$dst" "$src"
      ;;
    *)
      echo "link-state: unknown kind '$kind' for $rel" >&2
      exit 1
      ;;
  esac
done < "$MANIFEST"

exec "$@"
