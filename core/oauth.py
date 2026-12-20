"""Managed Google OAuth: connect, store (encrypted), refresh, disconnect.

Flow
1. Dashboard (signed-in user) POSTs ``/oauth/google/start`` with its Supabase
   access token. The gateway verifies it and returns a Google consent URL.
   ``state`` is Fernet-encrypted (user id, PKCE verifier, nonce) and expires
   after 10 minutes, so it can't be forged or replayed later.
2. Google redirects the browser to ``/oauth/google/callback``. The gateway
   exchanges the code (PKCE), reads the account email, and stores
   ``{access_token, refresh_token, expires_at, scope, email}`` encrypted in
   ``oauth_connections``. Then it redirects back to the dashboard.
3. Skills call ``await google_access_token(user)``: it returns a valid access
   token, refreshing (and re-saving) it when it is about to expire.
4. Disconnect revokes the token at Google and deletes the row.

Tokens never leave the gateway: not to the dashboard, not to the AI client.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import RedirectResponse
from mcp.server.mcpserver.exceptions import ToolError

from core.config import get_settings
from core.database import db

logger = logging.getLogger("opengate.oauth")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.compose",
]
STATE_TTL_SECONDS = 600
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)

router = APIRouter(prefix="/oauth", tags=["oauth"])


# --------------------------------------------------------------------------- helpers
def _fernet() -> Fernet:
    key = get_settings().encryption_key
    if not key:
        raise HTTPException(503, "ENCRYPTION_KEY is not configured on the gateway.")
    return Fernet(key.encode("utf-8"))


def _google_config() -> tuple[str, str, str]:
    s = get_settings()
    if not (s.google_client_id and s.google_client_secret):
        raise HTTPException(503, "Google sign-in is not configured on the gateway (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET).")
    return s.google_client_id, s.google_client_secret, f"{s.public_base_url.rstrip('/')}/oauth/google/callback"


def _dashboard_redirect(status: str) -> RedirectResponse:
    base = get_settings().dashboard_url.rstrip("/")
    return RedirectResponse(f"{base}/dashboard/connections?google={status}", status_code=303)


async def _dashboard_user(authorization: str | None) -> str:
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(401, "Missing dashboard session.")
    user_id = await db.user_id_from_dashboard_jwt(token)
    if not user_id:
        raise HTTPException(401, "Dashboard session is invalid or expired. Log in again.")
    return user_id


async def _post_form(url: str, data: dict[str, str]) -> httpx.Response:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        return await client.post(url, data=data)


# --------------------------------------------------------------------------- routes
@router.post("/google/start")
async def google_start(authorization: str | None = Header(default=None)) -> dict[str, str]:
    """Called server-to-server by the dashboard. Returns the Google consent URL."""
    user_id = await _dashboard_user(authorization)
    client_id, _, redirect_uri = _google_config()

    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = _fernet().encrypt(json.dumps({"u": user_id, "v": verifier, "n": secrets.token_hex(8)}).encode()).decode()

    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(GOOGLE_SCOPES),
        "access_type": "offline",  # get a refresh token
        "prompt": "consent",  # always return the refresh token
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return {"url": f"{GOOGLE_AUTH_URL}?{urlencode(params)}"}


@router.get("/google/callback")
async def google_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    if error:  # e.g. access_denied when the user clicks Cancel
        return _dashboard_redirect("cancelled")
    if not code or not state:
        return _dashboard_redirect("error")
    try:
        payload = json.loads(_fernet().decrypt(state.encode(), ttl=STATE_TTL_SECONDS))
        user_id, verifier = payload["u"], payload["v"]
    except (InvalidToken, ValueError, KeyError):
        return _dashboard_redirect("expired")

    client_id, client_secret, redirect_uri = _google_config()
    try:
        token_resp = await _post_form(GOOGLE_TOKEN_URL, {
            "code": code, "client_id": client_id, "client_secret": client_secret,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier,
        })
        tokens = token_resp.json()
        if token_resp.status_code != 200 or "access_token" not in tokens:
            logger.warning("Google token exchange failed: %s %s", token_resp.status_code, tokens.get("error"))
            return _dashboard_redirect("error")

        granted = set(tokens.get("scope", "").split())
        missing = [s for s in GOOGLE_SCOPES if s.startswith("https://") and s not in granted]

        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            info = await client.get(GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        email = info.json().get("email") if info.status_code == 200 else None

        record = {
            "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token"),
            "expires_at": int(time.time()) + int(tokens.get("expires_in", 3600)),
            "scope": tokens.get("scope", ""),
            "email": email,
        }
        if not record["refresh_token"]:  # Google omits it on some re-consents: keep the old one
            old = await db.get_oauth_token(user_id, "google")
            if old:
                record["refresh_token"] = json.loads(old).get("refresh_token")
        await db.save_oauth_token(user_id, "google", json.dumps(record))
    except httpx.HTTPError:
        logger.exception("Google OAuth callback network error")
        return _dashboard_redirect("error")

    logger.info("Google connected for user %s", user_id)
    return _dashboard_redirect("partial" if missing else "connected")


@router.get("/connections")
async def list_connections(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Which providers the dashboard user has connected (account email + scopes, never tokens)."""
    user_id = await _dashboard_user(authorization)
    result: dict[str, Any] = {}
    raw = await db.get_oauth_token(user_id, "google")
    if raw:
        record = json.loads(raw)
        result["google"] = {"email": record.get("email"), "scopes": record.get("scope", "").split()}
    raw = await db.get_oauth_token(user_id, "github")
    if raw:
        try:
            result["github"] = {"login": json.loads(raw).get("login")}
        except ValueError:
            pass
    from core.credentials import PROVIDERS, describe  # pasted API keys (Razorpay, Tavily, ...)

    for provider in PROVIDERS:
        raw = await db.get_oauth_token(user_id, provider)
        summary = describe(provider, raw) if raw else None
        if summary:
            result[provider] = summary
    return {"connections": result}


@router.post("/google/disconnect")
async def google_disconnect(authorization: str | None = Header(default=None)) -> dict[str, bool]:
    user_id = await _dashboard_user(authorization)
    raw = await db.get_oauth_token(user_id, "google")
    if raw:
        record = json.loads(raw)
        token = record.get("refresh_token") or record.get("access_token")
        if token:
            try:  # best effort: the row is deleted either way
                await _post_form(GOOGLE_REVOKE_URL, {"token": token})
            except httpx.HTTPError:
                logger.warning("Google token revoke failed for user %s", user_id)
    await db.delete_oauth_connection(user_id, "google")
    return {"ok": True}


# --------------------------------------------------------------------------- for skills
async def google_access_token(user: Any, required_scopes: list[str] | None = None) -> str:
    """Return a valid Google access token for the current user, refreshing if needed."""
    raw = user.oauth_token("google")
    if not raw:
        raise ToolError("Connect your Google account on the openGate dashboard (Connections page) first.")
    try:
        record = json.loads(raw)
    except ValueError as exc:
        raise ToolError("Your Google connection is damaged. Disconnect and connect Google again.") from exc

    granted = set(record.get("scope", "").split())
    lacking = [s for s in (required_scopes or []) if s not in granted]
    if lacking:
        raise ToolError("Your Google connection is missing a permission this skill needs. Reconnect Google and allow all requested access.")

    if record.get("access_token") and record.get("expires_at", 0) > time.time() + 60:
        return record["access_token"]
    if not record.get("refresh_token"):
        raise ToolError("Your Google connection has expired. Reconnect Google on the dashboard.")

    s = get_settings()
    try:
        resp = await _post_form(GOOGLE_TOKEN_URL, {
            "client_id": s.google_client_id, "client_secret": s.google_client_secret,
            "refresh_token": record["refresh_token"], "grant_type": "refresh_token",
        })
    except httpx.HTTPError as exc:
        raise ToolError("Could not reach Google to refresh your connection. Try again.") from exc
    data = resp.json()
    if resp.status_code != 200 or "access_token" not in data:
        if data.get("error") == "invalid_grant":
            await db.delete_oauth_connection(user.user_id, "google")
            raise ToolError("Google access was revoked or expired. Reconnect Google on the dashboard.")
        raise ToolError("Google refused to refresh your connection. Try again shortly.")

    record.update(access_token=data["access_token"], expires_at=int(time.time()) + int(data.get("expires_in", 3600)))
    if data.get("refresh_token"):
        record["refresh_token"] = data["refresh_token"]
    await db.save_oauth_token(user.user_id, "google", json.dumps(record))
    await db.invalidate_cache(getattr(user, "key_hash", None))
    return record["access_token"]
