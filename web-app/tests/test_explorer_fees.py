"""Navigator event fees: $10 per player via Stripe, admin confirm, DM reminders."""

import datetime
import json
from unittest.mock import MagicMock, patch

import pytest

from repositories.explorer import ExplorerRepository
from repositories.explorer_fees import ExplorerFeeRepository
from repositories.store import StoreRepository
from services import explorer_fees
from tests.test_explorer_event_links import NAVIGATOR, as_user, make_application

EASTERN = explorer_fees.EASTERN


@pytest.fixture()
def store(tmp_path):
    repo = StoreRepository(tmp_path / "store.db")
    with patch("services.explorer_fees.StoreRepository", return_value=repo):
        yield repo


@pytest.fixture()
def stripe_key(monkeypatch):
    monkeypatch.setenv("EXPLORER_STRIPE_SECRET_KEY", "sk_test_explorer")


@pytest.fixture(autouse=True)
def no_background_threads():
    with patch("services.explorer_fees.tell_checkers_in_background",
               side_effect=lambda app_id: explorer_fees.tell_checkers(app_id)):
        yield


def imported_event(event_id="abc123", day="2027-04-10", players=14):
    repo = ExplorerRepository()
    season = repo.create_season(f"Season 3 {event_id}", None, "{}")
    return repo.create_event(season["id"], event_id, "Waterloo Explorer", day,
                             players, "constructed", "Waterloo Games", None)


def navigator_event(event_id="abc123", day="2027-04-10", players=14, user_id=NAVIGATOR):
    application_id = make_application(user_id=user_id)
    from repositories.explorer_applications import ExplorerApplicationRepository
    ExplorerApplicationRepository().set_event_link(
        application_id, f"https://sorcerytcg.com/events/{event_id}", day)
    if players is not None:
        imported_event(event_id, day, players)
    return application_id


def dms(store):
    return [n for n in store.fetch_pending_notifications(("discord_dm",))]


def fake_session(session_id="cs_test_1", amount=14000, status="open",
                 payment_status="unpaid", url="https://checkout.stripe.com/c/1"):
    return {"id": session_id, "amount_total": amount, "status": status,
            "payment_status": payment_status, "url": url}


class TestWhatIsOwed:
    def test_fee_is_ten_dollars_a_player_once_results_are_in(self, app):
        application_id = navigator_event(players=14)
        row = explorer_fees.fee_for(application_id)
        assert row["player_count"] == 14
        assert row["amount_cents"] == 14000
        assert row["status"] == "unpaid"

    def test_no_fee_before_results_are_imported(self, app):
        application_id = navigator_event(players=None)
        assert explorer_fees.fee_for(application_id) is None

    def test_count_falls_back_to_results(self, app):
        application_id = navigator_event(players=None)
        event = imported_event(players=None)
        with ExplorerRepository()._conn() as conn:
            for i in range(9):
                conn.execute(
                    "INSERT INTO explorer_results (event_id, cardeio_user_id, display_name,"
                    " final_standing, wins, total_players) VALUES (?, ?, ?, ?, 0, 9)",
                    (event["id"], f"u{i}", f"P{i}", i + 1))
            conn.commit()
        assert explorer_fees.fee_for(application_id)["amount_cents"] == 9000

    def test_events_before_season_three_owe_nothing(self, app):
        application_id = navigator_event(day="2026-11-01")
        assert explorer_fees.fee_for(application_id) is None

    def test_navigator_sees_own_fee_only(self, client, app):
        application_id = navigator_event()
        body = as_user(client).get(f"/api/explorer/applications/mine/{application_id}/fee").get_json()
        assert body["fee"]["amount_cents"] == 14000
        assert body["fee"]["player_count"] == 14
        assert "stripe_session_id" not in body["fee"]
        other = as_user(client, "999").get(f"/api/explorer/applications/mine/{application_id}/fee")
        assert other.status_code == 404


class TestStripeCheckout:
    def test_checkout_uses_explorer_key_and_server_amount(self, client, app, stripe_key):
        application_id = navigator_event()
        with patch("services.explorer_fees.stripe.checkout.Session.create",
                   return_value=fake_session()) as create:
            resp = as_user(client).post(
                f"/api/explorer/applications/mine/{application_id}/fee/checkout",
                json={"amount_cents": 1})  # ignored
        assert resp.status_code == 200
        assert resp.get_json()["url"].startswith("https://checkout.stripe.com/")
        kwargs = create.call_args.kwargs
        assert kwargs["api_key"] == "sk_test_explorer"
        assert kwargs["line_items"][0]["price_data"]["unit_amount"] == 1000
        assert kwargs["line_items"][0]["quantity"] == 14
        assert kwargs["metadata"] == {"kind": "explorer_fee", "application_id": str(application_id)}
        saved = ExplorerFeeRepository().get(application_id)
        assert saved["stripe_session_id"] == "cs_test_1"
        assert saved["amount_cents"] == 14000

    def test_not_configured(self, client, app, monkeypatch):
        monkeypatch.delenv("EXPLORER_STRIPE_SECRET_KEY", raising=False)
        application_id = navigator_event()
        resp = as_user(client).post(f"/api/explorer/applications/mine/{application_id}/fee/checkout")
        assert resp.status_code == 503

    def test_someone_else_cannot_pay(self, client, app, stripe_key):
        application_id = navigator_event()
        resp = as_user(client, "999").post(f"/api/explorer/applications/mine/{application_id}/fee/checkout")
        assert resp.status_code == 404

    def test_no_results_yet(self, client, app, stripe_key):
        application_id = navigator_event(players=None)
        resp = as_user(client).post(f"/api/explorer/applications/mine/{application_id}/fee/checkout")
        assert resp.status_code == 409

    def test_card_payment_marks_paid_and_tells_checkers(self, app, store, stripe_key):
        ExplorerRepository().add_explorer_admin("111", "Tim")
        ExplorerRepository().add_explorer_admin("222", "Kiel")
        ExplorerRepository().add_explorer_admin("333", "Other")
        explorer_fees.set_checkers(["111", "222", "not-an-admin"])
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_test_1",
                                       amount_cents=14000, player_count=14)
        result = explorer_fees.handle_stripe_event(
            "checkout.session.completed",
            fake_session(status="complete", payment_status="paid"))
        assert result["handled"]
        assert explorer_fees.fee_for(application_id)["status"] == "paid"
        recipients = sorted(n["recipient"] for n in dms(store))
        assert recipients == ["111", "222"]
        assert "$140" in dms(store)[0]["subject"]

    def test_bank_payment_processing_then_paid(self, app, store, stripe_key):
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_test_1",
                                       amount_cents=14000, player_count=14)
        explorer_fees.handle_stripe_event(
            "checkout.session.completed", fake_session(status="complete", payment_status="unpaid"))
        assert explorer_fees.fee_for(application_id)["status"] == "processing"
        explorer_fees.handle_stripe_event(
            "checkout.session.async_payment_succeeded",
            fake_session(status="complete", payment_status="paid"))
        assert explorer_fees.fee_for(application_id)["status"] == "paid"

    def test_bank_payment_failure_goes_back_to_unpaid(self, app, store):
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_test_1",
                                       amount_cents=14000, status="processing")
        explorer_fees.handle_stripe_event(
            "checkout.session.async_payment_failed", fake_session(status="complete"))
        assert explorer_fees.fee_for(application_id)["status"] == "unpaid"

    def test_unknown_session_or_wrong_amount_changes_nothing(self, app, store):
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_test_1",
                                       amount_cents=14000)
        assert not explorer_fees.handle_stripe_event(
            "checkout.session.completed", fake_session("cs_other", payment_status="paid"))["handled"]
        assert not explorer_fees.handle_stripe_event(
            "checkout.session.completed", fake_session(amount=100, payment_status="paid"))["handled"]
        assert explorer_fees.fee_for(application_id)["status"] == "unpaid"

    def test_store_webhook_only_accepts_explorer_account(self, app, store):
        from services.store_checkout import StoreCheckoutService
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_test_1",
                                       amount_cents=14000)
        obj = {**fake_session(status="complete", payment_status="paid"),
               "metadata": {"kind": "explorer_fee", "application_id": str(application_id)}}
        event = {"type": "checkout.session.completed", "data": {"object": obj}}
        service = StoreCheckoutService(MagicMock())
        assert not service.handle_event(event, payee="key:OTHER_STRIPE_SECRET_KEY")["handled"]
        assert not service.handle_event(event)["handled"]
        assert explorer_fees.fee_for(application_id)["status"] == "unpaid"
        assert service.handle_event(event, payee="key:EXPLORER_STRIPE_SECRET_KEY")["handled"]
        assert explorer_fees.fee_for(application_id)["status"] == "paid"

    def test_return_from_checkout_checks_stripe(self, client, app, store, stripe_key):
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_test_1",
                                       amount_cents=14000)
        with patch("services.explorer_fees.stripe.checkout.Session.retrieve",
                   return_value=fake_session(status="complete", payment_status="paid")):
            body = as_user(client).get(
                f"/api/explorer/applications/mine/{application_id}/fee?session_id=cs_test_1").get_json()
        assert body["fee"]["status"] == "paid"


class TestAdminConfirm:
    def test_admin_confirms_and_navigator_is_thanked(self, explorer_admin_session, app, store):
        application_id = navigator_event()
        resp = explorer_admin_session.post(
            f"/api/explorer/applications/fees/{application_id}/confirm", json={"note": "Cash"})
        assert resp.status_code == 200
        assert resp.get_json()["fee"]["status"] == "confirmed"
        assert resp.get_json()["fee"]["note"] == "Cash"
        assert [n["recipient"] for n in dms(store)] == [NAVIGATOR]
        # A second press changes nothing
        again = explorer_admin_session.post(f"/api/explorer/applications/fees/{application_id}/confirm")
        assert again.status_code == 409

    def test_undo(self, explorer_admin_session, app, store):
        application_id = navigator_event()
        explorer_admin_session.post(f"/api/explorer/applications/fees/{application_id}/confirm")
        resp = explorer_admin_session.post(
            f"/api/explorer/applications/fees/{application_id}/confirm", json={"undo": True})
        assert resp.get_json()["fee"]["status"] == "unpaid"

    def test_navigator_cannot_confirm_or_list(self, client, app):
        application_id = navigator_event()
        as_user(client)
        assert client.post(f"/api/explorer/applications/fees/{application_id}/confirm").status_code == 403
        assert client.get("/api/explorer/applications/fees").status_code == 403
        assert client.put("/api/explorer/applications/fees/checkers", json={"checkers": []}).status_code == 403

    def test_list_hides_email_and_stripe_ids(self, explorer_admin_session, app):
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_test_1")
        body = explorer_admin_session.get("/api/explorer/applications/fees").get_json()
        fee = body["fees"][0]
        assert fee["amount_cents"] == 14000
        assert fee["has_stripe_payment"] is True
        assert "email" not in fee and "stripe_session_id" not in fee

    def test_set_checkers_keeps_only_explorer_admins(self, explorer_admin_session, app):
        resp = explorer_admin_session.put("/api/explorer/applications/fees/checkers",
                                          json={"checkers": ["explorer_admin_1", "random"]})
        assert resp.get_json()["checkers"] == ["explorer_admin_1"]
        assert json.loads(ExplorerRepository().get_setting("fee_checkers")) == ["explorer_admin_1"]


def at(day: str, hour=9):
    return datetime.datetime.fromisoformat(f"{day}T{hour:02d}:30").replace(tzinfo=EASTERN)


class TestReminders:
    def test_schedule_day_1_3_7_then_daily(self, app, store):
        application_id = navigator_event(day="2027-04-10")
        sent_on = []
        for offset in range(0, 11):
            day = (datetime.date(2027, 4, 10) + datetime.timedelta(days=offset)).isoformat()
            if explorer_fees.send_reminders(at(day)):
                sent_on.append(offset)
            # A second run the same day sends nothing more
            assert explorer_fees.send_reminders(at(day, 15)) == 0
        assert sent_on == [1, 3, 7, 8, 9, 10]
        assert all(n["recipient"] == NAVIGATOR for n in dms(store))
        assert "$140" in dms(store)[0]["body"]
        assert ExplorerFeeRepository().get(application_id)["reminders_sent"] == 6

    def test_not_before_nine_eastern(self, app, store):
        navigator_event(day="2027-04-10")
        assert explorer_fees.send_reminders(at("2027-04-11", 8)) == 0
        assert explorer_fees.send_reminders(at("2027-04-11", 9)) == 1

    def test_late_results_get_a_reminder_straight_away(self, app, store):
        navigator_event(day="2027-04-10")
        assert explorer_fees.send_reminders(at("2027-04-15")) == 1
        assert explorer_fees.send_reminders(at("2027-04-16")) == 0
        assert explorer_fees.send_reminders(at("2027-04-17")) == 1

    @pytest.mark.parametrize("status", ["processing", "paid", "confirmed"])
    def test_stop_once_paid(self, app, store, status):
        application_id = navigator_event(day="2027-04-10")
        ExplorerFeeRepository().update(application_id, status=status, amount_cents=14000)
        assert explorer_fees.send_reminders(at("2027-04-20")) == 0


class TestFeeCantBeDodged:
    def test_link_locked_once_fee_is_under_way(self, client, app, store):
        application_id = navigator_event(day="2027-04-10")
        imported_event("small1", "2027-04-10", players=2)
        explorer_fees.send_reminders(at("2027-04-11"))  # first reminder locks the event
        resp = as_user(client).put(f"/api/explorer/applications/mine/{application_id}/event",
                                   json={"event_url": "https://sorcerytcg.com/events/small1",
                                         "event_date": "2027-04-10"})
        assert resp.status_code == 409
        assert explorer_fees.fee_for(application_id)["amount_cents"] == 14000

    def test_locked_fee_survives_a_changed_link(self, app, store):
        from repositories.explorer_applications import ExplorerApplicationRepository
        application_id = navigator_event(day="2027-04-10")
        explorer_fees.lock_event(explorer_fees.fee_for(application_id))
        ExplorerApplicationRepository().set_event_link(application_id, None, None)
        # Cleared link (e.g. by an admin) no longer hides it from the fee list
        ExplorerApplicationRepository().set_event_link(
            application_id, "https://sorcerytcg.com/events/zzz", "2027-04-10")
        assert explorer_fees.fee_for(application_id)["amount_cents"] == 14000

    def test_two_navigators_cannot_link_one_event(self, client, app):
        navigator_event()
        other = make_application(user_id="777")
        resp = as_user(client, "777").put(f"/api/explorer/applications/mine/{other}/event",
                                         json={"event_url": "https://sorcerytcg.com/events/abc123",
                                               "event_date": "2027-04-10"})
        assert resp.status_code == 409

    def test_admin_cannot_confirm_own_fee(self, explorer_admin_session, app, store):
        application_id = navigator_event(user_id="explorer_admin_1")
        resp = explorer_admin_session.post(f"/api/explorer/applications/fees/{application_id}/confirm")
        assert resp.status_code == 403
        assert explorer_fees.fee_for(application_id)["status"] == "unpaid"

    def test_replaced_session_that_still_got_paid_counts(self, app, store):
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_new",
                                       amount_cents=14000, player_count=14)
        obj = {**fake_session("cs_old", status="complete", payment_status="paid"),
               "metadata": {"kind": "explorer_fee", "application_id": str(application_id)}}
        assert explorer_fees.handle_stripe_event("checkout.session.completed", obj)["handled"]
        assert explorer_fees.fee_for(application_id)["status"] == "paid"

    def test_no_new_session_if_old_one_cannot_be_closed(self, app, stripe_key):
        import stripe
        application_id = navigator_event()
        ExplorerFeeRepository().update(application_id, stripe_session_id="cs_old", amount_cents=999)
        with patch("services.explorer_fees.stripe.checkout.Session.retrieve",
                   return_value=fake_session("cs_old", amount=999)), \
             patch("services.explorer_fees.stripe.checkout.Session.expire",
                   side_effect=stripe.StripeError("down")), \
             patch("services.explorer_fees.stripe.checkout.Session.create") as create:
            with pytest.raises(stripe.StripeError):
                explorer_fees.start_checkout(explorer_fees.fee_for(application_id))
        create.assert_not_called()
