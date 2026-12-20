"""Credit packs sold with openGate's own Razorpay account (Billing page).

Flow
1. Dashboard (signed-in user) POSTs ``/billing/order`` with a pack id. The
   gateway creates a Razorpay order for the pack's price (the price is decided
   here, never by the browser) and records it in ``credit_purchases``.
2. The browser opens Razorpay Checkout for that order. On success Razorpay
   returns ``order_id``, ``payment_id`` and a signature to the browser.
3. The dashboard POSTs those to ``/billing/verify``. The gateway checks the
   HMAC signature with the key secret, fetches the payment from Razorpay to
   confirm amount and status (capturing it if needed), then calls the
   ``complete_credit_purchase`` RPC, which adds the credits exactly once.
4. Razorpay also calls ``/billing/razorpay/webhook`` (``payment.captured`` /
   ``order.paid``), signed with the webhook secret. That path adds the credits
   if the browser closed before step 3. Both paths are idempotent.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, Body, Header, HTTPException, Request

from core.config import get_settings
from core.database import db
from core.http import DEFAULT_USER_AGENT

logger = logging.getLogger("opengate.billing")

API = "https://api.razorpay.com/v1"
_TIMEOUT = httpx.Timeout(20.0, connect=5.0)
_ID = re.compile(r"^(order|pay)_[A-Za-z0-9]{6,40}$")

router = APIRouter(prefix="/billing", tags=["billing"])


@dataclass(frozen=True)
class Pack:
    id: str
    credits: int
    amount_paise: int
    note: str
    featured: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "credits": self.credits,
            "amount_paise": self.amount_paise,
            "price": f"₹{self.amount_paise // 100:,}",
            "note": self.note,
            "featured": self.featured,
        }


PACKS: dict[str, Pack] = {
    p.id: p
    for p in (
        Pack("starter", 500, 199_00, "Try more skills"),
        Pack("popular", 2_000, 699_00, "Most popular", featured=True),
        Pack("pro", 10_000, 2_999_00, "For teams and heavy agents"),
    )
}


def _keys() -> tuple[str, str]:
    s = get_settings()
    if not (s.razorpay_key_id and s.razorpay_key_secret):
        raise HTTPException(503, "Payments are not set up yet (RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET).")
    return s.razorpay_key_id, s.razorpay_key_secret


async def _razorpay(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    key_id, key_secret = _keys()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            resp = await client.request(method, f"{API}{path}", auth=(key_id, key_secret), **kwargs)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Could not reach Razorpay. Try again.") from exc
    data = resp.json() if resp.content else {}
    if resp.status_code >= 400:
        logger.warning("Razorpay %s %s -> %s %s", method, path, resp.status_code, (data.get("error") or {}).get("description"))
        raise HTTPException(502, "Razorpay refused the request. Try again shortly.")
    return data


def _signature_ok(message: bytes, secret: str, signature: str) -> bool:
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


async def _dashboard_user(authorization: str | None) -> str:
    from core.oauth import _dashboard_user as check

    return await check(authorization)


async def _complete(order_id: str, payment_id: str, amount_paise: int, source: str) -> dict[str, Any]:
    """Add credits for a paid order once. Raises if the order is unknown or the amount is wrong."""
    row = await db.get_credit_purchase(order_id)
    if not row:
        raise HTTPException(404, "Unknown order.")
    if row["status"] == "paid":
        return {"applied": False, "credits": row["credits"]}
    if int(amount_paise) != int(row["amount_paise"]):
        logger.error("Amount mismatch on %s: paid %s, expected %s", order_id, amount_paise, row["amount_paise"])
        raise HTTPException(400, "The payment amount doesn't match the order.")
    result = await db.complete_credit_purchase(order_id, payment_id)
    if result.get("applied"):
        logger.info("Credits added via %s: order %s user %s +%s", source, order_id, row["user_id"], row["credits"])
    return {"applied": bool(result.get("applied")), "credits": row["credits"], "balance": result.get("balance")}


# --------------------------------------------------------------------------- routes
@router.get("/packs")
async def list_packs() -> dict[str, Any]:
    s = get_settings()
    enabled = bool(s.razorpay_key_id and s.razorpay_key_secret)
    return {
        "packs": [p.public() for p in PACKS.values()],
        "enabled": enabled,
        "test_mode": s.razorpay_key_id.startswith("rzp_test_"),
    }


@router.post("/order")
async def create_order(pack: str = Body(..., embed=True), authorization: str | None = Header(default=None)) -> dict[str, Any]:
    user_id = await _dashboard_user(authorization)
    spec = PACKS.get(pack)
    if not spec:
        raise HTTPException(400, "Unknown credit pack.")
    key_id, _ = _keys()
    order = await _razorpay("POST", "/orders", json={
        "amount": spec.amount_paise,
        "currency": "INR",
        "receipt": f"og_{secrets.token_hex(8)}",
        "notes": {"user_id": user_id, "pack": spec.id, "credits": str(spec.credits)},
    })
    await db.insert_credit_purchase({
        "user_id": user_id,
        "order_id": order["id"],
        "pack": spec.id,
        "credits": spec.credits,
        "amount_paise": spec.amount_paise,
        "currency": "INR",
    })
    return {
        "order_id": order["id"],
        "amount": spec.amount_paise,
        "currency": "INR",
        "key_id": key_id,
        "credits": spec.credits,
        "description": f"{spec.credits:,} openGate credits",
    }


@router.post("/verify")
async def verify_payment(
    order_id: str = Body(...),
    payment_id: str = Body(...),
    signature: str = Body(...),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user_id = await _dashboard_user(authorization)
    _, key_secret = _keys()
    if not (_ID.fullmatch(order_id) and order_id.startswith("order_") and _ID.fullmatch(payment_id) and payment_id.startswith("pay_")):
        raise HTTPException(400, "Bad order or payment id.")
    if not _signature_ok(f"{order_id}|{payment_id}".encode(), key_secret, signature):
        raise HTTPException(400, "Payment signature check failed.")
    row = await db.get_credit_purchase(order_id)
    if not row or row["user_id"] != user_id:
        raise HTTPException(404, "Unknown order.")

    payment = await _razorpay("GET", f"/payments/{payment_id}")
    if payment.get("order_id") != order_id:
        raise HTTPException(400, "That payment belongs to a different order.")
    if payment.get("status") == "authorized":  # accounts without auto-capture
        payment = await _razorpay("POST", f"/payments/{payment_id}/capture", json={"amount": payment["amount"], "currency": "INR"})
    if payment.get("status") != "captured":
        raise HTTPException(400, f"The payment is {payment.get('status')}, not completed.")
    return await _complete(order_id, payment_id, payment["amount"], "verify")


@router.post("/razorpay/webhook")
async def razorpay_webhook(request: Request, x_razorpay_signature: str | None = Header(default=None)) -> dict[str, Any]:
    secret = get_settings().razorpay_webhook_secret
    if not secret:
        raise HTTPException(503, "Webhook secret not configured.")
    body = await request.body()
    if not _signature_ok(body, secret, x_razorpay_signature or ""):
        raise HTTPException(400, "Bad signature.")
    try:
        event = json.loads(body)
    except ValueError as exc:
        raise HTTPException(400, "Bad JSON.") from exc

    if event.get("event") not in ("payment.captured", "order.paid"):
        return {"ok": True, "ignored": event.get("event")}
    payment = ((event.get("payload") or {}).get("payment") or {}).get("entity") or {}
    order_id, payment_id = payment.get("order_id"), payment.get("id")
    if not order_id or not payment_id or payment.get("status") != "captured":
        return {"ok": True, "ignored": "not a captured order payment"}
    try:
        result = await _complete(order_id, payment_id, payment.get("amount", 0), "webhook")
    except HTTPException as exc:
        if exc.status_code == 404:  # not one of ours (e.g. a payment link): acknowledge so it isn't retried
            return {"ok": True, "ignored": "unknown order"}
        raise
    return {"ok": True, **result}
