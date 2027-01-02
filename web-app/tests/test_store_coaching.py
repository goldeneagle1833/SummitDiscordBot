"""Coaching listings: booking, session start, refunds and coach payouts."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from repositories.coaching import CoachingRepository, coach_share
from repositories.store import StoreRepository

BUYER = "111111111111111111"
COACH_USER = "222222222222222222"


def _setup(tmp_path):
    store = StoreRepository(db_path=tmp_path / "store.db")
    repo = CoachingRepository(store)
    pid = store.create_product(sku="COACH", name="Coaching", price_cents=0,
                               stock_quantity=100, product_type="coaching")
    deck = repo.create_option(pid, "Deck review", 1500)
    game = repo.create_option(pid, "Game review", 2000)
    live = repo.create_option(pid, "Live coaching (1 hour)", 4000)
    coach = repo.add_coach(COACH_USER, "coachy", display_name="Coach Ana")
    return store, repo, pid, {"deck": deck, "game": game, "live": live}, coach


def _book(store, pid, opts, coach, option_keys=("deck", "game"), note="Help with my deck"):
    return store.create_order(
        user_id=BUYER, username="Buyer", shipping_address={},
        items=[{"product_id": pid, "quantity": 1,
                "option_ids": [opts[k] for k in option_keys],
                "coach_id": coach["id"], "note": note}],
    )


def _paid_event(store, order, pi="pi_123"):
    return {"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_coach", "payment_status": "paid", "payment_intent": pi,
        "amount_total": store.get_order(order["id"])["total_cents"],
        "currency": "usd", "metadata": {"order_id": str(order["id"])},
    }}}


def _pay(store, order):
    from services.store_checkout import StoreCheckoutService
    store.attach_payment(order["id"], "stripe", "cs_coach")
    with patch("services.store_notifications.StoreNotificationService"):
        return StoreCheckoutService(repo=store).handle_event(_paid_event(store, order))


class TestBooking:
    def test_price_comes_from_options(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        order = store.get_order(_book(store, pid, opts, coach)["id"])
        assert order["total_cents"] == 3500
        assert order["shipping_cents"] == 0
        item = order["items"][0]
        assert item["unit_price_cents"] == 3500
        assert "Deck review" in item["product_name"] and "Coach Ana" in item["product_name"]
        s = repo.get_session_for_order(order["id"])
        assert s["status"] == "pending_payment"
        assert s["coach_cents"] == coach_share(3500, 65) == 2275
        assert s["partner_cents"] == 525 and s["partner_percent"] == 15
        assert s["buyer_note"] == "Help with my deck"
        assert [o["name"] for o in s["options"]] == ["Deck review", "Game review"]
        assert store.order_is_digital(order) and store.order_is_coaching(order)

    def test_needs_an_option_and_a_coach(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        with pytest.raises(ValueError, match="at least one"):
            _book(store, pid, opts, coach, option_keys=())
        with pytest.raises(ValueError, match="Pick a coach"):
            store.create_order(user_id=BUYER, username="B", shipping_address={},
                               items=[{"product_id": pid, "quantity": 1,
                                       "option_ids": [opts["deck"]]}])

    def test_removed_coach_or_option_refused(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        repo.update_option(opts["live"], is_active=False)
        with pytest.raises(ValueError, match="isn't available"):
            _book(store, pid, opts, coach, option_keys=("live",))
        repo.update_coach(coach["id"], is_active=False)
        with pytest.raises(ValueError, match="isn't taking sessions"):
            _book(store, pid, opts, coach)

    def test_coach_limited_to_some_options(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        repo.update_coach(coach["id"], option_ids=[opts["deck"]])
        with pytest.raises(ValueError, match="doesn't offer"):
            _book(store, pid, opts, coach, option_keys=("deck", "live"))
        assert _book(store, pid, opts, coach, option_keys=("deck",))

    def test_discord_only_and_booked_alone(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        with pytest.raises(ValueError, match="Sign in with Discord"):
            store.create_order(user_id="google_x", username="B", shipping_address={},
                               auth_provider="google",
                               items=[{"product_id": pid, "quantity": 1,
                                       "option_ids": [opts["deck"]], "coach_id": coach["id"]}])
        token = store.create_product(sku="TOK", name="Token", price_cents=100,
                                     stock_quantity=5)
        with pytest.raises(ValueError, match="on its own"):
            store.create_order(user_id=BUYER, username="B", shipping_address={},
                               items=[{"product_id": pid, "quantity": 1,
                                       "option_ids": [opts["deck"]], "coach_id": coach["id"]},
                                      {"product_id": token, "quantity": 1}])

    def test_summit_store_only(self, tmp_path):
        store = StoreRepository(db_path=tmp_path / "store.db")
        other = store.create_storefront("other", "Other")
        with pytest.raises(ValueError, match="only for the Summit Store"):
            store.create_product(sku="C2", name="C", price_cents=0,
                                 product_type="coaching", storefront_id=other)

    @patch("services.store_checkout.stripe")
    def test_checkout_collects_no_address(self, mock_stripe, tmp_path):
        from services.store_checkout import StoreCheckoutService
        mock_stripe.checkout.Session.create.return_value = MagicMock(id="cs_1", url="u")
        store, repo, pid, opts, coach = _setup(tmp_path)
        StoreCheckoutService(repo=store).create_checkout(
            user_id=BUYER, username="Buyer",
            items=[{"product_id": pid, "quantity": 1, "option_ids": [opts["deck"]],
                    "coach_id": coach["id"]}])
        params = mock_stripe.checkout.Session.create.call_args.kwargs
        assert "shipping_address_collection" not in params
        assert params["line_items"][0]["price_data"]["unit_amount"] == 1500


class TestPaidAndRefunded:
    def test_paid_starts_session_once(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        order = _book(store, pid, opts, coach)
        assert _pay(store, order)["handled"] is True
        _pay(store, order)  # duplicate webhook
        s = repo.get_session_for_order(order["id"])
        assert s["status"] == "paid" and s["payment_intent"] == "pi_123"
        assert store.get_order(order["id"])["status"] == "delivered"
        rows = store.fetch_pending_notifications(("coaching_session",))
        assert len(rows) == 1
        assert rows[0]["recipient"] == COACH_USER
        assert json.loads(rows[0]["body"]) == {"session_id": s["id"]}

    def test_expired_checkout_cancels_session(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        order = _book(store, pid, opts, coach)
        store.cancel_order(order["id"], from_statuses=("pending_payment",))
        assert repo.get_session_for_order(order["id"])["status"] == "cancelled"

    def test_refund_before_payout_not_owed(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        order = _book(store, pid, opts, coach)
        _pay(store, order)
        s = repo.get_session_for_order(order["id"])
        repo.mark_session_done(s["id"], COACH_USER)
        assert store.refund_order(order["id"])
        s = repo.get_session_for_order(order["id"])
        assert s["status"] == "refunded" and not s["reversal_needed"]
        assert repo.payable_sessions() == []


@patch("services.coaching_payouts.stripe")
class TestPayouts:
    def _ready(self, repo, coach):
        repo.set_coach_stripe(coach["id"], "acct_coach")
        repo.set_coach_account_status("acct_coach", True, True)

    def _paid_session(self, store, repo, pid, opts, coach, done=True):
        order = _book(store, pid, opts, coach)
        _pay(store, order)
        s = repo.get_session_for_order(order["id"])
        if done:
            repo.mark_session_done(s["id"], COACH_USER)
        return order, s

    def _service(self, store):
        from services.coaching_payouts import CoachPayoutService
        return CoachPayoutService(store)

    def test_pay_coach_transfers_each_session(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        _, s1 = self._paid_session(store, repo, pid, opts, coach)
        _, s2 = self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.side_effect = [MagicMock(id="tr_1"), MagicMock(id="tr_2")]
        result = self._service(store).pay_coach(coach["id"], "admin")
        assert result["status"] == "paid"
        assert result["amount_cents"] == 2 * 2275 and result["sessions"] == 2
        call = mock_stripe.Transfer.create.call_args_list[0].kwargs
        assert call["destination"] == "acct_coach"
        assert call["source_transaction"] == "ch_1"
        assert call["amount"] == 2275
        assert repo.get_session(s1["id"])["stripe_transfer_id"] == "tr_1"
        assert repo.payable_sessions() == []
        with pytest.raises(ValueError, match="Nothing to pay"):
            self._service(store).pay_coach(coach["id"], "admin")

    def test_not_payable_until_done_or_hold(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        _, s = self._paid_session(store, repo, pid, opts, coach, done=False)
        assert repo.payable_sessions() == []
        later = datetime.now(timezone.utc) + timedelta(days=8)
        assert [p["id"] for p in repo.payable_sessions(now=later)] == [s["id"]]

    def test_needs_payout_account(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._paid_session(store, repo, pid, opts, coach)
        with pytest.raises(ValueError, match="setting up payouts"):
            self._service(store).pay_coach(coach["id"], "admin")
        mock_stripe.Transfer.create.assert_not_called()

    def test_failed_transfer_stays_owed(self, mock_stripe, tmp_path):
        import stripe as real_stripe
        mock_stripe.StripeError = real_stripe.StripeError
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.side_effect = real_stripe.InvalidRequestError("nope", None)
        result = self._service(store).pay_coach(coach["id"], "admin")
        assert result["status"] == "failed" and result["sessions"] == 0
        assert [p["id"] for p in repo.payable_sessions()] == [s["id"]]

    def test_real_stripe_objects_not_dicts(self, mock_stripe, tmp_path):
        """Jan 2027: stripe-python objects have no .get(); Pay now crashed and
        left a $0 payout on "Sending". Use real Stripe objects, not dicts."""
        import stripe as real_stripe
        mock_stripe.StripeError = real_stripe.StripeError
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        self._partner_ready(repo)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.return_value = \
            real_stripe.PaymentIntent.construct_from(
                {"id": "pi_123", "latest_charge": "ch_real"}, "sk_test")
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_1")
        result = self._service(store).pay_coach(coach["id"], "admin")
        assert result["status"] == "paid" and result["amount_cents"] == 2275
        assert mock_stripe.Transfer.create.call_args.kwargs["source_transaction"] == "ch_real"
        assert repo.list_payouts()[0]["status"] == "paid"
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_pso")
        assert self._service(store).pay_partner("admin")["amount_cents"] == 525

    def test_expanded_charge_object(self, mock_stripe, tmp_path):
        import stripe as real_stripe
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.return_value = \
            real_stripe.PaymentIntent.construct_from(
                {"id": "pi_123", "latest_charge": {"id": "ch_x", "object": "charge"}},
                "sk_test")
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_1")
        self._service(store).pay_coach(coach["id"], "admin")
        assert mock_stripe.Transfer.create.call_args.kwargs["source_transaction"] == "ch_x"

    def test_crash_on_our_side_finishes_payout_as_failed(self, mock_stripe, tmp_path):
        import stripe as real_stripe
        mock_stripe.StripeError = real_stripe.StripeError
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.side_effect = AttributeError("boom")
        result = self._service(store).pay_coach(coach["id"], "admin")
        assert result["status"] == "failed" and result["sessions"] == 0
        assert "nothing was sent" in result["errors"][0]
        mock_stripe.Transfer.create.assert_not_called()
        payout = repo.list_payouts()[0]
        assert payout["status"] == "failed" and payout["finished_at"]
        # Still owed, and no error saved, so a retry reuses the same key
        assert [p["id"] for p in repo.payable_sessions()] == [s["id"]]
        assert not repo.get_session(s["id"]).get("transfer_error")

    def test_stuck_sending_payouts_closed(self, mock_stripe, tmp_path):
        from repositories.coaching import close_stuck_payouts
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        old = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        stuck = repo.create_payout(coach["id"], "manual", None, "admin")
        fresh = repo.create_payout(coach["id"], "manual", None, "admin")
        used = repo.create_payout(coach["id"], "manual", None, "admin")
        assert repo.record_transfer(s["id"], used, "tr_1")
        with repo._connect() as conn:
            conn.execute("UPDATE coach_payouts SET created_at = ? WHERE id IN (?, ?)",
                         (old, stuck, used))
            assert close_stuck_payouts(conn) == 1
        rows = {p["id"]: p for p in repo.list_payouts()}
        assert rows[stuck]["status"] == "failed" and "nothing was sent" not in rows[stuck]["error"]
        assert "before anything was sent" in rows[stuck]["error"]
        assert rows[fresh]["status"] == "pending"   # may still be running
        assert rows[used]["status"] == "pending"    # paid something: left alone

    def test_refund_after_payout_flags_reversal(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        order, s = self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_1")
        self._service(store).pay_coach(coach["id"], "admin")
        store.refund_order(order["id"])
        assert repo.get_session(s["id"])["reversal_needed"] is True
        mock_stripe.Transfer.create_reversal.return_value = MagicMock(id="trr_1")
        self._service(store).reverse_session(s["id"], "admin")
        mock_stripe.Transfer.create_reversal.assert_called_once()
        assert repo.get_session(s["id"])["reversal_needed"] is False

    def test_monthly_run_once_and_only_when_on(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_1")
        next_month = (datetime.now(timezone.utc).replace(day=1) + timedelta(days=40)
                      ).replace(day=1, hour=12)
        with patch("services.store_checkout.STRIPE_SECRET_KEY", "sk_test"):
            svc = self._service(store)
            assert svc.run_monthly(next_month) == []  # auto pay off
            repo.set_setting("auto_payouts", "1")
            results = svc.run_monthly(next_month)
            assert len(results) == 1 and results[0]["amount_cents"] == 2275
            assert svc.run_monthly(next_month) == []  # already ran this month
        payouts = repo.list_payouts()
        assert payouts[0]["kind"] == "monthly"
        assert payouts[0]["period"] == next_month.strftime("%Y-%m")

    def test_monthly_skips_this_months_sales(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        self._paid_session(store, repo, pid, opts, coach)
        repo.set_setting("auto_payouts", "1")
        with patch("services.store_checkout.STRIPE_SECRET_KEY", "sk_test"):
            assert self._service(store).run_monthly(datetime.now(timezone.utc)) == []
        mock_stripe.Transfer.create.assert_not_called()

    def test_account_updated_webhook_marks_coach_ready(self, mock_stripe, tmp_path):
        from services.store_checkout import StoreCheckoutService
        store, repo, pid, opts, coach = _setup(tmp_path)
        repo.set_coach_stripe(coach["id"], "acct_coach")
        event = {"type": "account.updated", "account": "acct_coach", "data": {"object": {
            "id": "acct_coach", "payouts_enabled": True, "details_submitted": True,
            "charges_enabled": False, "capabilities": {"transfers": "active"}}}}
        result = StoreCheckoutService(repo=store).handle_event(event)
        assert result["reason"] == "coach account updated"
        assert repo.get_coach(coach["id"])["payouts_enabled"] is True

    def _partner_ready(self, repo):
        repo.set_setting("partner_stripe_account_id", "acct_pso")
        repo.set_partner_account_status("acct_pso", True, True)

    def test_three_way_split(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        # $35 sale: coach 65%, PSO 15%, Summit keeps 20%
        assert (s["coach_cents"], s["partner_cents"]) == (2275, 525)
        split = repo.split_totals()
        assert split["sales_cents"] == 3500 and split["summit_cents"] == 700

    def test_split_never_over_100(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        with pytest.raises(ValueError, match="most the coach can get is 85%"):
            repo.update_coach(coach["id"], payout_percent=90)
        with pytest.raises(ValueError, match="at most 35%"):
            repo.set_partner_percent(40)
        repo.set_partner_percent(10)
        repo.update_coach(coach["id"], payout_percent=90)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        assert (s["payout_percent"], s["partner_percent"]) == (90, 10)

    def test_percent_change_keeps_past_sales(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        repo.set_partner_percent(20)
        assert repo.get_session(s["id"])["partner_cents"] == 525

    def test_pay_partner_transfers_its_cut(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        svc = self._service(store)
        with pytest.raises(ValueError, match="PSO hasn't finished"):
            svc.pay_partner("admin")
        self._partner_ready(repo)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_pso")
        result = svc.pay_partner("admin")
        assert result["amount_cents"] == 525 and result["status"] == "paid"
        call = mock_stripe.Transfer.create.call_args.kwargs
        assert call["destination"] == "acct_pso" and call["amount"] == 525
        assert call["idempotency_key"] == f"summit-coaching-pso-{s['id']}"
        # The coach's cut is separate and still owed
        assert [p["id"] for p in repo.payable_sessions()] == [s["id"]]
        assert repo.partner_payable_sessions() == []
        assert repo.list_payouts()[0]["coach_name"] == "PSO"

    def test_partner_paid_outside_stripe(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        _, s = self._paid_session(store, repo, pid, opts, coach)
        result = self._service(store).record_partner_paid_outside("admin", "Invoice 12")
        assert result["amount_cents"] == 525
        mock_stripe.Transfer.create.assert_not_called()
        assert repo.get_session(s["id"])["partner_transfer_id"].startswith("manual-")
        assert repo.partner_payable_sessions() == []

    def test_reversal_takes_back_both(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        self._partner_ready(repo)
        order, s = self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.side_effect = [MagicMock(id="tr_c"), MagicMock(id="tr_p")]
        svc = self._service(store)
        svc.pay_coach(coach["id"], "admin")
        svc.pay_partner("admin")
        store.refund_order(order["id"])
        mock_stripe.Transfer.create_reversal.side_effect = [MagicMock(id="trr_c"),
                                                            MagicMock(id="trr_p")]
        result = svc.reverse_session(s["id"], "admin")
        assert result["reversal_ids"] == ["trr_c", "trr_p"]
        amounts = [c.kwargs["amount"] for c in
                   mock_stripe.Transfer.create_reversal.call_args_list]
        assert amounts == [2275, 525]

    def test_monthly_run_pays_partner_too(self, mock_stripe, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        self._ready(repo, coach)
        self._partner_ready(repo)
        self._paid_session(store, repo, pid, opts, coach)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.side_effect = [MagicMock(id="tr_c"), MagicMock(id="tr_p")]
        next_month = (datetime.now(timezone.utc).replace(day=1) + timedelta(days=40)
                      ).replace(day=1, hour=12)
        repo.set_setting("auto_payouts", "1")
        with patch("services.store_checkout.STRIPE_SECRET_KEY", "sk_test"):
            results = self._service(store).run_monthly(next_month)
        assert sorted(r["amount_cents"] for r in results) == [525, 2275]
        assert repo.partner_monthly_payout_exists(next_month.strftime("%Y-%m"))

    def test_account_updated_webhook_marks_partner_ready(self, mock_stripe, tmp_path):
        from services.store_checkout import StoreCheckoutService
        store, repo, *_ = _setup(tmp_path)
        repo.set_setting("partner_stripe_account_id", "acct_pso")
        event = {"type": "account.updated", "account": "acct_pso", "data": {"object": {
            "id": "acct_pso", "payouts_enabled": True, "details_submitted": True,
            "charges_enabled": False, "capabilities": {"transfers": "active"}}}}
        result = StoreCheckoutService(repo=store).handle_event(event)
        assert result["reason"] == "coaching partner account updated"
        assert repo.partner_account()["payouts_enabled"] is True


# ----------------------------------------------------------------------
# API
# ----------------------------------------------------------------------

@pytest.fixture()
def store_repo(tmp_path):
    repo = StoreRepository(db_path=tmp_path / "store.db")
    with patch("routes.api.store._repo", return_value=repo), \
            patch("routes.api.coaching._store", return_value=repo):
        yield repo


def _login(client, user_id, provider="discord"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = "Someone"
        sess["auth_provider"] = provider


class TestApi:
    def _listing(self, store_repo):
        repo = CoachingRepository(store_repo)
        pid = store_repo.create_product(sku="COACH", name="Coaching", price_cents=0,
                                        stock_quantity=100, product_type="coaching")
        repo.create_option(pid, "Deck review", 1500)
        coach = repo.add_coach(COACH_USER, "coachy", display_name="Coach Ana")
        return pid, coach

    def test_public_listing(self, client, store_repo):
        pid, coach = self._listing(store_repo)
        data = client.get(f"/api/store/coaching/{pid}").get_json()
        assert [o["name"] for o in data["options"]] == ["Deck review"]
        assert data["coaches"][0]["display_name"] == "Coach Ana"
        assert "payout_percent" not in data["coaches"][0]
        assert "stripe_account_id" not in data["coaches"][0]

    def test_admin_only(self, client, store_repo):
        _login(client, "regular_user_1")
        assert client.get("/api/store/admin/coaching").status_code == 403
        assert client.post("/api/store/admin/coaching/coaches",
                           json={"user_id": "333333333333333333"}).status_code == 403

    def test_admin_adds_coach_and_dm_queued(self, client, store_repo):
        with patch("utils.store_auth.STORE_ADMIN_IDS", ["store_admin_1"]):
            _login(client, "store_admin_1")
            r = client.post("/api/store/admin/coaching/coaches", json={
                "user_id": "333333333333333333", "username": "newcoach",
                "display_name": "New Coach", "payout_percent": 75})
            assert r.status_code == 201
            data = client.get("/api/store/admin/coaching").get_json()
        coach = [c for c in data["coaches"] if c["display_name"] == "New Coach"][0]
        assert coach["payout_percent"] == 75
        dms = store_repo.fetch_pending_notifications(("discord_dm",))
        assert any(d["recipient"] == "333333333333333333" for d in dms)

    def test_coach_page_and_mark_done(self, client, store_repo):
        pid, coach = self._listing(store_repo)
        repo = CoachingRepository(store_repo)
        order = store_repo.create_order(
            user_id=BUYER, username="Buyer", shipping_address={},
            items=[{"product_id": pid, "quantity": 1,
                    "option_ids": [repo.list_options(pid)[0]["id"]], "coach_id": coach["id"]}])
        store_repo.mark_paid(order["id"])
        repo.mark_session_paid(order["id"], "pi_1")
        s = repo.get_session_for_order(order["id"])
        _login(client, BUYER)
        assert client.get("/api/coaching/me").get_json()["coach"] is None
        assert client.post(f"/api/coaching/sessions/{s['id']}/done").status_code == 404
        _login(client, COACH_USER)
        me = client.get("/api/coaching/me").get_json()
        assert me["coach"]["display_name"] == "Coach Ana"
        assert me["sessions"][0]["buyer_username"] == "Buyer"
        assert client.post(f"/api/coaching/sessions/{s['id']}/done").status_code == 200
        assert repo.get_session(s["id"])["status"] == "done"

    @patch("utils.store_auth.STORE_ADMIN_IDS", ["store_admin_1"])
    def test_partner_setup_link_needs_key(self, client, store_repo):
        r = client.post("/api/coaching/partner-setup", json={"key": "guess"})
        assert r.status_code == 403
        _login(client, "store_admin_1")
        url = client.post("/api/store/admin/coaching/partner/setup-link").get_json()["url"]
        key = url.split("key=")[1]
        calls = []

        def fake_v2(method, path, body=None, params=None):
            calls.append((method, path, body))
            if path == "/core/accounts":
                return {"id": "acct_pso"}
            return {"url": "https://stripe/x"}

        with patch("services.coaching_payouts.CoachPayoutService.is_configured",
                   return_value=True), \
                patch("services.coaching_payouts._v2", side_effect=fake_v2):
            r = client.post("/api/coaching/partner-setup", json={"key": key})
            assert r.status_code == 400 and r.get_json()["needs_email"]
            r = client.post("/api/coaching/partner-setup",
                            json={"key": key, "email": "pay@pso.example"})
        assert r.status_code == 200 and r.get_json()["url"] == "https://stripe/x"
        body = calls[0][2]
        # Accounts v2 recipient, Express dashboard, Summit carries losses (no v1 type)
        assert "type" not in body and body["dashboard"] == "express"
        assert body["identity"]["entity_type"] == "company"
        assert body["contact_email"] == "pay@pso.example"
        assert body["defaults"]["responsibilities"] == {"fees_collector": "application",
                                                        "losses_collector": "application"}
        assert body["configuration"]["recipient"]["capabilities"]["stripe_balance"][
            "stripe_transfers"] == {"requested": True}
        assert calls[1][1] == "/core/account_links"
        # Stripe rejects anything beyond return/refresh URLs here
        assert set(calls[1][2]["use_case"]["account_onboarding"]) == {"return_url",
                                                                     "refresh_url"}
        assert CoachingRepository(store_repo).partner_account()["stripe_account_id"] == "acct_pso"
        # A new link stops the old one
        client.post("/api/store/admin/coaching/partner/setup-link", json={"new": True})
        assert client.post("/api/coaching/partner-setup",
                           json={"key": key}).status_code == 403

    @patch("utils.store_auth.STORE_ADMIN_IDS", ["store_admin_1"])
    def test_admin_sets_partner_percent(self, client, store_repo):
        self._listing(store_repo)
        _login(client, "store_admin_1")
        r = client.put("/api/store/admin/coaching/settings", json={"partner_percent": 50})
        assert r.status_code == 400
        r = client.put("/api/store/admin/coaching/settings", json={"partner_percent": 20})
        assert r.get_json()["partner_percent"] == 20
        data = client.get("/api/store/admin/coaching").get_json()
        assert data["partner"]["percent"] == 20 and data["partner"]["name"] == "PSO"

    def test_coach_onboarding_v2_and_stripe_reason_shown(self, client, store_repo):
        import stripe as real_stripe
        self._listing(store_repo)
        _login(client, COACH_USER)
        with patch("services.coaching_payouts.CoachPayoutService.is_configured",
                   return_value=True), \
                patch("services.coaching_payouts._v2",
                      side_effect=real_stripe.InvalidRequestError("Platform profile not done", None)):
            r = client.post("/api/coaching/me/payouts/onboard", json={"email": "c@x.example"})
        assert r.status_code == 502
        assert r.get_json()["error"] == "Stripe said: Platform profile not done"


class TestRecipientStatus:
    def test_ready_only_when_transfers_active(self):
        from services.coaching_payouts import recipient_ready
        pending = {"configuration": {"recipient": {"capabilities": {"stripe_balance": {
            "stripe_transfers": {"status": "pending"}}}}},
            "requirements": {"summary": {"minimum_deadline": {"status": "currently_due"}}}}
        assert recipient_ready(pending) == (False, False)
        active = {"configuration": {"recipient": {"capabilities": {"stripe_balance": {
            "stripe_transfers": {"status": "active"}}}}}}
        assert recipient_ready(active) == (True, True)


class TestCoachServices:
    def test_coach_service_only_bookable_with_that_coach(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        other = repo.add_coach("333333333333333333", "other", display_name="Coach Bo")
        own = repo.add_coach_service(coach["id"], "Cube draft review", 2500, "Replays welcome")
        order = store.create_order(
            user_id=BUYER, username="Buyer", shipping_address={},
            items=[{"product_id": pid, "quantity": 1, "option_ids": [own, opts["deck"]],
                    "coach_id": coach["id"], "note": ""}])
        assert store.get_order(order["id"])["total_cents"] == 4000
        with pytest.raises(ValueError, match="doesn't offer"):
            store.create_order(
                user_id=BUYER, username="Buyer", shipping_address={},
                items=[{"product_id": pid, "quantity": 1, "option_ids": [own],
                        "coach_id": other["id"], "note": ""}])

    def test_shared_option_limits_ignore_own_services(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        own = repo.add_coach_service(coach["id"], "Sealed coaching", 3000)
        repo.update_coach(coach["id"], option_ids=[opts["deck"]])
        from repositories.coaching import coach_offers
        c = repo.get_coach(coach["id"])
        assert coach_offers(c, repo.get_option(own))
        assert coach_offers(c, repo.get_option(opts["deck"]))
        assert not coach_offers(c, repo.get_option(opts["live"]))

    def test_price_limits_and_ownership(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        with pytest.raises(ValueError, match="between"):
            repo.add_coach_service(coach["id"], "Free chat", 0)
        own = repo.add_coach_service(coach["id"], "Deck tune", 1000)
        other = repo.add_coach("333333333333333333", "other", display_name="Coach Bo")
        with pytest.raises(LookupError):
            repo.update_coach_service(other["id"], own, price_cents=500)
        with pytest.raises(LookupError):  # shared options aren't a coach's to edit
            repo.update_coach_service(coach["id"], opts["deck"], price_cents=500)
        repo.update_coach_service(coach["id"], own, price_cents=1200, is_active=False)
        assert repo.get_option(own)["price_cents"] == 1200
        assert repo.get_option(own)["is_active"] == 0


class TestCoachServicesApi:
    def test_coach_adds_service_and_listing_shows_it_under_coach(self, client, store_repo):
        repo = CoachingRepository(store_repo)
        pid = store_repo.create_product(sku="COACH", name="Coaching", price_cents=0,
                                        stock_quantity=100, product_type="coaching")
        coach = repo.add_coach(COACH_USER, "coachy", display_name="Coach Ana")
        other = repo.add_coach("333333333333333333", "other", display_name="Coach Bo")
        repo.create_option(pid, "Deck review", 1500)
        _login(client, BUYER)
        assert client.post("/api/coaching/me/services",
                           json={"name": "X", "price_cents": 1000}).status_code == 403
        _login(client, COACH_USER)
        r = client.post("/api/coaching/me/services",
                        json={"name": "Limited coaching", "price_cents": 2000,
                              "description": "Draft + games"})
        assert r.status_code == 201
        own = r.get_json()["id"]
        me = client.get("/api/coaching/me").get_json()
        assert [s["name"] for s in me["services"]] == ["Limited coaching"]
        data = client.get(f"/api/store/coaching/{pid}").get_json()
        by_id = {c["id"]: c for c in data["coaches"]}
        assert own in by_id[coach["id"]]["offers"]
        assert own not in by_id[other["id"]]["offers"]
        # Hidden services leave the listing
        assert client.patch(f"/api/coaching/me/services/{own}",
                            json={"is_active": False}).status_code == 200
        data = client.get(f"/api/store/coaching/{pid}").get_json()
        assert own not in [o["id"] for o in data["options"]]

    def test_coach_card_marks_coaches_taking_bookings(self, client, store_repo):
        repo = CoachingRepository(store_repo)
        assert client.get(f"/api/coaching/coach-card/{COACH_USER}").get_json()["coach"] is None
        pid = store_repo.create_product(sku="COACH", name="Coaching", price_cents=0,
                                        stock_quantity=100, product_type="coaching")
        coach = repo.add_coach(COACH_USER, "coachy", display_name="Coach Ana")
        # Offers nothing yet: no marker
        assert client.get(f"/api/coaching/coach-card/{COACH_USER}").get_json()["coach"] is None
        repo.add_coach_service(coach["id"], "Deck review", 1500)
        data = client.get(f"/api/coaching/coach-card/{COACH_USER}").get_json()
        assert data == {"coach": {"id": coach["id"], "display_name": "Coach Ana"},
                        "product_id": pid}
        assert client.get("/api/coaching/coach-card/999").get_json()["coach"] is None
        repo.update_coach(coach["id"], is_active=False)
        assert client.get(f"/api/coaching/coach-card/{COACH_USER}").get_json()["coach"] is None


class TestServiceDetails:
    def test_details_are_checked_and_saved(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        sid = repo.add_coach_service(coach["id"], "Replay breakdown", 2500,
                                     delivery="replay", turnaround_days=3,
                                     questions=["Replay links?", " ", "Your deck?"])
        o = repo.get_option(sid)
        assert (o["delivery"], o["turnaround_days"]) == ("replay", 3)
        assert o["questions"] == ["Replay links?", "Your deck?"]
        repo.update_coach_service(coach["id"], sid, delivery="video")
        assert repo.get_option(sid)["delivery"] == "video"
        with pytest.raises(ValueError):
            repo.update_coach_service(coach["id"], sid, delivery="carrier pigeon")
        with pytest.raises(ValueError):
            repo.update_coach_service(coach["id"], sid, duration_minutes=5)
        with pytest.raises(ValueError):
            repo.update_coach_service(coach["id"], sid, questions=["q"] * 6)
        repo.update_coach_service(coach["id"], sid, turnaround_days=None)
        assert repo.get_option(sid)["turnaround_days"] is None

    def test_answers_required_and_saved_on_session(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        repo.update_option(opts["deck"], questions=["Deck link?"])
        with pytest.raises(ValueError, match="Deck link"):
            _book(store, pid, opts, coach, option_keys=("deck",))
        order = store.create_order(
            user_id=BUYER, username="Buyer", shipping_address={},
            items=[{"product_id": pid, "quantity": 1, "option_ids": [opts["deck"]],
                    "coach_id": coach["id"],
                    "answers": {f"{opts['deck']}:0": "curiosa.io/decks/abc"}}])
        s = repo.get_session_for_order(order["id"])
        assert s["answers"] == [{"option": "Deck review", "question": "Deck link?",
                                 "answer": "curiosa.io/decks/abc"}]

    def test_paused_and_full_coaches_refuse_bookings(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        repo.update_coach(coach["id"], bookings_paused=True)
        with pytest.raises(ValueError, match="isn't taking bookings"):
            _book(store, pid, opts, coach)
        repo.update_coach(coach["id"], bookings_paused=False, max_open=1)
        order = _book(store, pid, opts, coach)
        repo.mark_session_paid(order["id"], "pi_1")
        assert repo.booking_state(repo.get_coach(coach["id"])) == "full"
        with pytest.raises(ValueError, match="fully booked"):
            _book(store, pid, opts, coach)
        s = repo.get_session_for_order(order["id"])
        repo.mark_session_done(s["id"], COACH_USER, "https://docs.example/n")
        assert repo.booking_state(repo.get_coach(coach["id"])) == "open"
        assert repo.get_session(s["id"])["delivery_url"] == "https://docs.example/n"
        with pytest.raises(ValueError):
            repo.update_coach(coach["id"], tags=[f"t{i}" for i in range(9)])

    def test_only_buyer_rates_done_sessions(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        order = _book(store, pid, opts, coach)
        repo.mark_session_paid(order["id"], "pi_1")
        s = repo.get_session_for_order(order["id"])
        assert repo.rate_session(s["id"], BUYER, 5) is False  # not done yet
        repo.mark_session_done(s["id"], COACH_USER)
        assert repo.rate_session(s["id"], COACH_USER, 5) is False
        assert repo.rate_session(s["id"], BUYER, 4, "Great notes") is True
        with pytest.raises(ValueError):
            repo.rate_session(s["id"], BUYER, 6)
        assert repo.coach_ratings()[coach["id"]] == {"avg": 4.0, "count": 1}


class TestCoachProfileApi:
    def test_profile_listing_done_and_rating(self, client, store_repo):
        repo = CoachingRepository(store_repo)
        pid = store_repo.create_product(sku="COACH", name="Coaching", price_cents=0,
                                        stock_quantity=100, product_type="coaching")
        coach = repo.add_coach(COACH_USER, "coachy", display_name="Coach Ana")
        repo.create_option(pid, "Deck review", 1500, questions=["Deck link?"])
        _login(client, COACH_USER)
        r = client.patch("/api/coaching/me/profile", json={
            "availability": "Weeknights", "timezone": "Eastern", "tags": ["Limited"],
            "max_open": 3})
        assert r.status_code == 200
        assert client.patch("/api/coaching/me/profile",
                            json={"max_open": 99}).status_code == 400
        me = client.get("/api/coaching/me").get_json()
        assert me["coach"]["availability"] == "Weeknights" and me["coach"]["max_open"] == 3
        listing = client.get(f"/api/store/coaching/{pid}").get_json()
        c = listing["coaches"][0]
        assert (c["state"], c["tags"], c["timezone"]) == ("open", ["Limited"], "Eastern")
        assert listing["options"][0]["questions"] == ["Deck link?"]
        client.patch("/api/coaching/me/profile", json={"bookings_paused": True})
        assert client.get(f"/api/coaching/coach-card/{COACH_USER}").get_json()["coach"] is None
        assert client.get(f"/api/store/coaching/{pid}").get_json()["coaches"][0]["state"] == "paused"

    def test_done_link_queues_buyer_notice_and_buyer_rates(self, client, store_repo):
        repo = CoachingRepository(store_repo)
        pid = store_repo.create_product(sku="COACH", name="Coaching", price_cents=0,
                                        stock_quantity=100, product_type="coaching")
        coach = repo.add_coach(COACH_USER, "coachy", display_name="Coach Ana")
        opt = repo.create_option(pid, "Deck review", 1500)
        order = store_repo.create_order(
            user_id=BUYER, username="Buyer", shipping_address={},
            items=[{"product_id": pid, "quantity": 1, "option_ids": [opt],
                    "coach_id": coach["id"]}])
        repo.mark_session_paid(order["id"], "pi_1")
        s = repo.get_session_for_order(order["id"])
        _login(client, COACH_USER)
        assert client.post(f"/api/coaching/sessions/{s['id']}/done",
                           json={"delivery_url": "ftp://x"}).status_code == 400
        assert client.post(f"/api/coaching/sessions/{s['id']}/done",
                           json={"delivery_url": "https://docs.example/n"}).status_code == 200
        with store_repo._connect() as conn:
            row = conn.execute("SELECT recipient FROM notifications WHERE channel = "
                               "'coaching_done'").fetchone()
        assert row[0] == BUYER
        _login(client, BUYER)
        assert client.post(f"/api/coaching/sessions/{s['id']}/rate",
                           json={"rating": 5, "comment": "Loved it"}).status_code == 200
        mine = client.get("/api/store/orders/mine").get_json()["orders"][0]
        assert mine["coaching"]["rating"] == 5
        assert mine["coaching"]["delivery_url"] == "https://docs.example/n"


class TestCoachingSetup:
    def test_one_click_setup_makes_one_listing(self, client, store_repo, monkeypatch):
        monkeypatch.setattr("routes.api.coaching.is_store_admin", lambda: True, raising=False)
        monkeypatch.setattr("utils.store_auth.is_store_admin", lambda: True)
        r = client.post("/api/store/admin/coaching/setup")
        assert r.status_code == 201 and r.get_json()["created"] is True
        again = client.post("/api/store/admin/coaching/setup").get_json()
        assert again == {"product_id": r.get_json()["product_id"], "created": False}
        p = store_repo.get_product(again["product_id"])
        assert p["product_type"] == "coaching" and p["is_active"]
        # Starts hidden: no Coaching tab, nothing in the public catalog
        assert p["is_private"]
        assert all(x["id"] != p["id"] for x in client.get("/api/store/products").get_json()["products"])

    def test_go_live_and_hide(self, client, store_repo, monkeypatch):
        monkeypatch.setattr("utils.store_auth.is_store_admin", lambda: True)
        assert client.post("/api/store/admin/coaching/live", json={"live": True}).status_code == 404
        pid = client.post("/api/store/admin/coaching/setup").get_json()["product_id"]
        r = client.post("/api/store/admin/coaching/live", json={"live": True})
        assert r.get_json() == {"product_id": pid, "live": True}
        assert not store_repo.get_product(pid)["is_private"]
        assert any(x["id"] == pid for x in client.get("/api/store/products").get_json()["products"])
        # Setup again doesn't hide a live listing
        client.post("/api/store/admin/coaching/setup")
        assert not store_repo.get_product(pid)["is_private"]
        client.post("/api/store/admin/coaching/live", json={"live": False})
        assert store_repo.get_product(pid)["is_private"]

    def test_menu_dot_waits_for_go_live(self, client, store_repo, monkeypatch):
        from services import new_content
        monkeypatch.setattr("utils.store_auth.is_store_admin", lambda: True)
        monkeypatch.setattr("repositories.store.STORE_DB_PATH", store_repo.db_path)
        client.post("/api/store/admin/coaching/setup")
        assert new_content.latest_store_product() is None
        # Even a listing made public by hand doesn't announce itself
        pid = [p for p in store_repo.list_products(include_inactive=True)
               if p.get("product_type") == "coaching"][0]["id"]
        store_repo.set_private(pid, False)
        assert new_content.latest_store_product() is None
        store_repo.set_private(pid, True)
        client.post("/api/store/admin/coaching/live", json={"live": True})
        item = new_content.latest_store_product()
        assert item["text"] == "Coaching is open in the Summit Store"
        assert item["link"] == "/store?storefront=coaching"
        client.post("/api/store/admin/coaching/live", json={"live": False})
        assert new_content.latest_store_product() is None


# ----------------------------------------------------------------------
# Deleting a past coach's account
# ----------------------------------------------------------------------

class TestDeleteCoach:
    def _paid(self, store, repo, pid, opts, coach):
        order = _book(store, pid, opts, coach)
        _pay(store, order)
        return order, repo.get_session_for_order(order["id"])

    def test_delete_hides_coach_everywhere_but_keeps_records(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        repo.add_coach_service(coach["id"], "Limited coaching", 2000)
        order, s = self._paid(store, repo, pid, opts, coach)
        repo.mark_session_done(s["id"], COACH_USER)
        store.refund_order(order["id"])  # nothing owed now
        repo.set_coach_stripe(coach["id"], "acct_old")
        repo.update_coach(coach["id"], is_active=False)
        repo.delete_coach(coach["id"], "admin")

        assert repo.get_coach_by_user(COACH_USER) is None
        assert repo.get_coach_by_user(COACH_USER, include_deleted=True) is not None
        assert repo.list_coaches(include_inactive=True) == []
        row = repo.get_coach(coach["id"])
        assert row["deleted_at"] and row["stripe_account_id"] is None
        assert repo.get_coach_by_account("acct_old") is None
        # The past session still shows who coached it
        assert repo.get_session(s["id"])["coach_name"] == "Coach Ana"
        assert repo.coach_services(coach["id"], include_inactive=False) == []

    def test_open_session_or_money_owed_blocks_delete(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        _, s = self._paid(store, repo, pid, opts, coach)
        with pytest.raises(ValueError, match="not done yet"):
            repo.delete_coach(coach["id"])
        repo.mark_session_done(s["id"], COACH_USER)
        with pytest.raises(ValueError, match="still owed"):
            repo.delete_coach(coach["id"])
        with repo._connect() as conn:
            conn.execute("UPDATE coaching_sessions SET stripe_transfer_id = 'tr_1' "
                         "WHERE id = ?", (s["id"],))
        repo.delete_coach(coach["id"])
        assert repo.get_coach_by_user(COACH_USER) is None

    def test_deleted_coach_can_be_added_again_fresh(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        repo.update_coach(coach["id"], is_active=False, bookings_paused=True)
        repo.delete_coach(coach["id"])
        again = repo.add_coach(COACH_USER, "coachy2", display_name="Ana B",
                               payout_percent=70)
        assert again["id"] == coach["id"]
        assert again["is_active"] and not again.get("deleted_at")
        assert again["display_name"] == "Ana B" and again["payout_percent"] == 70
        assert not again["bookings_paused"]
        assert repo.get_coach_by_user(COACH_USER)["id"] == coach["id"]

    def test_api_delete(self, client, store_repo):
        repo = CoachingRepository(store_repo)
        coach = repo.add_coach(COACH_USER, "coachy", display_name="Coach Ana")
        url = f"/api/store/admin/coaching/coaches/{coach['id']}"
        _login(client, "regular_user_1")
        assert client.delete(url).status_code == 403
        with patch("utils.store_auth.STORE_ADMIN_IDS", ["store_admin_1"]):
            _login(client, "store_admin_1")
            assert client.delete(url).status_code == 200
            assert client.delete(url).status_code == 404
            data = client.get("/api/store/admin/coaching").get_json()
            assert data["coaches"] == []
        _login(client, COACH_USER)
        assert client.get("/api/coaching/me").get_json()["coach"] is None


class TestCoachingStats:
    def _sold(self, store, repo, pid, opts, coach, keys=("deck",), buyer=BUYER):
        order = store.create_order(
            user_id=buyer, username="Buyer", shipping_address={},
            items=[{"product_id": pid, "quantity": 1,
                    "option_ids": [opts[k] for k in keys], "coach_id": coach["id"]}])
        _pay(store, order)
        return order, repo.get_session_for_order(order["id"])

    def test_totals_per_coach_services_and_months(self, tmp_path):
        store, repo, pid, opts, coach = _setup(tmp_path)
        repo.update_option(opts["deck"], turnaround_days=2)
        other = repo.add_coach("444444444444444444", "other", display_name="Coach Bo")
        _, s1 = self._sold(store, repo, pid, opts, coach, ("deck",))
        _, s2 = self._sold(store, repo, pid, opts, coach, ("deck", "game"))
        _, s3 = self._sold(store, repo, pid, opts, other, ("live",), buyer="555555555555555555")
        o4, _ = self._sold(store, repo, pid, opts, other, ("game",), buyer="555555555555555555")
        store.refund_order(o4["id"])
        repo.mark_session_done(s1["id"], COACH_USER)
        repo.rate_session(s1["id"], BUYER, 5)
        repo.mark_session_done(s3["id"], "444444444444444444")
        # s3 finished 4 days after it was paid
        with repo._connect() as conn:
            paid = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
            conn.execute("UPDATE coaching_sessions SET paid_at = ? WHERE id = ?", (paid, s3["id"]))

        stats = repo.stats()
        t = stats["totals"]
        assert t["bookings"] == 3 and t["refunded"] == 1
        assert t["sales_cents"] == 1500 + 3500 + 4000
        assert t["avg_order_cents"] == 3000
        assert t["buyers"] == 2 and t["repeat_buyers"] == 1
        assert t["done"] == 2 and t["open"] == 1
        assert t["avg_rating"] == 5 and t["ratings"] == 1
        # Only the deck review promises a turnaround (2 days), and it was on time
        assert t["on_time"] == 1 and t["on_time_known"] == 1
        assert 47 < t["avg_turnaround_hours"] < 49

        by_name = {c["name"]: c for c in stats["coaches"]}
        assert by_name["Coach Ana"]["bookings"] == 2 and by_name["Coach Ana"]["sales_cents"] == 5000
        assert by_name["Coach Bo"]["bookings"] == 1 and by_name["Coach Bo"]["refunded"] == 1
        assert [c["name"] for c in stats["coaches"]] == ["Coach Ana", "Coach Bo"]
        assert stats["services"][0] == {"name": "Deck review", "bookings": 2, "sales_cents": 3000}
        assert sum(m["bookings"] for m in stats["by_month"]) == 3

        # A window that starts after everything was booked
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        assert repo.stats(future)["totals"]["bookings"] == 0

    def test_admin_endpoint(self, client, store_repo):
        repo = CoachingRepository(store_repo)
        pid = store_repo.create_product(sku="COACH", name="Coaching", price_cents=0,
                                        stock_quantity=100, product_type="coaching")
        repo.create_option(pid, "Deck review", 1500)
        coach = repo.add_coach(COACH_USER, "coachy", display_name="Coach Ana")
        from repositories.item_views import ItemViewsRepository
        views = ItemViewsRepository()
        views.record("coaching", "store_tab", "v1")
        views.record("coaching", "store_tab", "v2")
        views.record("coaching", f"coach-{coach['id']}", "v1")

        _login(client, "regular_user_1")
        assert client.get("/api/store/admin/coaching/stats").status_code == 403
        with patch("utils.store_auth.STORE_ADMIN_IDS", ["store_admin_1"]):
            _login(client, "store_admin_1")
            data = client.get("/api/store/admin/coaching/stats?days=30").get_json()
        assert data["days"] == 30
        assert data["totals"]["bookings"] == 0
        assert data["views"]["store_tab"] == 2 and data["views"]["coach_links"] == 1
        # Coaches with no bookings still get a row, with their link views
        assert data["coaches"] == [{**{k: data["coaches"][0][k] for k in data["coaches"][0]},
                                    "name": "Coach Ana", "bookings": 0, "link_views": 1}]
