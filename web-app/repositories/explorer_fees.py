"""Navigator event fees: the $10 per player each Navigator pays the Explorer
Series LLC after their event (services/explorer_fees.py has the rules)."""

import sqlite3

import webapp_config

FEE_STATUSES = ("unpaid", "processing", "paid", "confirmed")


class ExplorerFeeRepository:
    def _conn(self):
        # Resolved per call so tests can repoint webapp_config at a temp DB.
        conn = sqlite3.connect(str(webapp_config.EXPLORER_DB_PATH))
        conn.row_factory = sqlite3.Row
        return conn

    # ── Reading ──────────────────────────────────────────────────────────────

    def approved_events_with_links(self) -> list[dict]:
        """Approved, published applications that have a sorcerytcg.com link."""
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT id, discord_user_id, discord_handle, first_name, last_name,
                          email, lgs_name, city, state, event_url, event_date,
                          confirmed_date
                   FROM explorer_applications
                   WHERE status = 'approved' AND published_status = 'approved'
                     AND COALESCE(event_url, '') != ''
                   ORDER BY id"""
            ).fetchall()
        return [dict(r) for r in rows]

    def events_by_cardeio_ids(self, ids: list[str]) -> dict[str, dict]:
        """Imported events keyed by their sorcerytcg.com id, with a player
        count from the event, or from its results when the event has none."""
        if not ids:
            return {}
        marks = ", ".join("?" for _ in ids)
        with self._conn() as conn:
            rows = conn.execute(
                f"""SELECT e.id, e.cardeio_event_id, e.event_name, e.event_date,
                           e.venue_name, e.total_players,
                           (SELECT COUNT(*) FROM explorer_results r
                             WHERE r.event_id = e.id) AS result_count
                    FROM explorer_events e
                    WHERE e.cardeio_event_id IN ({marks})""",
                ids,
            ).fetchall()
        return {r["cardeio_event_id"]: dict(r) for r in rows}

    def get(self, application_id: int) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM explorer_fee_payments WHERE application_id = ?",
                (application_id,),
            ).fetchone()
        return dict(row) if row else None

    def all(self) -> dict[int, dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM explorer_fee_payments").fetchall()
        return {r["application_id"]: dict(r) for r in rows}

    def get_by_session(self, session_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM explorer_fee_payments WHERE stripe_session_id = ?",
                (session_id,),
            ).fetchone()
        return dict(row) if row else None

    def with_status(self, status: str) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM explorer_fee_payments WHERE status = ?", (status,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Writing ──────────────────────────────────────────────────────────────

    def ensure(self, application_id: int) -> dict:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO explorer_fee_payments (application_id) VALUES (?)",
                (application_id,),
            )
            conn.commit()
        return self.get(application_id)

    def update(self, application_id: int, **fields) -> None:
        if not fields:
            return
        self.ensure(application_id)
        sets = ", ".join(f"{name} = ?" for name in fields)
        with self._conn() as conn:
            conn.execute(
                f"""UPDATE explorer_fee_payments
                    SET {sets}, updated_at = datetime('now')
                    WHERE application_id = ?""",
                (*fields.values(), application_id),
            )
            conn.commit()

    def move_status(self, application_id: int, from_statuses: tuple[str, ...],
                    **fields) -> bool:
        """Change a row only while it is in one of from_statuses. Returns
        whether it changed, so a webhook retry can't apply twice."""
        self.ensure(application_id)
        sets = ", ".join(f"{name} = ?" for name in fields)
        marks = ", ".join("?" for _ in from_statuses)
        with self._conn() as conn:
            cur = conn.execute(
                f"""UPDATE explorer_fee_payments
                    SET {sets}, updated_at = datetime('now')
                    WHERE application_id = ? AND status IN ({marks})""",
                (*fields.values(), application_id, *from_statuses),
            )
            conn.commit()
            return cur.rowcount > 0
