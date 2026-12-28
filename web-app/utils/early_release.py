"""Admins see a new release first during a canary rollout.

nginx decides per visitor which release serves them (deploy/summit-deploy.sh,
canary). It can't read our session, so we mark admin logins with the cookie
``summit_early=1``; while a canary runs, nginx sends those browsers to the new
release from the first step. The cookie only picks which release answers: it
grants no access (every admin check still reads the session), so it doesn't
matter if someone sets it by hand.
"""

from flask import Flask, Response, request, session

import webapp_config

COOKIE = "summit_early"
MAX_AGE = 30 * 24 * 3600


def _session_is_admin() -> bool:
    user_id = session.get("user_id")
    if user_id is None:
        return False
    return str(user_id) in {str(a) for a in getattr(webapp_config, "ADMINS", [])}


def init_early_release(app: Flask) -> None:
    @app.after_request
    def _mark_admins(response: Response):
        # Only API and sign-in replies: touching the session elsewhere would add
        # "Vary: Cookie" to pages and images Cloudflare caches.
        if not request.path.startswith(("/api/", "/auth/")):
            return response
        has = request.cookies.get(COOKIE) == "1"
        if "user_id" not in session:
            return response  # logged out: leave it, so a logged-out admin still gets the new release
        admin = _session_is_admin()
        if admin and not has:
            response.set_cookie(
                COOKIE, "1", max_age=MAX_AGE, path="/", samesite="Lax",
                secure=request.is_secure or webapp_config.IS_PRODUCTION, httponly=True,
            )
        elif has and not admin:
            response.delete_cookie(COOKIE, path="/")
        return response
