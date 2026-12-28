"""API key authentication for external service integrations."""

import hmac
from functools import wraps

from flask import g, jsonify, request

import webapp_config


def require_api_key(f):
    """Decorator that validates the X-API-Key header against the configured Draft Sorcery key."""

    @wraps(f)
    def decorated(*args, **kwargs):
        api_key = request.headers.get("X-API-Key")
        if not api_key or api_key != webapp_config.DRAFT_SORCERY_API_KEY:
            return jsonify({"success": False, "error": "Invalid API key"}), 401
        return f(*args, **kwargs)

    return decorated


def require_integration_api_key(f):
    """Accept the dedicated Sorcery key or an existing general integration key."""

    @wraps(f)
    def decorated(*args, **kwargs):
        api_key = request.headers.get("X-API-Key") or request.headers.get("Authorization")
        if api_key and api_key.startswith("Bearer "):
            api_key = api_key[7:]
        accepted_keys = [
            key for key in [webapp_config.DRAFT_SORCERY_API_KEY, *webapp_config.VALID_API_KEYS]
            if key
        ]
        if not api_key or not any(
            hmac.compare_digest(api_key, accepted_key)
            for accepted_key in accepted_keys
        ):
            return jsonify({"success": False, "error": "Invalid API key"}), 401
        return f(*args, **kwargs)

    decorated._auth_required = True
    return decorated


# Partners that report games. "pso" also covers the general integration keys
# (API_KEYS), which have always been accepted on the reporting endpoint.
PSO = "pso"
FOUR_CORES = "four_cores"
PARTNER_NAMES = {PSO: "Play Sorcery Online", FOUR_CORES: "Four Cores"}


def provided_api_key() -> str | None:
    api_key = request.headers.get("X-API-Key") or request.headers.get("Authorization")
    if api_key and api_key.startswith("Bearer "):
        api_key = api_key[7:]
    return api_key or None


def partner_for_key(api_key: str | None) -> str | None:
    """Which reporting partner owns ``api_key`` (None for an unknown key)."""
    if not api_key:
        return None
    # PSO's keys first: a Four Cores key set by mistake to a PSO key value
    # must never turn PSO's reports into Four Cores ones.
    accepted_keys = [
        key for key in [webapp_config.DRAFT_SORCERY_API_KEY, *webapp_config.VALID_API_KEYS]
        if key
    ]
    if any(hmac.compare_digest(api_key, key) for key in accepted_keys):
        return PSO
    four_cores = (webapp_config.FOUR_CORES_API_KEY or "").strip()
    if four_cores and hmac.compare_digest(api_key, four_cores):
        return FOUR_CORES
    return None


def require_reporting_api_key(f):
    """The game-reporting endpoint: PSO's key, the general keys, or Four Cores' key.

    Sets ``g.api_partner`` to the partner that called, so a report is filed
    under the right platform. Four Cores' key is accepted nowhere else
    (besides the report status lookups next to the report endpoint).
    """

    @wraps(f)
    def decorated(*args, **kwargs):
        partner = partner_for_key(provided_api_key())
        if partner is None:
            return jsonify({"success": False, "error": "Invalid API key"}), 401
        g.api_partner = partner
        return f(*args, **kwargs)

    decorated._auth_required = True
    return decorated


def current_partner() -> str:
    return g.get("api_partner") or PSO
