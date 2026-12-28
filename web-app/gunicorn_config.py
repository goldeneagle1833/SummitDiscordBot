"""
Gunicorn configuration for Summit Web Application

Production WSGI server configuration for running the Flask app
behind nginx reverse proxy.
"""

import multiprocessing

# Server socket
bind = "unix:/tmp/summit-web.sock"
backlog = 2048

# Worker processes
# Each worker runs 4 threads, so up to 8 requests are served at once. With
# plain "sync" workers only 2 ran at a time: one slow page (Fun Stats took
# 4.5 s) made half the site queue behind it, and the home page's ~27 small
# calls waited in line. Threads share their worker's memory and caches, so
# this costs little RAM; the search pool has run this way since it started.
workers = 2
worker_class = "gthread"
threads = 4
worker_connections = 1000
timeout = 120
keepalive = 5

# Recycle each worker after a few thousand requests. Python rarely hands freed
# memory back to the OS, so a worker's RSS only ever ratchets up to the biggest
# request it has served; recycling resets it on our schedule instead of the
# OOM killer's. Jitter keeps both workers from restarting together.
# Was 2000: background polling used that up every 15-90 min, and each new
# worker spends 1-2 min rebuilding the deck corpus, which set off the
# 2026-12-08 slowdowns. 10000 is roughly every few hours.
max_requests = 10000
max_requests_jitter = 1000

# Logging
errorlog = "/var/log/summit-web/error.log"
accesslog = "/var/log/summit-web/access.log"
loglevel = "info"
# %(M)s = request duration in ms; %({x-request-id}o)s matches X-Request-ID / CF-Ray
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s %(M)sms "%(f)s" "%(a)s" rid=%({x-request-id}o)s'

# Process naming
proc_name = "summit-web"

# Server mechanics
daemon = False  # Systemd handles daemonization
pidfile = "/tmp/summit-web.pid"
umask = 0
user = None
group = None
tmp_upload_dir = None



# Hooks
def worker_abort(worker):
    """Runs when a worker exceeds `timeout` (SIGABRT). Log every thread's stack so we know what hung."""
    import sys
    import threading
    import traceback

    names = {t.ident: t.name for t in threading.enumerate()}
    lines = [f"Worker {worker.pid} timed out; thread dump:"]
    for thread_id, frame in sys._current_frames().items():
        lines.append(f"--- Thread {names.get(thread_id, thread_id)} ---")
        lines.extend(line.rstrip() for line in traceback.format_stack(frame))
    worker.log.critical("\n".join(lines))


def post_worker_init(worker):
    """Warm caches that are far too expensive to build on a request.

    Clustering the match archive against every tournament seed takes seconds.
    Building it here means the first visitor to the deck rec pages gets a warm
    snapshot rather than waiting for the build; it runs on a background thread
    so the worker starts serving immediately.
    """
    try:
        from routes.api.deck_recommendations import warm_deck_caches

        warm_deck_caches()
    except Exception as e:
        worker.log.warning("Could not warm deck rec caches: %s", e)
    try:
        from services.deck_archetypes import warm_cache

        warm_cache()
    except Exception as e:
        worker.log.warning("Could not warm deck archetype cache: %s", e)
    try:
        from routes.api.cards import warm_timeline_cache

        warm_timeline_cache()
    except Exception as e:
        worker.log.warning("Could not warm Elements timeline cache: %s", e)
    try:
        from routes.api.cards import warm_card_match_tally
        from routes.api.creator import warm_popular_cards

        warm_card_match_tally()
        warm_popular_cards()
    except Exception as e:
        worker.log.warning("Could not warm card stats caches: %s", e)
    try:
        from services.deck_guides import warm_key_cards

        warm_key_cards()
    except Exception as e:
        worker.log.warning("Could not warm Avatar guide card cache: %s", e)
    try:
        from app import app
        from routes.api.avatars import start_avatar_prewarm

        start_avatar_prewarm(app)
    except Exception as e:
        worker.log.warning("Could not start Avatar page pre-build: %s", e)
    try:
        from services.archetype_trends import warm_ranked_trends

        warm_ranked_trends()
    except Exception as e:
        worker.log.warning("Could not warm metagame chart cache: %s", e)
    try:
        from services.skill_match_estimate import start_refresher

        start_refresher()
    except Exception as e:
        worker.log.warning("Could not start the Skill matching wait estimate refresh: %s", e)
    try:
        from services.meta_report import start_scheduler

        start_scheduler()
    except Exception as e:
        worker.log.warning("Could not start the Meta Report scheduler: %s", e)
    try:
        from services.coaching_payouts import start_scheduler as start_coaching_payouts

        start_coaching_payouts()
    except Exception as e:
        worker.log.warning("Could not start the coaching payout scheduler: %s", e)
    try:
        from services.explorer_fees import start_scheduler as start_explorer_fees

        start_explorer_fees()
    except Exception as e:
        worker.log.warning("Could not start the Explorer fee reminders: %s", e)


def worker_exit(server, worker):
    """Persist in-memory request metrics before the worker process goes away."""
    try:
        from utils.monitoring import collector
        collector.flush()
    except Exception as e:  # never block shutdown on monitoring
        server.log.warning("Monitoring flush on worker exit failed: %s", e)


# SSL (handled by nginx)
# keyfile = None
# certfile = None
