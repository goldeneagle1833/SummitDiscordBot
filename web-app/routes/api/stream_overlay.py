"""OBS stream overlay: card pop-up + player bar for Summit live streams.

- The OBS Browser Sources (/stream-overlay/card, /stream-overlay/players)
  poll GET /api/stream-overlay/state with the overlay key.
- The PSO hover script (a Tampermonkey userscript in the streamer's Play
  Sorcery Online tab) sends the card under the mouse to
  POST /api/stream-overlay/hover. It runs on PSO's site, so it has no site
  token: the endpoint is exempt from the site gate and checks the overlay
  key itself instead.
- Admins run it from /stream-overlay/control.
"""

from functools import wraps

from flask import Blueprint, jsonify, request

from services import stream_overlay as overlay
from utils.auth import require_admin

stream_overlay_bp = Blueprint("stream_overlay", __name__)


def _provided_key():
    data = request.get_json(silent=True) if request.method == "POST" else None
    return (
        request.headers.get("X-Overlay-Key")
        or (data or {}).get("key")
        or request.args.get("key")
        or ""
    )


def require_overlay_key(f):
    """The overlay key from the control page (header, JSON body or ?key=)."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not overlay.key_matches(_provided_key()):
            return jsonify({"error": "Invalid or missing overlay key"}), 401
        return f(*args, **kwargs)

    decorated._auth_required = True
    return decorated


def _cors(resp):
    # The hover script sends from Play Sorcery Online's page. Tampermonkey's
    # request skips CORS, but allow PSO's own origins for a plain fetch too.
    origin = request.headers.get("Origin", "")
    if origin in ("https://playsorceryonline.com", "https://playsorcery.online"):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Overlay-Key"
        resp.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        resp.headers["Vary"] = "Origin"
    return resp


@stream_overlay_bp.route("/stream-overlay/state", methods=["GET"])
@require_overlay_key
def get_overlay_state():
    resp = jsonify(overlay.public_state(request.args.get("v")))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@stream_overlay_bp.route("/stream-overlay/hover", methods=["POST", "OPTIONS"])
def push_hover():
    if request.method == "OPTIONS":
        return _cors(jsonify({}))
    # Checked here (not with the decorator) so the CORS preflight above works
    if not overlay.key_matches(_provided_key()):
        return _cors(jsonify({"error": "Invalid or missing overlay key"})), 401
    data = request.get_json(silent=True) or {}
    return _cors(jsonify(overlay.record_hover(data.get("card"), data.get("via") or "hover")))


push_hover._auth_required = True  # overlay key checked inside


@stream_overlay_bp.route("/stream-overlay/admin", methods=["GET"])
@require_admin
def get_overlay_admin():
    return jsonify(overlay.get_admin_view())


@stream_overlay_bp.route("/stream-overlay/admin", methods=["POST"])
@require_admin
def update_overlay_admin():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send a JSON object"}), 400
    try:
        return jsonify(overlay.update_from_admin(data))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@stream_overlay_bp.route("/stream-overlay/admin/rotate-key", methods=["POST"])
@require_admin
def rotate_overlay_key():
    return jsonify({"key": overlay.rotate_key()})
