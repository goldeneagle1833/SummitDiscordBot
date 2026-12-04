---
name: new-endpoint
description: Checklist for adding a Flask API endpoint to web-app (auth decorator or KNOWN_PUBLIC_ENDPOINTS, site gate, repository/service/route layers, openapi.yaml, React fetch wrapper, tests). Use whenever a new /api route is added.
argument-hint: "[METHOD /api/path] [what it does]"
---

# Add a web-app API endpoint

Endpoint to add: $ARGUMENTS

Work through every step. Say at the end which steps you did and which you skipped and why.

## 1. Pick the file and blueprint

- Routes live in `web-app/routes/api/<area>.py`, one blueprint per file (`<area>_bp = Blueprint("<area>", __name__)`).
- Add to an existing file when the area fits. For a new file, import and register it in `web-app/routes/api/__init__.py` (some blueprints use `url_prefix=`, check before you pick the path).
- The Flask endpoint name is `api.<blueprint>.<function>` (for example `api.feedback.list_feedback`). Steps 2 and 3 need this name exactly.
- Every endpoint returns JSON (`jsonify(...)`), errors as `jsonify({"error": "..."}), <status>`. No HTML rendering.

## 2. Auth decision (CI fails without one)

Add a decorator directly under `@<bp>.route(...)`:

| Decorator | From | Who gets in |
|---|---|---|
| `@require_auth` | `utils.auth` | any logged-in user (session) |
| `@require_admin` | `utils.auth` | ADMINS list **or a valid API key** |
| `@require_moderator`, `@require_creator`, `@require_explorer_admin`, `@require_rumble_admin`, `@require_card_points_admin` | `utils.auth` | that role, admins, or API key |
| `@require_api_key` | `utils.auth` | server-to-server callers (bot, PSO, partners) |
| `@require_store_admin` | `utils.store_auth` | STORE_ADMIN_IDS only (global admins are NOT included) |

If the endpoint really needs no login (read-only public data), do NOT add a decorator. Instead add its endpoint name to `KNOWN_PUBLIC_ENDPOINTS` in `web-app/tests/test_endpoint_auth.py`, in the matching section, with a comment saying why. `test_endpoint_auth.py` fails CI for any route that has neither.

Read the current user with `get_current_user()` / `session["user_id"]`; never trust a user id sent in the request body for permission checks.

## 3. Site gate (`web-app/utils/site_gate.py`)

- Every `/api/*` request already needs an API key or the site token cookie. "Public" in step 2 means "no login", not "open to the internet".
- Do NOT add to `EXEMPT_ENDPOINTS` unless an outside system must call it with no key at all (a signature-verified webhook like `api.store.stripe_webhook`, or something Bruce explicitly opened up). If you think it needs it, stop and ask Bruce.
- Tests run with `SITE_GATE_ENABLED = False` (see `tests/conftest.py`); gate behaviour is tested in `tests/test_site_gate.py`.

## 4. Layers

Keep SQL out of routes.

- **Repository** `web-app/repositories/<thing>.py`: all SQL. Read the DB path at call time from `webapp_config` (for example `webapp_config.ANALYTICS_DB_PATH`) so tests can monkeypatch it. New tables follow the existing `CREATE TABLE IF NOT EXISTS` on first connect pattern (see `repositories/item_views.py`) or a migration (use `/new-migration`).
- **Service** `web-app/services/<thing>.py`: business rules, aggregation, calls to outside APIs. Skip it only for a trivial read.
- **Route**: parse input, check permissions, call the service, return JSON.
- Store data lives only in `store.db` via `repositories/store.py`; never join store data into the game databases.
- Ranked deck lists are never exposed by any endpoint; ranked data is aggregate only. Deck lists come only from public Top 8 events.
- No endpoint may call Play Sorcery Online (PSO) live per visitor. Pull PSO data in a job and save it in our DB.

## 5. openapi.yaml (repo root)

Add the path under `paths:` in the same style as its neighbours: summary, the security it needs (`SessionAuth` and/or the API key scheme), parameters, request body and response shape. Keep paths roughly grouped with the same area.

## 6. React fetch wrapper

- Add a function to `web-app/frontend/src/api/<area>.js` using the shared client: `import { get, post, put, patch, del } from './client'`.
- Never call `fetch` directly for `/api/*` (the client adds the site token and retries once when it expires).
- One-line comment above it saying what it returns, like the existing wrappers (see `api/views.js`).

## 7. Tests

- Backend: `web-app/tests/test_<area>.py`, using the `client`, `admin_session`, `user_session` fixtures from `tests/conftest.py`, and `monkeypatch.setattr(webapp_config, "..._DB_PATH", tmp_path / "x.db")` for any database.
- Cover: the happy path, the auth rule (logged out gets 401/403, wrong role gets 403), and bad input.
- Any table a test builds by hand must match the live table layout (fixtures once had columns production lacked and a feature shipped broken). Prefer creating tables through the real repository or migration code.
- Frontend: if a page uses the new data, add or update a Vitest test under `web-app/frontend/src/**/__tests__/`.

## 8. Check

```bash
cd web-app && python -m pytest tests/test_endpoint_auth.py tests/test_<area>.py -q
cd web-app/frontend && npm test -- --run <changed test files>
```

Python syntax is checked automatically after each edit by the repo hook.
