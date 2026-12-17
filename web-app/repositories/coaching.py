"""Coaching sessions sold in the Summit Store, and paying the coaches.

Lives in store.db next to the orders it belongs to, so a coaching order and
its session are written in one transaction.

  coaching_options   what a coaching listing offers (deck review, game
                     review, live coaching...), each with its own price.
                     coach_id NULL = a shared option an admin set up;
                     otherwise a coach's own service, which only that coach
                     offers (coaches add and price these on /coaching).
  coaches            the approved coaches buyers pick from, each with their
                     cut of a sale and their Stripe Connect (Express)
                     account that payouts go to.
  coaching_sessions  one per coaching order: buyer, coach, the options
                     picked (snapshot), the buyer's note, the Discord
                     channel the bot opened, and the Stripe transfer that
                     paid the coach.
  coach_payouts      one per payout run per payee (a coach, or the partner)
                     (monthly or "Pay now"), grouping the per-session
                     transfers for the books.
  coaching_settings  key/value: auto pay on/off, hold days, last auto run,
                     the partner's cut and payout account.

Each sale is split three ways: the coach's cut (per coach, default 65%), the
partner's cut (PSO, for the replay service; one setting, default 15%) and
Summit keeps the rest (20% by default). Both cuts are saved on the session
at purchase, so changing a percent later never changes past sales.

Session statuses: pending_payment -> paid -> done, or cancelled (checkout
never paid) / refunded. A session becomes payable once it is marked done,
or HOLD_DAYS after payment if nobody marked it.
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

SESSION_STATUSES = ("pending_payment", "paid", "done", "cancelled", "refunded")
DEFAULT_PAYOUT_PERCENT = 65
DEFAULT_PARTNER_PERCENT = 15
PARTNER_NAME = "PSO"
DEFAULT_HOLD_DAYS = 7
MAX_NOTE_LENGTH = 1500
MAX_COACH_SERVICES = 12
MIN_SERVICE_CENTS = 100        # $1
MAX_SERVICE_CENTS = 100_000    # $1,000

SCHEMA = """
CREATE TABLE IF NOT EXISTS coaching_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    coach_id INTEGER REFERENCES coaches(id),  -- NULL = shared option
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS coaches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT UNIQUE NOT NULL,          -- Discord user id
    username TEXT NOT NULL,
    display_name TEXT NOT NULL,
    bio TEXT DEFAULT '',
    payout_percent INTEGER NOT NULL DEFAULT 65
        CHECK (payout_percent BETWEEN 0 AND 100),
    option_ids TEXT,                       -- JSON list; NULL = every option
    is_active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    stripe_account_id TEXT,
    payouts_enabled INTEGER NOT NULL DEFAULT 0,
    details_submitted INTEGER NOT NULL DEFAULT 0,
    added_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS coaching_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    coach_id INTEGER NOT NULL REFERENCES coaches(id),
    buyer_user_id TEXT NOT NULL,
    buyer_username TEXT NOT NULL,
    options TEXT NOT NULL,                 -- JSON [{id, name, price_cents}]
    buyer_note TEXT DEFAULT '',
    amount_cents INTEGER NOT NULL,
    payout_percent INTEGER NOT NULL,       -- snapshot at purchase
    coach_cents INTEGER NOT NULL,
    partner_percent INTEGER NOT NULL DEFAULT 0, -- PSO's cut, snapshot
    partner_cents INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending_payment',
    payment_intent TEXT,                   -- Stripe PaymentIntent of the order
    channel_id TEXT,                       -- private Discord channel
    paid_at TEXT,
    done_at TEXT,
    done_by TEXT,
    refunded_at TEXT,
    payout_id INTEGER REFERENCES coach_payouts(id),
    stripe_transfer_id TEXT,
    paid_out_at TEXT,
    transfer_error TEXT,
    partner_payout_id INTEGER REFERENCES coach_payouts(id),
    partner_transfer_id TEXT,              -- tr_... or manual-<payout id>
    partner_paid_out_at TEXT,
    partner_transfer_error TEXT,
    reversal_needed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS coach_payouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payee TEXT NOT NULL DEFAULT 'coach',   -- coach | partner
    coach_id INTEGER REFERENCES coaches(id), -- NULL for the partner
    period TEXT,                           -- YYYY-MM for monthly runs
    kind TEXT NOT NULL DEFAULT 'manual',   -- monthly | manual | outside
    amount_cents INTEGER NOT NULL DEFAULT 0,
    sessions INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | paid | partial | failed
    note TEXT,
    error TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS coaching_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_coaching_options_product
    ON coaching_options(product_id);
CREATE INDEX IF NOT EXISTS idx_coaching_sessions_coach
    ON coaching_sessions(coach_id, status);
CREATE INDEX IF NOT EXISTS idx_coaching_sessions_buyer
    ON coaching_sessions(buyer_user_id);
CREATE INDEX IF NOT EXISTS idx_coach_payouts_coach ON coach_payouts(coach_id);
"""


_ADDED_SESSION_COLUMNS = {
    "partner_percent": "INTEGER NOT NULL DEFAULT 0",
    "partner_cents": "INTEGER NOT NULL DEFAULT 0",
    "partner_payout_id": "INTEGER",
    "partner_transfer_id": "TEXT",
    "partner_paid_out_at": "TEXT",
    "partner_transfer_error": "TEXT",
}


def ensure_schema(conn) -> None:
    """Create the coaching tables (called from StoreRepository._init_db)."""
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(coaching_sessions)")}
    for name, kind in _ADDED_SESSION_COLUMNS.items():
        if name not in have:
            conn.execute(f"ALTER TABLE coaching_sessions ADD COLUMN {name} {kind}")
    option_cols = {r[1] for r in conn.execute("PRAGMA table_info(coaching_options)")}
    if "coach_id" not in option_cols:
        conn.execute("ALTER TABLE coaching_options ADD COLUMN coach_id INTEGER")
    payout_cols = {r[1] for r in conn.execute("PRAGMA table_info(coach_payouts)")}
    if "payee" not in payout_cols:
        conn.execute("ALTER TABLE coach_payouts ADD COLUMN payee TEXT NOT NULL "
                     "DEFAULT 'coach'")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def coach_share(amount_cents: int, percent: int) -> int:
    """A payee's cents of a sale, rounded down so we never overpay."""
    return (int(amount_cents) * int(percent)) // 100


def coach_offers(coach: dict, option: dict) -> bool:
    """Whether a coach offers an option: their own service, or a shared one
    their option_ids allow (None = every shared option)."""
    owner = option.get("coach_id")
    if owner is not None:
        return int(owner) == int(coach["id"])
    allowed = coach.get("option_ids")
    if isinstance(allowed, str):
        allowed = _json_list(allowed)
    return allowed is None or option["id"] in allowed


def _partner_percent(conn) -> int:
    row = conn.execute("SELECT value FROM coaching_settings WHERE key = 'partner_percent'"
                       ).fetchone()
    try:
        return max(0, min(100, int(row[0]))) if row else DEFAULT_PARTNER_PERCENT
    except (TypeError, ValueError):
        return DEFAULT_PARTNER_PERCENT


def price_coaching_item(conn, product: dict, item: dict) -> dict:
    """Check a coaching cart item and price it from the database.

    item carries option_ids (one or more of the listing's options) and
    coach_id (an active coach who offers every picked option). Returns
    {unit_price_cents, name, options, coach, note}. Raises ValueError.
    """
    raw_ids = item.get("option_ids") or []
    if not isinstance(raw_ids, (list, tuple)):
        raise ValueError("Pick what you want in your coaching session")
    try:
        option_ids = sorted({int(i) for i in raw_ids})
    except (TypeError, ValueError):
        raise ValueError("Pick what you want in your coaching session")
    if not option_ids:
        raise ValueError("Pick at least one coaching option")
    placeholders = ",".join("?" for _ in option_ids)
    rows = conn.execute(
        f"""SELECT * FROM coaching_options
            WHERE product_id = ? AND is_active = 1 AND id IN ({placeholders})
            ORDER BY sort_order, id""",
        (product["id"], *option_ids),
    ).fetchall()
    if len(rows) != len(option_ids):
        raise ValueError("One of those coaching options isn't available any more")

    try:
        coach_id = int(item.get("coach_id"))
    except (TypeError, ValueError):
        raise ValueError("Pick a coach")
    coach = conn.execute(
        "SELECT * FROM coaches WHERE id = ? AND is_active = 1", (coach_id,)
    ).fetchone()
    if coach is None:
        raise ValueError("That coach isn't taking sessions right now")
    coach = dict(coach)
    if not all(coach_offers(coach, dict(r)) for r in rows):
        raise ValueError(f"{coach['display_name']} doesn't offer every option you picked")

    note = str(item.get("note") or "").strip()[:MAX_NOTE_LENGTH]
    options = [{"id": r["id"], "name": r["name"], "price_cents": r["price_cents"]}
               for r in rows]
    price = int(product["price_cents"]) + sum(o["price_cents"] for o in options)
    name = (f"{product['name']}: {', '.join(o['name'] for o in options)}"
            f" with {coach['display_name']}")
    return {"unit_price_cents": price, "name": name[:200], "options": options,
            "coach": coach, "note": note}


def insert_session(conn, order_id: int, product_id: int, user_id: str,
                   username: str, priced: dict, now: str) -> None:
    """Write the session for a new coaching order (same transaction as the order)."""
    coach = priced["coach"]
    amount = priced["unit_price_cents"]
    coach_percent = int(coach["payout_percent"])
    # The two cuts can never add up to more than the sale
    partner_percent = min(_partner_percent(conn), 100 - coach_percent)
    conn.execute(
        """INSERT INTO coaching_sessions
           (order_id, product_id, coach_id, buyer_user_id, buyer_username,
            options, buyer_note, amount_cents, payout_percent, coach_cents,
            partner_percent, partner_cents, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_payment', ?, ?)""",
        (order_id, product_id, coach["id"], str(user_id), username,
         json.dumps(priced["options"]), priced["note"], amount,
         coach_percent, coach_share(amount, coach_percent),
         partner_percent, coach_share(amount, partner_percent), now, now),
    )


def _json_list(raw) -> list[int] | None:
    if raw in (None, ""):
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(value, list):
        return None
    return [int(v) for v in value if str(v).lstrip("-").isdigit()]


class CoachingRepository:
    """Data access for coaching options, coaches, sessions and payouts."""

    def __init__(self, store_repo=None):
        from repositories.store import StoreRepository
        self.store = store_repo or StoreRepository()
        self.db_path = self.store.db_path

    def _connect(self):
        return self.store._connect()

    # ------------------------------------------------------------------
    # Options
    # ------------------------------------------------------------------

    def list_options(self, product_id: int, include_inactive: bool = False) -> list[dict]:
        query = "SELECT * FROM coaching_options WHERE product_id = ?"
        if not include_inactive:
            query += " AND is_active = 1"
        query += " ORDER BY sort_order, id"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, (product_id,)).fetchall()]

    def get_option(self, option_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM coaching_options WHERE id = ?",
                               (option_id,)).fetchone()
            return dict(row) if row else None

    def create_option(self, product_id: int, name: str, price_cents: int,
                      description: str = "", coach_id: int | None = None) -> int:
        name = (name or "").strip()
        if not name:
            raise ValueError("Give the option a name")
        price_cents = int(price_cents)
        if price_cents < 0:
            raise ValueError("Price can't be negative")
        product = self.store.get_product(product_id)
        if not product or product.get("product_type") != "coaching":
            raise ValueError("Options can only be added to a coaching listing")
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO coaching_options
                   (product_id, coach_id, name, description, price_cents, sort_order,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, (SELECT COALESCE(MAX(sort_order), -1) + 1
                           FROM coaching_options WHERE product_id = ?), ?, ?)""",
                (product_id, coach_id, name[:80], (description or "").strip()[:300],
                 price_cents, product_id, now, now),
            )
            return cur.lastrowid

    def update_option(self, option_id: int, **fields) -> bool:
        allowed = {"name", "description", "price_cents", "is_active", "sort_order"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "name" in updates:
            updates["name"] = (updates["name"] or "").strip()[:80]
            if not updates["name"]:
                raise ValueError("Give the option a name")
        if "description" in updates:
            updates["description"] = (updates["description"] or "").strip()[:300]
        if "price_cents" in updates:
            updates["price_cents"] = int(updates["price_cents"])
            if updates["price_cents"] < 0:
                raise ValueError("Price can't be negative")
        if "is_active" in updates:
            updates["is_active"] = 1 if updates["is_active"] else 0
        if not updates:
            return False
        updates["updated_at"] = _now()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        with self._connect() as conn:
            cur = conn.execute(f"UPDATE coaching_options SET {set_clause} WHERE id = ?",
                               (*updates.values(), option_id))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # A coach's own services
    # ------------------------------------------------------------------

    def coaching_listing_for_services(self) -> dict | None:
        """The listing coaches' own services go on: the first active, public
        coaching listing (Summit sells one), else any coaching listing."""
        products = [p for p in self.store.list_products(include_inactive=True)
                    if p.get("product_type") == "coaching"]
        products.sort(key=lambda p: (not p.get("is_active"), bool(p.get("is_private")),
                                     p["id"]))
        return products[0] if products else None

    def coach_services(self, coach_id: int, include_inactive: bool = True) -> list[dict]:
        query = "SELECT * FROM coaching_options WHERE coach_id = ?"
        if not include_inactive:
            query += " AND is_active = 1"
        query += " ORDER BY sort_order, id"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, (coach_id,)).fetchall()]

    @staticmethod
    def _check_service_price(price_cents) -> int:
        try:
            price_cents = int(price_cents)
        except (TypeError, ValueError):
            raise ValueError("Give the service a price")
        if not MIN_SERVICE_CENTS <= price_cents <= MAX_SERVICE_CENTS:
            raise ValueError("Price must be between $1 and $1,000")
        return price_cents

    def add_coach_service(self, coach_id: int, name: str, price_cents,
                          description: str = "") -> int:
        product = self.coaching_listing_for_services()
        if product is None:
            raise ValueError("Summit hasn't opened coaching in the store yet")
        if len(self.coach_services(coach_id)) >= MAX_COACH_SERVICES:
            raise ValueError(f"You can have up to {MAX_COACH_SERVICES} services")
        return self.create_option(product["id"], name, self._check_service_price(price_cents),
                                  description, coach_id=coach_id)

    def update_coach_service(self, coach_id: int, option_id: int, **fields) -> bool:
        option = self.get_option(option_id)
        if option is None or option.get("coach_id") != coach_id:
            raise LookupError("Service not found")
        if "price_cents" in fields:
            fields["price_cents"] = self._check_service_price(fields["price_cents"])
        allowed = {k: v for k, v in fields.items()
                   if k in ("name", "description", "price_cents", "is_active")}
        return self.update_option(option_id, **allowed)

    # ------------------------------------------------------------------
    # Coaches
    # ------------------------------------------------------------------

    @staticmethod
    def _coach_from_row(row) -> dict:
        coach = dict(row)
        coach["option_ids"] = _json_list(coach.get("option_ids"))
        coach["is_active"] = bool(coach["is_active"])
        coach["payouts_enabled"] = bool(coach["payouts_enabled"])
        coach["details_submitted"] = bool(coach["details_submitted"])
        return coach

    def list_coaches(self, include_inactive: bool = False) -> list[dict]:
        query = "SELECT * FROM coaches"
        if not include_inactive:
            query += " WHERE is_active = 1"
        query += " ORDER BY sort_order, display_name COLLATE NOCASE"
        with self._connect() as conn:
            return [self._coach_from_row(r) for r in conn.execute(query).fetchall()]

    def get_coach(self, coach_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM coaches WHERE id = ?", (coach_id,)).fetchone()
            return self._coach_from_row(row) if row else None

    def get_coach_by_user(self, user_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM coaches WHERE user_id = ?",
                               (str(user_id),)).fetchone()
            return self._coach_from_row(row) if row else None

    def get_coach_by_account(self, account_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM coaches WHERE stripe_account_id = ?",
                               (account_id,)).fetchone()
            return self._coach_from_row(row) if row else None

    def add_coach(self, user_id: str, username: str, display_name: str = "",
                  bio: str = "", payout_percent: int = DEFAULT_PAYOUT_PERCENT,
                  added_by: str = "") -> dict:
        """Approve a coach, or switch a removed one back on. Returns the coach."""
        user_id = str(user_id).strip()
        if not user_id:
            raise ValueError("Pick the coach's Discord account")
        payout_percent = self._clean_percent(payout_percent)
        self._check_split(payout_percent, self.partner_percent())
        display_name = (display_name or username or "").strip()[:60]
        if not display_name:
            raise ValueError("Give the coach a name")
        now = _now()
        existing = self.get_coach_by_user(user_id)
        with self._connect() as conn:
            if existing:
                conn.execute(
                    """UPDATE coaches SET is_active = 1, username = ?, updated_at = ?
                       WHERE id = ?""",
                    (username or existing["username"], now, existing["id"]),
                )
                coach_id = existing["id"]
            else:
                cur = conn.execute(
                    """INSERT INTO coaches
                       (user_id, username, display_name, bio, payout_percent,
                        added_by, sort_order, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?,
                               (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM coaches),
                               ?, ?)""",
                    (user_id, username or display_name, display_name,
                     (bio or "").strip()[:500], payout_percent, added_by, now, now),
                )
                coach_id = cur.lastrowid
        return self.get_coach(coach_id)

    @staticmethod
    def _check_split(coach_percent: int, partner_percent: int) -> None:
        if coach_percent + partner_percent > 100:
            raise ValueError(
                f"Coach's cut plus {PARTNER_NAME}'s {partner_percent}% can't be "
                f"over 100% (most the coach can get is {100 - partner_percent}%)")

    @staticmethod
    def _clean_percent(value) -> int:
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise ValueError("Coach's cut must be a whole percent")
        if not 0 <= value <= 100:
            raise ValueError("Coach's cut must be between 0 and 100%")
        return value

    def update_coach(self, coach_id: int, **fields) -> bool:
        allowed = {"display_name", "bio", "payout_percent", "option_ids",
                   "is_active", "sort_order"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "display_name" in updates:
            updates["display_name"] = (updates["display_name"] or "").strip()[:60]
            if not updates["display_name"]:
                raise ValueError("Give the coach a name")
        if "bio" in updates:
            updates["bio"] = (updates["bio"] or "").strip()[:500]
        if "payout_percent" in updates:
            updates["payout_percent"] = self._clean_percent(updates["payout_percent"])
            self._check_split(updates["payout_percent"], self.partner_percent())
        if "option_ids" in updates:
            ids = updates["option_ids"]
            if ids is None:
                updates["option_ids"] = None
            elif isinstance(ids, (list, tuple)):
                updates["option_ids"] = json.dumps(sorted({int(i) for i in ids}))
            else:
                raise ValueError("option_ids must be a list or null")
        if "is_active" in updates:
            updates["is_active"] = 1 if updates["is_active"] else 0
        if not updates:
            return False
        updates["updated_at"] = _now()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        with self._connect() as conn:
            cur = conn.execute(f"UPDATE coaches SET {set_clause} WHERE id = ?",
                               (*updates.values(), coach_id))
            return cur.rowcount > 0

    def set_coach_stripe(self, coach_id: int, account_id: str | None) -> None:
        with self._connect() as conn:
            conn.execute(
                """UPDATE coaches SET stripe_account_id = ?, payouts_enabled = 0,
                   details_submitted = 0, updated_at = ? WHERE id = ?""",
                (account_id, _now(), coach_id),
            )

    def set_coach_account_status(self, account_id: str, payouts_enabled: bool,
                                 details_submitted: bool) -> bool:
        """From Stripe (account.updated or a refresh). False if no coach has it."""
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE coaches SET payouts_enabled = ?, details_submitted = ?,
                   updated_at = ? WHERE stripe_account_id = ?""",
                (1 if payouts_enabled else 0, 1 if details_submitted else 0,
                 _now(), account_id),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------

    @staticmethod
    def _session_from_row(row) -> dict:
        s = dict(row)
        try:
            s["options"] = json.loads(s.get("options") or "[]")
        except (TypeError, ValueError):
            s["options"] = []
        s["reversal_needed"] = bool(s.get("reversal_needed"))
        return s

    _SESSION_SELECT = """
        SELECT cs.*, o.order_number, o.status AS order_status,
               c.display_name AS coach_name, c.user_id AS coach_user_id
        FROM coaching_sessions cs
        JOIN orders o ON o.id = cs.order_id
        JOIN coaches c ON c.id = cs.coach_id
    """

    def get_session(self, session_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(self._SESSION_SELECT + " WHERE cs.id = ?",
                               (session_id,)).fetchone()
            return self._session_from_row(row) if row else None

    def get_session_for_order(self, order_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(self._SESSION_SELECT + " WHERE cs.order_id = ?",
                               (order_id,)).fetchone()
            return self._session_from_row(row) if row else None

    def list_sessions(self, coach_id: int | None = None, buyer_user_id: str | None = None,
                      statuses: tuple[str, ...] | None = None,
                      limit: int = 500) -> list[dict]:
        conditions, params = [], []
        if coach_id is not None:
            conditions.append("cs.coach_id = ?")
            params.append(coach_id)
        if buyer_user_id is not None:
            conditions.append("cs.buyer_user_id = ?")
            params.append(str(buyer_user_id))
        if statuses:
            conditions.append(f"cs.status IN ({','.join('?' for _ in statuses)})")
            params.extend(statuses)
        query = self._SESSION_SELECT
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY cs.created_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            return [self._session_from_row(r) for r in conn.execute(query, params).fetchall()]

    def mark_session_paid(self, order_id: int, payment_intent: str | None) -> bool:
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE coaching_sessions
                   SET status = 'paid', paid_at = ?, payment_intent = ?, updated_at = ?
                   WHERE order_id = ? AND status = 'pending_payment'""",
                (now, payment_intent, now, order_id),
            )
            return cur.rowcount > 0

    def mark_session_done(self, session_id: int, by: str) -> bool:
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE coaching_sessions
                   SET status = 'done', done_at = ?, done_by = ?, updated_at = ?
                   WHERE id = ? AND status = 'paid'""",
                (now, str(by), now, session_id),
            )
            return cur.rowcount > 0

    def reopen_session(self, session_id: int) -> bool:
        """Undo "done" while the coach hasn't been paid for it."""
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE coaching_sessions
                   SET status = 'paid', done_at = NULL, done_by = NULL, updated_at = ?
                   WHERE id = ? AND status = 'done' AND stripe_transfer_id IS NULL
                     AND partner_transfer_id IS NULL""",
                (now, session_id),
            )
            return cur.rowcount > 0

    def set_session_channel(self, session_id: int, channel_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE coaching_sessions SET channel_id = ?, updated_at = ? WHERE id = ?",
                (str(channel_id), _now(), session_id),
            )

    def clear_reversal_flag(self, session_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE coaching_sessions SET reversal_needed = 0, updated_at = ?
                   WHERE id = ? AND reversal_needed = 1""",
                (_now(), session_id),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Payouts
    # ------------------------------------------------------------------

    def payable_sessions(self, coach_id: int | None = None,
                         paid_before: str | None = None,
                         now: datetime | None = None) -> list[dict]:
        """Sessions whose coach is owed and not paid yet.

        Payable = paid for, not refunded, no transfer yet, and either marked
        done or paid more than hold_days ago. paid_before limits it to
        sessions paid before that time (the monthly run's cut-off).
        """
        now = now or datetime.now(timezone.utc)
        hold_cutoff = (now - timedelta(days=self.hold_days())).isoformat()
        conditions = [
            "cs.stripe_transfer_id IS NULL",
            "cs.coach_cents > 0",
            "o.status NOT IN ('refunded', 'cancelled')",
            "(cs.status = 'done' OR (cs.status = 'paid' AND cs.paid_at <= ?))",
        ]
        params: list = [hold_cutoff]
        if coach_id is not None:
            conditions.append("cs.coach_id = ?")
            params.append(coach_id)
        if paid_before:
            conditions.append("cs.paid_at < ?")
            params.append(paid_before)
        query = (self._SESSION_SELECT + " WHERE " + " AND ".join(conditions)
                 + " ORDER BY cs.paid_at")
        with self._connect() as conn:
            return [self._session_from_row(r) for r in conn.execute(query, params).fetchall()]

    def partner_payable_sessions(self, paid_before: str | None = None,
                                 now: datetime | None = None) -> list[dict]:
        """Sessions whose partner (PSO) cut is owed and not paid yet (same rules)."""
        now = now or datetime.now(timezone.utc)
        hold_cutoff = (now - timedelta(days=self.hold_days())).isoformat()
        conditions = [
            "cs.partner_transfer_id IS NULL",
            "cs.partner_cents > 0",
            "o.status NOT IN ('refunded', 'cancelled')",
            "(cs.status = 'done' OR (cs.status = 'paid' AND cs.paid_at <= ?))",
        ]
        params: list = [hold_cutoff]
        if paid_before:
            conditions.append("cs.paid_at < ?")
            params.append(paid_before)
        query = (self._SESSION_SELECT + " WHERE " + " AND ".join(conditions)
                 + " ORDER BY cs.paid_at")
        with self._connect() as conn:
            return [self._session_from_row(r) for r in conn.execute(query, params).fetchall()]

    def coach_totals(self) -> dict[int, dict]:
        """Per coach: sessions sold, earned, paid out, and waiting (not payable yet)."""
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT cs.coach_id,
                          COUNT(*) AS sessions,
                          SUM(cs.coach_cents) AS earned_cents,
                          SUM(CASE WHEN cs.stripe_transfer_id IS NOT NULL
                                   THEN cs.coach_cents ELSE 0 END) AS paid_cents,
                          SUM(CASE WHEN cs.stripe_transfer_id IS NULL
                                   THEN cs.coach_cents ELSE 0 END) AS unpaid_cents,
                          SUM(CASE WHEN cs.status = 'paid' THEN 1 ELSE 0 END) AS open_sessions
                   FROM coaching_sessions cs
                   JOIN orders o ON o.id = cs.order_id
                   WHERE cs.status IN ('paid', 'done')
                     AND o.status NOT IN ('refunded', 'cancelled')
                   GROUP BY cs.coach_id"""
            ).fetchall()
        return {r["coach_id"]: dict(r) for r in rows}

    def split_totals(self) -> dict:
        """All sold sessions: sales, coaches' cut, partner's cut, Summit's share."""
        with self._connect() as conn:
            row = conn.execute(
                """SELECT COUNT(*) AS sessions,
                          COALESCE(SUM(cs.amount_cents), 0) AS sales_cents,
                          COALESCE(SUM(cs.coach_cents), 0) AS coach_cents,
                          COALESCE(SUM(cs.partner_cents), 0) AS partner_cents,
                          COALESCE(SUM(CASE WHEN cs.partner_transfer_id IS NOT NULL
                                       THEN cs.partner_cents ELSE 0 END), 0)
                              AS partner_paid_cents
                   FROM coaching_sessions cs
                   JOIN orders o ON o.id = cs.order_id
                   WHERE cs.status IN ('paid', 'done')
                     AND o.status NOT IN ('refunded', 'cancelled')"""
            ).fetchone()
        totals = dict(row)
        totals["summit_cents"] = (totals["sales_cents"] - totals["coach_cents"]
                                  - totals["partner_cents"])
        return totals

    def create_payout(self, coach_id: int | None, kind: str, period: str | None,
                      created_by: str, note: str = "", payee: str = "coach") -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO coach_payouts
                   (payee, coach_id, period, kind, note, created_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (payee, coach_id, period, kind, (note or "").strip()[:200],
                 created_by, _now()),
            )
            return cur.lastrowid

    def record_transfer(self, session_id: int, payout_id: int, transfer_id: str) -> bool:
        """Mark one session paid out. Only once, so a retry can't double count."""
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE coaching_sessions
                   SET stripe_transfer_id = ?, payout_id = ?, paid_out_at = ?,
                       transfer_error = NULL, updated_at = ?
                   WHERE id = ? AND stripe_transfer_id IS NULL""",
                (transfer_id, payout_id, now, now, session_id),
            )
            return cur.rowcount > 0

    def record_partner_transfer(self, session_id: int, payout_id: int,
                                transfer_id: str) -> bool:
        """Mark the partner's cut of one session paid. Only once."""
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE coaching_sessions
                   SET partner_transfer_id = ?, partner_payout_id = ?,
                       partner_paid_out_at = ?, partner_transfer_error = NULL,
                       updated_at = ?
                   WHERE id = ? AND partner_transfer_id IS NULL""",
                (transfer_id, payout_id, now, now, session_id),
            )
            return cur.rowcount > 0

    def record_partner_transfer_error(self, session_id: int, error: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """UPDATE coaching_sessions SET partner_transfer_error = ?, updated_at = ?
                   WHERE id = ?""",
                ((error or "")[:300], _now(), session_id),
            )

    def record_transfer_error(self, session_id: int, error: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """UPDATE coaching_sessions SET transfer_error = ?, updated_at = ?
                   WHERE id = ?""",
                ((error or "")[:300], _now(), session_id),
            )

    def finish_payout(self, payout_id: int, amount_cents: int, sessions: int,
                      status: str, error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                """UPDATE coach_payouts SET amount_cents = ?, sessions = ?, status = ?,
                   error = ?, finished_at = ? WHERE id = ?""",
                (amount_cents, sessions, status, (error or None) and error[:500],
                 _now(), payout_id),
            )

    def list_payouts(self, coach_id: int | None = None, limit: int = 200) -> list[dict]:
        query = f"""SELECT p.*,
                          CASE WHEN p.payee = 'partner' THEN '{PARTNER_NAME}'
                               ELSE c.display_name END AS coach_name,
                          c.user_id AS coach_user_id
                   FROM coach_payouts p LEFT JOIN coaches c ON c.id = p.coach_id"""
        params: list = []
        if coach_id is not None:
            query += " WHERE p.coach_id = ?"
            params.append(coach_id)
        query += " ORDER BY p.created_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def monthly_payout_exists(self, coach_id: int, period: str) -> bool:
        with self._connect() as conn:
            return conn.execute(
                """SELECT 1 FROM coach_payouts WHERE payee = 'coach' AND coach_id = ?
                   AND period = ? AND kind = 'monthly'
                   AND status IN ('paid', 'partial', 'pending')""",
                (coach_id, period),
            ).fetchone() is not None

    def partner_monthly_payout_exists(self, period: str) -> bool:
        with self._connect() as conn:
            return conn.execute(
                """SELECT 1 FROM coach_payouts WHERE payee = 'partner' AND period = ?
                   AND kind = 'monthly' AND status IN ('paid', 'partial', 'pending')""",
                (period,),
            ).fetchone() is not None

    def payout_rows_for_export(self, year: int | None = None) -> list[dict]:
        """Every session paid out (optionally in one year), for the CSV."""
        query = """
            SELECT cs.paid_out_at, c.display_name AS coach_name, c.user_id AS coach_user_id,
                   o.order_number, cs.buyer_username, cs.options, cs.amount_cents,
                   cs.payout_percent, cs.coach_cents, cs.stripe_transfer_id,
                   cs.payout_id, p.kind, p.period, cs.reversal_needed,
                   cs.partner_percent, cs.partner_cents, cs.partner_transfer_id,
                   cs.partner_paid_out_at
            FROM coaching_sessions cs
            JOIN orders o ON o.id = cs.order_id
            JOIN coaches c ON c.id = cs.coach_id
            LEFT JOIN coach_payouts p ON p.id = cs.payout_id
            WHERE (cs.stripe_transfer_id IS NOT NULL
                   OR cs.partner_transfer_id IS NOT NULL)"""
        params: list = []
        if year:
            query += (" AND (substr(cs.paid_out_at, 1, 4) = ?"
                      " OR substr(cs.partner_paid_out_at, 1, 4) = ?)")
            params.extend([str(year), str(year)])
        query += " ORDER BY COALESCE(cs.paid_out_at, cs.partner_paid_out_at)"
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        for r in rows:
            try:
                r["options"] = ", ".join(o["name"] for o in json.loads(r["options"]))
            except (TypeError, ValueError, KeyError):
                pass
        return rows

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM coaching_settings WHERE key = ?",
                               (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO coaching_settings (key, value) VALUES (?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                (key, str(value)),
            )

    def auto_payouts_on(self) -> bool:
        # Off until an admin turns it on, so nothing pays out by surprise
        return self.get_setting("auto_payouts", "0") == "1"

    def partner_percent(self) -> int:
        try:
            value = int(self.get_setting("partner_percent", str(DEFAULT_PARTNER_PERCENT)))
        except (TypeError, ValueError):
            return DEFAULT_PARTNER_PERCENT
        return max(0, min(100, value))

    def set_partner_percent(self, value) -> int:
        """PSO's cut of new sales. Can't push any active coach over 100%."""
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"{PARTNER_NAME}'s cut must be a whole percent")
        if not 0 <= value <= 100:
            raise ValueError(f"{PARTNER_NAME}'s cut must be between 0 and 100%")
        top = max((c["payout_percent"] for c in self.list_coaches()), default=0)
        if top + value > 100:
            raise ValueError(f"A coach gets {top}%, so {PARTNER_NAME} can get at most "
                             f"{100 - top}%")
        self.set_setting("partner_percent", str(value))
        return value

    def partner_account(self) -> dict:
        return {
            "stripe_account_id": self.get_setting("partner_stripe_account_id") or None,
            "payouts_enabled": self.get_setting("partner_payouts_enabled", "0") == "1",
            "details_submitted": self.get_setting("partner_details_submitted", "0") == "1",
        }

    def set_partner_account_status(self, account_id: str, payouts_enabled: bool,
                                   details_submitted: bool) -> bool:
        """From Stripe. False if that isn't the partner's account."""
        if not account_id or account_id != self.get_setting("partner_stripe_account_id"):
            return False
        self.set_setting("partner_payouts_enabled", "1" if payouts_enabled else "0")
        self.set_setting("partner_details_submitted", "1" if details_submitted else "0")
        return True

    def hold_days(self) -> int:
        try:
            return max(0, int(self.get_setting("hold_days", str(DEFAULT_HOLD_DAYS))))
        except (TypeError, ValueError):
            return DEFAULT_HOLD_DAYS


def session_refunded(conn, order_id: int, now: str) -> None:
    """Order refunded: the session too; flag it if the coach was already paid."""
    try:
        conn.execute(
            """UPDATE coaching_sessions
               SET status = 'refunded', refunded_at = ?, updated_at = ?,
                   reversal_needed = CASE WHEN stripe_transfer_id IS NOT NULL
                                       OR partner_transfer_id IS NOT NULL
                                     THEN 1 ELSE 0 END
               WHERE order_id = ? AND status != 'refunded'""",
            (now, now, order_id),
        )
    except sqlite3.OperationalError:
        pass  # coaching tables not created (very old test databases)


def session_cancelled(conn, order_id: int, now: str) -> None:
    try:
        conn.execute(
            """UPDATE coaching_sessions SET status = 'cancelled', updated_at = ?
               WHERE order_id = ? AND status IN ('pending_payment', 'paid')""",
            (now, order_id),
        )
    except sqlite3.OperationalError:
        pass
