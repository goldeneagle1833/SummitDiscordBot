"""Store Admin: message a buyer about their order (email and/or site + Discord)."""

from unittest.mock import patch

from tests.test_store import _seed_order, _seed_product, store_admin_session, store_repo  # noqa: F401


def _paid(repo, **kw):
    pid = _seed_product(repo, stock_quantity=20)
    o = _seed_order(repo, product_id=pid, **kw)
    repo.mark_paid(o["id"])
    return repo.get_order(o["id"])


def _post(client, oid, **body):
    payload = {"subject": "Running late", "body": "Ships Monday.", "email": True, "in_app": True}
    payload.update(body)
    return client.post(f"/api/store/admin/orders/{oid}/message", json=payload)


class TestMessageBuyer:
    def test_email_and_discord(self, store_admin_session, store_repo):
        o = _paid(store_repo, email="buyer@example.com")
        with patch("services.store_notifications.SMTP_HOST", "smtp.test"), \
             patch("services.store_notifications.SMTP_FROM", "store@test"), \
             patch("services.store_notifications.smtplib.SMTP") as smtp:
            r = _post(store_admin_session, o["id"])
        assert r.status_code == 200, r.get_json()
        res = r.get_json()["result"]
        assert res == {"email": "sent", "discord": "queued", "site": "sent"}
        sent = smtp.return_value.__enter__.return_value.send_message.call_args[0][0]
        assert sent["To"] == "buyer@example.com"
        assert "Running late" in sent["Subject"]
        msgs = r.get_json()["messages"]
        assert {m["channel"] for m in msgs} == {"email", "discord_dm"}
        notes = store_repo.list_web_notifications(o["user_id"])
        assert any(n["type"] == "order_message" for n in notes)

    def test_reply_to_header(self, store_admin_session, store_repo):
        o = _paid(store_repo, email="buyer@example.com")
        with patch("services.store_notifications.SMTP_HOST", "smtp.test"), \
             patch("services.store_notifications.SMTP_FROM", "noreply@test"), \
             patch("services.store_notifications.STORE_REPLY_TO", "store@test"), \
             patch("services.store_notifications.smtplib.SMTP") as smtp:
            _post(store_admin_session, o["id"], in_app=False)
        sent = smtp.return_value.__enter__.return_value.send_message.call_args[0][0]
        assert sent["Reply-To"] == "store@test"

    def test_no_email_on_order(self, store_admin_session, store_repo):
        o = _paid(store_repo)
        r = _post(store_admin_session, o["id"])
        assert r.get_json()["result"]["email"] == "no_email"
        assert r.get_json()["result"]["site"] == "sent"

    def test_email_not_configured(self, store_admin_session, store_repo):
        o = _paid(store_repo, email="buyer@example.com")
        with patch("services.store_notifications.SMTP_HOST", ""):
            r = _post(store_admin_session, o["id"], in_app=False)
        assert r.get_json()["result"]["email"] == "not_configured"

    def test_google_buyer_gets_no_discord_dm(self, store_admin_session, store_repo):
        o = _paid(store_repo, user_id="google_123", auth_provider="google")
        r = _post(store_admin_session, o["id"], email=False)
        assert r.get_json()["result"] == {"email": None, "discord": None, "site": "sent"}

    def test_needs_subject_body_and_a_channel(self, store_admin_session, store_repo):
        o = _paid(store_repo)
        assert _post(store_admin_session, o["id"], subject=" ").status_code == 400
        assert _post(store_admin_session, o["id"], body="").status_code == 400
        assert _post(store_admin_session, o["id"], email=False, in_app=False).status_code == 400

    def test_html_is_escaped(self, store_admin_session, store_repo):
        o = _paid(store_repo, email="buyer@example.com")
        with patch("services.store_notifications.SMTP_HOST", "smtp.test"), \
             patch("services.store_notifications.SMTP_FROM", "store@test"), \
             patch("services.store_notifications.smtplib.SMTP") as smtp:
            _post(store_admin_session, o["id"], body="<script>x</script>", in_app=False)
        sent = smtp.return_value.__enter__.return_value.send_message.call_args[0][0]
        html = sent.get_body(("html",)).get_content()
        assert "<script>" not in html and "&lt;script&gt;" in html

    def test_buyer_cannot_send(self, client, store_repo):
        o = _paid(store_repo)
        with client.session_transaction() as sess:
            sess["user_id"] = "buyer_1"
        assert _post(client, o["id"]).status_code in (401, 403)


class TestOrderMessages:
    def test_history_leaves_out_staff_alerts(self, store_admin_session, store_repo):
        o = _paid(store_repo, email="buyer@example.com")
        store_repo.enqueue_notification(o["id"], "discord_dm", o["user_id"], "Receipt", "b")
        store_repo.enqueue_notification(o["id"], "discord_dm", "staff_99", "New sale", "b")
        store_repo.enqueue_notification(o["id"], "discord_admin", "store-admins", "Paid", "b")
        r = store_admin_session.get(f"/api/store/admin/orders/{o['id']}/messages")
        d = r.get_json()
        assert [m["subject"] for m in d["messages"]] == ["Receipt"]
        assert d["email"] == "buyer@example.com"
        assert d["discord_buyer"] is True

    def test_unknown_order(self, store_admin_session, store_repo):
        assert store_admin_session.get("/api/store/admin/orders/999/messages").status_code == 404


class TestContactLink:
    def test_footer_links_contact_page(self, store_admin_session, store_repo):
        o = _paid(store_repo, email="buyer@example.com")
        with patch("services.store_notifications.SMTP_HOST", "smtp.test"), \
             patch("services.store_notifications.SMTP_FROM", "store@test"), \
             patch("services.store_notifications.PUBLIC_SITE_URL", "https://site.test"), \
             patch("services.store_notifications.smtplib.SMTP") as smtp:
            _post(store_admin_session, o["id"], in_app=False)
        sent = smtp.return_value.__enter__.return_value.send_message.call_args[0][0]
        assert "https://site.test/contact" in sent.get_body(("plain",)).get_content()
        assert 'href="https://site.test/contact"' in sent.get_body(("html",)).get_content()
