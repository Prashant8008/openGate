"""razorpay: act on the user's own Razorpay account with the keys they saved.

Keys come from the Connections page (``core.credentials``), stored encrypted.
Requests only go to ``api.razorpay.com``; ids are validated so the path can't
be changed. Amounts are taken in rupees and sent in paise.

Safety: customers are contacted only when ``notify_customer`` is true, contact
details are only the ones the user typed, and invoices start as drafts unless
``issue_now`` is true.
"""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from core.credentials import user_credentials
from core.http import DEFAULT_USER_AGENT
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

API = "https://api.razorpay.com/v1"
IST = timezone(timedelta(hours=5, minutes=30))
_TIMEOUT = httpx.Timeout(20.0, connect=5.0)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE = re.compile(r"^\+?[0-9]{10,15}$")
MAX_AMOUNT_INR = Decimal("5000000")  # 50 lakh, a sanity cap against typos


class InvoiceItem(BaseModel):
    name: str = Field(min_length=1, max_length=200, description="What is being billed.")
    amount_inr: float = Field(gt=0, description="Price of one unit in rupees, e.g. 1499.50.")
    quantity: int = Field(default=1, ge=1, le=100000)


def _paise(amount_inr: float | str) -> int:
    try:
        value = Decimal(str(amount_inr)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ToolError("amount_inr must be a number of rupees, e.g. 499 or 1299.50.") from exc
    if value < 1:
        raise ToolError("The amount must be at least ₹1.")
    if value > MAX_AMOUNT_INR:
        raise ToolError("That amount is over ₹50,00,000. Check it; split very large bills.")
    return int(value * 100)


def _rupees(paise: int | None) -> str:
    value = Decimal(paise or 0) / 100
    return f"₹{value:,.2f}"


def _when(ts: int | None) -> str:
    if not ts:
        return "-"
    return datetime.fromtimestamp(ts, IST).strftime("%d %b %Y, %I:%M %p IST")


def _check_id(value: str, prefix: str, what: str) -> str:
    value = value.strip()
    if not re.fullmatch(rf"{prefix}_[A-Za-z0-9]{{6,40}}", value):
        raise ToolError(f"{what} should look like {prefix}_XXXXXXXXXXXX.")
    return value


def _customer(name: str, email: str, phone: str) -> dict[str, str]:
    customer: dict[str, str] = {}
    if name.strip():
        customer["name"] = name.strip()[:100]
    if email.strip():
        if not _EMAIL.match(email.strip()):
            raise ToolError("customer_email doesn't look like an email address.")
        customer["email"] = email.strip()
    if phone.strip():
        digits = re.sub(r"[\s-]", "", phone)
        if not _PHONE.match(digits):
            raise ToolError("customer_phone should be 10-15 digits, e.g. +919876543210.")
        customer["contact"] = digits
    return customer


async def _call(user: Any, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    creds = user_credentials(user, "razorpay")
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            resp = await client.request(method, f"{API}{path}", auth=(creds["key_id"], creds["key_secret"]), **kwargs)
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not reach Razorpay ({exc.__class__.__name__}). Try again.") from exc
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code in (401, 403):
        raise ToolError("Razorpay rejected your saved keys. Update them on the Connections page.")
    if resp.status_code == 404:
        raise ToolError("Razorpay has no record with that id in your account (check test vs live keys).")
    if resp.status_code >= 400:
        message = (data.get("error") or {}).get("description") or f"HTTP {resp.status_code}"
        raise ToolError(f"Razorpay said: {message}")
    return data


def _mode(user: Any) -> str:
    return "test mode" if user_credentials(user, "razorpay")["key_id"].startswith("rzp_test_") else "LIVE mode"


def _payment_line(p: dict[str, Any]) -> str:
    who = p.get("email") or p.get("contact") or "unknown payer"
    method = p.get("method") or "-"
    return f"| `{p.get('id')}` | {_rupees(p.get('amount'))} | {p.get('status')} | {method} | {who} | {_when(p.get('created_at'))} |"


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="razorpay_create_payment_link",
        description=(
            "Create a Razorpay payment link in rupees on the user's own Razorpay account and return its URL. "
            "Only use customer contact details the user gave. The customer is sent the link by SMS/email "
            f"only if notify_customer is true. {SKILL.cost_text}"
        ),
    )
    async def razorpay_create_payment_link(
        amount_inr: float,
        description: str,
        customer_name: str = "",
        customer_email: str = "",
        customer_phone: str = "",
        reference_id: str = "",
        expire_in_days: int = 0,
        notify_customer: bool = False,
    ) -> str:
        user = SKILL.require_user(get_current_user)
        description = description.strip()
        if not description:
            raise ToolError("description must say what the payment is for.")
        customer = _customer(customer_name, customer_email, customer_phone)
        if notify_customer and not (customer.get("email") or customer.get("contact")):
            raise ToolError("To notify the customer, give customer_email or customer_phone.")
        body: dict[str, Any] = {
            "amount": _paise(amount_inr),
            "currency": "INR",
            "description": description[:2048],
            "notify": {
                "sms": bool(notify_customer and customer.get("contact")),
                "email": bool(notify_customer and customer.get("email")),
            },
            "reminder_enable": bool(notify_customer),
        }
        if customer:
            body["customer"] = customer
        if reference_id.strip():
            body["reference_id"] = reference_id.strip()[:40]
        if expire_in_days:
            if not 1 <= expire_in_days <= 180:
                raise ToolError("expire_in_days must be between 1 and 180 (or 0 for no expiry).")
            body["expire_by"] = int(time.time()) + expire_in_days * 86400

        link = await _call(user, "POST", "/payment_links", json=body)
        lines = [
            f"# Payment link created ({_mode(user)})",
            f"- **Link:** {link.get('short_url')}",
            f"- **Id:** `{link.get('id')}`",
            f"- **Amount:** {_rupees(link.get('amount'))}",
            f"- **For:** {link.get('description')}",
            f"- **Status:** {link.get('status')}",
        ]
        if link.get("expire_by"):
            lines.append(f"- **Expires:** {_when(link.get('expire_by'))}")
        lines.append(
            "- The customer was notified by Razorpay." if notify_customer else "- Nobody was notified: share the link yourself."
        )
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="razorpay_payment_link_status",
        description=f"Check a Razorpay payment link (plink_...): paid or not, amount paid and the payments made. {SKILL.cost_text}",
    )
    async def razorpay_payment_link_status(link_id: str) -> str:
        user = SKILL.require_user(get_current_user)
        link = await _call(user, "GET", f"/payment_links/{_check_id(link_id, 'plink', 'link_id')}")
        lines = [
            f"# Payment link `{link.get('id')}` ({_mode(user)})",
            f"- **Status:** {link.get('status')}",
            f"- **Amount:** {_rupees(link.get('amount'))}, paid so far {_rupees(link.get('amount_paid'))}",
            f"- **For:** {link.get('description') or '-'}",
            f"- **Link:** {link.get('short_url')}",
            f"- **Created:** {_when(link.get('created_at'))}",
        ]
        payments = link.get("payments") or []
        if payments:
            lines.append("\n**Payments:**")
            for p in payments:
                lines.append(f"- `{p.get('payment_id')}` {_rupees(p.get('amount'))} {p.get('status')} via {p.get('method') or '-'}")
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="razorpay_get_payment",
        description=f"Look up one Razorpay payment (pay_...): status, amount, method, payer and fees. {SKILL.cost_text}",
    )
    async def razorpay_get_payment(payment_id: str) -> str:
        user = SKILL.require_user(get_current_user)
        p = await _call(user, "GET", f"/payments/{_check_id(payment_id, 'pay', 'payment_id')}")
        lines = [
            f"# Payment `{p.get('id')}` ({_mode(user)})",
            f"- **Status:** {p.get('status')}",
            f"- **Amount:** {_rupees(p.get('amount'))} {p.get('currency', 'INR')}",
            f"- **Method:** {p.get('method') or '-'}",
            f"- **Payer:** {p.get('email') or '-'} / {p.get('contact') or '-'}",
            f"- **Description:** {p.get('description') or '-'}",
            f"- **Order:** {p.get('order_id') or '-'}",
            f"- **Created:** {_when(p.get('created_at'))}",
        ]
        if p.get("fee") is not None:
            lines.append(f"- **Razorpay fee:** {_rupees(p.get('fee'))} (incl. tax {_rupees(p.get('tax'))})")
        if p.get("amount_refunded"):
            lines.append(f"- **Refunded:** {_rupees(p.get('amount_refunded'))}")
        if p.get("error_description"):
            lines.append(f"- **Failure reason:** {p.get('error_description')}")
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="razorpay_list_payments",
        description=(
            "List recent payments on the user's Razorpay account (newest first), with a total of captured amounts. "
            f"days is how far back to look (1-90). {SKILL.cost_text}"
        ),
    )
    async def razorpay_list_payments(days: int = 7, count: int = 20) -> str:
        user = SKILL.require_user(get_current_user)
        days = max(1, min(days, 90))
        count = max(1, min(count, 100))
        data = await _call(user, "GET", "/payments", params={"from": int(time.time()) - days * 86400, "count": count})
        items = data.get("items") or []
        if not items:
            return f"No payments in the last {days} days ({_mode(user)})." + await SKILL.charge(deduct_credits, user)
        captured = sum(p.get("amount", 0) for p in items if p.get("status") == "captured")
        lines = [
            f"# Last {len(items)} payments, past {days} days ({_mode(user)})",
            f"Captured total in this list: **{_rupees(captured)}**",
            "",
            "| Payment | Amount | Status | Method | Payer | When |",
            "|---|---|---|---|---|---|",
            *(_payment_line(p) for p in items),
        ]
        if len(items) == count:
            lines.append(f"\n_Showing the newest {count}; there may be more._")
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="razorpay_create_invoice",
        description=(
            "Create a Razorpay invoice in rupees on the user's account. It is saved as a draft unless issue_now is true "
            "(issuing makes it payable at a link; the customer is emailed/texted only if notify_customer is true). "
            f"Only use customer details the user gave. {SKILL.cost_text}"
        ),
    )
    async def razorpay_create_invoice(
        customer_name: str,
        items: list[InvoiceItem],
        customer_email: str = "",
        customer_phone: str = "",
        description: str = "",
        issue_now: bool = False,
        notify_customer: bool = False,
    ) -> str:
        user = SKILL.require_user(get_current_user)
        if not customer_name.strip():
            raise ToolError("customer_name is required.")
        if not items:
            raise ToolError("Add at least one item.")
        if len(items) > 50:
            raise ToolError("An invoice can have at most 50 items here.")
        if notify_customer and not issue_now:
            raise ToolError("A draft can't be sent. Set issue_now to true to notify the customer.")
        customer = _customer(customer_name, customer_email, customer_phone)
        line_items = [
            {"name": i.name.strip(), "amount": _paise(i.amount_inr), "currency": "INR", "quantity": i.quantity} for i in items
        ]
        total = sum(li["amount"] * li["quantity"] for li in line_items)
        body: dict[str, Any] = {
            "type": "invoice",
            "customer": customer,
            "line_items": line_items,
            "currency": "INR",
            "sms_notify": 1 if notify_customer and customer.get("contact") else 0,
            "email_notify": 1 if notify_customer and customer.get("email") else 0,
            "draft": "0" if issue_now else "1",
        }
        if description.strip():
            body["description"] = description.strip()[:2048]

        inv = await _call(user, "POST", "/invoices", json=body)
        lines = [
            f"# Invoice {'issued' if issue_now else 'saved as draft'} ({_mode(user)})",
            f"- **Id:** `{inv.get('id')}`",
            f"- **Customer:** {customer.get('name')}",
            f"- **Total:** {_rupees(inv.get('amount') or total)}",
            f"- **Status:** {inv.get('status')}",
        ]
        if inv.get("short_url"):
            lines.append(f"- **Pay link:** {inv.get('short_url')}")
        lines.append("\n| Item | Unit price | Qty |\n|---|---|---|")
        lines += [f"| {li['name']} | {_rupees(li['amount'])} | {li['quantity']} |" for li in line_items]
        if not issue_now:
            lines.append("\n_Draft: review and issue it in the Razorpay dashboard (Invoices)._")
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)
