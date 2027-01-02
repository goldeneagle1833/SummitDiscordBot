"""Invited sellers: invites, payout setup, sales split, payouts, refunds, routes."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from repositories.sellers import SellerRepository, split_sale
from repositories.store import StoreRepository

SELLER_USER = "333333333333333333"
OTHER_USER = "444444444444444444"
ADDRESS = {"name": "Buyer", "line1": "1 Main St", "city": "Columbus",
           "state": "OH", "postal": "43004", "country": "US"}


def _setup(tmp_path, percent=10):
    store = StoreRepository(db_path=tmp_path / "store.db")
    sellers = SellerRepository(store)
    invite = sellers.create_invite("Posey Tokens", percent, "admin")
    sid = sellers.accept_invite(invite["token"], SELLER_USER, "posey")
    return store, sellers, sid


def _ready(sellers, sid):
    sellers.set_account(sid, "acct_seller")
    sellers.set_account_status("acct_seller", True, True)


def _token(store, sid, price=600):
    return store.create_product(sku=f"TOK-{price}-{sid}", name="Horns token",
                                price_cents=price, stock_quantity=20, storefront_id=sid,
                                shipping_cents=150)


def _paid_order(store, pid, qty=2, pi="pi_1"):
    from services.store_checkout import StoreCheckoutService
    order = store.create_order(user_id="buyer_1", username="Buyer",
                               items=[{"product_id": pid, "quantity": qty}],
                               shipping_address=ADDRESS, shipping_cents=150)
    store.attach_payment(order["id"], "stripe", f"cs_{order['id']}")
    event = {"type": "checkout.session.completed", "data": {"object": {
        "id": f"cs_{order['id']}", "payment_status": "paid", "payment_intent": pi,
        "amount_total": store.get_order(order["id"])["total_cents"], "currency": "usd",
        "metadata": {"order_id": str(order["id"])}}}}
    with patch("services.store_notifications.StoreNotificationService"):
        result = StoreCheckoutService(repo=store).handle_event(event)
    assert result["handled"], result
    return store.get_order(order["id"])


def _age_shipment(store, order_id, days=8):
    old = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with store._connect() as conn:
        conn.execute("UPDATE orders SET shipped_at = ? WHERE id = ?", (old, order_id))


class TestInvites:
    def test_accept_makes_hidden_seller_storefront(self, tmp_path):
        store, sellers, sid = _setup(tmp_path, percent=12)
        sf = store.get_storefront(sid)
        assert sf["seller_mode"] == 1 and sf["summit_percent"] == 12
        assert sf["is_active"] == 0 and sf["slug"] == "posey-tokens"
        assert store.storefront_roles_for_user(SELLER_USER) == {sid: "manager"}
        assert not store.accepts_payments(sf)

    def test_invite_works_once(self, tmp_path):
        store = StoreRepository(db_path=tmp_path / "store.db")
        sellers = SellerRepository(store)
        invite = sellers.create_invite("A", 10, "admin")
        sellers.accept_invite(invite["token"], SELLER_USER, "posey")
        with pytest.raises(ValueError, match="already been used"):
            sellers.accept_invite(invite["token"], OTHER_USER, "other")

    def test_named_invite_only_for_that_player(self, tmp_path):
        store = StoreRepository(db_path=tmp_path / "store.db")
        sellers = SellerRepository(store)
        invite = sellers.create_invite("A", 10, "admin", invited_user_id=SELLER_USER)
        with pytest.raises(ValueError, match="someone else"):
            sellers.accept_invite(invite["token"], OTHER_USER, "other")
        assert sellers.accept_invite(invite["token"], SELLER_USER, "posey")

    def test_cancelled_and_expired_refused(self, tmp_path):
        store = StoreRepository(db_path=tmp_path / "store.db")
        sellers = SellerRepository(store)
        a = sellers.create_invite("A", 10, "admin")
        sellers.cancel_invite(a["id"])
        with pytest.raises(ValueError, match="cancelled"):
            sellers.accept_invite(a["token"], SELLER_USER, "posey")
        b = sellers.create_invite("B", 10, "admin")
        with store._connect() as conn:
            conn.execute("UPDATE seller_invites SET expires_at = '2000-01-01' WHERE id = ?",
                         (b["id"],))
        with pytest.raises(ValueError, match="expired"):
            sellers.accept_invite(b["token"], SELLER_USER, "posey")

    def test_taken_name_gets_new_slug(self, tmp_path):
        store = StoreRepository(db_path=tmp_path / "store.db")
        store.create_storefront("posey-tokens", "Other")
        sellers = SellerRepository(store)
        sid = sellers.accept_invite(sellers.create_invite("Posey Tokens", 10, "a")["token"],
                                    SELLER_USER, "posey")
        assert store.get_storefront(sid)["slug"] == "posey-tokens-2"

    def test_percent_checked(self, tmp_path):
        sellers = SellerRepository(StoreRepository(db_path=tmp_path / "store.db"))
        with pytest.raises(ValueError):
            sellers.create_invite("A", 101, "admin")
        with pytest.raises(ValueError):
            sellers.create_invite("", 10, "admin")


class TestPayoutAccount:
    def test_ready_account_opens_storefront_once(self, tmp_path):
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        sf = store.get_storefront(sid)
        assert sf["is_active"] == 1 and store.accepts_payments(sf)
        # An admin hides it later: a new account.updated doesn't show it again
        store.update_storefront(sid, is_active=0)
        sellers.set_account_status("acct_seller", False, True)
        sellers.set_account_status("acct_seller", True, True)
        assert store.get_storefront(sid)["is_active"] == 0

    def test_account_updated_webhook(self, tmp_path):
        from services.store_checkout import StoreCheckoutService
        store, sellers, sid = _setup(tmp_path)
        sellers.set_account(sid, "acct_v2")
        event = {"type": "account.updated", "data": {"object": {
            "id": "acct_v2", "configuration": {"recipient": {"capabilities": {
                "stripe_balance": {"stripe_transfers": {"status": "active"}}}}}}}}
        result = StoreCheckoutService(repo=store).handle_event(event)
        assert result == {"handled": True, "reason": "seller account updated"}
        assert store.get_storefront(sid)["seller_payouts_enabled"] == 1

    def test_checkout_on_summit_account_with_seller_shipping(self, tmp_path):
        from services.store_checkout import StoreCheckoutService
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        pid = _token(store, sid)
        with patch("services.store_checkout.stripe") as mock_stripe, \
                patch("services.store_checkout.free_shipping_role_ids",
                      return_value={"patreon"}):
            mock_stripe.checkout.Session.create.return_value = MagicMock(id="cs_1", url="u")
            StoreCheckoutService(repo=store).create_checkout(
                user_id="buyer_1", username="Buyer",
                items=[{"product_id": pid, "quantity": 1}],
                ship_state="OH", discord_roles=["patreon"])
            kwargs = mock_stripe.checkout.Session.create.call_args.kwargs
        assert "stripe_account" not in kwargs and "api_key" not in kwargs
        # Summit's free shipping for Patreon doesn't apply to a seller's listing
        assert any(li["price_data"]["product_data"]["name"] == "Shipping"
                   for li in kwargs["line_items"])


class TestSales:
    def test_default_cut_is_15(self, tmp_path):
        sellers = SellerRepository(StoreRepository(db_path=tmp_path / "store.db"))
        assert sellers.settings()["default_percent"] == 15

    def test_split(self):
        assert split_sale(1200, 150, 10) == (120, 1230)
        assert split_sale(999, 0, 15) == (149, 850)

    def test_paid_order_records_split(self, tmp_path):
        store, sellers, sid = _setup(tmp_path, percent=10)
        _ready(sellers, sid)
        order = _paid_order(store, _token(store, sid))
        sale = sellers.get_sale_for_order(order["id"])
        assert sale["items_cents"] == 1200 and sale["shipping_cents"] == 150
        assert sale["summit_cents"] == 120 and sale["seller_cents"] == 1230
        assert sale["status"] == "owed" and sale["payment_intent"] == "pi_1"
        # Changing the cut later leaves the sale alone
        sellers.set_percent(sid, 50)
        assert sellers.get_sale_for_order(order["id"])["summit_percent"] == 10

    def test_summit_orders_make_no_sale(self, tmp_path):
        store, sellers, sid = _setup(tmp_path)
        pid = store.create_product(sku="SUM", name="Summit", price_cents=500,
                                   stock_quantity=5)
        order = _paid_order(store, pid, qty=1)
        assert sellers.get_sale_for_order(order["id"]) is None

    def test_payable_only_after_shipped_and_hold(self, tmp_path):
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        order = _paid_order(store, _token(store, sid))
        assert sellers.payable_sales() == []
        store.mark_shipped(order["id"], "9400")
        assert sellers.payable_sales() == []
        _age_shipment(store, order["id"])
        assert [s["order_id"] for s in sellers.payable_sales()] == [order["id"]]
        seller = sellers.get_seller(sid)
        assert seller["payable_cents"] == 1230 and seller["owed_cents"] == 1230

    def test_refund_before_payout_voids_sale(self, tmp_path):
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        order = _paid_order(store, _token(store, sid))
        store.refund_order(order["id"])
        sale = sellers.get_sale_for_order(order["id"])
        assert sale["status"] == "refunded" and not sale["reversal_needed"]

    def test_backfill_missing_sale(self, tmp_path):
        from services.sellers import backfill_missing_sales
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        order = _paid_order(store, _token(store, sid))
        with store._connect() as conn:
            conn.execute("DELETE FROM seller_sales")
        assert backfill_missing_sales(store) == 1
        assert sellers.get_sale_for_order(order["id"])["seller_cents"] == 1230


@patch("services.seller_payouts.stripe")
class TestPayouts:
    def _service(self, store):
        from services.seller_payouts import SellerPayoutService
        return SellerPayoutService(store)

    def _shipped_sale(self, store, sid):
        order = _paid_order(store, _token(store, sid))
        store.mark_shipped(order["id"], "9400")
        _age_shipment(store, order["id"])
        return order

    def test_pay_seller(self, mock_stripe, tmp_path):
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        order = self._shipped_sale(store, sid)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_1")
        result = self._service(store).pay_seller(sid, "admin")
        assert result["status"] == "paid" and result["amount_cents"] == 1230
        call = mock_stripe.Transfer.create.call_args.kwargs
        assert call["destination"] == "acct_seller" and call["amount"] == 1230
        assert call["source_transaction"] == "ch_1"
        sale = sellers.get_sale_for_order(order["id"])
        assert sale["status"] == "paid" and sale["stripe_transfer_id"] == "tr_1"
        with pytest.raises(ValueError, match="Nothing to pay"):
            self._service(store).pay_seller(sid, "admin")

    def test_needs_ready_account(self, mock_stripe, tmp_path):
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        self._shipped_sale(store, sid)
        sellers.set_account_status("acct_seller", False, True)
        with pytest.raises(ValueError, match="hasn't finished"):
            self._service(store).pay_seller(sid, "admin")
        mock_stripe.Transfer.create.assert_not_called()

    def test_failed_transfer_stays_owed(self, mock_stripe, tmp_path):
        import stripe as real_stripe
        mock_stripe.StripeError = real_stripe.StripeError
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        order = self._shipped_sale(store, sid)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.side_effect = real_stripe.InvalidRequestError("nope", None)
        result = self._service(store).pay_seller(sid, "admin")
        assert result["status"] == "failed"
        sale = sellers.get_sale_for_order(order["id"])
        assert sale["status"] == "owed" and "nope" in sale["transfer_error"]

    def test_real_stripe_objects_not_dicts(self, mock_stripe, tmp_path):
        import stripe as real_stripe
        mock_stripe.StripeError = real_stripe.StripeError
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        self._shipped_sale(store, sid)
        mock_stripe.PaymentIntent.retrieve.return_value = \
            real_stripe.PaymentIntent.construct_from(
                {"id": "pi_1", "latest_charge": "ch_real"}, "sk_test")
        mock_stripe.checkout.Session.retrieve.return_value = \
            real_stripe.checkout.Session.construct_from(
                {"id": "cs_1", "payment_intent": "pi_1"}, "sk_test")
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_1")
        result = self._service(store).pay_seller(sid, "admin")
        assert result["status"] == "paid"
        assert mock_stripe.Transfer.create.call_args.kwargs["source_transaction"] == "ch_real"

    def test_crash_on_our_side_finishes_payout(self, mock_stripe, tmp_path):
        import stripe as real_stripe
        mock_stripe.StripeError = real_stripe.StripeError
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        order = self._shipped_sale(store, sid)
        mock_stripe.PaymentIntent.retrieve.side_effect = AttributeError("boom")
        mock_stripe.checkout.Session.retrieve.side_effect = AttributeError("boom")
        result = self._service(store).pay_seller(sid, "admin")
        assert result["status"] == "failed"
        mock_stripe.Transfer.create.assert_not_called()
        assert sellers.get_sale_for_order(order["id"])["status"] == "owed"

    def test_refund_after_payout_then_reverse(self, mock_stripe, tmp_path):
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        order = self._shipped_sale(store, sid)
        mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
        mock_stripe.Transfer.create.return_value = MagicMock(id="tr_1")
        self._service(store).pay_seller(sid, "admin")
        store.refund_order(order["id"])
        sale = sellers.get_sale_for_order(order["id"])
        assert sale["reversal_needed"] == 1
        mock_stripe.Transfer.create_reversal.return_value = MagicMock(id="trr_1")
        assert self._service(store).reverse_sale(sale["id"], "admin") == {"reversal_id": "trr_1"}
        kwargs = mock_stripe.Transfer.create_reversal.call_args
        assert kwargs.args[0] == "tr_1" and kwargs.kwargs["amount"] == 1230
        assert not sellers.get_sale(sale["id"])["reversal_needed"]

    def test_auto_payouts_on_by_default_and_can_be_turned_off(self, mock_stripe, tmp_path):
        store, sellers, sid = _setup(tmp_path)
        _ready(sellers, sid)
        self._shipped_sale(store, sid)
        assert sellers.settings()["auto_payouts"] is True
        with patch("services.store_checkout.STRIPE_SECRET_KEY", "sk_test"):
            sellers.set_setting("auto_payouts", "0")
            assert self._service(store).run_auto() == []
            sellers.set_setting("auto_payouts", "1")
            mock_stripe.PaymentIntent.retrieve.return_value = {"latest_charge": "ch_1"}
            mock_stripe.Transfer.create.return_value = MagicMock(id="tr_1")
            results = self._service(store).run_auto()
        assert len(results) == 1 and results[0]["amount_cents"] == 1230


# ----------------------------------------------------------------------
# Routes
# ----------------------------------------------------------------------

@pytest.fixture()
def store_repo(tmp_path):
    repo = StoreRepository(db_path=tmp_path / "store.db")
    with patch("routes.api.store._repo", return_value=repo), \
            patch("routes.api.sellers._store", return_value=repo):
        yield repo


def _login(client, user_id, username="User"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = username


class TestRoutes:
    def test_admin_invites_and_seller_accepts(self, client, store_repo):
        with patch("utils.store_auth.STORE_ADMIN_IDS", ["store_admin_1"]):
            _login(client, "store_admin_1", "Owner")
            r = client.post("/api/store/admin/sellers/invites",
                            json={"store_name": "Posey Tokens", "summit_percent": 15})
            assert r.status_code == 201, r.get_json()
            url = r.get_json()["url"]
            token = url.split("invite=")[1]
            # Regular players can't see the admin list
        _login(client, SELLER_USER, "posey")
        assert client.get("/api/store/admin/sellers").status_code == 403
        r = client.get(f"/api/store/sell/invite/{token}")
        assert r.get_json()["summit_percent"] == 15 and r.get_json()["for_you"]
        r = client.post(f"/api/store/sell/invite/{token}/accept", json={})
        assert r.status_code == 201
        sid = r.get_json()["storefront_id"]
        mine = client.get("/api/store/sell/mine").get_json()["sellers"]
        assert [s["id"] for s in mine] == [sid] and mine[0]["summit_percent"] == 15
        # The seller now manages their storefront in Store Admin
        me = client.get("/api/store/admin/me").get_json()
        assert me["storefronts"][0]["seller_mode"] is True

    def test_google_account_cannot_accept(self, client, store_repo):
        sellers = SellerRepository(store_repo)
        invite = sellers.create_invite("A", 10, "admin")
        _login(client, "google_abc", "g")
        r = client.post(f"/api/store/sell/invite/{invite['token']}/accept", json={})
        assert r.status_code == 400 and "Discord" in r.get_json()["error"]

    def test_seller_cannot_mark_refunded_or_use_connect(self, client, store_repo):
        sellers = SellerRepository(store_repo)
        sid = sellers.accept_invite(sellers.create_invite("A", 10, "a")["token"],
                                    SELLER_USER, "posey")
        _ready(sellers, sid)
        order = _paid_order(store_repo, _token(store_repo, sid))
        _login(client, SELLER_USER, "posey")
        r = client.post(f"/api/store/admin/orders/{order['id']}/status",
                        json={"status": "refunded"})
        assert r.status_code == 403
        r = client.post(f"/api/store/admin/storefronts/{sid}/stripe/onboard")
        assert r.status_code == 409
        # Shipping works as for any storefront
        r = client.post(f"/api/store/admin/orders/{order['id']}/ship",
                        json={"tracking_number": "9400"})
        assert r.status_code == 200, r.get_json()

    def test_only_manager_sets_up_payouts(self, client, store_repo):
        sellers = SellerRepository(store_repo)
        sid = sellers.accept_invite(sellers.create_invite("A", 10, "a")["token"],
                                    SELLER_USER, "posey")
        _login(client, OTHER_USER, "other")
        r = client.post(f"/api/store/sell/{sid}/payouts/setup", json={"email": "a@b.co"})
        assert r.status_code == 403
        _login(client, SELLER_USER, "posey")
        with patch("services.seller_payouts.SellerPayoutService.is_configured",
                   return_value=True), \
                patch("services.seller_payouts.create_recipient_account",
                      return_value="acct_new") as create, \
                patch("services.seller_payouts.onboarding_url", return_value="https://stripe"):
            r = client.post(f"/api/store/sell/{sid}/payouts/setup",
                            json={"email": "a@b.co", "entity_type": "company"})
        assert r.get_json() == {"url": "https://stripe"}
        assert create.call_args.args[2] == "company"
        assert store_repo.get_storefront(sid)["seller_account_id"] == "acct_new"


def test_public_storefronts_mark_sellers(client, store_repo):
    sellers = SellerRepository(store_repo)
    sid = sellers.accept_invite(sellers.create_invite("A", 15, "a")["token"], SELLER_USER, "posey")
    _ready(sellers, sid)
    rows = client.get("/api/store/storefronts").get_json()["storefronts"]
    seller = next(r for r in rows if r["id"] == sid)
    assert seller["seller_mode"] == 1 and seller["accepts_payments"] is True
