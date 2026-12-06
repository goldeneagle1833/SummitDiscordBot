"""OAuth authentication routes for Discord and Google."""

import json
import logging
import secrets
from urllib.parse import urlencode, urlparse

import requests
from flask import Blueprint, redirect, url_for, session, request

from webapp_config import (
    DISCORD_CLIENT_ID,
    DISCORD_CLIENT_SECRET,
    DISCORD_REDIRECT_URI,
    DISCORD_GUILD_ID,
    CREATOR_ROLE_ID,
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    GOOGLE_REDIRECT_URI,
    FRONTEND_URL,
)
from repositories.user_profiles import UserProfileRepository

logger = logging.getLogger(__name__)

# Outbound OAuth calls run inside a sync gunicorn worker; never let them hang it
OAUTH_TIMEOUT_S = 15

auth_bp = Blueprint("auth", __name__)

# Allowed hosts for post-login redirects (prevent open redirect)
_PRODUCTION_HOSTS = {"sorcererssummit.com", "www.sorcererssummit.com"}
_DEV_HOSTS = {"localhost", "127.0.0.1"}
_is_dev = "localhost" in FRONTEND_URL or "127.0.0.1" in FRONTEND_URL
_ALLOWED_REDIRECT_HOSTS = _PRODUCTION_HOSTS | (_DEV_HOSTS if _is_dev else set())


def _safe_redirect_url(url):
    """Return url if it's a safe redirect target, else None."""
    if not url:
        return None
    parsed = urlparse(url)
    # Allow relative URLs (no host)
    if not parsed.netloc:
        return url
    # Allow known hosts (any port)
    host = parsed.hostname
    if host in _ALLOWED_REDIRECT_HOSTS:
        return url
    return None


def _get_post_login_redirect():
    """Get the redirect URL after login from session, falling back to the frontend."""
    next_url = _safe_redirect_url(session.pop("next_url", None))
    return next_url or FRONTEND_URL


def _validate_oauth_state() -> bool:
    """Validate the OAuth `state` parameter against the value stored in the session.

    Protects the OAuth callbacks against login CSRF: without this, an attacker
    could complete the code exchange in a victim's browser and silently log the
    victim into an attacker-controlled account. The stored state is single-use
    (popped regardless of outcome).
    """
    expected = session.pop("oauth_state", None)
    provided = request.args.get("state")
    if not expected or not provided:
        return False
    return secrets.compare_digest(expected, provided)


@auth_bp.route("/login")
def login():
    """Old login URL; the login page now lives in the React app at /login."""
    next_url = _safe_redirect_url(request.args.get("next"))
    if next_url:
        session["next_url"] = next_url
        return redirect("/login?" + urlencode({"next": next_url}))
    return redirect("/login")


@auth_bp.route("/discord")
def discord_login():
    """Redirect user to Discord OAuth authorization."""
    next_url = _safe_redirect_url(request.args.get("next"))
    if next_url:
        session["next_url"] = next_url
    if not DISCORD_CLIENT_ID:
        logger.error("DISCORD_CLIENT_ID not configured")
        return "OAuth not configured", 500

    # CSRF protection: bind this login attempt to the user's session
    state = secrets.token_urlsafe(32)
    session["oauth_state"] = state

    params = {
        "client_id": DISCORD_CLIENT_ID,
        "redirect_uri": DISCORD_REDIRECT_URI,
        "response_type": "code",
        "scope": "identify email guilds.members.read",
        "state": state,
    }
    auth_url = f"https://discord.com/api/oauth2/authorize?{urlencode(params)}"
    return redirect(auth_url)


@auth_bp.route("/discord/callback")
def discord_callback():
    """Handle Discord OAuth callback."""
    if not _validate_oauth_state():
        logger.warning("Discord OAuth callback with missing/invalid state parameter")
        return redirect(FRONTEND_URL)

    error = request.args.get("error")
    if error:
        logger.error(f"Discord OAuth error: {error}")
        return redirect(FRONTEND_URL)

    code = request.args.get("code")
    if not code:
        logger.error("No code received from Discord")
        return redirect(FRONTEND_URL)

    # Exchange code for access token
    token_url = "https://discord.com/api/oauth2/token"
    token_data = {
        "client_id": DISCORD_CLIENT_ID,
        "client_secret": DISCORD_CLIENT_SECRET,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": DISCORD_REDIRECT_URI,
    }

    try:
        token_response = requests.post(token_url, data=token_data, timeout=OAUTH_TIMEOUT_S)
        token_response.raise_for_status()
        tokens = token_response.json()
    except requests.RequestException as e:
        logger.error(f"Failed to get Discord token: {e}")
        return redirect(FRONTEND_URL)

    access_token = tokens.get("access_token")
    if not access_token:
        logger.error("No access token in Discord response")
        return redirect(FRONTEND_URL)

    # Get user info from Discord
    user_url = "https://discord.com/api/users/@me"
    headers = {"Authorization": f"Bearer {access_token}"}

    try:
        user_response = requests.get(user_url, headers=headers, timeout=OAUTH_TIMEOUT_S)
        user_response.raise_for_status()
        user_data = user_response.json()
    except requests.RequestException as e:
        logger.error(f"Failed to get Discord user info: {e}")
        return redirect(FRONTEND_URL)

    # Check guild membership and roles
    is_creator = False
    discord_roles = []
    if DISCORD_GUILD_ID and CREATOR_ROLE_ID:
        try:
            guild_url = f"https://discord.com/api/users/@me/guilds/{DISCORD_GUILD_ID}/member"
            member_response = requests.get(guild_url, headers=headers, timeout=OAUTH_TIMEOUT_S)
            if member_response.status_code == 200:
                member_data = member_response.json()
                member_roles = member_data.get("roles", [])
                is_creator = CREATOR_ROLE_ID in member_roles
                discord_roles = member_roles
        except requests.RequestException as e:
            logger.error(f"Failed to check guild roles: {e}")

    # Store user info in session (permanent = survives browser close)
    session.permanent = True
    session["user_id"] = int(user_data["id"])
    session["username"] = user_data["username"]
    session["avatar"] = user_data.get("avatar")
    session["auth_provider"] = "discord"
    session["is_creator"] = is_creator
    session["discord_roles"] = discord_roles

    # Save comprehensive user profile to database (non-blocking)
    try:
        profile_repo = UserProfileRepository()
        profile_repo.upsert_profile(
            user_id=str(session["user_id"]),
            display_name=session["username"],
            avatar=session["avatar"],
            provider="discord",
            email=user_data.get("email"),
            email_verified=user_data.get("verified"),
            discriminator=user_data.get("discriminator"),
            flags=user_data.get("flags"),
            public_flags=user_data.get("public_flags"),
            raw_oauth_data=json.dumps(user_data),
        )
    except Exception as e:
        logger.error(f"Failed to save user profile: {e}")

    logger.info(f"User {user_data['username']} (ID: {user_data['id']}) logged in")

    return redirect(_get_post_login_redirect())


@auth_bp.route("/logout")
def logout():
    """Clear session and log out user."""
    username = session.get("username", "Unknown")
    next_url = _safe_redirect_url(request.args.get("next"))
    session.clear()
    logger.info(f"User {username} logged out")
    return redirect(next_url or FRONTEND_URL)


@auth_bp.route("/google")
def google_login():
    """Redirect user to Google OAuth authorization."""
    next_url = _safe_redirect_url(request.args.get("next"))
    if next_url:
        session["next_url"] = next_url
    if not GOOGLE_CLIENT_ID:
        logger.error("GOOGLE_CLIENT_ID not configured")
        return "Google OAuth not configured", 500

    # CSRF protection: bind this login attempt to the user's session
    state = secrets.token_urlsafe(32)
    session["oauth_state"] = state

    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "online",
        "state": state,
    }
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    return redirect(auth_url)


@auth_bp.route("/google/callback")
def google_callback():
    """Handle Google OAuth callback."""
    if not _validate_oauth_state():
        logger.warning("Google OAuth callback with missing/invalid state parameter")
        return redirect(FRONTEND_URL)

    error = request.args.get("error")
    if error:
        logger.error(f"Google OAuth error: {error}")
        return redirect(FRONTEND_URL)

    code = request.args.get("code")
    if not code:
        logger.error("No code received from Google")
        return redirect(FRONTEND_URL)

    # Exchange code for access token
    token_url = "https://oauth2.googleapis.com/token"
    token_data = {
        "client_id": GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": GOOGLE_REDIRECT_URI,
    }

    try:
        token_response = requests.post(token_url, data=token_data, timeout=OAUTH_TIMEOUT_S)
        token_response.raise_for_status()
        tokens = token_response.json()
    except requests.RequestException as e:
        logger.error(f"Failed to get Google token: {e}")
        return redirect(FRONTEND_URL)

    access_token = tokens.get("access_token")
    if not access_token:
        logger.error("No access token in Google response")
        return redirect(FRONTEND_URL)

    # Get user info from Google
    user_url = "https://www.googleapis.com/oauth2/v2/userinfo"
    headers = {"Authorization": f"Bearer {access_token}"}

    try:
        user_response = requests.get(user_url, headers=headers, timeout=OAUTH_TIMEOUT_S)
        user_response.raise_for_status()
        user_data = user_response.json()
    except requests.RequestException as e:
        logger.error(f"Failed to get Google user info: {e}")
        return redirect(FRONTEND_URL)

    # Store user info in session (permanent = survives browser close)
    session.permanent = True
    # Use Google ID prefixed with 'google_' to distinguish from Discord IDs
    google_user_id = f"google_{user_data['id']}"
    session["user_id"] = google_user_id
    session["username"] = user_data.get("name", user_data.get("email", "Unknown"))
    session["avatar"] = user_data.get("picture")
    session["auth_provider"] = "google"

    # Save comprehensive user profile to database (non-blocking)
    try:
        profile_repo = UserProfileRepository()
        profile_repo.upsert_profile(
            user_id=google_user_id,
            display_name=session["username"],
            avatar=session["avatar"],
            provider="google",
            email=user_data.get("email"),
            email_verified=user_data.get("verified_email"),
            given_name=user_data.get("given_name"),
            family_name=user_data.get("family_name"),
            locale=user_data.get("locale"),
            raw_oauth_data=json.dumps(user_data),
        )
    except Exception as e:
        logger.error(f"Failed to save user profile: {e}")

    logger.info(
        f"User {session['username']} (Google ID: {user_data['id']}) logged in via Google"
    )

    return redirect(_get_post_login_redirect())


# ── Email code sign-in ────────────────────────────────────────────────────


def _client_ip() -> str:
    # Behind Cloudflare + Nginx the real address is forwarded
    return (
        request.headers.get("CF-Connecting-IP")
        or (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        or request.remote_addr
        or ""
    )


@auth_bp.route("/email/start", methods=["POST"])
def email_login_start():
    """POST /auth/email/start {email, next?}: email a 6-digit login code."""
    from flask import jsonify
    from services import email_login

    data = request.get_json(silent=True) or {}
    try:
        email = email_login.start(data.get("email"), _client_ip())
    except email_login.EmailLoginError as e:
        return jsonify({"success": False, "error": str(e)}), e.status
    next_url = _safe_redirect_url(data.get("next"))
    if next_url:
        session["next_url"] = next_url
    return jsonify({"success": True, "email": email})


@auth_bp.route("/email/verify", methods=["POST"])
def email_login_verify():
    """POST /auth/email/verify {email, code}: sign in with the emailed code."""
    from flask import jsonify
    from services import email_login
    from webapp_config import ADMINS

    data = request.get_json(silent=True) or {}
    try:
        email = email_login.check_code(data.get("email"), data.get("code"))
        account = email_login.account_for_email(email)
    except email_login.EmailLoginError as e:
        return jsonify({"success": False, "error": str(e)}), e.status

    if account["user_id"] in ADMINS:
        # Admin accounts keep Discord's own sign-in (and its two-factor)
        return jsonify({"success": False, "error": "Admins sign in with Discord."}), 403

    session.permanent = True
    user_id = account["user_id"]
    is_discord = account["provider"] == "discord"
    session["user_id"] = int(user_id) if is_discord else user_id
    session["username"] = account["display_name"]
    session["avatar"] = account["avatar"]
    session["auth_provider"] = account["provider"]
    session["is_creator"] = False
    session["discord_roles"] = []
    # A brand-new email account gets the welcome pop-up (pick a name, a favorite card)
    session["welcome_setup"] = bool(account.get("new"))
    logger.info("User %s signed in with an email code (%s account)", user_id, account["provider"])
    return jsonify({"success": True, "redirect": _get_post_login_redirect()})


# ---------------------------------------------------------------------------
# Four Cores account link (not a login: links a deck account to the Summit
# player who is already signed in). See services/four_cores.py.
# ---------------------------------------------------------------------------

def _same_site_path(path: str | None) -> str:
    """A path on this site, never another host (//host, /\\host)."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


def _four_cores_return(path: str | None, result: str) -> str:
    """Back to the page the player linked from (same-site paths only)."""
    path = _same_site_path(path)
    sep = "&" if "?" in path else "?"
    return f"{path}{sep}{urlencode({'fourcores': result})}"


@auth_bp.route("/fourcores/start")
def four_cores_start():
    """Send the signed-in player to Four Cores' approve screen."""
    from services import four_cores

    next_path = request.args.get("next")
    if not session.get("user_id"):
        return redirect("/login?" + urlencode({"next": _same_site_path(next_path)}))
    if not four_cores.enabled():
        return redirect(_four_cores_return(next_path, "off"))
    state = secrets.token_urlsafe(32)
    session["fc_state"] = state
    session["fc_next"] = _same_site_path(next_path)
    return redirect(four_cores.link_url(state))


@auth_bp.route("/fourcores/callback")
def four_cores_callback():
    """Four Cores sends the player back here with ?code= (Allow) or ?error= (Deny)."""
    from services import four_cores

    expected = session.pop("fc_state", None)
    next_path = session.pop("fc_next", "/")
    provided = request.args.get("state")
    user_id = session.get("user_id")
    if not expected or not provided or not secrets.compare_digest(expected, provided) or not user_id:
        logger.warning("Four Cores callback with missing/invalid state or no signed-in player")
        return redirect(_four_cores_return(next_path, "error"))
    if request.args.get("error"):
        return redirect(_four_cores_return(next_path, "denied"))
    code = request.args.get("code")
    if not code:
        return redirect(_four_cores_return(next_path, "error"))
    try:
        four_cores.redeem_code(str(user_id), code)
    except four_cores.FourCoresError as e:
        logger.warning("Four Cores link failed for %s: %s", user_id, e)
        return redirect(_four_cores_return(next_path, "error"))
    logger.info("Player %s linked a Four Cores account", user_id)
    return redirect(_four_cores_return(next_path, "linked"))
