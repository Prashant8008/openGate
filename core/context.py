"""Per-request tenant context.

The auth middleware stores the authenticated user in a ``ContextVar``. Every
asyncio task created while handling that request (including the MCP server task
that runs the tool) inherits a copy of the context, so ``get_current_user()``
returns the right tenant even with many concurrent requests on one instance.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, field, replace
from typing import Any


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    user_id: str
    email: str | None
    credits: int
    plan_tier: str
    enabled_skills: frozenset[str] = field(default_factory=frozenset)
    oauth_tokens: dict[str, str] = field(default_factory=dict, repr=False)
    api_key_id: str | None = None
    # SHA-256 of the API key: used to invalidate the auth cache after a charge.
    key_hash: str | None = field(default=None, repr=False)

    def has_skill(self, slug: str) -> bool:
        return slug in self.enabled_skills

    def oauth_token(self, provider: str) -> str | None:
        return self.oauth_tokens.get(provider)

    def with_credits(self, credits: int) -> AuthenticatedUser:
        return replace(self, credits=credits)

    def public_dict(self) -> dict[str, Any]:
        """Safe to log or return: never includes tokens or the key hash."""
        return {
            "user_id": self.user_id,
            "email": self.email,
            "credits": self.credits,
            "plan_tier": self.plan_tier,
            "enabled_skills": sorted(self.enabled_skills),
            "oauth_providers": sorted(self.oauth_tokens),
        }


class NotAuthenticatedError(RuntimeError):
    """Raised when a tool asks for the user outside an authenticated request."""


_current_user: ContextVar[AuthenticatedUser | None] = ContextVar("opengate_current_user", default=None)


def set_current_user(user: AuthenticatedUser) -> Token[AuthenticatedUser | None]:
    return _current_user.set(user)


def reset_current_user(token: Token[AuthenticatedUser | None]) -> None:
    _current_user.reset(token)


def get_current_user_optional() -> AuthenticatedUser | None:
    return _current_user.get()


def get_current_user() -> AuthenticatedUser:
    user = _current_user.get()
    if user is None:
        raise NotAuthenticatedError("No authenticated user in this request context")
    return user


def update_current_user_credits(credits: int) -> None:
    """Keep the in-request snapshot in step after a successful deduction."""
    user = _current_user.get()
    if user is not None:
        _current_user.set(user.with_credits(credits))


# Facts about the current /mcp request, filled in by the gateway while it runs
# (tool name, owning skill, outcome) and written to request_logs at the end.
# The middleware sets a fresh dict; tasks share it because they copy the
# context (the variable), not the dict.
_request_info: ContextVar[dict[str, Any] | None] = ContextVar("opengate_request_info", default=None)


def set_request_info(info: dict[str, Any]) -> Token[dict[str, Any] | None]:
    return _request_info.set(info)


def reset_request_info(token: Token[dict[str, Any] | None]) -> None:
    _request_info.reset(token)


def note_request(**values: Any) -> None:
    info = _request_info.get()
    if info is not None:
        info.update(values)
