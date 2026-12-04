"""
Gunicorn configuration for the site search pool.

A third, tiny gunicorn instance that serves only /api/search* (the site-wide
search box and the "plays like" deck finder), routed here by nginx. It runs one
worker and its systemd unit (summit-web-search.service) caps its memory and
gives it the lowest CPU priority, so a burst of searches can never slow the
bot's pairing or the main site. If it is down, nginx falls back to the main
pool.

Like the matchmaking pool it skips the main pool's cache warming and Meta
Report scheduler. Instead it warms only the search caches (deck index, player
data, names) in the background as soon as the worker starts, so the first
visitor after a deploy or worker recycle doesn't wait for them; after that they
refresh in the background too.
"""

from gunicorn_config import worker_abort, worker_exit  # noqa: F401  (gunicorn hooks)



def post_worker_init(worker):
    import threading

    def warm():
        import time
        started = time.time()
        try:
            from services.search_warm import warm_search_caches
            warm_search_caches()
            worker.log.info("search caches warmed in %.1fs", time.time() - started)
        except Exception:
            worker.log.exception("search cache warm-up failed")

    threading.Thread(target=warm, name="search-warm", daemon=True).start()


bind = "unix:/tmp/summit-web-search.sock"
backlog = 256
workers = 1
worker_class = "gthread"
threads = 4
timeout = 60
keepalive = 5

# Recycle now and then so memory never ratchets up over weeks.
max_requests = 5000
max_requests_jitter = 500

errorlog = "/var/log/summit-web/search-error.log"
accesslog = "/var/log/summit-web/search-access.log"
loglevel = "info"
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s %(M)sms "%(f)s" "%(a)s" rid=%({x-request-id}o)s'

proc_name = "summit-web-search"
daemon = False
pidfile = "/tmp/summit-web-search.pid"
umask = 0
