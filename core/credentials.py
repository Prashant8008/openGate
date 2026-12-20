"""API keys that users paste themselves (Razorpay, Tavily; add more in PROVIDERS).

Some services have no "Connect" button: each user brings their own key. The
dashboard posts the key here server-to-server (with the user's Supabase token);
the gateway checks its format, verifies it with the provider where that is
cheap, and stores it Fernet-encrypted in ``oauth_connections`` under the
provider name, exactly like OAuth tokens. Skills read it with
``user_credentials(user, provider)`` and set ``required_oauth: [<provider>]``.

Keys never leave the gateway again: ``/oauth/connections`` only shows a short
hint such as ``rzp_test_...a1b2``.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, Body, Header, HTTPException
from mcp.server.mcpserver.exceptions import ToolError

from core.database import db
from core.http import DEFAULT_USER_AGENT

logger = logging.getLogger("opengate.credentials")

_TIMEOUT = httpx.Timeout(15.0, connect=5.0)

router = APIRouter(prefix="/credentials", tags=["credentials"])


@dataclass(frozen=True)
class Field:
    name: str
    pattern: re.Pattern[str]
    error: str


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    fields: tuple[Field, ...]


PROVIDERS: dict[str, Provider] = {
    "razorpay": Provider(
        name="razorpay",
        label="Razorpay",
        fields=(
            Field("key_id", re.compile(r"^rzp_(test|live)_[A-Za-z0-9]{8,32}$"), "The Key Id starts with rzp_test_ or rzp_live_."),
            Field("key_secret", re.compile(r"^[A-Za-z0-9]{16,64}$"), "The Key Secret looks wrong (letters and digits only)."),
        ),
    ),
    "tavily": Provider(
        name="tavily",
        label="Tavily",
        fields=(Field("api_key", re.compile(r"^tvly-[A-Za-z0-9_-]{10,100}$"), "A Tavily API key starts with tvly-."),),
    ),
}


def _hint(value: str) -> str:
    if value.startswith("rzp_"):
        prefix = value[: value.index("_", 4) + 1]  # rzp_test_ / rzp_live_
    else:
        prefix = value[:5]
    return f"{prefix}...{value[-4:]}"


def describe(provider: str, raw: str) -> dict[str, Any] | None:
    """Safe summary for the dashboard (never the key itself)."""
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    if provider == "razorpay":
        key_id = record.get("key_id", "")
        return {"hint": _hint(key_id), "mode": "live" if key_id.startswith("rzp_live_") else "test"}
    if provider == "tavily":
        key = record.get("api_key", "")
        return {"hint": f"tvly-...{key[-4:]}"} if key else None
    return None


async def _verify_razorpay(key_id: str, key_secret: str) -> None:
    """One cheap authenticated read: wrong keys get 401."""
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            resp = await client.get("https://api.razorpay.com/v1/payments", params={"count": 1}, auth=(key_id, key_secret))
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Could not reach Razorpay to check the keys. Try again.") from exc
    if resp.status_code in (401, 403):
        raise HTTPException(400, "Razorpay rejected these keys. Copy the Key Id and Key Secret again.")
    if resp.status_code >= 400:
        raise HTTPException(502, f"Razorpay answered HTTP {resp.status_code} while checking the keys.")


async def _verify_tavily(api_key: str) -> None:
    """GET /usage costs no search credits; a wrong key gets 401."""
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            resp = await client.get("https://api.tavily.com/usage", headers={"Authorization": f"Bearer {api_key}"})
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Could not reach Tavily to check the key. Try again.") from exc
    if resp.status_code in (401, 403):
        raise HTTPException(400, "Tavily rejected this key. Copy it again from app.tavily.com.")
    if resp.status_code >= 500:
        raise HTTPException(502, f"Tavily answered HTTP {resp.status_code} while checking the key.")


async def _dashboard_user(authorization: str | None) -> str:
    from core.oauth import _dashboard_user as check  # shared helper; avoids a circular import

    return await check(authorization)


@router.post("/{provider}")
async def save_credentials(
    provider: str,
    payload: dict[str, str] = Body(...),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    user_id = await _dashboard_user(authorization)
    spec = PROVIDERS.get(provider)
    if not spec:
        raise HTTPException(404, "Unknown provider.")
    record: dict[str, str] = {}
    for field in spec.fields:
        value = str(payload.get(field.name, "")).strip()
        if not field.pattern.match(value):
            raise HTTPException(400, field.error)
        record[field.name] = value
    if provider == "razorpay":
        await _verify_razorpay(record["key_id"], record["key_secret"])
    elif provider == "tavily":
        await _verify_tavily(record["api_key"])
    await db.save_oauth_token(user_id, provider, json.dumps(record))
    logger.info("%s key saved for user %s", spec.label, user_id)
    return {"ok": True, "connection": describe(provider, json.dumps(record))}


@router.post("/{provider}/disconnect")
async def delete_credentials(provider: str, authorization: str | None = Header(default=None)) -> dict[str, bool]:
    user_id = await _dashboard_user(authorization)
    if provider not in PROVIDERS:
        raise HTTPException(404, "Unknown provider.")
    await db.delete_oauth_connection(user_id, provider)
    return {"ok": True}


# --------------------------------------------------------------------------- for skills
def user_credentials(user: Any, provider: str) -> dict[str, str]:
    """The stored key record for the current user, or a clear ToolError."""
    label = PROVIDERS[provider].label
    raw = user.oauth_token(provider)
    if not raw:
        raise ToolError(f"Add your {label} key on the openGate dashboard (Connections page) first.")
    try:
        record = json.loads(raw)
    except ValueError as exc:
        raise ToolError(f"Your saved {label} key is damaged. Remove it and add it again on the Connections page.") from exc
    if not all(record.get(f.name) for f in PROVIDERS[provider].fields):
        raise ToolError(f"Your saved {label} key is incomplete. Add it again on the Connections page.")
    return record
