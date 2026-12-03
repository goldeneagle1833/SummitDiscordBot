"""
Gunicorn configuration for the site search pool.

A third, tiny gunicorn instance that serves only /api/search* (the site-wide
search box and the "plays like" deck finder), routed here by nginx. It runs one
worker and its systemd unit (summit-web-search.service) caps its memory and
gives it the lowest CPU priority, so a burst of searches can never slow the
bot's pairing or the main site. If it is down, nginx falls back to the main
pool.

Like the matchmaking pool it skips the main pool's cache warming and Meta
Report scheduler; the search index is built on the first search and refreshed
hourly.
"""

from gunicorn_config import worker_abort, worker_exit  # noqa: F401  (gunicorn hooks)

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
