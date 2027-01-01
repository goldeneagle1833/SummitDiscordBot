"""Invited sellers: people Summit invites to sell their own tokens in the store.

A seller runs a storefront like any other (Store Admin: listings, orders,
shipping), but buyers pay Summit, not the seller. Summit keeps its cut of
each sale and pays the rest to the seller's Stripe payout account, the same
way coaches are paid (services/seller_payouts.py).

Lives in store.db next to the orders it belongs to.

  seller_invites   a private, single-use link a full store admin makes
                   (Store Admin > Sellers). Whoever opens it signed in
                   (or only the player it names) becomes the manager of a
                   new seller storefront with the invite's Summit cut.
  seller_sales     one per paid order of a seller storefront: the item
                   total, shipping, Summit's percent and cents, and the
                   seller's cents, all saved at payment so changing a
                   percent later never changes past sales. Records the
                   Stripe transfer that paid the seller.
  seller_payouts   one per payout run per seller (Pay now or automatic),
                   grouping the per-sale transfers for the books.
  seller_settings  key/value: automatic payouts on/off (on by default), hold days,
                   default Summit percent for new invites.

Storefront columns added here: seller_mode (1 = invited seller, paid out by
Summit), summit_percent, seller_account_id (Stripe v2 recipient account),
seller_payouts_enabled, seller_details_submitted.

Split (Bruce, 2026-12-30): Summit keeps summit_percent (default 15) of the
items; the seller gets the rest of the items plus all of the shipping, since
shipping is on them. Stripe's processing fee comes out of Summit's share.

Sellers have no store tab of their own: their listings show in the Summit
Store's Tokens tab ("Sold and shipped by ..."), each seller with its own
cart and checkout, because each seller ships its own orders.

Sale statuses: owed -> paid (transferred), or refunded (before payout) /
refunded with reversal_needed (after payout). A sale becomes payable once
its order is marked shipped and hold_days have passed since then.
"""

import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

DEFAULT_SUMMIT_PERCENT = 15
DEFAULT_HOLD_DAYS = 7
MAX_HOLD_DAYS = 60
INVITE_DAYS = 14
MAX_NAME_LENGTH = 60
MAX_NOTE_LENGTH = 500

SCHEMA = """
CREATE TABLE IF NOT EXISTS seller_invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT UNIQUE NOT NULL,
    store_name TEXT NOT NULL,
    summit_percent INTEGER NOT NULL,
    note TEXT,
    invited_user_id TEXT,          -- only this player may accept (optional)
    invited_username TEXT,
    status TEXT NOT NULL DEFAULT 'open',   -- open | accepted | cancelled
    storefront_id INTEGER REFERENCES storefronts(id),
    accepted_by TEXT,
    accepted_at TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seller_sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER UNIQUE NOT NULL REFERENCES orders(id),
    storefront_id INTEGER NOT NULL REFERENCES storefronts(id),
    items_cents INTEGER NOT NULL,
    shipping_cents INTEGER NOT NULL,
    summit_percent INTEGER NOT NULL,
    summit_cents INTEGER NOT NULL,
    seller_cents INTEGER NOT NULL,
    payment_intent TEXT,
    status TEXT NOT NULL DEFAULT 'owed',   -- owed | paid | refunded
    stripe_transfer_id TEXT,
    transfer_error TEXT,
    payout_id INTEGER,
    reversal_needed INTEGER NOT NULL DEFAULT 0,
    paid_out_at TEXT,
    refunded_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seller_payouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    storefront_id INTEGER NOT NULL REFERENCES storefronts(id),
    kind TEXT NOT NULL,            -- manual | auto
    actor TEXT,
    amount_cents INTEGER NOT NULL DEFAULT 0,
    sales INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',   -- running | paid | partial | failed
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS seller_settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_seller_sales_storefront ON seller_sales(storefront_id, status);
"""

_STOREFRONT_COLUMNS = {
    "seller_mode": "INTEGER NOT NULL DEFAULT 0",
    "summit_percent": "INTEGER",
    "seller_account_id": "TEXT",
    "seller_payouts_enabled": "INTEGER NOT NULL DEFAULT 0",
    "seller_details_submitted": "INTEGER NOT NULL DEFAULT 0",
}


def ensure_schema(conn) -> None:
    """Create the seller tables (called from StoreRepository._init_db)."""
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(storefronts)")}
    for name, kind in _STOREFRONT_COLUMNS.items():
        if name not in have:
            conn.execute(f"ALTER TABLE storefronts ADD COLUMN {name} {kind}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def split_sale(items_cents: int, shipping_cents: int, summit_percent: int) -> tuple[int, int]:
    """(summit cents, seller cents). Summit's cut is rounded down, never up."""
    summit = (int(items_cents) * int(summit_percent)) // 100
    return summit, int(items_cents) - summit + int(shipping_cents)


def clean_percent(raw) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError("Summit's cut must be a whole percent from 0 to 100")
    if not 0 <= value <= 100:
        raise ValueError("Summit's cut must be a whole percent from 0 to 100")
    return value


def is_seller_storefront(storefront: dict | None) -> bool:
    return bool(storefront and storefront.get("seller_mode"))


def sale_refunded(conn, order_id: int, now: str) -> None:
    """Order refunded: void its sale; flag it if the seller was already paid."""
    try:
        conn.execute(
            """UPDATE seller_sales
               SET status = 'refunded', refunded_at = ?, updated_at = ?,
                   reversal_needed = CASE WHEN stripe_transfer_id IS NOT NULL
                                     THEN 1 ELSE 0 END
               WHERE order_id = ? AND status != 'refunded'""",
            (now, now, order_id),
        )
    except sqlite3.OperationalError:
        pass  # seller tables not created (very old test databases)


class SellerRepository:
    def __init__(self, store_repo=None):
        from repositories.store import StoreRepository
        self.store = store_repo or StoreRepository()

    def _connect(self):
        return self.store._connect()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM seller_settings WHERE key = ?",
                               (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO seller_settings (key, value) VALUES (?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                (key, None if value is None else str(value)),
            )

    def settings(self) -> dict:
        return {
            "auto_payouts": self.get_setting("auto_payouts", "1") == "1",
            "hold_days": int(self.get_setting("hold_days", str(DEFAULT_HOLD_DAYS))),
            "default_percent": int(self.get_setting("default_percent",
                                                    str(DEFAULT_SUMMIT_PERCENT))),
        }

    # ------------------------------------------------------------------
    # Invites
    # ------------------------------------------------------------------

    def create_invite(self, store_name: str, summit_percent, created_by: str,
                      note: str = "", invited_user_id: str | None = None,
                      invited_username: str | None = None) -> dict:
        name = " ".join(str(store_name or "").split())[:MAX_NAME_LENGTH]
        if not name:
            raise ValueError("Give the seller's store a name")
        percent = clean_percent(summit_percent)
        now = datetime.now(timezone.utc)
        token = secrets.token_urlsafe(24)
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO seller_invites
                   (token, store_name, summit_percent, note, invited_user_id,
                    invited_username, created_by, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (token, name, percent, (note or "").strip()[:MAX_NOTE_LENGTH] or None,
                 str(invited_user_id) if invited_user_id else None,
                 invited_username or None, created_by, now.isoformat(),
                 (now + timedelta(days=INVITE_DAYS)).isoformat()),
            )
        return self.get_invite(cur.lastrowid)

    @staticmethod
    def _invite_state(invite: dict) -> dict:
        if invite["status"] == "open" and invite["expires_at"] < _now():
            invite["status"] = "expired"
        return invite

    def get_invite(self, invite_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM seller_invites WHERE id = ?",
                               (invite_id,)).fetchone()
            return self._invite_state(dict(row)) if row else None

    def get_invite_by_token(self, token: str) -> dict | None:
        if not token:
            return None
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM seller_invites WHERE token = ?",
                               (str(token),)).fetchone()
            return self._invite_state(dict(row)) if row else None

    def list_invites(self) -> list[dict]:
        with self._connect() as conn:
            return [self._invite_state(dict(r)) for r in conn.execute(
                "SELECT * FROM seller_invites ORDER BY created_at DESC LIMIT 100"
            ).fetchall()]

    def cancel_invite(self, invite_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE seller_invites SET status = 'cancelled' WHERE id = ? AND status = 'open'",
                (invite_id,),
            )
            return cur.rowcount > 0

    def accept_invite(self, token: str, user_id: str, username: str,
                      store_name: str | None = None) -> int:
        """Make the seller storefront and its manager. Returns the storefront id.

        All or nothing; an invite works once. Raises ValueError with a
        reason the invitee can read.
        """
        from repositories.store import slugify
        now = _now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT * FROM seller_invites WHERE token = ?",
                                   (str(token or ""),)).fetchone()
                if row is None:
                    raise ValueError("That invite link isn't valid")
                invite = self._invite_state(dict(row))
                if invite["status"] == "accepted":
                    raise ValueError("That invite has already been used")
                if invite["status"] != "open":
                    raise ValueError(f"That invite is {invite['status']}. "
                                     "Ask Summit for a new one.")
                if invite["invited_user_id"] and invite["invited_user_id"] != str(user_id):
                    raise ValueError("That invite is for someone else")
                name = " ".join(str(store_name or invite["store_name"]).split())
                name = name[:MAX_NAME_LENGTH] or invite["store_name"]
                base = slugify(name) or "seller"
                if len(base) < 2:
                    base = f"seller-{base}"
                slug, n = base, 1
                while conn.execute("SELECT 1 FROM storefronts WHERE slug = ?",
                                   (slug,)).fetchone():
                    n += 1
                    slug = f"{base[:36]}-{n}"
                storefront_id = self.store._create_storefront(conn, slug, name, "", None, now)
                conn.execute(
                    """UPDATE storefronts SET seller_mode = 1, summit_percent = ?,
                       is_active = 0 WHERE id = ?""",
                    (invite["summit_percent"], storefront_id),
                )
                conn.execute(
                    """INSERT INTO storefront_admins
                       (storefront_id, user_id, username, role, added_by, created_at)
                       VALUES (?, ?, ?, 'manager', ?, ?)""",
                    (storefront_id, str(user_id), username, invite["created_by"], now),
                )
                conn.execute(
                    """UPDATE seller_invites SET status = 'accepted', storefront_id = ?,
                       accepted_by = ?, accepted_at = ? WHERE id = ?""",
                    (storefront_id, str(user_id), now, invite["id"]),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return storefront_id

    # ------------------------------------------------------------------
    # Sellers (seller storefronts)
    # ------------------------------------------------------------------

    def list_sellers(self) -> list[dict]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM storefronts WHERE seller_mode = 1 ORDER BY name COLLATE NOCASE"
            ).fetchall()]
        return [self._with_totals(s) for s in rows]

    def get_seller(self, storefront_id: int) -> dict | None:
        storefront = self.store.get_storefront(storefront_id)
        if not is_seller_storefront(storefront):
            return None
        return self._with_totals(storefront)

    def sellers_for_user(self, user_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(
                """SELECT s.*, a.role AS my_role FROM storefronts s
                   JOIN storefront_admins a ON a.storefront_id = s.id
                   WHERE s.seller_mode = 1 AND a.user_id = ?
                   ORDER BY s.name COLLATE NOCASE""",
                (str(user_id),),
            ).fetchall()]
        return [self._with_totals(s) for s in rows]

    def _with_totals(self, storefront: dict) -> dict:
        hold = self.settings()["hold_days"]
        cutoff = (datetime.now(timezone.utc) - timedelta(days=hold)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """SELECT
                     COALESCE(SUM(CASE WHEN ss.status = 'owed' THEN ss.seller_cents END), 0) AS owed_cents,
                     COALESCE(SUM(CASE WHEN ss.status = 'owed' AND o.status IN ('shipped', 'delivered')
                                        AND COALESCE(o.shipped_at, o.paid_at) <= ?
                                   THEN ss.seller_cents END), 0) AS payable_cents,
                     COALESCE(SUM(CASE WHEN ss.status = 'paid' THEN ss.seller_cents END), 0) AS paid_cents,
                     COALESCE(SUM(CASE WHEN ss.status != 'refunded' THEN ss.summit_cents END), 0) AS summit_cents,
                     COALESCE(SUM(CASE WHEN ss.status != 'refunded' THEN 1 END), 0) AS sales,
                     COALESCE(SUM(ss.reversal_needed), 0) AS reversals_needed
                   FROM seller_sales ss JOIN orders o ON o.id = ss.order_id
                   WHERE ss.storefront_id = ?""",
                (cutoff, storefront["id"]),
            ).fetchone()
            listings = conn.execute(
                "SELECT COUNT(*) FROM products WHERE storefront_id = ? AND is_active = 1",
                (storefront["id"],),
            ).fetchone()[0]
            team = [dict(r) for r in conn.execute(
                """SELECT user_id, username, role FROM storefront_admins
                   WHERE storefront_id = ? ORDER BY role, username""",
                (storefront["id"],),
            ).fetchall()]
        return {**storefront, **dict(row), "active_listings": listings, "team": team,
                "seller_payouts_enabled": bool(storefront.get("seller_payouts_enabled")),
                "seller_details_submitted": bool(storefront.get("seller_details_submitted"))}

    def set_percent(self, storefront_id: int, percent) -> bool:
        value = clean_percent(percent)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE storefronts SET summit_percent = ?, updated_at = ? "
                "WHERE id = ? AND seller_mode = 1",
                (value, _now(), storefront_id),
            )
            return cur.rowcount > 0

    def set_account(self, storefront_id: int, account_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE storefronts SET seller_account_id = ?, updated_at = ? WHERE id = ?",
                (account_id, _now(), storefront_id),
            )

    def set_account_status(self, account_id: str, ready: bool, submitted: bool) -> bool:
        """Record what Stripe says about a seller's payout account.

        The first time it can be paid, the storefront shows in the store.
        """
        if not account_id:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, seller_payouts_enabled FROM storefronts "
                "WHERE seller_mode = 1 AND seller_account_id = ?",
                (account_id,),
            ).fetchone()
            if row is None:
                return False
            conn.execute(
                """UPDATE storefronts SET seller_payouts_enabled = ?,
                   seller_details_submitted = ?, updated_at = ? WHERE id = ?""",
                (1 if ready else 0, 1 if submitted else 0, _now(), row["id"]),
            )
            if ready and not row["seller_payouts_enabled"]:
                first = conn.execute(
                    "SELECT 1 FROM store_audit WHERE action = 'seller_opened' "
                    "AND details = ?", (f"storefront={row['id']}",),
                ).fetchone()
                if not first:
                    conn.execute("UPDATE storefronts SET is_active = 1 WHERE id = ?",
                                 (row["id"],))
                    conn.execute(
                        """INSERT INTO store_audit (actor_id, actor_name, action, details,
                           created_at) VALUES ('system', 'system', 'seller_opened', ?, ?)""",
                        (f"storefront={row['id']}", _now()),
                    )
            return True

    # ------------------------------------------------------------------
    # Sales
    # ------------------------------------------------------------------

    def record_sale(self, order: dict, storefront: dict,
                    payment_intent: str | None = None) -> bool:
        """Save the split of a just-paid seller order. False if already saved."""
        percent = storefront.get("summit_percent")
        if percent is None:
            percent = self.settings()["default_percent"]
        items = int(order.get("subtotal_cents") or 0)
        shipping = int(order.get("shipping_cents") or 0)
        summit, seller = split_sale(items, shipping, percent)
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT OR IGNORE INTO seller_sales
                   (order_id, storefront_id, items_cents, shipping_cents, summit_percent,
                    summit_cents, seller_cents, payment_intent, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (order["id"], storefront["id"], items, shipping, int(percent),
                 summit, seller, payment_intent, now, now),
            )
            return cur.rowcount > 0

    _SALE_SELECT = """SELECT ss.*, o.order_number, o.status AS order_status,
                             o.username AS buyer_username, o.paid_at, o.shipped_at,
                             s.name AS storefront_name
                      FROM seller_sales ss
                      JOIN orders o ON o.id = ss.order_id
                      JOIN storefronts s ON s.id = ss.storefront_id"""

    def get_sale(self, sale_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(f"{self._SALE_SELECT} WHERE ss.id = ?", (sale_id,)).fetchone()
            return dict(row) if row else None

    def get_sale_for_order(self, order_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(f"{self._SALE_SELECT} WHERE ss.order_id = ?",
                               (order_id,)).fetchone()
            return dict(row) if row else None

    def list_sales(self, storefront_id: int | None = None, limit: int = 100) -> list[dict]:
        query, params = self._SALE_SELECT, []
        if storefront_id is not None:
            query += " WHERE ss.storefront_id = ?"
            params.append(storefront_id)
        query += " ORDER BY ss.created_at DESC LIMIT ?"
        params.append(int(limit))
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        hold = self.settings()["hold_days"]
        for r in rows:
            r["reversal_needed"] = bool(r["reversal_needed"])
            r["payable_from"] = None
            if r["status"] == "owed" and r["order_status"] in ("shipped", "delivered"):
                start = r.get("shipped_at") or r.get("paid_at")
                if start:
                    r["payable_from"] = (datetime.fromisoformat(start)
                                         + timedelta(days=hold)).isoformat()
        return rows

    def payable_sales(self, storefront_id: int | None = None) -> list[dict]:
        """Owed sales whose order shipped at least hold_days ago."""
        hold = self.settings()["hold_days"]
        cutoff = (datetime.now(timezone.utc) - timedelta(days=hold)).isoformat()
        query = (f"{self._SALE_SELECT} WHERE ss.status = 'owed' "
                 "AND o.status IN ('shipped', 'delivered') "
                 "AND COALESCE(o.shipped_at, o.paid_at) <= ?")
        params: list = [cutoff]
        if storefront_id is not None:
            query += " AND ss.storefront_id = ?"
            params.append(storefront_id)
        query += " ORDER BY ss.id"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def record_transfer(self, sale_id: int, payout_id: int, transfer_id: str) -> bool:
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE seller_sales SET status = 'paid', stripe_transfer_id = ?,
                   payout_id = ?, paid_out_at = ?, transfer_error = NULL, updated_at = ?
                   WHERE id = ? AND status = 'owed' AND stripe_transfer_id IS NULL""",
                (transfer_id, payout_id, now, now, sale_id),
            )
            return cur.rowcount > 0

    def record_transfer_error(self, sale_id: int, message: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE seller_sales SET transfer_error = ?, updated_at = ? WHERE id = ?",
                (str(message)[:500], _now(), sale_id),
            )

    def clear_reversal_flag(self, sale_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE seller_sales SET reversal_needed = 0, updated_at = ?
                   WHERE id = ? AND reversal_needed = 1""",
                (_now(), sale_id),
            )
            return cur.rowcount > 0

    def create_payout(self, storefront_id: int, kind: str, actor: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO seller_payouts (storefront_id, kind, actor, created_at)
                   VALUES (?, ?, ?, ?)""",
                (storefront_id, kind, actor, _now()),
            )
            return cur.lastrowid

    def finish_payout(self, payout_id: int, amount_cents: int, sales: int,
                      status: str, error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                """UPDATE seller_payouts SET amount_cents = ?, sales = ?, status = ?,
                   error = ?, finished_at = ? WHERE id = ?""",
                (amount_cents, sales, status, error, _now(), payout_id),
            )

    def list_payouts(self, storefront_id: int | None = None, limit: int = 50) -> list[dict]:
        query = ("SELECT p.*, s.name AS storefront_name FROM seller_payouts p "
                 "JOIN storefronts s ON s.id = p.storefront_id")
        params: list = []
        if storefront_id is not None:
            query += " WHERE p.storefront_id = ?"
            params.append(storefront_id)
        query += " ORDER BY p.created_at DESC LIMIT ?"
        params.append(int(limit))
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]
