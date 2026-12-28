#!/usr/bin/env bash
# Run in CI before `docker build`: the image has no .git folder, so save the
# git facts the app reads at run time into the build context.
#   GIT_LOG.txt   recent first-parent history (/new-features "Recent updates",
#                 Admin > Deploys "What changed")
#   GIT_TAGS.txt  "<version tag> <commit sha>" (Admin > Deploys "What changed")
#   GIT_CHANGED.txt frontend files each commit changed (Admin > Deploys links
#                 each change to the site page it touched)
#   GIT_FILES.txt tracked files (what @Summit Bot may answer questions from)
# Needs a checkout with ~30 days of history (fetch-depth in the workflow).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
git log HEAD --first-parent --since="30 days ago" \
  --format=%H%x1f%cI%x1f%s%x1f%b%x1e > GIT_LOG.txt
git log HEAD --first-parent --since="30 days ago" \
  --format=%x1e%H --name-only -- web-app/frontend/src > GIT_CHANGED.txt
git fetch -q --tags --force origin 2>/dev/null || true
git for-each-ref 'refs/tags/v*' --format='%(refname:short) %(*objectname)%(objectname)' \
  | awk '{print $1, substr($2, 1, 40)}' > GIT_TAGS.txt
git ls-files > GIT_FILES.txt
echo "wrote GIT_LOG.txt ($(grep -c $'\x1e' GIT_LOG.txt || true) commits), GIT_TAGS.txt ($(wc -l < GIT_TAGS.txt) tags) and GIT_FILES.txt ($(wc -l < GIT_FILES.txt) files)"
