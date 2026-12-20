"""Connect GitHub (OAuth app), used by the community skill hub.

Creators connect GitHub so the gateway can prove they own the repository a
skill is published from, and read its ``opengate.yaml``. The token asks for no
extra scopes: it can read public repositories and the user's public profile,
nothing more. It is stored encrypted in ``oauth_connections`` as
``{access_token, login, id}`` and is never given to skills or AI clients.

Flow (same shape as core/oauth.py for Google):
1. Dashboard POSTs ``/oauth/github/start`` with the user's Supabase token and
   gets the GitHub consent URL (``state`` is Fernet-encrypted, 10-minute TTL, PKCE).
2. GitHub redirects to ``/oauth/github/callback``; the gateway exchanges the
   code, reads the GitHub login and stores the token.
3. ``/oauth/github/disconnect`` revokes the grant at GitHub and deletes the row.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import RedirectResponse

from core.config import get_settings
from core.database import db
from core.oauth import STATE_TTL_SECONDS, _dashboard_user, _fernet

logger = logging.getLogger("opengate.github")

GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_API = "https://api.github.com"
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_API_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "openGate"}

router = APIRouter(prefix="/oauth/github", tags=["oauth"])


def _github_config() -> tuple[str, str, str]:
    s = get_settings()
    if not (s.github_client_id and s.github_client_secret):
        raise HTTPException(503, "GitHub sign-in is not configured on the gateway (GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET).")
    return s.github_client_id, s.github_client_secret, f"{s.public_base_url.rstrip('/')}/oauth/github/callback"


def _redirect(status: str) -> RedirectResponse:
    base = get_settings().dashboard_url.rstrip("/")
    return RedirectResponse(f"{base}/dashboard/connections?github={status}", status_code=303)


async def github_record(user_id: str) -> dict[str, Any] | None:
    """The stored ``{access_token, login, id}`` for a dashboard user, or None."""
    raw = await db.get_oauth_token(user_id, "github")
    if not raw:
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    return record if record.get("access_token") else None


async def github_get(token: str, path: str, *, raw: bool = False) -> httpx.Response:
    headers = dict(_API_HEADERS, Authorization=f"Bearer {token}")
    if raw:
        headers["Accept"] = "application/vnd.github.raw+json"
    async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False) as client:
        return await client.get(f"{GITHUB_API}{path}", headers=headers)


def repo_path(full_name: str) -> str:
    owner, _, name = full_name.partition("/")
    return f"/repos/{quote(owner, safe='')}/{quote(name, safe='')}"


# --------------------------------------------------------------------------- routes
@router.post("/start")
async def github_start(authorization: str | None = Header(default=None)) -> dict[str, str]:
    user_id = await _dashboard_user(authorization)
    client_id, _, redirect_uri = _github_config()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = _fernet().encrypt(json.dumps({"u": user_id, "v": verifier, "n": secrets.token_hex(8)}).encode()).decode()
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "",  # public data only
        "state": state,
        "allow_signup": "true",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return {"url": f"{GITHUB_AUTH_URL}?{urlencode(params)}"}


@router.get("/callback")
async def github_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    if error:
        return _redirect("cancelled")
    if not code or not state:
        return _redirect("error")
    try:
        payload = json.loads(_fernet().decrypt(state.encode(), ttl=STATE_TTL_SECONDS))
        user_id, verifier = payload["u"], payload["v"]
    except (InvalidToken, ValueError, KeyError):
        return _redirect("expired")

    client_id, client_secret, redirect_uri = _github_config()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                GITHUB_TOKEN_URL,
                headers={"Accept": "application/json"},
                data={
                    "client_id": client_id, "client_secret": client_secret, "code": code,
                    "redirect_uri": redirect_uri, "code_verifier": verifier,
                },
            )
        tokens = resp.json()
        token = tokens.get("access_token")
        if resp.status_code != 200 or not token:
            logger.warning("GitHub token exchange failed: %s %s", resp.status_code, tokens.get("error"))
            return _redirect("error")
        me = await github_get(token, "/user")
        if me.status_code != 200:
            return _redirect("error")
        profile = me.json()
        record = {"access_token": token, "login": profile.get("login"), "id": profile.get("id")}
        await db.save_oauth_token(user_id, "github", json.dumps(record))
    except (httpx.HTTPError, ValueError):
        logger.exception("GitHub OAuth callback failed")
        return _redirect("error")

    logger.info("GitHub connected for user %s as %s", user_id, record["login"])
    return _redirect("connected")


@router.post("/disconnect")
async def github_disconnect(authorization: str | None = Header(default=None)) -> dict[str, bool]:
    user_id = await _dashboard_user(authorization)
    record = await github_record(user_id)
    s = get_settings()
    if record and s.github_client_id and s.github_client_secret:
        try:  # best effort: the row is deleted either way
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                await client.request(
                    "DELETE",
                    f"{GITHUB_API}/applications/{s.github_client_id}/grant",
                    auth=(s.github_client_id, s.github_client_secret),
                    headers=_API_HEADERS,
                    json={"access_token": record["access_token"]},
                )
        except httpx.HTTPError:
            logger.warning("GitHub grant revoke failed for user %s", user_id)
    await db.delete_oauth_connection(user_id, "github")
    return {"ok": True}
