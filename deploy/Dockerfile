# syntax=docker/dockerfile:1.7
#
# One image for the whole app (web pools, bot, MCP server). Each container
# runs a different command from the same release, so the bot and the site can
# never be on different versions of the shared code. See deploy/README.md.

# --- React site -------------------------------------------------------------
FROM node:20-bookworm-slim AS frontend
WORKDIR /src/web-app/frontend
COPY web-app/frontend/package.json web-app/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web-app/frontend/ ./
RUN npm run build

# --- Python app -------------------------------------------------------------
FROM python:3.11-slim-bookworm AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MALLOC_ARENA_MAX=2

# Dependencies first so a code-only change reuses these layers.
COPY web-app/requirements.txt /tmp/req/web.txt
COPY discord-bot/requirements.txt /tmp/req/bot.txt
COPY web-app/mcp_server/requirements.txt /tmp/req/mcp.txt
RUN python -m venv /opt/venv/web && /opt/venv/web/bin/pip install --no-cache-dir -r /tmp/req/web.txt
RUN python -m venv /opt/venv/bot && /opt/venv/bot/bin/pip install --no-cache-dir -r /tmp/req/bot.txt
RUN python -m venv /opt/venv/mcp && /opt/venv/mcp/bin/pip install --no-cache-dir -r /tmp/req/mcp.txt

WORKDIR /app
COPY . /app
COPY --from=frontend /src/web-app/frontend/dist /app/web-app/frontend/dist

# Release id + the git facts the app reads at run time (there is no .git in
# the image): the version string, /new-features "Recent updates", and the
# file list @Summit Bot may answer from. CI writes these into the context.
ARG GIT_SHA=dev
ENV SUMMIT_RELEASE=${GIT_SHA}
RUN echo "${GIT_SHA}" > /app/RELEASE \
 && chmod +x /app/deploy/*.sh \
 && /app/deploy/selftest.sh

# Containers run with `docker run --init`, so signals reach gunicorn / the bot
# and a stop is graceful (see deploy/summit-deploy.sh).
ENTRYPOINT ["/app/deploy/link-state.sh"]
CMD ["/opt/venv/web/bin/gunicorn", "--chdir", "/app/web-app", "--config", "/app/web-app/gunicorn_config.py", "app:app"]
