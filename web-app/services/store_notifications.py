"""Order notification routing for the store.

Routing rules:
  - Admin channel ping: always, via the notifications outbox
    (the Discord bot's StoreNotificationsCog polls and delivers).
  - Storefront team: a bot DM to each manager and shipper of the order's
    storefront who has sale alerts on (their toggle in Store Admin).
  - Buyer, logged in with Discord: bot DM via the outbox.
  - Email receipt: ALWAYS sent when the buyer has an email address.
    The order confirmation email is a full HTML receipt.

The outbox table in store.db is the bridge between the two processes:
the web app enqueues, the bot delivers Discord messages, and the web app
delivers email.
"""

import logging
import os
import smtplib
from email.message import EmailMessage

from repositories.store import StoreRepository

logger = logging.getLogger(__name__)

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", SMTP_USER)
STORE_NAME = os.environ.get("STORE_NAME", "Summit Store")
# Optional: where buyer replies to store emails go (SMTP_FROM is often a
# no-reply address). Unset = no Reply-To header.
STORE_REPLY_TO = os.environ.get("STORE_REPLY_TO", "")
MESSAGE_SUBJECT_MAX = 150
MESSAGE_BODY_MAX = 5000
PUBLIC_SITE_URL = os.environ.get("PUBLIC_SITE_URL", "http://localhost:5173")


def _fmt_money(cents: int, currency: str = "USD") -> str:
    return f"${cents / 100:.2f}" if currency == "USD" else f"{cents / 100:.2f} {currency}"


class StoreNotificationService:
    def __init__(self, repo: StoreRepository | None = None):
        self.repo = repo or StoreRepository()

    # ------------------------------------------------------------------
    # Event entry points
    # ------------------------------------------------------------------

    def notify_order_paid(self, order: dict) -> None:
        items = order.get("items", [])
        item_lines = "\n".join(
            f"  {i['quantity']}x {i['product_name']}" for i in items
        )
        total = _fmt_money(order["total_cents"], order["currency"])
        digital = self.repo.order_is_digital(order)
        next_step = _receipt_next_step(order)
        ship_to = (
            "Nothing to ship" if digital
            else f"Ship to: {order.get('ship_city', '')}, {order.get('ship_state', '')}"
        )

        # Admin ping (recipient resolved by the bot from its config)
        self.repo.enqueue_notification(
            order["id"], "discord_admin", "store-admins",
            f"New paid order {order['order_number']}",
            f"**{order['username']}** ({order['user_id']}) — {total}\n"
            f"{item_lines}\n"
            f"{ship_to}",
        )

        self._notify_storefront_team(order, total, item_lines)

        # In-app web notification
        self.repo.create_web_notification(
            order["user_id"], "order_paid",
            f"Order {order['order_number']} confirmed",
            f"Your order for {total} has been confirmed. {next_step}",
        )

        # Discord DM for Discord users
        provider = order.get("auth_provider") or "discord"
        if provider == "discord" and not str(order["user_id"]).startswith("google_"):
            dm_body = (
                f"Thanks for your order, {order.get('ship_name') or order['username']}!\n\n"
                f"Order {order['order_number']} — {total}\n{item_lines}\n\n"
                f"{next_step}"
            )
            self.repo.enqueue_notification(
                order["id"], "discord_dm", str(order["user_id"]),
                f"{STORE_NAME}: order {order['order_number']} confirmed",
                dm_body,
            )

        # Email receipt — always send when we have an email
        email = order.get("email")
        if email:
            subject = f"{STORE_NAME}: Receipt for order {order['order_number']}"
            html = _build_receipt_html(order)
            plain = _build_receipt_plain(order)
            nid = self.repo.enqueue_notification(
                order["id"], "email", email, subject, plain
            )
            self._try_send_email(nid, email, subject, plain, html=html)
        else:
            self.repo.log_action(
                "notifications", "system", "no_email_for_receipt",
                f"order={order['order_number']} provider={provider}",
            )
            logger.warning(
                f"No email for receipt on {order['order_number']}: provider={provider}"
            )

    def _notify_storefront_team(self, order: dict, total: str, item_lines: str) -> None:
        storefront_id = order.get("storefront_id")
        if not storefront_id:
            return
        storefront = self.repo.get_storefront(storefront_id) or {}
        name = storefront.get("name") or STORE_NAME
        link = (f"{PUBLIC_SITE_URL.rstrip('/')}/admin/store"
                f"?storefront={storefront_id}")
        ship_to = (
            "Nothing to ship" if self.repo.order_is_digital(order)
            else f"Ship to: {order.get('ship_city') or '?'}, {order.get('ship_state') or '?'}"
        )
        for user_id in self.repo.sale_alert_recipients(storefront_id):
            self.repo.enqueue_notification(
                order["id"], "discord_dm", user_id,
                f"New sale in {name}: {total}",
                f"Order {order['order_number']} from **{order['username']}**\n"
                f"{item_lines}\n"
                f"{ship_to}\n\n"
                f"Open the order queue: {link}\n"
                f"Turn these messages off in Store Admin.",
            )

    def notify_order_shipped(self, order: dict) -> None:
        tracking = order.get("tracking_number")
        carrier = order.get("tracking_carrier") or "Carrier"
        subject = f"{STORE_NAME}: order {order['order_number']} shipped!"
        if tracking:
            body = (
                f"Good news — your order {order['order_number']} is on the way.\n\n"
                f"{carrier} tracking: {tracking}"
            )
            notif_body = f"{carrier} tracking: {tracking}"
        else:
            body = (
                f"Good news — your order {order['order_number']} is on the way."
            )
            notif_body = "Your order is on its way!"
        self._notify_buyer(order, subject, body)

        # In-app web notification
        self.repo.create_web_notification(
            order["user_id"], "order_shipped",
            f"Order {order['order_number']} shipped!",
            notif_body,
        )

    def notify_order_refunded(self, order: dict) -> None:
        total = _fmt_money(order["total_cents"], order.get("currency") or "USD")
        subject = f"{STORE_NAME}: order {order['order_number']} refunded"
        body = (
            f"Your order {order['order_number']} has been refunded ({total}).\n\n"
            f"The money goes back to the card you paid with. Banks usually "
            f"show it within 5-10 business days."
        )
        self._notify_buyer(order, subject, body)

        # In-app web notification
        self.repo.create_web_notification(
            order["user_id"], "order_refunded",
            f"Order {order['order_number']} refunded",
            f"{total} is on its way back to your card.",
        )

    def send_buyer_message(self, order: dict, subject: str, body: str,
                           email: bool = True, in_app: bool = True) -> dict:
        """A message a store admin writes to one buyer from Store Admin.

        email:  sent now from the store's address (SMTP_FROM).
        in_app: the bell on the website, plus a Discord DM when the buyer
                checked out with Discord.
        Returns what happened on each channel.
        """
        subject = (subject or "").strip()
        body = (body or "").strip()
        if not subject or not body:
            raise ValueError("Write a subject and a message")
        if len(subject) > MESSAGE_SUBJECT_MAX:
            raise ValueError(f"Subject is too long (max {MESSAGE_SUBJECT_MAX})")
        if len(body) > MESSAGE_BODY_MAX:
            raise ValueError(f"Message is too long (max {MESSAGE_BODY_MAX})")
        if not email and not in_app:
            raise ValueError("Pick at least one way to send it")

        store = _storefront_name(self.repo, order)
        number = order["order_number"]
        result = {"email": None, "discord": None, "site": None}

        if email:
            to_addr = order.get("email")
            if not to_addr:
                result["email"] = "no_email"
            elif not self.email_configured():
                result["email"] = "not_configured"
            else:
                full_subject = f"{store}: {subject}"
                plain = _buyer_message_plain(order, body, store)
                nid = self.repo.enqueue_notification(
                    order["id"], "email", to_addr, full_subject, plain)
                ok = self._try_send_email(
                    nid, to_addr, full_subject, plain,
                    html=_buyer_message_html(order, body, store))
                result["email"] = "sent" if ok else "failed"

        if in_app:
            self.repo.create_web_notification(
                order["user_id"], "order_message",
                f"Order {number}: {subject}", body,
            )
            result["site"] = "sent"
            if _is_discord_buyer(order):
                self.repo.enqueue_notification(
                    order["id"], "discord_dm", str(order["user_id"]),
                    f"{store}: {subject}",
                    f"{body}\n\n(Order {number})",
                )
                result["discord"] = "queued"

        return result

    # ------------------------------------------------------------------
    # Routing (for non-receipt notifications like shipping)
    # ------------------------------------------------------------------

    def _notify_buyer(self, order: dict, subject: str, body: str) -> None:
        provider = order.get("auth_provider") or "discord"
        email = order.get("email")

        if provider == "discord" and not str(order["user_id"]).startswith("google_"):
            self.repo.enqueue_notification(
                order["id"], "discord_dm", str(order["user_id"]), subject, body
            )

        # Always email when available
        if email:
            nid = self.repo.enqueue_notification(
                order["id"], "email", email, subject, body
            )
            self._try_send_email(nid, email, subject, body)
        elif provider != "discord":
            self.repo.log_action(
                "notifications", "system", "no_buyer_channel",
                f"order={order['order_number']} provider={provider} no email",
            )
            logger.warning(
                f"No way to reach buyer for {order['order_number']}: "
                f"provider={provider}, no email on order"
            )

    # ------------------------------------------------------------------
    # Email delivery
    # ------------------------------------------------------------------

    def email_configured(self) -> bool:
        return bool(SMTP_HOST and SMTP_FROM)

    def _try_send_email(self, notification_id: int, to_addr: str,
                        subject: str, body: str, html: str | None = None) -> bool:
        if not self.email_configured():
            self.repo.mark_notification(
                notification_id, success=False, error="SMTP not configured"
            )
            return False
        try:
            msg = EmailMessage()
            msg["From"] = SMTP_FROM
            msg["To"] = to_addr
            msg["Subject"] = subject
            if STORE_REPLY_TO:
                msg["Reply-To"] = STORE_REPLY_TO
            msg.set_content(body)
            if html:
                msg.add_alternative(html, subtype="html")
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as smtp:
                smtp.starttls()
                if SMTP_USER:
                    smtp.login(SMTP_USER, SMTP_PASSWORD)
                smtp.send_message(msg)
            self.repo.mark_notification(notification_id, success=True)
            logger.info(f"Order email sent to {to_addr}")
            return True
        except Exception as e:
            self.repo.mark_notification(notification_id, success=False, error=str(e))
            logger.warning(f"Order email to {to_addr} failed: {e}")
            return False

    def retry_pending_emails(self) -> int:
        """Retry unsent emails; call opportunistically or from cron."""
        pending = self.repo.fetch_pending_notifications(("email",))
        for n in pending:
            self._try_send_email(n["id"], n["recipient"], n["subject"], n["body"])
        return len(pending)


def _is_discord_buyer(order: dict) -> bool:
    provider = order.get("auth_provider") or "discord"
    return provider == "discord" and not str(order["user_id"]).startswith("google_")


def _storefront_name(repo: StoreRepository, order: dict) -> str:
    sid = order.get("storefront_id")
    if sid:
        try:
            name = (repo.get_storefront(sid) or {}).get("name")
            if name:
                return name
        except Exception:
            pass
    return STORE_NAME


def _buyer_message_footer(order: dict, store: str) -> str:
    lines = [f"Order {order['order_number']}"]
    if STORE_REPLY_TO:
        lines.append("Questions? Just reply to this email.")
    else:
        lines.append(f"Questions? Contact us: {_contact_url()}")
    return f"{store}\n" + "\n".join(lines)


def _contact_url() -> str:
    return f"{PUBLIC_SITE_URL.rstrip('/')}/contact"


def _buyer_message_plain(order: dict, body: str, store: str) -> str:
    return f"{body}\n\n--\n{_buyer_message_footer(order, store)}"


def _buyer_message_html(order: dict, body: str, store: str) -> str:
    from html import escape
    paras = "".join(
        f'<p style="margin:0 0 14px">{escape(p).replace(chr(10), "<br>")}</p>'
        for p in body.split("\n\n") if p.strip()
    )
    url = _contact_url()
    footer = escape(_buyer_message_footer(order, store)).replace("\n", "<br>").replace(
        escape(url), f'<a href="{escape(url)}" style="color:#3653A0">{escape(url)}</a>')
    return (
        '<!DOCTYPE html><html><body style="margin:0;padding:24px;background:#f4f5f7;'
        'font-family:Arial,Helvetica,sans-serif;color:#1f2328">'
        '<div style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:8px;'
        'overflow:hidden;border:1px solid #e1e4e8">'
        f'<div style="background:#0D1117;color:#FFD700;padding:16px 24px;font-size:18px;'
        f'font-weight:bold">{escape(store)}</div>'
        f'<div style="padding:24px;font-size:15px;line-height:1.5">{paras}</div>'
        f'<div style="padding:16px 24px;border-top:1px solid #e1e4e8;font-size:12px;'
        f'color:#6a737d">{footer}</div>'
        '</div></body></html>'
    )


# ======================================================================
# Receipt templates
# ======================================================================

def _build_receipt_plain(order: dict) -> str:
    """Plain-text fallback for the receipt email."""
    items = order.get("items", [])
    currency = order.get("currency", "USD")
    lines = [
        f"{STORE_NAME} — Order Receipt",
        f"Order: {order['order_number']}",
        "",
        "Items:",
    ]
    for item in items:
        line_total = item["unit_price_cents"] * item["quantity"]
        lines.append(
            f"  {item['quantity']}x {item['product_name']}  "
            f"{_fmt_money(item['unit_price_cents'], currency)} each  "
            f"= {_fmt_money(line_total, currency)}"
        )
    lines.append("")
    lines.append(f"Subtotal:  {_fmt_money(order.get('subtotal_cents', 0), currency)}")
    if order.get("shipping_cents"):
        lines.append(f"Shipping:  {_fmt_money(order['shipping_cents'], currency)}")
    if order.get("tax_cents"):
        lines.append(f"Tax:       {_fmt_money(order['tax_cents'], currency)}")
    lines.append(f"Total:     {_fmt_money(order['total_cents'], currency)}")
    lines.append("")

    # Shipping address
    if order.get("ship_name") or order.get("ship_line1"):
        lines.append("Shipping to:")
        if order.get("ship_name"):
            lines.append(f"  {order['ship_name']}")
        if order.get("ship_line1"):
            lines.append(f"  {order['ship_line1']}")
        if order.get("ship_line2"):
            lines.append(f"  {order['ship_line2']}")
        city_state = ", ".join(
            filter(None, [order.get("ship_city"), order.get("ship_state")])
        )
        if city_state or order.get("ship_postal"):
            lines.append(f"  {city_state} {order.get('ship_postal', '')}".strip())
        if order.get("ship_country") and order["ship_country"] != "US":
            lines.append(f"  {order['ship_country']}")
        lines.append("")

    lines.append(_receipt_next_step(order))
    lines.append("")
    lines.append(f"View your orders: {PUBLIC_SITE_URL.rstrip('/')}/store/orders")
    return "\n".join(lines)


def _receipt_next_step(order: dict) -> str:
    if StoreRepository.order_is_coaching(order):
        return ("Your coach has been told, and Summit Bot opens a private Discord "
                "channel for the two of you within a minute or two.")
    role = ("Your Discord role is added to your account in the Summit server "
            "within a minute or two.")
    if StoreRepository.order_is_digital(order):
        return role
    ship = "We'll send tracking as soon as your order ships."
    if any(StoreRepository.is_role_product(i) for i in order.get("items") or []):
        # A bundle: the role now, the rest in the mail
        return f"{role} {ship}"
    return ship


def _build_receipt_html(order: dict) -> str:
    """HTML receipt email with order details."""
    items = order.get("items", [])
    currency = order.get("currency", "USD")
    site = PUBLIC_SITE_URL.rstrip("/")

    # Build item rows
    item_rows = ""
    for item in items:
        line_total = item["unit_price_cents"] * item["quantity"]
        img_cell = ""
        if item.get("image_url"):
            img_src = item["image_url"]
            if img_src.startswith("/"):
                img_src = f"{site}{img_src}"
            img_cell = (
                f'<td style="padding:12px 12px 12px 0;width:60px;vertical-align:top">'
                f'<img src="{img_src}" alt="" width="60" height="60" '
                f'style="border-radius:6px;object-fit:cover;display:block" />'
                f'</td>'
            )
        else:
            img_cell = (
                '<td style="padding:12px 12px 12px 0;width:60px;vertical-align:top">'
                '<div style="width:60px;height:60px;border-radius:6px;'
                'background:#2a2a2e;border:1px solid #3a3a3e"></div>'
                '</td>'
            )
        item_rows += f"""
        <tr>
          {img_cell}
          <td style="padding:12px 0;vertical-align:top">
            <div style="font-weight:600;color:#e0e0e0">{item['product_name']}</div>
            <div style="font-size:13px;color:#999;margin-top:2px">
              {_fmt_money(item['unit_price_cents'], currency)} x {item['quantity']}
            </div>
          </td>
          <td style="padding:12px 0 12px 12px;text-align:right;vertical-align:top;
                      font-weight:600;color:#e0e0e0;white-space:nowrap">
            {_fmt_money(line_total, currency)}
          </td>
        </tr>"""

    # Build totals
    totals_rows = f"""
    <tr>
      <td style="padding:6px 0;color:#999">Subtotal</td>
      <td style="padding:6px 0;text-align:right;color:#e0e0e0">
        {_fmt_money(order.get('subtotal_cents', 0), currency)}
      </td>
    </tr>"""
    if order.get("shipping_cents"):
        totals_rows += f"""
    <tr>
      <td style="padding:6px 0;color:#999">Shipping</td>
      <td style="padding:6px 0;text-align:right;color:#e0e0e0">
        {_fmt_money(order['shipping_cents'], currency)}
      </td>
    </tr>"""
    else:
        totals_rows += """
    <tr>
      <td style="padding:6px 0;color:#999">Shipping</td>
      <td style="padding:6px 0;text-align:right;color:#70c77e">Free</td>
    </tr>"""
    if order.get("tax_cents"):
        totals_rows += f"""
    <tr>
      <td style="padding:6px 0;color:#999">Tax</td>
      <td style="padding:6px 0;text-align:right;color:#e0e0e0">
        {_fmt_money(order['tax_cents'], currency)}
      </td>
    </tr>"""

    # Shipping address block
    shipping_html = ""
    if order.get("ship_name") or order.get("ship_line1"):
        addr_lines = []
        if order.get("ship_name"):
            addr_lines.append(f"<strong>{order['ship_name']}</strong>")
        if order.get("ship_line1"):
            addr_lines.append(order["ship_line1"])
        if order.get("ship_line2"):
            addr_lines.append(order["ship_line2"])
        city_state = ", ".join(
            filter(None, [order.get("ship_city"), order.get("ship_state")])
        )
        if city_state or order.get("ship_postal"):
            addr_lines.append(f"{city_state} {order.get('ship_postal', '')}".strip())
        if order.get("ship_country") and order["ship_country"] != "US":
            addr_lines.append(order["ship_country"])
        addr_body = "<br>".join(addr_lines)
        shipping_html = f"""
      <div style="margin-top:24px;padding-top:20px;border-top:1px solid #3a3a3e">
        <div style="font-size:13px;color:#999;margin-bottom:8px;text-transform:uppercase;
                    letter-spacing:0.5px;font-weight:600">Shipping to</div>
        <div style="color:#e0e0e0;font-size:14px;line-height:1.6">{addr_body}</div>
      </div>"""

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#1a1a1e;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif">
  <div style="max-width:560px;margin:0 auto;padding:32px 16px">
    <!-- Header -->
    <div style="text-align:center;margin-bottom:32px">
      <h1 style="margin:0;font-size:22px;color:#d4a843;font-weight:700">{STORE_NAME}</h1>
      <p style="margin:8px 0 0;color:#999;font-size:14px">Order Receipt</p>
    </div>

    <!-- Card -->
    <div style="background:#222226;border:1px solid #3a3a3e;border-radius:12px;overflow:hidden">
      <!-- Order header -->
      <div style="padding:20px 24px;border-bottom:1px solid #3a3a3e;
                  display:flex;justify-content:space-between;align-items:center">
        <div>
          <div style="font-size:13px;color:#999;margin-bottom:4px">Order number</div>
          <div style="font-family:monospace;font-size:15px;color:#e0e0e0;font-weight:600">
            {order['order_number']}
          </div>
        </div>
      </div>

      <!-- Items -->
      <div style="padding:12px 24px">
        <table style="width:100%;border-collapse:collapse;font-size:14px">
          {item_rows}
        </table>
      </div>

      <!-- Totals -->
      <div style="padding:16px 24px;border-top:1px solid #3a3a3e">
        <table style="width:100%;border-collapse:collapse;font-size:14px">
          {totals_rows}
          <tr>
            <td style="padding:12px 0 6px;font-weight:700;color:#e0e0e0;font-size:16px;
                        border-top:1px solid #3a3a3e">Total</td>
            <td style="padding:12px 0 6px;text-align:right;font-weight:700;color:#d4a843;
                        font-size:16px;border-top:1px solid #3a3a3e">
              {_fmt_money(order['total_cents'], currency)}
            </td>
          </tr>
        </table>
      </div>

      <!-- Shipping address -->
      {shipping_html and f'<div style="padding:0 24px 20px">{shipping_html}</div>' or ''}
    </div>

    <!-- Footer -->
    <div style="text-align:center;margin-top:24px;font-size:13px;color:#777">
      <p style="margin:0 0 12px">{_receipt_next_step(order)}</p>
      <a href="{site}/store/orders"
         style="color:#d4a843;text-decoration:none;font-weight:600">View your orders</a>
    </div>

    <div style="text-align:center;margin-top:32px;font-size:11px;color:#555">
      {STORE_NAME} &mdash; sorcererssummit.com
    </div>
  </div>
</body>
</html>"""
