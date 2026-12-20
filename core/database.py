"""Supabase access: API key verification and atomic credit metering.

Uses the async Supabase client so database round trips never block the event
loop. Redis (optional) caches the raw API key lookup for a few seconds; OAuth
tokens are stored encrypted in that cache and only decrypted per request.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from redis import asyncio as aioredis
from redis.exceptions import RedisError
from supabase import AsyncClient, acreate_client

from core.config import Settings, get_settings
from core.context import AuthenticatedUser, get_current_user_optional, update_current_user_credits

logger = logging.getLogger("opengate.database")

API_KEY_PREFIX = "sk_live_"
_API_KEY_PATTERN = re.compile(r"^sk_live_[A-Za-z0-9_\-]{16,128}$")
_AUTH_CACHE_PREFIX = "opengate:auth:"

_KEY_LOOKUP_COLUMNS = (
    "id,user_id,is_active,"
    "profiles!inner(id,email,credits,plan_tier,"
    "user_skills(skill_slug,is_enabled),"
    "oauth_connections(provider,encrypted_token))"
)


class GatewayAuthError(Exception):
    """An auth or billing failure that maps to an HTTP status code."""

    status_code = 401
    error = "unauthorized"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class MissingApiKeyError(GatewayAuthError):
    status_code = 401
    error = "missing_api_key"


class InvalidApiKeyError(GatewayAuthError):
    status_code = 401
    error = "invalid_api_key"


class RevokedApiKeyError(GatewayAuthError):
    status_code = 403
    error = "api_key_revoked"


class InsufficientCreditsError(GatewayAuthError):
    status_code = 402
    error = "insufficient_credits"


class DatabaseUnavailableError(GatewayAuthError):
    status_code = 503
    error = "database_unavailable"


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise MissingApiKeyError("Missing Authorization header. Use 'Authorization: Bearer sk_live_...'.")
    scheme, _, token = authorization.strip().partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise MissingApiKeyError("Authorization header must be 'Bearer sk_live_...'.")
    if not _API_KEY_PATTERN.match(token):
        raise InvalidApiKeyError("Malformed API key.")
    return token


class Database:
    """Holds the Supabase client, the optional Redis cache and the Fernet key."""

    def __init__(self) -> None:
        self._client: AsyncClient | None = None
        self._redis: aioredis.Redis | None = None
        self._fernet: Fernet | None = None
        self._settings: Settings | None = None

    # ------------------------------------------------------------------ lifecycle
    async def connect(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        s = self._settings

        if s.supabase_configured:
            self._client = await acreate_client(s.supabase_url, s.supabase_service_key)
            logger.info("Supabase client ready")
        else:
            logger.warning("SUPABASE_URL / SUPABASE_SERVICE_KEY not set: /mcp will answer 503")

        if s.encryption_key:
            try:
                self._fernet = Fernet(s.encryption_key.encode("utf-8"))
            except (ValueError, TypeError) as exc:
                raise RuntimeError("ENCRYPTION_KEY must be a valid Fernet key (32 url-safe base64 bytes)") from exc
        else:
            logger.warning("ENCRYPTION_KEY not set: OAuth tokens will not be available to skills")

        if s.redis_url and s.auth_cache_ttl_seconds > 0:
            client = aioredis.from_url(s.redis_url, encoding="utf-8", decode_responses=True)
            try:
                await client.ping()
                self._redis = client
                logger.info("Redis auth cache enabled (ttl=%ss)", s.auth_cache_ttl_seconds)
            except (RedisError, OSError) as exc:
                logger.warning("Redis unreachable (%s): continuing without auth cache", exc)
                await client.aclose()

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
        self._client = None

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    @property
    def redis_enabled(self) -> bool:
        return self._redis is not None

    def _require_client(self) -> AsyncClient:
        if self._client is None:
            raise DatabaseUnavailableError("Database is not configured on this gateway.")
        return self._client

    # ------------------------------------------------------------------ crypto
    def decrypt_token(self, encrypted: str) -> str | None:
        if self._fernet is None or not encrypted:
            return None
        try:
            return self._fernet.decrypt(encrypted.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            logger.warning("Could not decrypt an OAuth token (wrong ENCRYPTION_KEY or corrupt row)")
            return None

    def encrypt_token(self, token: str) -> str:
        if self._fernet is None:
            raise RuntimeError("ENCRYPTION_KEY is not set")
        return self._fernet.encrypt(token.encode("utf-8")).decode("utf-8")

    # ------------------------------------------------------------------ OAuth connections
    async def user_id_from_dashboard_jwt(self, jwt: str) -> str | None:
        """Verify a Supabase Auth access token (sent by the dashboard) and return its user id."""
        client = self._require_client()
        try:
            response = await client.auth.get_user(jwt)
        except Exception:
            return None
        user = getattr(response, "user", None)
        return str(user.id) if user else None

    async def get_oauth_token(self, user_id: str, provider: str) -> str | None:
        client = self._require_client()
        response = await (
            client.table("oauth_connections").select("encrypted_token")
            .eq("user_id", user_id).eq("provider", provider).limit(1).execute()
        )
        rows = response.data or []
        return self.decrypt_token(rows[0]["encrypted_token"]) if rows else None

    async def save_oauth_token(self, user_id: str, provider: str, plaintext: str) -> None:
        client = self._require_client()
        await client.table("oauth_connections").upsert(
            {"user_id": user_id, "provider": provider, "encrypted_token": self.encrypt_token(plaintext)},
            on_conflict="user_id,provider",
        ).execute()

    async def delete_oauth_connection(self, user_id: str, provider: str) -> None:
        client = self._require_client()
        await client.table("oauth_connections").delete().eq("user_id", user_id).eq("provider", provider).execute()

    # ------------------------------------------------------------------ cache
    async def _cache_get(self, key_hash: str) -> dict[str, Any] | None:
        if self._redis is None:
            return None
        try:
            raw = await self._redis.get(_AUTH_CACHE_PREFIX + key_hash)
        except (RedisError, OSError) as exc:
            logger.warning("Redis get failed: %s", exc)
            return None
        return json.loads(raw) if raw else None

    async def _cache_set(self, key_hash: str, row: dict[str, Any]) -> None:
        if self._redis is None or self._settings is None:
            return
        try:
            await self._redis.set(
                _AUTH_CACHE_PREFIX + key_hash, json.dumps(row), ex=self._settings.auth_cache_ttl_seconds
            )
        except (RedisError, OSError) as exc:
            logger.warning("Redis set failed: %s", exc)

    async def invalidate_cache(self, key_hash: str | None) -> None:
        if self._redis is None or not key_hash:
            return
        try:
            await self._redis.delete(_AUTH_CACHE_PREFIX + key_hash)
        except (RedisError, OSError) as exc:
            logger.warning("Redis delete failed: %s", exc)

    # ------------------------------------------------------------------ auth
    async def _fetch_key_row(self, key_hash: str) -> dict[str, Any] | None:
        client = self._require_client()
        try:
            response = await (
                client.table("api_keys").select(_KEY_LOOKUP_COLUMNS).eq("key_hash", key_hash).limit(1).execute()
            )
        except Exception as exc:  # network errors, PostgREST errors
            logger.exception("API key lookup failed")
            raise DatabaseUnavailableError("Could not verify the API key right now.") from exc
        rows = response.data or []
        return rows[0] if rows else None

    def _row_to_user(self, row: dict[str, Any], key_hash: str) -> AuthenticatedUser:
        profile = row.get("profiles") or {}
        if isinstance(profile, list):  # defensive: PostgREST returns an object for many-to-one
            profile = profile[0] if profile else {}

        enabled = frozenset(
            item["skill_slug"] for item in profile.get("user_skills") or [] if item.get("is_enabled", True)
        )
        tokens: dict[str, str] = {}
        for conn in profile.get("oauth_connections") or []:
            plain = self.decrypt_token(conn.get("encrypted_token") or "")
            if plain is not None:
                tokens[conn["provider"]] = plain

        return AuthenticatedUser(
            user_id=str(row["user_id"]),
            email=profile.get("email"),
            credits=int(profile.get("credits") or 0),
            plan_tier=profile.get("plan_tier") or "free",
            enabled_skills=enabled,
            oauth_tokens=tokens,
            api_key_id=str(row["id"]) if row.get("id") else None,
            key_hash=key_hash,
        )

    async def authenticate(self, authorization: str | None) -> AuthenticatedUser:
        """Verify ``Authorization: Bearer sk_live_...`` and load the tenant.

        Raises a ``GatewayAuthError`` subclass carrying the HTTP status to send.
        """
        api_key = extract_bearer_token(authorization)
        self._require_client()
        key_hash = hash_api_key(api_key)

        row = await self._cache_get(key_hash)
        if row is None:
            row = await self._fetch_key_row(key_hash)
            if row is None:
                raise InvalidApiKeyError("Invalid API key.")
            await self._cache_set(key_hash, row)

        if not row.get("is_active", False):
            raise RevokedApiKeyError("This API key has been revoked.")

        user = self._row_to_user(row, key_hash)
        if user.credits <= 0:
            raise InsufficientCreditsError("No credits left. Top up your balance to keep using skills.")
        return user

    # ------------------------------------------------------------------ metering
    async def deduct_credits(self, user_id: str, credits: int, skill_slug: str) -> int:
        """Atomically charge ``credits`` and log the execution. Returns the new balance."""
        if credits < 0:
            raise ValueError("credits must be >= 0")
        client = self._require_client()
        try:
            response = await client.rpc(
                "deduct_user_credits",
                {"p_user_id": user_id, "p_amount": credits, "p_skill": skill_slug},
            ).execute()
        except Exception as exc:
            logger.exception("deduct_user_credits RPC failed for user %s", user_id)
            raise DatabaseUnavailableError("Could not record credit usage right now.") from exc

        result = response.data
        if isinstance(result, list):
            result = result[0] if result else {}
        if not isinstance(result, dict) or not result.get("success"):
            raise InsufficientCreditsError(
                f"Not enough credits for '{skill_slug}' (needs {credits}, balance {(result or {}).get('remaining')})."
            )

        remaining = int(result.get("remaining", 0))
        current = get_current_user_optional()
        if current is not None and current.user_id == user_id:
            update_current_user_credits(remaining)
            await self.invalidate_cache(current.key_hash)
        return remaining

    async def log_execution(self, user_id: str, skill_slug: str, status: str, credits_used: int = 0) -> None:
        """Record a run that did not charge credits (errors, timeouts). Never raises."""
        if self._client is None:
            return
        try:
            await self._client.table("execution_logs").insert(
                {"user_id": user_id, "skill_slug": skill_slug, "credits_used": credits_used, "status": status}
            ).execute()
        except Exception:
            logger.exception("Could not write execution log for user %s", user_id)

    # ------------------------------------------------------------------ admin data
    async def fetch_skill_settings(self) -> list[dict[str, Any]] | None:
        """Admin catalog overrides (skill_settings). None if unavailable."""
        if self._client is None:
            return []
        try:
            response = await self._client.table("skill_settings").select("*").execute()
        except Exception as exc:
            logger.warning("Could not load skill_settings (run schema.sql?): %s", exc)
            return None
        return list(response.data or [])

    async def is_admin(self, user_id: str) -> bool:
        client = self._require_client()
        try:
            response = await client.table("profiles").select("is_admin").eq("id", user_id).limit(1).execute()
        except Exception as exc:
            logger.warning("Admin check failed (run schema.sql?): %s", exc)
            return False
        rows = response.data or []
        return bool(rows and rows[0].get("is_admin"))

    # ------------------------------------------------------------------ community hub
    async def fetch_community_skills(
        self, *, status: str | None = None, owner_id: str | None = None, slug: str | None = None
    ) -> list[dict[str, Any]] | None:
        """Rows of community_skills (secret column included: server-side only). None if unavailable."""
        if self._client is None:
            return []
        query = self._client.table("community_skills").select("*")
        if status:
            query = query.eq("status", status)
        if owner_id:
            query = query.eq("owner_id", owner_id)
        if slug:
            query = query.eq("slug", slug)
        try:
            response = await query.order("slug").execute()
        except Exception as exc:
            logger.warning("Could not load community_skills (run schema.sql?): %s", exc)
            return None
        return list(response.data or [])

    async def insert_community_skill(self, row: dict[str, Any]) -> None:
        client = self._require_client()
        await client.table("community_skills").insert(row).execute()

    async def update_community_skill(self, slug: str, values: dict[str, Any]) -> None:
        client = self._require_client()
        await client.table("community_skills").update(values).eq("slug", slug).execute()

    async def delete_community_skill(self, slug: str, owner_id: str) -> None:
        client = self._require_client()
        await client.table("community_skills").delete().eq("slug", slug).eq("owner_id", owner_id).execute()

    # ------------------------------------------------------------------ credit purchases
    async def insert_credit_purchase(self, row: dict[str, Any]) -> None:
        client = self._require_client()
        await client.table("credit_purchases").insert(row).execute()

    async def get_credit_purchase(self, order_id: str) -> dict[str, Any] | None:
        client = self._require_client()
        resp = await client.table("credit_purchases").select("*").eq("order_id", order_id).limit(1).execute()
        return resp.data[0] if resp.data else None

    async def complete_credit_purchase(self, order_id: str, payment_id: str) -> dict[str, Any]:
        """Mark the order paid and add its credits, once. Returns {applied, credits, balance}."""
        client = self._require_client()
        resp = await client.rpc(
            "complete_credit_purchase", {"p_order_id": order_id, "p_payment_id": payment_id}
        ).execute()
        result = resp.data
        if isinstance(result, list):
            result = result[0] if result else {}
        return result if isinstance(result, dict) else {}

    async def log_request(self, row: dict[str, Any]) -> None:
        """Record one /mcp request for the admin traffic charts. Never raises."""
        if self._client is None:
            return
        try:
            await self._client.table("request_logs").insert(row).execute()
        except Exception as exc:
            logger.warning("Could not write request log: %s", exc)


db = Database()


async def authenticate_request(authorization: str | None) -> AuthenticatedUser:
    return await db.authenticate(authorization)


async def deduct_credits(user_id: str, credits: int, skill_slug: str) -> int:
    """Atomically decrement credits in Supabase and insert an execution_logs row."""
    return await db.deduct_credits(user_id, credits, skill_slug)


async def log_execution(user_id: str, skill_slug: str, status: str, credits_used: int = 0) -> None:
    await db.log_execution(user_id, skill_slug, status, credits_used)
