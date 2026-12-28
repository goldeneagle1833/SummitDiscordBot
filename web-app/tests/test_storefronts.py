"""Tests for storefronts: per-storefront products, orders, admins and applications."""

import json
import sqlite3
from unittest.mock import patch

import pytest

from repositories.store import StoreRepository, DEFAULT_STOREFRONT_SLUG, slugify


ADDRESS = {"name": "Test", "line1": "123 Main St", "city": "Columbus",
           "state": "OH", "postal": "43201", "country": "US"}


def _product(repo, sku, storefront_id=None, **overrides):
    fields = dict(sku=sku, name=f"Product {sku}", price_cents=500, stock_quantity=10,
                  storefront_id=storefront_id)
    fields.update(overrides)
    return repo.create_product(**fields)


def _order(repo, product_id, user_id="buyer_1"):
    return repo.create_order(
        user_id=user_id, username="Buyer",
        items=[{"product_id": product_id, "quantity": 1}],
        shipping_address=ADDRESS,
    )


@pytest.fixture()
def repo(tmp_path):
    return StoreRepository(db_path=tmp_path / "store.db")


@pytest.fixture()
def shop(repo):
    """Summit plus an Explorer storefront, one product and one order in each."""
    return _make_shop(repo)


# ── Repository ──────────────────────────────────────────────


class TestStorefrontRepository:
    def test_default_storefront_is_seeded_once(self, tmp_path):
        StoreRepository(db_path=tmp_path / "store.db")
        repo = StoreRepository(db_path=tmp_path / "store.db")
        storefronts = repo.list_storefronts()
        assert [s["slug"] for s in storefronts] == [DEFAULT_STOREFRONT_SLUG]

    def test_existing_rows_move_into_default_storefront(self, tmp_path):
        db = tmp_path / "store.db"
        conn = sqlite3.connect(db)
        conn.executescript("""
            CREATE TABLE products (
                id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL, description TEXT DEFAULT '',
                price_cents INTEGER NOT NULL, currency TEXT NOT NULL DEFAULT 'USD',
                image_url TEXT, stock_quantity INTEGER NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            INSERT INTO products (sku, name, price_cents, created_at, updated_at)
                VALUES ('OLD', 'Old product', 100, 'x', 'x');
        """)
        conn.commit()
        conn.close()

        repo = StoreRepository(db_path=db)
        product = repo.list_products()[0]
        assert product["storefront_id"] == repo.default_storefront_id()

    def test_new_product_defaults_to_summit(self, repo):
        pid = _product(repo, "A")
        assert repo.get_product(pid)["storefront_id"] == repo.default_storefront_id()

    def test_unknown_storefront_rejected(self, repo):
        with pytest.raises(ValueError):
            _product(repo, "A", storefront_id=999)

    def test_order_records_its_storefront(self, repo, shop):
        order = repo.get_order(shop["explorer_order"])
        assert order["storefront_id"] == shop["explorer"]

    def test_mixed_storefront_cart_is_rejected_without_taking_stock(self, repo, shop):
        with pytest.raises(ValueError, match="separately"):
            repo.create_order(
                user_id="buyer_1", username="Buyer",
                items=[{"product_id": shop["summit_product"], "quantity": 1},
                       {"product_id": shop["explorer_product"], "quantity": 1}],
                shipping_address=ADDRESS,
            )
        assert repo.get_product(shop["summit_product"])["stock_quantity"] == 9

    def test_hidden_storefront_hides_its_products(self, repo, shop):
        repo.update_storefront(shop["explorer"], is_active=0)
        skus = [p["sku"] for p in repo.list_products()]
        assert skus == ["SUM-1"]
        assert len(repo.list_products(include_inactive=True)) == 2

    def test_hidden_storefront_takes_no_orders(self, repo, shop):
        repo.update_storefront(shop["explorer"], is_active=0)
        stock = repo.get_product(shop["explorer_product"])["stock_quantity"]
        with pytest.raises(ValueError, match="not available"):
            repo.create_order(
                user_id="buyer_1", username="Buyer",
                items=[{"product_id": shop["explorer_product"], "quantity": 1}],
                shipping_address=ADDRESS,
            )
        assert repo.get_product(shop["explorer_product"])["stock_quantity"] == stock

    def test_filter_orders_by_storefront(self, repo, shop):
        orders = repo.list_orders_filtered(storefront_ids=[shop["explorer"]])
        assert [o["id"] for o in orders] == [shop["explorer_order"]]
        assert orders[0]["storefront_name"] == "Explorer Store"
        assert repo.list_orders_filtered(storefront_ids=[]) == []

    def test_user_orders_carry_storefront_name(self, repo, shop):
        names = {o["storefront_name"] for o in repo.list_orders_by_user("buyer_1")}
        assert names == {"Summit Store", "Explorer Store"}

    def test_slug_rules(self, repo):
        with pytest.raises(ValueError):
            repo.create_storefront("Bad Slug", "Bad")
        with pytest.raises(ValueError, match="already"):
            repo.create_storefront(DEFAULT_STOREFRONT_SLUG, "Again")
        assert slugify("Explorer Store!") == "explorer-store"

    def test_admin_roles(self, repo, shop):
        repo.add_storefront_admin(shop["explorer"], "u1", "Helper", "fulfillment")
        repo.add_storefront_admin(shop["explorer"], "u1", "Helper", "manager")
        assert repo.storefront_roles_for_user("u1") == {shop["explorer"]: "manager"}
        with pytest.raises(ValueError):
            repo.add_storefront_admin(shop["explorer"], "u2", "X", "owner")
        assert repo.remove_storefront_admin(shop["explorer"], "u1")
        assert repo.storefront_roles_for_user("u1") == {}


class TestStorefrontApplicationsRepository:
    def _apply(self, repo, user_id="applicant", name="VIP"):
        return repo.create_storefront_application(
            user_id=user_id, username="Applicant", name=name,
            contact_email="a@example.com", description="Playmats",
            shipping="We ship from Ohio",
        )

    def test_one_pending_application_per_user(self, repo):
        self._apply(repo)
        with pytest.raises(ValueError):
            self._apply(repo)

    def test_approve_creates_storefront_and_manager(self, repo):
        app_id = self._apply(repo)
        storefront_id = repo.approve_storefront_application(app_id, "vip", "Bruce")
        assert repo.get_storefront(storefront_id)["name"] == "VIP"
        assert repo.storefront_roles_for_user("applicant") == {storefront_id: "manager"}
        assert repo.get_storefront_application(app_id)["status"] == "approved"
        with pytest.raises(ValueError):
            repo.approve_storefront_application(app_id, "vip-2", "Bruce")

    def test_approve_with_taken_slug_changes_nothing(self, repo):
        app_id = self._apply(repo)
        with pytest.raises(ValueError):
            repo.approve_storefront_application(app_id, DEFAULT_STOREFRONT_SLUG, "Bruce")
        assert repo.get_storefront_application(app_id)["status"] == "pending"
        assert repo.storefront_roles_for_user("applicant") == {}

    def test_decline(self, repo):
        app_id = self._apply(repo)
        assert repo.decline_storefront_application(app_id, "Bruce")
        assert not repo.decline_storefront_application(app_id, "Bruce")
        self._apply(repo)  # can apply again after a decline


# ── Routes ──────────────────────────────────────────────────


@pytest.fixture()
def store_repo(tmp_path):
    repo = StoreRepository(db_path=tmp_path / "store.db")
    with patch("routes.api.store._repo", return_value=repo):
        yield repo


def _login(client, user_id, username="User"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = username


@pytest.fixture()
def full_admin(client, store_repo):
    with patch("utils.store_auth.STORE_ADMIN_IDS", ["store_admin_1"]):
        _login(client, "store_admin_1", "Owner")
        yield client


def _make_shop(repo):
    explorer = repo.create_storefront("explorer", "Explorer Store")
    summit_product = _product(repo, "SUM-1")
    explorer_product = _product(repo, "EXP-1", storefront_id=explorer)
    return {
        "summit": repo.default_storefront_id(),
        "explorer": explorer,
        "summit_product": summit_product,
        "explorer_product": explorer_product,
        "summit_order": _order(repo, summit_product)["id"],
        "explorer_order": _order(repo, explorer_product)["id"],
    }


@pytest.fixture()
def explorer_manager(client, store_repo):
    s = _make_shop(store_repo)
    store_repo.add_storefront_admin(s["explorer"], "mgr_1", "Manager", "manager")
    _login(client, "mgr_1", "Manager")
    return client, s


@pytest.fixture()
def explorer_fulfillment(client, store_repo):
    s = _make_shop(store_repo)
    store_repo.add_storefront_admin(s["explorer"], "ful_1", "Packer", "fulfillment")
    _login(client, "ful_1", "Packer")
    return client, s


class TestPublicStorefrontRoutes:
    def test_list_storefronts(self, client, store_repo):
        _make_shop(store_repo)
        data = client.get("/api/store/storefronts").get_json()
        assert [s["slug"] for s in data["storefronts"]] == ["summit", "explorer"]
        assert "contact_email" not in data["storefronts"][0]

    def test_products_carry_storefront_id(self, client, store_repo):
        s = _make_shop(store_repo)
        products = client.get("/api/store/products").get_json()["products"]
        assert {p["sku"]: p["storefront_id"] for p in products} == {
            "SUM-1": s["summit"], "EXP-1": s["explorer"],
        }


class TestScopedAdminRoutes:
    def test_regular_user_is_refused(self, client, store_repo):
        _make_shop(store_repo)
        _login(client, "nobody")
        assert client.get("/api/store/admin/orders").status_code == 403

    def test_manager_sees_only_their_orders(self, explorer_manager):
        client, s = explorer_manager
        orders = client.get("/api/store/admin/orders").get_json()["orders"]
        assert [o["id"] for o in orders] == [s["explorer_order"]]

    def test_manager_cannot_open_other_storefront_order(self, explorer_manager):
        client, s = explorer_manager
        assert client.get(f"/api/store/admin/orders/{s['summit_order']}").status_code == 404
        resp = client.post(f"/api/store/admin/orders/{s['summit_order']}/status",
                           json={"status": "delivered"})
        assert resp.status_code == 404

    def test_manager_sees_only_their_products(self, explorer_manager):
        client, s = explorer_manager
        products = client.get("/api/store/admin/products").get_json()["products"]
        assert [p["sku"] for p in products] == ["EXP-1"]

    def test_manager_adds_product_to_own_storefront(self, explorer_manager, store_repo):
        client, s = explorer_manager
        resp = client.post("/api/store/admin/products", json={
            "sku": "EXP-2", "name": "Mat", "price_cents": 2000,
            "storefront_id": s["explorer"],
        })
        assert resp.status_code == 201
        assert store_repo.get_product(resp.get_json()["id"])["storefront_id"] == s["explorer"]

    def test_manager_cannot_add_to_other_storefront(self, explorer_manager):
        client, s = explorer_manager
        resp = client.post("/api/store/admin/products", json={
            "sku": "X", "name": "X", "price_cents": 1, "storefront_id": s["summit"],
        })
        assert resp.status_code == 403
        # Leaving storefront_id out means Summit, which is still not theirs
        resp = client.post("/api/store/admin/products",
                           json={"sku": "Y", "name": "Y", "price_cents": 1})
        assert resp.status_code == 403

    def test_manager_cannot_edit_other_storefront_product(self, explorer_manager):
        client, s = explorer_manager
        resp = client.patch(f"/api/store/admin/products/{s['summit_product']}",
                            json={"price_cents": 1})
        assert resp.status_code == 404

    def test_manager_cannot_move_product(self, explorer_manager):
        client, s = explorer_manager
        resp = client.patch(f"/api/store/admin/products/{s['explorer_product']}",
                            json={"storefront_id": s["summit"]})
        assert resp.status_code == 403

    def test_fulfillment_can_ship_but_not_edit_products(self, explorer_fulfillment, store_repo):
        client, s = explorer_fulfillment
        store_repo.mark_paid(s["explorer_order"])
        resp = client.post(f"/api/store/admin/orders/{s['explorer_order']}/ship",
                           json={"tracking_number": "T1"})
        assert resp.status_code == 200
        resp = client.patch(f"/api/store/admin/products/{s['explorer_product']}",
                            json={"price_cents": 1})
        assert resp.status_code == 403
        resp = client.post("/api/store/admin/products", json={
            "sku": "Z", "name": "Z", "price_cents": 1, "storefront_id": s["explorer"],
        })
        assert resp.status_code == 403

    def test_storefront_admin_cannot_download_backup_or_audit(self, explorer_manager):
        client, _ = explorer_manager
        assert client.get("/api/store/admin/backup").status_code == 403
        assert client.get("/api/store/admin/audit").status_code == 403

    def test_admin_me_for_manager(self, explorer_manager):
        client, s = explorer_manager
        data = client.get("/api/store/admin/me").get_json()
        assert data["is_full_admin"] is False
        assert [(x["id"], x["role"]) for x in data["storefronts"]] == [(s["explorer"], "manager")]

    def test_admin_me_for_full_admin(self, full_admin, store_repo):
        _make_shop(store_repo)
        data = full_admin.get("/api/store/admin/me").get_json()
        assert data["is_full_admin"] is True
        assert len(data["storefronts"]) == 2

    def test_full_admin_filters_orders_by_storefront(self, full_admin, store_repo):
        s = _make_shop(store_repo)
        orders = full_admin.get(
            f"/api/store/admin/orders?storefront_id={s['summit']}").get_json()["orders"]
        assert [o["id"] for o in orders] == [s["summit_order"]]


class TestStorefrontAdminManagement:
    def test_full_admin_adds_and_removes_admin(self, full_admin, store_repo):
        s = _make_shop(store_repo)
        url = f"/api/store/admin/storefronts/{s['explorer']}/admins"
        resp = full_admin.post(url, json={"user_id": "12345", "username": "Helper",
                                          "role": "fulfillment"})
        assert resp.status_code == 201
        admins = full_admin.get(url).get_json()["admins"]
        assert [(a["user_id"], a["role"]) for a in admins] == [("12345", "fulfillment")]
        assert full_admin.delete(f"{url}/12345").status_code == 200
        assert full_admin.delete(f"{url}/12345").status_code == 404

    def test_add_admin_validation(self, full_admin, store_repo):
        s = _make_shop(store_repo)
        url = f"/api/store/admin/storefronts/{s['explorer']}/admins"
        assert full_admin.post(url, json={"user_id": "abc"}).status_code == 400
        assert full_admin.post(url, json={"user_id": "1", "role": "owner"}).status_code == 400

    def test_manager_manages_own_team_only(self, explorer_manager, store_repo):
        client, s = explorer_manager
        url = f"/api/store/admin/storefronts/{s['explorer']}/admins"
        assert client.post(url, json={"user_id": "999", "username": "Packer",
                                      "role": "fulfillment"}).status_code == 201
        assert store_repo.storefront_roles_for_user("999") == {s["explorer"]: "fulfillment"}
        assert client.delete(f"{url}/999").status_code == 200
        assert client.delete(f"{url}/mgr_1").status_code == 400  # not themselves
        other = f"/api/store/admin/storefronts/{s['summit']}/admins"
        assert client.post(other, json={"user_id": "999", "role": "manager"}).status_code == 404
        assert client.get("/api/store/admin/user-search?q=ab").status_code == 200

    def test_fulfillment_cannot_assign_admins(self, explorer_fulfillment):
        client, s = explorer_fulfillment
        resp = client.post(f"/api/store/admin/storefronts/{s['explorer']}/admins",
                           json={"user_id": "999", "role": "manager"})
        assert resp.status_code == 404

    def test_manager_can_see_own_team_only(self, explorer_manager):
        client, s = explorer_manager
        assert client.get(
            f"/api/store/admin/storefronts/{s['explorer']}/admins").status_code == 200
        assert client.get(
            f"/api/store/admin/storefronts/{s['summit']}/admins").status_code == 404

    def test_create_and_hide_storefront(self, full_admin, store_repo):
        resp = full_admin.post("/api/store/admin/storefronts", json={"name": "VIP Lounge"})
        assert resp.status_code == 201
        assert resp.get_json()["slug"] == "vip-lounge"
        sid = resp.get_json()["id"]
        assert full_admin.patch(f"/api/store/admin/storefronts/{sid}",
                                json={"is_active": False}).status_code == 200
        assert not store_repo.get_storefront(sid)["is_active"]

    def test_manager_cannot_create_storefront(self, explorer_manager):
        client, _ = explorer_manager
        resp = client.post("/api/store/admin/storefronts", json={"name": "Mine"})
        assert resp.status_code == 403


class TestStorefrontDescription:
    def _put(self, client, sid, text):
        return client.put(f"/api/store/admin/storefronts/{sid}/description",
                          json={"description": text})

    def test_manager_sets_own_description(self, explorer_manager, store_repo):
        client, s = explorer_manager
        text = "Prints from the Explorer Series. More at https://example.com/explorer"
        assert self._put(client, s["explorer"], text).status_code == 200
        storefronts = client.get("/api/store/storefronts").get_json()["storefronts"]
        assert {sf["slug"]: sf["description"] for sf in storefronts}["explorer"] == text

    def test_manager_cannot_set_other_storefront(self, explorer_manager):
        client, s = explorer_manager
        assert self._put(client, s["summit"], "hi").status_code == 404

    def test_shipper_cannot_set_description(self, explorer_fulfillment):
        client, s = explorer_fulfillment
        assert self._put(client, s["explorer"], "hi").status_code == 404

    def test_full_admin_sets_any_description(self, full_admin, store_repo):
        s = _make_shop(store_repo)
        assert self._put(full_admin, s["summit"], "Summit gear").status_code == 200
        assert store_repo.get_storefront(s["summit"])["description"] == "Summit gear"

    def test_too_long_is_refused(self, full_admin, store_repo):
        s = _make_shop(store_repo)
        assert self._put(full_admin, s["summit"], "x" * 1001).status_code == 400


class TestStorefrontApplicationRoutes:
    BODY = {"name": "VIP", "contact_email": "vip@example.com",
            "description": "Supporter gear", "shipping": "Ohio", "agreed": True}

    def test_apply_requires_login(self, client, store_repo):
        resp = client.post("/api/store/storefront-applications", json=self.BODY)
        assert resp.status_code == 401

    def test_apply_and_list_mine(self, client, store_repo):
        _login(client, "555", "Applicant")
        assert client.post("/api/store/storefront-applications",
                           json=self.BODY).status_code == 201
        assert client.post("/api/store/storefront-applications",
                           json=self.BODY).status_code == 409
        mine = client.get("/api/store/storefront-applications/mine").get_json()
        assert [a["status"] for a in mine["applications"]] == ["pending"]

    def test_apply_needs_agreement_and_fields(self, client, store_repo):
        _login(client, "555")
        assert client.post("/api/store/storefront-applications",
                           json={**self.BODY, "agreed": False}).status_code == 400
        assert client.post("/api/store/storefront-applications",
                           json={**self.BODY, "shipping": ""}).status_code == 400

    def test_full_admin_approves(self, full_admin, store_repo):
        app_id = store_repo.create_storefront_application(
            user_id="555", username="Applicant", name="VIP",
            contact_email="vip@example.com", description="x", shipping="y")
        resp = full_admin.post(
            f"/api/store/admin/storefront-applications/{app_id}/approve", json={})
        assert resp.status_code == 200
        assert resp.get_json()["slug"] == "vip"
        sid = resp.get_json()["storefront_id"]
        assert store_repo.storefront_roles_for_user("555") == {sid: "manager"}

    def test_apply_with_team_uses_profile_names(self, client, store_repo):
        _login(client, "555", "Applicant")
        profiles = {"601": {"display_name": "Mia"}, "602": {"display_name": "Sam"}}
        with patch("repositories.user_profiles.UserProfileRepository.get_by_user_id",
                   side_effect=lambda uid: profiles.get(uid)):
            resp = client.post("/api/store/storefront-applications", json={**self.BODY, "team": [
                {"user_id": "601", "username": "Fake name", "role": "manager"},
                {"user_id": "602", "role": "fulfillment"},
                {"user_id": "555", "role": "fulfillment"},  # the applicant: ignored
            ]})
        assert resp.status_code == 201
        app = store_repo.list_storefront_applications()[0]
        assert app["team"] == [
            {"user_id": "601", "username": "Mia", "role": "manager"},
            {"user_id": "602", "username": "Sam", "role": "fulfillment"},
        ]

    def test_apply_team_validation(self, client, store_repo):
        _login(client, "555")
        with patch("repositories.user_profiles.UserProfileRepository.get_by_user_id",
                   return_value=None):
            for team in ([{"user_id": "abc", "role": "manager"}],
                         [{"user_id": "601", "role": "owner"}],
                         [{"user_id": "601", "role": "manager"}],  # no profile
                         "601"):
                resp = client.post("/api/store/storefront-applications",
                                   json={**self.BODY, "team": team})
                assert resp.status_code == 400, team

    def test_approval_gives_the_team_access(self, full_admin, store_repo):
        app_id = store_repo.create_storefront_application(
            user_id="555", username="Applicant", name="VIP",
            contact_email="vip@example.com", description="x", shipping="y",
            team=[{"user_id": "601", "username": "Mia", "role": "manager"},
                  {"user_id": "602", "username": "Sam", "role": "fulfillment"}])
        sid = full_admin.post(
            f"/api/store/admin/storefront-applications/{app_id}/approve", json={}
        ).get_json()["storefront_id"]
        assert store_repo.storefront_roles_for_user("555") == {sid: "manager"}
        assert store_repo.storefront_roles_for_user("601") == {sid: "manager"}
        assert store_repo.storefront_roles_for_user("602") == {sid: "fulfillment"}

    def test_member_search_needs_login(self, client, store_repo):
        assert client.get("/api/store/user-search?q=mi").status_code == 401
        _login(client, "555")
        with patch("repositories.user_profiles.UserProfileRepository.search_users",
                   return_value=[{"user_id": "601", "display_name": "Mia", "email": "x@y"},
                                 {"user_id": "google-9", "display_name": "G"}]):
            users = client.get("/api/store/user-search?q=mi").get_json()["users"]
        assert users == [{"user_id": "601", "display_name": "Mia"}]

    def test_manager_cannot_review_applications(self, explorer_manager):
        client, _ = explorer_manager
        assert client.get("/api/store/admin/storefront-applications").status_code == 403


# ── Payments: each storefront's own Stripe account ──────────


from unittest.mock import MagicMock  # noqa: E402

from services.store_checkout import StoreCheckoutService  # noqa: E402


def _paid_event(order, session_id, account=None):
    event = {
        "type": "checkout.session.completed",
        "data": {"object": {
            "id": session_id, "payment_status": "paid",
            "amount_total": order["total_cents"], "currency": "usd",
            "metadata": {"order_id": str(order["id"])},
        }},
    }
    if account:
        event["account"] = account
    return event


def _mock_session(mock_stripe):
    mock_stripe.StripeError = Exception
    mock_stripe.checkout.Session.create.return_value = MagicMock(id="cs_1", url="https://pay")


class TestStorefrontPayments:
    def test_summit_always_accepts_payments(self, repo, shop):
        summit = repo.get_storefront(shop["summit"])
        assert repo.accepts_payments(summit)
        assert repo.stripe_account_for(summit) is None

    def test_storefront_needs_a_ready_stripe_account(self, repo, shop):
        explorer = repo.get_storefront(shop["explorer"])
        assert not repo.accepts_payments(explorer)
        repo.set_storefront_stripe(shop["explorer"], "acct_exp", False)
        assert not repo.accepts_payments(repo.get_storefront(shop["explorer"]))
        repo.set_stripe_charges_enabled("acct_exp", True)
        explorer = repo.get_storefront(shop["explorer"])
        assert repo.accepts_payments(explorer)
        assert repo.stripe_account_for(explorer) == "acct_exp"

    @patch("services.store_checkout.stripe")
    def test_checkout_refused_until_connected_without_taking_stock(self, mock_stripe, repo, shop):
        _mock_session(mock_stripe)
        with pytest.raises(ValueError, match="isn't taking orders yet"):
            StoreCheckoutService(repo).create_checkout(
                user_id="u", username="U", ship_state="OH",
                items=[{"product_id": shop["explorer_product"], "quantity": 1}],
            )
        assert repo.get_product(shop["explorer_product"])["stock_quantity"] == 9  # only the fixture order
        mock_stripe.checkout.Session.create.assert_not_called()

    @patch("services.store_checkout.stripe")
    @patch("services.store_checkout.FREE_SHIPPING_ROLE_IDS", {"patreon"})
    @patch("services.store_checkout.STRIPE_SHIPPING_RATE_DOMESTIC", "shr_dom")
    @patch("services.store_checkout.STRIPE_SHIPPING_RATE_INTERNATIONAL", "shr_int")
    def test_checkout_runs_on_the_storefront_account(self, mock_stripe, repo, shop):
        _mock_session(mock_stripe)
        repo.set_storefront_stripe(shop["explorer"], "acct_exp", True)
        repo.update_storefront(shop["explorer"], shipping_cents=350)
        StoreCheckoutService(repo).create_checkout(
            user_id="u", username="U", ship_state="OH",
            items=[{"product_id": shop["explorer_product"], "quantity": 1}],
            discord_roles=["patreon"],
        )
        kwargs = mock_stripe.checkout.Session.create.call_args.kwargs
        assert kwargs["stripe_account"] == "acct_exp"
        # Summit's shipping rates and free-shipping perk don't apply
        assert "shipping_options" not in kwargs
        assert kwargs["line_items"][-1]["price_data"]["unit_amount"] == 350

    @patch("services.store_checkout.stripe")
    @patch("services.store_checkout.STRIPE_SHIPPING_RATE_DOMESTIC", "shr_dom")
    @patch("services.store_checkout.STRIPE_SHIPPING_RATE_INTERNATIONAL", "shr_int")
    def test_every_storefront_ships_to_the_us_only(self, mock_stripe, repo, shop):
        _mock_session(mock_stripe)
        repo.set_storefront_stripe(shop["explorer"], "acct_exp", True)
        service = StoreCheckoutService(repo)
        for product in (shop["summit_product"], shop["explorer_product"]):
            service.create_checkout(user_id="u", username="U", ship_state="OH",
                                    items=[{"product_id": product, "quantity": 1}])
            kwargs = mock_stripe.checkout.Session.create.call_args.kwargs
            assert kwargs["shipping_address_collection"] == {"allowed_countries": ["US"]}
            assert {"shipping_rate": "shr_int"} not in kwargs.get("shipping_options", [])

    @patch("services.store_checkout.stripe")
    def test_summit_checkout_stays_on_platform(self, mock_stripe, repo, shop):
        _mock_session(mock_stripe)
        StoreCheckoutService(repo).create_checkout(
            user_id="u", username="U", ship_state="OH",
            items=[{"product_id": shop["summit_product"], "quantity": 1}],
        )
        assert "stripe_account" not in mock_stripe.checkout.Session.create.call_args.kwargs

    def test_connected_payment_marks_its_order_paid(self, repo, shop):
        repo.set_storefront_stripe(shop["explorer"], "acct_exp", True)
        order = repo.get_order(shop["explorer_order"])
        with patch("services.store_notifications.StoreNotificationService"):
            result = StoreCheckoutService(repo).handle_event(_paid_event(order, "cs_x", "acct_exp"))
        assert result["handled"] is True
        assert repo.get_order(order["id"])["status"] == "paid"

    def test_storefront_account_cannot_pay_another_storefronts_order(self, repo, shop):
        repo.set_storefront_stripe(shop["explorer"], "acct_exp", True)
        order = repo.get_order(shop["summit_order"])
        result = StoreCheckoutService(repo).handle_event(_paid_event(order, "cs_x", "acct_exp"))
        assert result["handled"] is False
        assert repo.get_order(order["id"])["status"] == "pending_payment"

    def test_platform_event_cannot_pay_connected_order(self, repo, shop):
        repo.set_storefront_stripe(shop["explorer"], "acct_exp", True)
        order = repo.get_order(shop["explorer_order"])
        result = StoreCheckoutService(repo).handle_event(_paid_event(order, "cs_x"))
        assert result["handled"] is False

    def test_account_updated_event_turns_on_payments(self, repo, shop):
        repo.set_storefront_stripe(shop["explorer"], "acct_exp", False)
        StoreCheckoutService(repo).handle_event({
            "type": "account.updated",
            "data": {"object": {"id": "acct_exp", "charges_enabled": True}},
            "account": "acct_exp",
        })
        assert repo.accepts_payments(repo.get_storefront(shop["explorer"]))

    @patch("services.store_checkout.stripe")
    def test_cancel_expires_session_on_the_storefront_account(self, mock_stripe, repo, shop):
        mock_stripe.StripeError = Exception
        repo.set_storefront_stripe(shop["explorer"], "acct_exp", True)
        repo.attach_payment(shop["explorer_order"], "stripe", "cs_open")
        StoreCheckoutService(repo).cancel_order(repo.get_order(shop["explorer_order"]))
        mock_stripe.checkout.Session.expire.assert_called_once_with("cs_open", stripe_account="acct_exp")


class TestStorefrontPaymentRoutes:
    def test_public_list_says_who_takes_orders(self, client, store_repo):
        _make_shop(store_repo)
        data = client.get("/api/store/storefronts").get_json()["storefronts"]
        assert {s["slug"]: s["accepts_payments"] for s in data} == {"summit": True, "explorer": False}
        assert "stripe_account_id" not in data[0]

    @patch("services.store_checkout.STRIPE_SECRET_KEY", "sk")
    @patch("services.store_checkout.STRIPE_WEBHOOK_SECRET", "wh")
    @patch("services.store_checkout.stripe")
    def test_manager_starts_onboarding(self, mock_stripe, explorer_manager, store_repo):
        client, s = explorer_manager
        mock_stripe.Account.create.return_value = MagicMock(id="acct_new")
        mock_stripe.AccountLink.create.return_value = MagicMock(url="https://connect.stripe.com/x")
        res = client.post(f"/api/store/admin/storefronts/{s['explorer']}/stripe/onboard")
        assert res.status_code == 200
        assert res.get_json()["url"] == "https://connect.stripe.com/x"
        assert store_repo.get_storefront(s["explorer"])["stripe_account_id"] == "acct_new"

        # A second visit resumes onboarding on the same account
        client.post(f"/api/store/admin/storefronts/{s['explorer']}/stripe/onboard")
        assert mock_stripe.Account.create.call_count == 1

    def test_manager_cannot_onboard_other_storefront(self, explorer_manager):
        client, s = explorer_manager
        res = client.post(f"/api/store/admin/storefronts/{s['summit']}/stripe/onboard")
        assert res.status_code == 404

    def test_fulfillment_cannot_onboard(self, explorer_fulfillment):
        client, s = explorer_fulfillment
        res = client.post(f"/api/store/admin/storefronts/{s['explorer']}/stripe/onboard")
        assert res.status_code == 404

    def test_summit_cannot_be_onboarded(self, full_admin, store_repo):
        sid = store_repo.default_storefront_id()
        res = full_admin.post(f"/api/store/admin/storefronts/{sid}/stripe/onboard")
        assert res.status_code == 400

    @patch("services.store_checkout.stripe")
    def test_status_refresh(self, mock_stripe, explorer_manager, store_repo):
        client, s = explorer_manager
        store_repo.set_storefront_stripe(s["explorer"], "acct_exp", False)
        mock_stripe.Account.retrieve.return_value = {"charges_enabled": True}
        data = client.get(f"/api/store/admin/storefronts/{s['explorer']}/stripe?refresh=1").get_json()
        assert data["accepts_payments"] is True

    def test_only_full_admin_disconnects(self, explorer_manager, store_repo):
        client, s = explorer_manager
        store_repo.set_storefront_stripe(s["explorer"], "acct_exp", True)
        res = client.delete(f"/api/store/admin/storefronts/{s['explorer']}/stripe")
        assert res.status_code == 403

    def test_full_admin_sets_shipping(self, full_admin, store_repo):
        s = _make_shop(store_repo)
        res = full_admin.patch(f"/api/store/admin/storefronts/{s['explorer']}", json={"shipping_cents": 450})
        assert res.status_code == 200
        assert store_repo.get_storefront(s["explorer"])["shipping_cents"] == 450
        res = full_admin.patch(f"/api/store/admin/storefronts/{s['explorer']}", json={"shipping_cents": -1})
        assert res.status_code == 400


    def test_full_admin_sets_shipping_note(self, full_admin, store_repo, client):
        s = _make_shop(store_repo)
        note = "LIMITED RUN PRE-ORDER. Shipping to US addresses only."
        url = f"/api/store/admin/storefronts/{s['explorer']}"
        assert full_admin.patch(url, json={"shipping_note": note}).status_code == 200
        assert store_repo.get_storefront(s["explorer"])["shipping_note"] == note
        store_repo.update_storefront(s["explorer"], is_active=1)
        public = {sf["id"]: sf for sf in client.get("/api/store/storefronts").get_json()["storefronts"]}
        assert public[s["explorer"]]["shipping_note"] == note
        # Blank goes back to the standard line
        assert full_admin.patch(url, json={"shipping_note": "  "}).status_code == 200
        assert store_repo.get_storefront(s["explorer"])["shipping_note"] is None

class TestDeleteStorefront:
    def test_full_admin_deletes_storefront_without_orders(self, full_admin, store_repo):
        sid = store_repo.create_storefront("vip", "VIP")
        pid = _product(store_repo, "VIP-1", storefront_id=sid)
        store_repo.add_storefront_admin(sid, "601", "Mia", "manager")
        res = full_admin.delete(f"/api/store/admin/storefronts/{sid}")
        assert res.status_code == 200
        assert res.get_json()["products"] == 1
        assert store_repo.get_storefront(sid) is None
        assert store_repo.get_product(pid) is None
        assert store_repo.storefront_roles_for_user("601") == {}

    def test_storefront_with_orders_cannot_be_deleted(self, full_admin, store_repo):
        s = _make_shop(store_repo)
        res = full_admin.delete(f"/api/store/admin/storefronts/{s['explorer']}")
        assert res.status_code == 409
        assert "Hide it instead" in res.get_json()["error"]
        assert store_repo.get_storefront(s["explorer"]) is not None

    def test_summit_cannot_be_deleted(self, full_admin, store_repo):
        sid = store_repo.default_storefront_id()
        assert full_admin.delete(f"/api/store/admin/storefronts/{sid}").status_code == 409

    def test_approved_application_stays_after_delete(self, repo):
        app_id = repo.create_storefront_application(
            user_id="555", username="A", name="VIP", contact_email="a@b.c",
            description="x", shipping="y")
        sid = repo.approve_storefront_application(app_id, "vip", "Owner")
        repo.delete_storefront(sid)
        assert repo.get_storefront_application(app_id)["storefront_id"] is None

    def test_manager_cannot_delete(self, explorer_manager):
        client, s = explorer_manager
        assert client.delete(f"/api/store/admin/storefronts/{s['explorer']}").status_code == 403

    def test_unknown_storefront(self, full_admin, store_repo):
        assert full_admin.delete("/api/store/admin/storefronts/999").status_code == 404


@patch("services.store_checkout.STRIPE_SECRET_KEY", "sk")
@patch("services.store_checkout.STRIPE_WEBHOOK_SECRET", "wh")
def test_onboarding_shows_stripes_reason(explorer_manager):
    import stripe
    client, s = explorer_manager
    err = stripe.InvalidRequestError(
        "You can only create new accounts if you've signed up for Connect", None)
    with patch("services.store_checkout.stripe.Account.create", side_effect=err):
        res = client.post(f"/api/store/admin/storefronts/{s['explorer']}/stripe/onboard")
    assert res.status_code == 502
    assert "signed up for Connect" in res.get_json()["error"]


class TestLinkExistingStripeAccount:
    @pytest.fixture(autouse=True)
    def _client_id(self):
        with patch("services.store_checkout.STRIPE_CONNECT_CLIENT_ID", "ca_test"):
            yield

    def _start(self, client, sid):
        res = client.post(f"/api/store/admin/storefronts/{sid}/stripe/link")
        assert res.status_code == 200
        url = res.get_json()["url"]
        assert url.startswith("https://connect.stripe.com/oauth/authorize?")
        assert "client_id=ca_test" in url
        from urllib.parse import parse_qs, urlparse
        return parse_qs(urlparse(url).query)["state"][0]

    @patch("services.store_checkout.stripe")
    def test_manager_links_existing_account(self, mock_stripe, explorer_manager, store_repo):
        client, s = explorer_manager
        mock_stripe.OAuth.token.return_value = {"stripe_user_id": "acct_old"}
        mock_stripe.Account.retrieve.return_value = {"charges_enabled": True}
        state = self._start(client, s["explorer"])
        res = client.get(f"/api/store/stripe/oauth/callback?state={state}&code=ac_1")
        assert res.status_code == 302
        assert res.headers["Location"].endswith(f"/admin/store?storefront={s['explorer']}&stripe=return")
        sf = store_repo.get_storefront(s["explorer"])
        assert sf["stripe_account_id"] == "acct_old"
        assert store_repo.accepts_payments(sf)

    @patch("services.store_checkout.stripe")
    def test_wrong_state_is_refused(self, mock_stripe, explorer_manager, store_repo):
        client, s = explorer_manager
        self._start(client, s["explorer"])
        res = client.get("/api/store/stripe/oauth/callback?state=forged&code=ac_1")
        assert "stripe_error=" in res.headers["Location"]
        mock_stripe.OAuth.token.assert_not_called()
        assert store_repo.get_storefront(s["explorer"])["stripe_account_id"] is None

    def test_cancelled_on_stripe(self, explorer_manager):
        client, s = explorer_manager
        state = self._start(client, s["explorer"])
        res = client.get(f"/api/store/stripe/oauth/callback?state={state}&error=access_denied"
                         "&error_description=The+user+denied+your+request")
        assert "stripe_error=The%20user%20denied" in res.headers["Location"]

    def test_already_connected_is_refused(self, explorer_manager, store_repo):
        client, s = explorer_manager
        store_repo.set_storefront_stripe(s["explorer"], "acct_x", True)
        res = client.post(f"/api/store/admin/storefronts/{s['explorer']}/stripe/link")
        assert res.status_code == 409

    def test_fulfillment_cannot_link(self, explorer_fulfillment):
        client, s = explorer_fulfillment
        res = client.post(f"/api/store/admin/storefronts/{s['explorer']}/stripe/link")
        assert res.status_code == 404

    def test_not_configured(self, explorer_manager):
        client, s = explorer_manager
        with patch("services.store_checkout.STRIPE_CONNECT_CLIENT_ID", ""):
            res = client.post(f"/api/store/admin/storefronts/{s['explorer']}/stripe/link")
            assert res.status_code == 503
            assert client.get("/api/store/admin/me").get_json()["can_link_stripe"] is False


# ── Payments: a storefront with its own Stripe key on the server ──────


KEY_ENV = "EXPLORER_STRIPE_SECRET_KEY"


@pytest.fixture()
def key_env(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "rk_test_explorer")
    monkeypatch.setenv("EXPLORER_STRIPE_WEBHOOK_SECRET", "whsec_explorer")


class TestOwnKeyStorefronts:
    def test_seeded_once_hidden_when_key_is_set(self, tmp_path, key_env):
        StoreRepository(db_path=tmp_path / "store.db")
        repo = StoreRepository(db_path=tmp_path / "store.db")
        sf = repo.get_storefront_by_slug("explorer-series")
        assert sf["name"] == "Explorer Series Art Prints"
        assert sf["stripe_key_env"] == KEY_ENV
        assert sf["is_active"] == 0
        assert repo.accepts_payments(sf)
        assert repo.stripe_account_for(sf) is None
        assert len(repo.list_storefronts(include_inactive=True)) == 2

    def test_not_seeded_without_key(self, repo):
        assert repo.get_storefront_by_slug("explorer-series") is None

    def test_deleted_seed_stays_deleted(self, tmp_path, key_env):
        repo = StoreRepository(db_path=tmp_path / "store.db")
        repo.delete_storefront(repo.get_storefront_by_slug("explorer-series")["id"])
        repo = StoreRepository(db_path=tmp_path / "store.db")
        assert repo.get_storefront_by_slug("explorer-series") is None

    def test_missing_key_stops_orders(self, repo, shop, monkeypatch):
        repo.update_storefront(shop["explorer"], stripe_key_env=KEY_ENV)
        monkeypatch.delenv(KEY_ENV, raising=False)
        assert not repo.accepts_payments(repo.get_storefront(shop["explorer"]))

    @patch("services.store_checkout.stripe")
    @patch("services.store_checkout.FREE_SHIPPING_ROLE_IDS", {"patreon"})
    @patch("services.store_checkout.STRIPE_SHIPPING_RATE_DOMESTIC", "shr_dom")
    @patch("services.store_checkout.STRIPE_SHIPPING_RATE_INTERNATIONAL", "shr_int")
    def test_checkout_uses_the_storefront_key(self, mock_stripe, repo, shop, key_env):
        _mock_session(mock_stripe)
        repo.update_storefront(shop["explorer"], stripe_key_env=KEY_ENV, shipping_cents=350)
        StoreCheckoutService(repo).create_checkout(
            user_id="u", username="U", ship_state="OH",
            items=[{"product_id": shop["explorer_product"], "quantity": 1}],
            discord_roles=["patreon"],
        )
        kwargs = mock_stripe.checkout.Session.create.call_args.kwargs
        assert kwargs["api_key"] == "rk_test_explorer"
        assert "stripe_account" not in kwargs
        assert "shipping_options" not in kwargs
        assert kwargs["line_items"][-1]["price_data"]["unit_amount"] == 350

    @patch("services.store_checkout.stripe")
    def test_cancel_expires_with_the_storefront_key(self, mock_stripe, repo, shop, key_env):
        mock_stripe.StripeError = Exception
        repo.update_storefront(shop["explorer"], stripe_key_env=KEY_ENV)
        repo.attach_payment(shop["explorer_order"], "stripe", "cs_open")
        StoreCheckoutService(repo).cancel_order(repo.get_order(shop["explorer_order"]))
        mock_stripe.checkout.Session.expire.assert_called_once_with(
            "cs_open", api_key="rk_test_explorer")

    def test_own_endpoint_event_pays_only_its_orders(self, repo, shop):
        repo.update_storefront(shop["explorer"], stripe_key_env=KEY_ENV)
        service = StoreCheckoutService(repo)
        summit_order = repo.get_order(shop["summit_order"])
        assert service.handle_event(_paid_event(summit_order, "cs_s"),
                                    payee=f"key:{KEY_ENV}")["handled"] is False
        # Summit's endpoint can't settle the key storefront's order either
        explorer_order = repo.get_order(shop["explorer_order"])
        assert service.handle_event(_paid_event(explorer_order, "cs_e"))["handled"] is False
        with patch("services.store_notifications.StoreNotificationService"):
            result = service.handle_event(_paid_event(explorer_order, "cs_e"),
                                          payee=f"key:{KEY_ENV}")
        assert result["handled"] is True
        assert repo.get_order(explorer_order["id"])["status"] == "paid"
        assert repo.get_order(summit_order["id"])["status"] == "pending_payment"


class TestOwnKeyRoutes:
    def _signed(self, client, slug, payload, secret="whsec_explorer"):
        import stripe as real_stripe
        import time
        ts = int(time.time())
        sig = real_stripe.WebhookSignature._compute_signature(f"{ts}.{payload}", secret)
        return client.post(f"/api/store/webhooks/stripe/{slug}", data=payload,
                           headers={"Stripe-Signature": f"t={ts},v1={sig}"},
                           content_type="application/json")

    def test_webhook_marks_order_paid(self, client, store_repo, key_env):
        s = _make_shop(store_repo)
        store_repo.update_storefront(s["explorer"], stripe_key_env=KEY_ENV)
        order = store_repo.get_order(s["explorer_order"])
        payload = json.dumps({"id": "evt_1", "object": "event", **_paid_event(order, "cs_e")})
        with patch("services.store_notifications.StoreNotificationService"):
            res = self._signed(client, "explorer", payload)
        assert res.status_code == 200, res.get_json()
        assert store_repo.get_order(order["id"])["status"] == "paid"

    def test_webhook_rejects_wrong_signature(self, client, store_repo, key_env):
        s = _make_shop(store_repo)
        store_repo.update_storefront(s["explorer"], stripe_key_env=KEY_ENV)
        order = store_repo.get_order(s["explorer_order"])
        payload = json.dumps({"id": "evt_1", "object": "event", **_paid_event(order, "cs_e")})
        assert self._signed(client, "explorer", payload, secret="whsec_other").status_code == 400
        assert store_repo.get_order(order["id"])["status"] == "pending_payment"

    def test_webhook_404_for_storefront_without_key(self, client, store_repo):
        _make_shop(store_repo)
        assert client.post("/api/store/webhooks/stripe/explorer", data="{}").status_code == 404
        assert client.post("/api/store/webhooks/stripe/summit", data="{}").status_code == 404

    def test_full_admin_sets_and_clears_key(self, full_admin, store_repo, key_env):
        s = _make_shop(store_repo)
        url = f"/api/store/admin/storefronts/{s['explorer']}"
        assert full_admin.patch(url, json={"stripe_key_env": "STRIPE_SECRET_KEY"}).status_code == 400
        assert full_admin.patch(url, json={"stripe_key_env": "OTHER_STRIPE_SECRET_KEY"}).status_code == 400
        assert full_admin.patch(f"/api/store/admin/storefronts/{s['summit']}",
                                json={"stripe_key_env": KEY_ENV}).status_code == 400
        assert full_admin.patch(url, json={"stripe_key_env": KEY_ENV}).status_code == 200
        me = full_admin.get("/api/store/admin/me").get_json()
        assert KEY_ENV in me["stripe_key_envs"]
        sf = next(x for x in me["storefronts"] if x["id"] == s["explorer"])
        assert sf["uses_api_key"] and sf["accepts_payments"] and sf["webhook_secret_present"]
        assert sf["webhook_url"].endswith("/api/store/webhooks/stripe/explorer")
        assert "rk_test_explorer" not in json.dumps(me)
        # Connect is refused while the key is in use
        assert full_admin.post(f"{url}/stripe/onboard").status_code in (409, 503)
        assert full_admin.delete(f"{url}/stripe").status_code == 200
        assert store_repo.get_storefront(s["explorer"])["stripe_key_env"] is None

    def test_key_refused_while_connect_account_linked(self, full_admin, store_repo, key_env):
        s = _make_shop(store_repo)
        store_repo.set_storefront_stripe(s["explorer"], "acct_exp", True)
        res = full_admin.patch(f"/api/store/admin/storefronts/{s['explorer']}",
                               json={"stripe_key_env": KEY_ENV})
        assert res.status_code == 409

    def test_manager_cannot_set_key(self, explorer_manager, key_env):
        client, s = explorer_manager
        res = client.patch(f"/api/store/admin/storefronts/{s['explorer']}",
                           json={"stripe_key_env": KEY_ENV})
        assert res.status_code == 403


# ── Sale alerts: Discord DMs to the storefront's team ─────────────────


class TestSaleAlerts:
    def _pay(self, repo, order_id):
        from services.store_notifications import StoreNotificationService
        repo.mark_paid(order_id)
        with patch("services.store_notifications.StoreNotificationService._try_send_email"):
            StoreNotificationService(repo).notify_order_paid(repo.get_order(order_id))

    def _dms(self, repo, order_id):
        with repo._connect() as conn:
            return sorted(
                (r["recipient"], r["subject"]) for r in conn.execute(
                    "SELECT recipient, subject FROM notifications "
                    "WHERE order_id = ? AND channel = 'discord_dm'", (order_id,))
            )

    def test_team_gets_a_dm_unless_turned_off(self, repo, shop):
        repo.add_storefront_admin(shop["explorer"], "111", "Mgr", "manager")
        repo.add_storefront_admin(shop["explorer"], "222", "Packer", "fulfillment")
        repo.add_storefront_admin(shop["explorer"], "333", "Quiet", "manager")
        repo.set_sale_alerts(shop["explorer"], "333", False)
        self._pay(repo, shop["explorer_order"])
        dms = self._dms(repo, shop["explorer_order"])
        recipients = [r for r, _ in dms]
        assert "111" in recipients and "222" in recipients and "333" not in recipients
        assert any(s.startswith("New sale in Explorer Store") for _, s in dms)

    def test_other_storefronts_team_not_told(self, repo, shop):
        repo.add_storefront_admin(shop["explorer"], "111", "Mgr", "manager")
        self._pay(repo, shop["summit_order"])
        assert "111" not in [r for r, _ in self._dms(repo, shop["summit_order"])]

    def test_toggle_route(self, explorer_manager, store_repo):
        client, s = explorer_manager
        sf = lambda: next(x for x in client.get("/api/store/admin/me").get_json()["storefronts"]
                          if x["id"] == s["explorer"])  # noqa: E731
        assert sf()["sale_alerts"] is True
        res = client.put(f"/api/store/admin/storefronts/{s['explorer']}/sale-alerts", json={"on": False})
        assert res.status_code == 200
        assert sf()["sale_alerts"] is False
        assert store_repo.sale_alert_recipients(s["explorer"]) == []
        res = client.put(f"/api/store/admin/storefronts/{s['summit']}/sale-alerts", json={"on": True})
        assert res.status_code == 404
