# Release images and blue/green deploys

Plain-English version: every merge builds one **release image** in GitHub
(the site, the bot and the MCP server, all from the same commit). Deploying
starts the new release **next to** the live one, waits until it passes its
health check, then switches traffic over. Requests already in progress finish
on the old copy, so nobody sees an error. A release that never gets healthy is
thrown away and the live site is never touched.

Nothing here changes production until the one-time cutover below. Until then
the old "Deploy Web App" / "Deploy Discord Bot" workflows keep working as
before. After the cutover they see `/srv/summit/run/active` and skip
themselves, so they can never restart the old systemd services by accident.

## Pieces

| File | What it does |
|---|---|
| `deploy/Dockerfile` | Builds the image: React site (Node 20), then Python 3.11 with three venvs (`/opt/venv/web`, `bot`, `mcp`). Runs `selftest.sh` so a broken image never gets pushed. |
| `deploy/state-paths.txt` | Every path the app **writes** at run time (databases, `.env`, `config.py`, uploads, imported Top 8 files, logs). |
| `deploy/link-state.sh` | Container entrypoint: links those paths from the image into the server's state folder. |
| `deploy/summit-deploy.sh` | Runs on the server: `web`, `bot`, `all`, `rollback`, `status`, `cutover`, `uncutover`. |
| `deploy/write-git-facts.sh` | CI step: saves `git log` / `git ls-files` into the image (there is no `.git` inside). |
| `.github/workflows/build-image.yml` | "Build Release Image": on every merge, push `ghcr.io/goldeneagle1833/summit-app:sha-<commit>`. |
| `.github/workflows/deploy-release.yml` | "Deploy Release": runs after each build (or by hand), runs `summit-deploy` over SSH. |
| `.github/workflows/cleanup-images.yml` | Weekly: deletes registry images beyond the newest 20. |

## Version numbers

Every build on main gets a version like **v1.20261228**: `v` + major number
(`deploy/MAJOR`, bump it by hand for a big change) + the date in Eastern time.
A second release the same day is **v1.20261228.2**, then `.3`, and so on. The
build tags the git commit with it (so GitHub shows which commit each version
is) and tags the image with it as well as `sha-xxxxxxx`. Deploy Release and
`summit-deploy` take either. The site's `/api/health` reports it as `version`.

## Where images are stored

- **GitHub container registry** (`ghcr.io/goldeneagle1833/summit-app`), tags per
  build: the version (`v1.20261228`), `sha-xxxxxxx` and `main` for the newest. An image is ~1.2 GB
  but built in layers: a code-only change adds just the small code layer; the
  Python/Node package layers are reused. "Clean Up Old Release Images" runs
  weekly and keeps the newest 20.
- **The server** keeps the images of the last 5 releases it ran (instant
  rollback, no download) and deletes older ones after each deploy, plus the
  static files of those releases in `/srv/summit/releases`.

## Where things live on the server

```
/root/Summit/SummitDiscordBot   state folder (unchanged!) - databases, .env, config.py,
                                uploads, Top 8 files. Mounted at /state in every container.
/srv/summit/run/blue|green      gunicorn sockets for each slot
/srv/summit/run/active          symlink -> blue or green (nginx + bot + MCP use this)
/srv/summit/run/search          search pool socket
/srv/summit/releases/<tag>      React build + static files copied out of each image
/srv/summit/current             symlink -> releases/<live tag> (nginx serves from here)
/srv/summit/cache/web           shared /tmp/summit-web-cache for every web container
/srv/summit/deploy.log          every deploy step, with times
```

Because the state folder stays where it is, nothing is copied or moved at the
cutover, and the read-only scripts Bruce runs against the databases keep
working with the same paths.

## Containers

| Container | Command | Notes |
|---|---|---|
| `summit-web-blue` / `-green` | gunicorn `gunicorn_config.py` | Main site pool. Two slots for the switch. |
| `summit-priority-blue` / `-green` | gunicorn `gunicorn_priority_config.py` | LFG/PSO pool. nginx falls back to the main pool while it restarts. |
| `summit-search` | gunicorn `gunicorn_search_config.py` | Capped at 400 MB / half a CPU, lowest priority, like the systemd unit. |
| `summit-mcp` | `python -m mcp_server.server` | 300 MB / half a CPU, like the systemd unit. |
| `summit-bot` | `python main.py` | Only one at a time (one Discord token). |

All use host networking (same addresses as today), `--restart unless-stopped`
(they come back after a reboot) and `--init` (so `docker stop` is graceful).
Logs go to journald: `journalctl CONTAINER_NAME=summit-bot -n 50`, or
`docker logs summit-bot`.

## What a site deploy does

1. Pull the image (the live site keeps running).
2. Copy its React build and static files to `/srv/summit/releases/<tag>`.
3. Start the main pool in the idle slot (say green) and call `/api/health` on
   its socket until it passes three times in a row (up to 4 minutes).
   - Never healthy: green is removed, the deploy fails, blue was never touched.
4. Flip `/srv/summit/current` and `/srv/summit/run/active` to the new release.
   nginx follows the links on every new connection; no reload is needed.
5. Stop blue gracefully (in-flight requests finish), start green's LFG pool,
   restart the search pool and MCP server.

Tested in a sandbox with six loops hammering nginx: 8,433 requests during a
switch, 16,806 during a deploy of a broken release, 5,445 during a rollback.
Every one returned 200.

**Rollback** (`summit-deploy rollback` or Deploy Release > rollback) is the
same switch back to the previous release. The image is already on the
server, so it takes about 10 seconds.

## Canary: give the new release to a few visitors first

`Deploy Release` → target **canary** starts the release next to the live one,
then gives it a growing share of visitors: 5%, 20%, 50% (field
`canary_steps`), watching each step for 10 minutes (`canary_minutes`), then
everyone. Each visitor is placed by IP address + browser, so they stay on one
version for the whole rollout.

**Admins and owners go first:** the web app gives a signed-in admin (the
`ADMIN_IDS` list) the cookie `summit_early`, and nginx sends that browser to the
new release from the first step. The cookie grants no access. The first release
with this code has to be live, and you have to have loaded the site once while
signed in, before it works on that browser.

**Watching it:** Admin > Deploys shows the step, the share of visitors, requests,
errors and speed for new vs live, and the last 30 deploys. It reads
`/srv/summit/status/`, written by summit-deploy.

After each step it compares the new release with the live one, on the
visitors each served (`/var/log/nginx/summit-slots.log`). It stops the rollout,
puts everyone back on the live release and stops the new one when:

- more than 2% of its requests fail with a server error and that's over twice the live rate,
- or its slowest 5% of requests are over 3× slower than live (plus 1 s),
- or most of its requests fail, however few there were,
- or it stops answering its health check (checked every 5 s; visitors it
  can't answer are passed to the live release meanwhile),
- or the deploy is cancelled.

**Database changes:** old and new code share the same databases during a
canary. So canary first compares every `CREATE/ALTER/DROP/RENAME` statement in
the live release's code with the new one and **refuses** if anything changed.
Use **web** (the normal all-at-once switchover) for those releases.

Small traffic means 5% is only a few hundred requests an hour: enough to catch
a crash or a broken page, not a rare bug. Nothing else can deploy the site while a
canary runs. The bot can't be canaried (one Discord token).

## Force deploy (button on Admin > Deploys)

For when you can't wait for a merge, for example after changing the server's
`.env`:

- **While a canary rolls out** the button is "Put it live for everyone now": the
  canary checks for it every 5 seconds, skips its remaining steps and switches
  everyone to the new release.
- **Otherwise** it is "Force deploy now": the site is deployed all at once (the
  usual blue/green switch, no dropped requests), and the bot is restarted too if
  that box is ticked. It deploys the release whose deploy just failed or was
  stopped if that one is newer than live, else the live release again (fresh
  processes read `.env` again). Only releases already on the server; nothing is
  built or downloaded.

How it works: the web app writes `deploy-requests/force` in the state folder.
The `summit-deploy-force.path` systemd unit (installed and refreshed by every
deploy) sees it and runs `summit-deploy force-request`. `summit-deploy` takes a
lock (`/srv/summit/deploy.lock`), so a forced deploy and one from GitHub never
run at the same time. Deploys show "forced by <admin>" and the admin audit log
gets a `web_force_deploy` row.

## The bot

Two bots can't run on one token, so the bot doesn't overlap: the image is
pulled first, then the old bot is stopped and the new one started (a few
seconds plus Discord login). The LFG queue is saved on stop and loaded on
start so players stay queued (separate PR). If the new bot doesn't stay up for
15 seconds the deploy says so; `summit-deploy bot <previous tag>` puts the old
one back.

## Rules for new code

- **A new database, upload folder or other file the app writes must be added
  to `deploy/state-paths.txt`.** Otherwise each container gets its own copy
  and it is lost on the next deploy. `web-app/tests/test_state_paths.py`
  fails the PR for a `*.db` name that isn't listed.
- Database migrations must work while the previous release is still running
  for a minute (add columns/tables; don't rename or drop in the same release).
- The site's web database paths are passed as `*_DB_PATH` environment
  variables pointing straight at `/state/...` (see `WEB_ENV` in
  `summit-deploy.sh`), so lock files next to them are shared by every
  container. A new web database setting should get one too.

## What a merge does

"Build Release Image" builds, then "Deploy Release" starts by itself with
target **auto**:

- Site: canary (5%, 20%, 50%, then everyone, 10 minutes each, about 30
  minutes). Watch it on Admin > Deploys. If the release changes a database
  statement, the site switches all at once instead.
- Bot: restarted after the site, only if something in `discord-bot/` changed.
- If the canary is stopped, everyone stays on the old release and the bot is
  not touched.
- A merge during a rollout waits its turn; with several waiting, only the
  newest is deployed.

To stop a rollout, cancel the run. To undo a finished one, run Deploy Release
with target **rollback** (the next merge deploys again).

## One-time cutover (~1-2 minutes of downtime, all from GitHub)

Nothing to type on the server. Pick a quiet time (early morning ET).

1. Check there's room for images: the server needs ~5 GB free (`df -h /`).
2. Merge this PR and wait for "Build Release Image" to finish; its summary
   shows the version (e.g. `v1.20261228`).
3. Actions > **Deploy Release** > Run workflow: target **cutover**, tag = that
   version. It installs Docker if it isn't there, stops the systemd services,
   starts the containers, writes the nginx config and disables the systemd
   services. If the new site never gets healthy, or the bot doesn't stay up,
   it puts the systemd services back by itself.
   Before stopping anything it loads the bot with the server's real config, so
   a config problem ends the run with no downtime.
4. Check the site, a queue join, and the bot. If anything is wrong: Deploy
   Release with target **uncutover** (back to the systemd services and the old
   nginx config).
5. After the cutover every merge deploys itself (below).

Doing it by hand over SSH instead: install Docker
(`curl -fsSL https://get.docker.com | sh`), `docker login ghcr.io` with a
token that can read packages, copy the script out of the image
(`docker run --rm --entrypoint cat ghcr.io/goldeneagle1833/summit-app:<version> /app/deploy/summit-deploy.sh > /usr/local/bin/summit-deploy && chmod +x /usr/local/bin/summit-deploy`),
then `summit-deploy cutover <version>`.

### Things that change after the cutover

- Host cron jobs and scripts that use the old venvs in
  `/root/Summit/SummitDiscordBot/*/venv` would run the **old** code. Run app
  scripts through the image instead, e.g.
  `docker exec summit-web-$(readlink /srv/summit/run/active) /opt/venv/web/bin/python scripts/<script>.py`.
- An Event import running when a site deploy stops the old slot is stopped,
  as it is today on every deploy. Its job files are shared between slots, so
  re-running it picks up the decks already fetched.
- Memory: during the ~1 minute overlap, two main pools run at once. Watch
  `free -m` on the first few deploys; the 2 GB extra swap from Dec 8 covers
  the peak. If it gets tight, the switch can be done with the LFG pool
  stopped first.
