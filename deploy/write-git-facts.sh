#!/usr/bin/env bash
# Run in CI before `docker build`: the image has no .git folder, so save the
# git facts the app reads at run time into the build context.
#   GIT_LOG.txt   recent first-parent history (/new-features "Recent updates")
#   GIT_FILES.txt tracked files (what @Summit Bot may answer questions from)
# Needs a checkout with ~30 days of history (fetch-depth in the workflow).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
git log HEAD --first-parent --since="30 days ago" \
  --format=%H%x1f%cI%x1f%s%x1f%b%x1e > GIT_LOG.txt
git ls-files > GIT_FILES.txt
echo "wrote GIT_LOG.txt ($(grep -c $'\x1e' GIT_LOG.txt || true) commits) and GIT_FILES.txt ($(wc -l < GIT_FILES.txt) files)"
