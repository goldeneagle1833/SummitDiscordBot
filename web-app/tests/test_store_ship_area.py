"""The store ships to the continental US only (lower 48 states + DC)."""

from unittest.mock import MagicMock, patch

import pytest

from repositories.store import StoreRepository
from services.store_ship_area import (
    NO_SHIP_STATES, SHIP_STATES, address_ships, order_outside_area, ship_area, state_ships,
)
from tests.test_store import (  # noqa: F401  (fixtures)
    _seed_order, _seed_product, store_repo, store_admin_session, buyer_session,
)


@pytest.fixture()
def repo(tmp_path):
    return StoreRepository(db_path=tmp_path / "store.db")


def _service(repo):
    from services.store_checkout import StoreCheckoutService
    return StoreCheckoutService(repo)


class TestArea:
    def test_lower_48_and_dc(self):
        assert len(SHIP_STATES) == 49
        for code in ("OH", "CA", "TX", "ME", "WA", "FL", "DC", "oh"):
            assert state_ships(code)

    def test_alaska_hawaii_territories_military_refused(self):
        for code in ("AK", "HI", "PR", "GU", "VI", "AS", "MP", "AA", "AE", "AP", "", None, "ZZ"):
            assert not state_ships(code)
        assert not set(SHIP_STATES) & NO_SHIP_STATES

    def test_addresses(self):
        assert address_ships({"state": "OH", "country": "US"})
        assert not address_ships({"state": "AK", "country": "US"})
        assert not address_ships({"state": "ON", "country": "CA"})
        # Old orders with no state are not flagged
        assert address_ships({"state": "", "country": "US"})
        assert not order_outside_area({"ship_state": "OH", "ship_country": "US"})
        assert order_outside_area({"ship_state": "HI", "ship_country": "US"})
        assert not order_outside_area({"ship_state": None, "ship_country": None})

    def test_picker_list(self):
        codes = [s["code"] for s in ship_area()["states"]]
        assert "OH" in codes and "AK" not in codes and "PR" not in codes


@patch("services.store_checkout.stripe")
class TestCheckoutRefusesOutsideArea:
    def _mock(self, mock_stripe):
        mock_stripe.checkout.Session.create.return_value = MagicMock(id="cs_1", url="https://pay/1")
        mock_stripe.StripeError = Exception

    @pytest.mark.parametrize("state", ["AK", "HI", "PR", "AP"])
    def test_refused_and_no_order(self, mock_stripe, repo, state):
        self._mock(mock_stripe)
        pid = _seed_product(repo)
        with pytest.raises(ValueError, match="continental US"):
            _service(repo).create_checkout(
                user_id="u", username="U", ship_state=state,
                items=[{"product_id": pid, "quantity": 1}])
        mock_stripe.checkout.Session.create.assert_not_called()
        assert repo.get_product(pid)["stock_quantity"] == 10

    def test_state_required(self, mock_stripe, repo):
        self._mock(mock_stripe)
        pid = _seed_product(repo)
        with pytest.raises(ValueError, match="state"):
            _service(repo).create_checkout(
                user_id="u", username="U", items=[{"product_id": pid, "quantity": 1}])

    def test_allowed_state_saved_and_stripe_told(self, mock_stripe, repo):
        self._mock(mock_stripe)
        pid = _seed_product(repo)
        result = _service(repo).create_checkout(
            user_id="u", username="U", ship_state="oh",
            items=[{"product_id": pid, "quantity": 1}])
        kwargs = mock_stripe.checkout.Session.create.call_args.kwargs
        assert kwargs["shipping_address_collection"] == {"allowed_countries": ["US"]}
        assert "lower 48" in kwargs["custom_text"]["shipping_address"]["message"]
        order = repo.get_order_by_number(result["order_number"])
        assert order["ship_state"] == "OH"


class TestCheckoutRoute:
    def test_route_refuses_alaska(self, buyer_session, store_repo):
        pid = _seed_product(store_repo)
        with patch("routes.api.store.StoreCheckoutService.is_configured", return_value=True):
            resp = buyer_session.post("/api/store/checkout", json={
                "items": [{"product_id": pid, "quantity": 1}], "ship_state": "AK"})
        assert resp.status_code == 409
        assert "continental US" in resp.get_json()["error"]

    def test_products_send_ship_area(self, client, store_repo):
        data = client.get("/api/store/products").get_json()
        assert data["ship_area"]["label"] == "Continental US"


class TestPaidOutsideArea:
    def _event(self, order, state):
        return {
            "type": "checkout.session.completed",
            "data": {"object": {
                "id": "cs_x", "payment_status": "paid",
                "amount_total": order["total_cents"], "currency": "usd",
                "metadata": {"order_id": str(order["id"])},
                "shipping_details": {"name": "Jane", "address": {
                    "line1": "1 Rd", "city": "Anchorage", "state": state,
                    "postal_code": "99501", "country": "US"}},
            }},
        }

    def _pay(self, repo, state):
        order = _seed_order(repo, shipping_address={})
        repo.attach_payment(order["id"], "stripe", "cs_x")
        full = repo.get_order(order["id"])
        with patch("services.store_notifications.StoreNotificationService"):
            result = _service(repo).handle_event(self._event(full, state))
        return result, repo.get_order(order["id"])

    def _alerts(self, repo):
        return [n for n in repo.fetch_pending_notifications(("discord_admin",))
                if "continental US" in n["subject"]]

    def test_alaska_paid_order_kept_and_flagged(self, repo):
        result, order = self._pay(repo, "AK")
        assert result["handled"] is True
        assert order["status"] == "paid"
        assert order["ship_state"] == "AK"
        assert order_outside_area(order)
        alerts = self._alerts(repo)
        assert len(alerts) == 1 and "Alaska" in alerts[0]["body"]

    def test_ohio_not_flagged(self, repo):
        _, order = self._pay(repo, "OH")
        assert order["status"] == "paid"
        assert self._alerts(repo) == []

    def test_admin_order_list_shows_flag(self, store_admin_session, store_repo):
        pid = _seed_product(store_repo)
        hi = _seed_order(store_repo, product_id=pid, shipping_address={
            "name": "H", "line1": "1", "city": "Honolulu", "state": "HI",
            "postal": "96801", "country": "US"})
        oh = _seed_order(store_repo, product_id=pid)
        orders = store_admin_session.get("/api/store/admin/orders").get_json()["orders"]
        flags = {o["id"]: o["outside_ship_area"] for o in orders}
        assert flags[hi["id"]] is True and flags[oh["id"]] is False
        # Old orders outside the area still open, ship and refund like before
        detail = store_admin_session.get(f"/api/store/admin/orders/{hi['id']}").get_json()
        assert detail["order"]["outside_ship_area"] is True
