#!/usr/bin/env bash
# Prints the version for the commit being built: v<MAJOR>.<YYYYMMDD>, by the
# date in Eastern time. The first release of a day is v1.20261228; more
# releases the same day get .2, .3, ... (v1.20261228.2). A commit that already
# has a version tag (a re-run) keeps it. MAJOR comes from deploy/MAJOR; bump
# it by hand for a big change.
# Needs the repo's tags (the workflow fetches them).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
git fetch -q --tags --force origin 2>/dev/null || true
major="$(tr -d '[:space:]' < deploy/MAJOR)"
day="${SUMMIT_VERSION_DAY:-$(TZ=America/New_York date +%Y%m%d)}"

existing="$(git tag --points-at HEAD -l "v$major.$day" "v$major.$day.*" | head -n 1)"
if [ -n "$existing" ]; then echo "$existing"; exit 0; fi

count="$(git tag -l "v$major.$day" "v$major.$day.*" | wc -l | tr -d ' ')"
if [ "$count" -eq 0 ]; then
  echo "v$major.$day"
else
  echo "v$major.$day.$((count + 1))"
fi
