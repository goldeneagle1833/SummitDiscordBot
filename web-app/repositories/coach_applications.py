"""Applications to become a Summit coach.

A logged-in player who isn't a coach sees an application form on /coaching:
who they are, their tournament finishes, and a short interview about the
feedback they'd give players and how they'd give it. Store admins review
them in Store Admin > Coaching; approving one adds the player as a coach
(repositories/coaching.py) and the bot DMs them.

Lives in store.db next to the coaches table.

Statuses: pending -> approved | rejected, or withdrawn by the player.
A player has at most one pending application; after a rejection or a
withdrawal they can apply again.
"""

import json
from datetime import datetime, timezone

STATUSES = ("pending", "approved", "rejected", "withdrawn")
FORMATS = ("Constructed", "Limited")
DELIVERY = ("written", "replay", "video", "live")

# key -> (label, max length, required). The order is the form's order.
TEXT_FIELDS = {
    "about": ("Who are you?", 1500, True),
    "finishes": ("Tournament finishes", 2000, True),
    "feedback_focus": ("What feedback would you give players?", 2000, True),
    "feedback_method": ("How would you give that feedback?", 2000, True),
    "scenario": ("A player sends you a replay of a game they lost. What do you do?", 2000, True),
    # Interview: hard conversations
    "communication": ("A player is upset after a loss and can't explain what went wrong. "
                      "How do you work out what happened and talk it through with them?", 2000, True),
    "hard_truth": ("Their deck or play has a big problem they don't want to hear. "
                   "How do you tell them?", 2000, True),
    "disagreement": ("A player disagrees with your advice or says the session wasn't worth "
                     "the money. What do you do?", 2000, True),
    "why": ("Why do you want to coach?", 1000, False),
    "availability": ("When could you coach?", 300, False),
}
MIN_ANSWER = 20  # characters for a required long answer

SCHEMA = """
CREATE TABLE IF NOT EXISTS coach_applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,                 -- Discord user id
    username TEXT NOT NULL,
    display_name TEXT NOT NULL,            -- name they'd coach under
    about TEXT NOT NULL DEFAULT '',
    finishes TEXT NOT NULL DEFAULT '',
    formats TEXT NOT NULL DEFAULT '[]',    -- JSON list from FORMATS
    delivery TEXT NOT NULL DEFAULT '[]',   -- JSON list from DELIVERY
    feedback_focus TEXT NOT NULL DEFAULT '',
    feedback_method TEXT NOT NULL DEFAULT '',
    scenario TEXT NOT NULL DEFAULT '',
    communication TEXT NOT NULL DEFAULT '',
    hard_truth TEXT NOT NULL DEFAULT '',
    disagreement TEXT NOT NULL DEFAULT '',
    why TEXT NOT NULL DEFAULT '',
    availability TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    admin_note TEXT,                       -- shown to the player on reject
    reviewed_by TEXT,
    reviewed_by_name TEXT,
    reviewed_at TEXT,
    coach_id INTEGER,                      -- set on approve
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_coach_applications_user
    ON coach_applications(user_id, status);
CREATE INDEX IF NOT EXISTS idx_coach_applications_status
    ON coach_applications(status, created_at);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pick(raw, allowed) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        return []
    return [a for a in allowed if a in raw]


def clean_application(data: dict) -> dict:
    """Checked, trimmed answers, or ValueError with what to fix."""
    out = {}
    name = str(data.get("display_name") or "").strip()[:60]
    if not name:
        raise ValueError("Add the name you'd coach under")
    out["display_name"] = name
    for key, (label, limit, required) in TEXT_FIELDS.items():
        value = str(data.get(key) or "").strip()
        if len(value) > limit:
            raise ValueError(f"\"{label}\" is too long (max {limit} characters)")
        if required and len(value) < MIN_ANSWER:
            raise ValueError(f"Answer \"{label}\" (a sentence or two at least)")
        out[key] = value
    out["formats"] = _pick(data.get("formats"), FORMATS)
    if not out["formats"]:
        raise ValueError("Pick at least one format you'd coach")
    out["delivery"] = _pick(data.get("delivery"), DELIVERY)
    if not out["delivery"]:
        raise ValueError("Pick at least one way you'd coach")
    return out


class CoachApplicationRepository:
    _ready: set = set()

    def __init__(self, store_repo=None):
        from repositories.store import StoreRepository
        self.store = store_repo or StoreRepository()
        key = str(self.store.db_path)
        if key not in self._ready:
            with self.store._connect() as conn:
                conn.executescript(SCHEMA)
                have = {r[1] for r in conn.execute("PRAGMA table_info(coach_applications)")}
                for key in TEXT_FIELDS:  # questions added later
                    if key not in have:
                        conn.execute(f"ALTER TABLE coach_applications ADD COLUMN {key} "
                                     f"TEXT NOT NULL DEFAULT ''")
            self._ready.add(key)

    def _connect(self):
        return self.store._connect()

    @staticmethod
    def _from_row(row) -> dict:
        d = dict(row)
        d["formats"] = json.loads(d.get("formats") or "[]")
        d["delivery"] = json.loads(d.get("delivery") or "[]")
        return d

    def get(self, app_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM coach_applications WHERE id = ?",
                               (app_id,)).fetchone()
            return self._from_row(row) if row else None

    def latest_for_user(self, user_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM coach_applications WHERE user_id = ? "
                "ORDER BY id DESC LIMIT 1", (str(user_id),)).fetchone()
            return self._from_row(row) if row else None

    def list(self, status: str | None = None, limit: int = 200) -> list[dict]:
        query = "SELECT * FROM coach_applications"
        args: tuple = ()
        if status:
            query += " WHERE status = ?"
            args = (status,)
        query += " ORDER BY (status = 'pending') DESC, id DESC LIMIT ?"
        with self._connect() as conn:
            return [self._from_row(r) for r in conn.execute(query, (*args, limit))]

    def pending_count(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM coach_applications "
                                "WHERE status = 'pending'").fetchone()[0]

    def submit(self, user_id: str, username: str, data: dict) -> tuple[dict, bool]:
        """Save a new application, or update the player's pending one.

        Returns (application, is_new).
        """
        fields = clean_application(data)
        fields["formats"] = json.dumps(fields["formats"])
        fields["delivery"] = json.dumps(fields["delivery"])
        now = _now()
        current = self.latest_for_user(user_id)
        with self._connect() as conn:
            if current and current["status"] == "pending":
                sets = ", ".join(f"{k} = ?" for k in fields)
                conn.execute(
                    f"UPDATE coach_applications SET {sets}, username = ?, updated_at = ? "
                    f"WHERE id = ?",
                    (*fields.values(), username, now, current["id"]))
                app_id, is_new = current["id"], False
            else:
                cols = ", ".join(fields)
                marks = ", ".join("?" for _ in fields)
                cur = conn.execute(
                    f"INSERT INTO coach_applications (user_id, username, {cols}, "
                    f"created_at, updated_at) VALUES (?, ?, {marks}, ?, ?)",
                    (str(user_id), username, *fields.values(), now, now))
                app_id, is_new = cur.lastrowid, True
        return self.get(app_id), is_new

    def withdraw(self, user_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE coach_applications SET status = 'withdrawn', updated_at = ? "
                "WHERE user_id = ? AND status = 'pending'", (_now(), str(user_id)))
            return cur.rowcount > 0

    def review(self, app_id: int, status: str, by: str, by_name: str,
               note: str = "", coach_id: int | None = None) -> bool:
        """Approve or reject a pending application. False if it isn't pending."""
        if status not in ("approved", "rejected"):
            raise ValueError("status must be approved or rejected")
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE coach_applications
                   SET status = ?, admin_note = ?, reviewed_by = ?, reviewed_by_name = ?,
                       reviewed_at = ?, coach_id = ?, updated_at = ?
                   WHERE id = ? AND status = 'pending'""",
                (status, (note or "").strip()[:1000] or None, by, by_name, now,
                 coach_id, now, app_id))
            return cur.rowcount > 0
