---
name: security-check
description: Run a Summit-specific security review of current changes, a PR, or a part of the code (logins, admin rights, site gate, Stripe store, partner/PSO APIs, privacy rules). Use when asked for a security review or check, and before opening a PR that touches web-app/routes/, utils/auth*.py, utils/site_gate.py, utils/store_auth.py, the store, OAuth, or moderation.
argument-hint: "[nothing = this branch's changes | PR number | path or area, e.g. store]"
---

# Security check

Target: $ARGUMENTS

This uses the repo's `security-reviewer` agent (`.claude/agents/security-reviewer.md`), which holds the rules taken from this codebase. This skill decides what to review, hands it over, then checks and reports the findings. Do not change any code during the review.

## 1. Work out what to review

- **Nothing given**: the current branch's changes. Run `git fetch origin main` if needed, then `git diff --stat origin/main...HEAD` plus uncommitted changes (`git status --short`). If there are no changes, say so and ask which area to review.
- **A PR number**: `gh api repos/goldeneagle1833/SummitDiscordBot/pulls/<n>/files --paginate --jq '.[].filename'` for the file list, and review the PR's head branch (fetch it with `git fetch origin pull/<n>/head:pr-<n>` and diff against `origin/main`).
- **A path or area name**: review that code as it is now, not a diff. Map common names:
  - `store` → `web-app/routes/api/store.py`, `web-app/repositories/store.py`, `web-app/services/store*.py`, `web-app/utils/store_auth.py`
  - `auth` / `login` → `web-app/routes/auth.py`, `web-app/routes/mcp_oauth.py`, `web-app/utils/auth.py`, `web-app/utils/api_auth.py`
  - `gate` → `web-app/utils/site_gate.py`, `web-app/frontend/src/api/siteSession.js`, `web-app/frontend/src/api/client.js`
  - `partner` / `pso` → `web-app/routes/api/partner_*.py`, `web-app/routes/api/match_reporting.py`, `web-app/routes/api/matchmaking.py`
  - `mod` / `admin` → `web-app/routes/api/mod_tools.py`, `web-app/routes/api/admin.py`, block-list and report routes
  - `mcp` → `web-app/routes/api/mcp_account.py`, `web-app/routes/mcp_oauth.py` and `web-app/mcp_server/`
  - `whole site` → do each area above in turn, one agent run per area, and merge the results.

Skip files that can't carry risk (images, lockfiles, plain docs) and say you skipped them.

## 2. Hand it to the security-reviewer agent

Start the `security-reviewer` agent with: the list of files or the diff range, what the change is meant to do (from the PR description, commit messages or the user), and any area you want it to look at hardest. For a big area, run one agent per area in parallel.

## 3. Check what comes back

The agent can be wrong. For each finding, open the code at the `file:line` it gives and confirm it is real before you report it:
- Is the route actually reachable that way? (Remember the site gate: every `/api/*` call needs an API key or the site token, except `EXEMPT_ENDPOINTS`.)
- Is there already a check somewhere else (decorator, service, repository) that stops it?
Drop anything you can't confirm, or list it separately as "unconfirmed".

Also run the existing guard tests when routes changed:

```bash
cd web-app && python -m pytest tests/test_endpoint_auth.py tests/test_site_gate.py -q
```

## 4. Report

Keep it short and plain (Bruce often reads on his phone):

1. One line verdict: "No problems found" or "N problems found (X high)".
2. Each confirmed finding, most serious first: severity, `file:line`, what someone could do with it, the smallest fix.
3. Unconfirmed findings, if any, in one short list.
4. One line on what was checked.

Never print secrets (keys, tokens, the server's address, customer details) in the report, even if you find them in code; say where they are instead.

Don't fix anything unless the user asks. If they ask, fix in a branch with a test that fails before the fix, and re-run this check on the fix.
