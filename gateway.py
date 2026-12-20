"""openGate gateway: FastAPI + MCP Streamable HTTP (stateless) on one port.

Endpoints
---------
* ``POST /mcp``    MCP Streamable HTTP endpoint (Bearer sk_live_... required)
* ``GET  /health`` Cloud Run health check
* ``GET  /skills`` Live skill manifests for the dashboard (admin overrides applied)
* ``GET  /admin/catalog`` Every skill with its skill.yaml and override values (admins)
* ``POST /admin/catalog/refresh`` Re-read skill_settings now (admins)
* ``/oauth/github/*``, ``/hub/*``, ``/admin/hub*`` Community skill hub (core/hub.py)

Request flow for /mcp: ``TenantAuthMiddleware`` hashes the API key, loads the
tenant from Supabase, rejects bad keys (401/403) or empty balances (402), and
stores the user in a ContextVar. ``TenantMCPServer`` then hides tools of skills
the tenant has not enabled and enforces enablement, OAuth, credit and timeout
rules on every tool call. Skills charge credits through ``deduct_credits``.

Note: the ``mcp`` SDK 2.x renamed ``FastMCP`` to ``MCPServer``; it is the same
high-level server (decorator-based tools, ``streamable_http_app()``).
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, Tool
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from core.catalog import catalog
from core.config import get_settings
from core.context import (
    NotAuthenticatedError,
    get_current_user,
    get_current_user_optional,
    note_request,
    reset_current_user,
    reset_request_info,
    set_current_user,
    set_request_info,
)
from core.database import GatewayAuthError, authenticate_request, db, deduct_credits, log_execution
from core.billing import router as billing_router
from core.credentials import router as credentials_router
from core.github import router as github_router
from core.hub import hub
from core.hub import router as hub_router
from core.loader import SkillRegistry, load_skills
from core.oauth import _dashboard_user
from core.oauth import router as oauth_router
from core.skillkit import cost_sentence

VERSION = "0.1.0"
MCP_PATH = "/mcp"

settings = get_settings()
logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("opengate.gateway")


# --------------------------------------------------------------------------- MCP server
class TenantMCPServer(MCPServer):
    """MCP server that scopes tools to the authenticated tenant."""

    registry: SkillRegistry = SkillRegistry()

    async def list_tools(self) -> list[Tool]:
        user = get_current_user_optional()
        if user is None:
            return []
        visible: list[Tool] = []
        for tool in await super().list_tools():
            skill = self.registry.skill_for_tool(tool.name)
            if skill is None or not skill.enabled or not user.has_skill(skill.manifest.slug):
                continue
            base_cost, cost = skill.base_manifest.credit_cost, skill.manifest.credit_cost
            if cost != base_cost and tool.description:
                # The admin changed the price: keep the description's price line true.
                tool = tool.model_copy(
                    update={"description": tool.description.replace(cost_sentence(base_cost), cost_sentence(cost))}
                )
            visible.append(tool)
        visible.extend(hub.tools_for(user))
        return visible

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> Any:
        try:
            user = get_current_user()
        except NotAuthenticatedError as exc:
            raise ToolError("Not authenticated.") from exc

        note_request(tool=name, outcome="denied")
        skill = self.registry.skill_for_tool(name)
        if skill is None and (community := hub.lookup(name)) is not None:
            return await self._call_community(user, *community, arguments)
        if skill is None:
            raise ToolError(f"Unknown tool: {name}")
        manifest = skill.manifest
        note_request(skill=manifest.slug)
        if not skill.enabled:
            raise ToolError(f"Skill '{manifest.slug}' is turned off right now. Try again later.")
        if not user.has_skill(manifest.slug):
            raise ToolError(f"Skill '{manifest.slug}' is not enabled for your account.")
        missing = [p for p in manifest.required_oauth if not user.oauth_token(p)]
        if missing:
            raise ToolError(f"Connect {', '.join(missing)} in your dashboard to use '{manifest.slug}'.")
        if user.credits < manifest.credit_cost:
            raise ToolError(
                f"'{manifest.slug}' costs {manifest.credit_cost} credits; your balance is {user.credits}."
            )

        try:
            with anyio.fail_after(manifest.timeout_seconds):
                result = await super().call_tool(name, arguments, context)
        except TimeoutError as exc:
            note_request(outcome="timeout")
            await log_execution(user.user_id, manifest.slug, "timeout")
            raise ToolError(f"'{name}' timed out after {manifest.timeout_seconds:g}s.") from exc
        except Exception as exc:
            note_request(outcome="error", error=str(exc)[:300])
            await log_execution(user.user_id, manifest.slug, "error")
            raise
        if isinstance(result, CallToolResult) and result.is_error:
            note_request(outcome="error")
            await log_execution(user.user_id, manifest.slug, "error")
        else:
            note_request(outcome="ok")
        return result


    async def _call_community(self, user: Any, skill: Any, tool: str, arguments: dict[str, Any]) -> Any:
        """Forward a call to a community skill's own server (core/hub.py); the gateway charges credits."""
        note_request(skill=skill.slug)
        if not user.has_skill(skill.slug):
            raise ToolError(f"Skill '{skill.slug}' is not enabled for your account.")
        if user.credits < skill.credit_cost:
            raise ToolError(f"'{skill.slug}' costs {skill.credit_cost} credits; your balance is {user.credits}.")
        try:
            with anyio.fail_after(skill.timeout_seconds):
                result = await hub.call(skill, tool, arguments, user.user_id)
        except TimeoutError as exc:
            note_request(outcome="timeout")
            await log_execution(user.user_id, skill.slug, "timeout")
            raise ToolError(f"'{skill.name}' timed out after {skill.timeout_seconds:g}s.") from exc
        except Exception as exc:
            note_request(outcome="error", error=str(exc)[:300])
            await log_execution(user.user_id, skill.slug, "error")
            raise
        if result.is_error:
            note_request(outcome="error")
            await log_execution(user.user_id, skill.slug, "error")
            return result
        try:
            remaining = await deduct_credits(user.user_id, skill.credit_cost, skill.slug)
        except Exception as exc:
            note_request(outcome="error", error="charge failed")
            raise ToolError(getattr(exc, "message", None) or "Could not charge credits for this call.") from exc
        unit = "credit" if skill.credit_cost == 1 else "credits"
        result.content.append(TextContent(type="text", text=f"\n\n---\n_{skill.credit_cost} {unit} used, {remaining} remaining._"))
        note_request(outcome="ok")
        return result


mcp = TenantMCPServer(
    name="openGate",
    instructions="openGate gives you the skills enabled on your account. Each tool call costs credits.",
    version=VERSION,
)
mcp.registry = load_skills(mcp, settings.skills_dir, get_current_user, deduct_credits)
hub.builtin_slugs = set(mcp.registry.skills)

if settings.mcp_allowed_hosts:
    _transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=settings.mcp_allowed_hosts,
        allowed_origins=[o for o in settings.cors_allow_origins if o != "*"],
    )
else:
    # Remote multi-tenant deployment: every request is authenticated by API key,
    # and Cloud Run hostnames are not known ahead of time.
    _transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)

# The MCP Starlette app exposes exactly one route at MCP_PATH (stateless mode:
# no session affinity needed, so Cloud Run can scale horizontally).
mcp_app = mcp.streamable_http_app(
    streamable_http_path=MCP_PATH,
    stateless_http=True,
    transport_security=_transport_security,
)


# --------------------------------------------------------------------------- middleware
def _is_mcp_path(path: str) -> bool:
    return path == MCP_PATH or path.startswith(MCP_PATH + "/")


_BODY_PEEK_LIMIT = 64 * 1024  # enough to read the JSON-RPC method of a request


def _jsonrpc_summary(body: bytes) -> tuple[str | None, str | None]:
    """(method, tool name) of a JSON-RPC request body, best effort."""
    try:
        message = json.loads(body)
    except ValueError:
        return None, None
    if isinstance(message, list):  # batch: describe the first message
        message = message[0] if message else {}
    if not isinstance(message, dict):
        return None, None
    method = message.get("method")
    params = message.get("params")
    tool = params.get("name") if method == "tools/call" and isinstance(params, dict) else None
    return (str(method)[:80] if method else None), (str(tool)[:120] if tool else None)


class TenantAuthMiddleware:
    """Pure ASGI middleware (streaming-safe) that authenticates every /mcp request.

    Errors are written as JSON responses directly; raising HTTPException from
    middleware would bypass FastAPI's exception handlers. Every request is also
    written to request_logs (method, tool, status, latency) for the admin panel.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _is_mcp_path(scope["path"]) or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        info: dict[str, Any] = {"status": 500}
        body = bytearray()

        async def receive_peek() -> Message:
            message = await receive()
            if message["type"] == "http.request" and len(body) < _BODY_PEEK_LIMIT:
                body.extend(message.get("body", b"")[: _BODY_PEEK_LIMIT - len(body)])
            return message

        info_token = set_request_info(info)
        try:
            await self._handle(scope, receive_peek, send, info)
        finally:
            reset_request_info(info_token)
            await self._log(scope, info, bytes(body), started)

    async def _log(self, scope: Scope, info: dict[str, Any], body: bytes, started: float) -> None:
        method, tool = _jsonrpc_summary(body) if body else (None, None)
        status = int(info.get("status", 500))
        outcome = info.get("outcome") or ("ok" if status < 400 else "auth_error" if status in (401, 402, 403) else "error")
        await db.log_request({
            "user_id": info.get("user_id"),
            "http_method": scope["method"],
            "rpc_method": method,
            "tool_name": info.get("tool") or tool,
            "skill_slug": info.get("skill"),
            "http_status": status,
            "outcome": outcome,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "error": info.get("error"),
        })

    async def _handle(self, scope: Scope, receive: Receive, send: Send, info: dict[str, Any]) -> None:
        async def send_tracked(message: Message) -> None:
            if message["type"] == "http.response.start":
                info["status"] = message["status"]
            await send(message)

        authorization = None
        for key, value in scope["headers"]:
            if key == b"authorization":
                authorization = value.decode("latin-1")
                break

        try:
            user = await authenticate_request(authorization)
        except GatewayAuthError as exc:
            info["error"] = exc.error
            headers = {"X-Accel-Buffering": "no"}
            if exc.status_code == 401:
                headers["WWW-Authenticate"] = 'Bearer realm="openGate"'
            response = JSONResponse(
                {"error": exc.error, "message": exc.message}, status_code=exc.status_code, headers=headers
            )
            await response(scope, receive, send_tracked)
            return
        info["user_id"] = user.user_id
        await catalog.refresh_if_stale(mcp.registry, db)
        await hub.refresh_if_stale()

        async def send_unbuffered(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Accel-Buffering"] = "no"
                headers.setdefault("Cache-Control", "no-cache, no-transform")
            await send_tracked(message)

        token = set_current_user(user)
        try:
            await self.app(scope, receive, send_unbuffered)
        finally:
            reset_current_user(token)


# --------------------------------------------------------------------------- app
@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await db.connect(settings)
    try:
        # The MCP session manager owns the task group that runs each request.
        await catalog.refresh_if_stale(mcp.registry, db, force=True)
        await hub.refresh_if_stale(force=True)
        async with mcp.session_manager.run():
            logger.info("openGate %s ready with skills: %s", VERSION, sorted(mcp.registry.skills))
            yield
    finally:
        await db.close()


app = FastAPI(title="openGate Gateway", version=VERSION, lifespan=lifespan)
app.include_router(oauth_router)
app.include_router(github_router)
app.include_router(hub_router)
app.include_router(credentials_router)
app.include_router(billing_router)


@app.get("/health", tags=["ops"])
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": VERSION,
        "skills_loaded": len(mcp.registry.skills),
        "database_configured": db.is_configured,
        "redis_cache": db.redis_enabled,
    }


def _tool_details(tool_names: list[str]) -> list[dict[str, Any]]:
    details = []
    for name in tool_names:
        tool = mcp._tool_manager.get_tool(name)
        details.append({
            "name": name,
            "description": (tool.description or "") if tool else "",
            "parameters": sorted((tool.parameters or {}).get("properties", {})) if tool else [],
        })
    return details


@app.get("/skills", tags=["skills"])
async def list_skills() -> dict[str, Any]:
    await catalog.refresh_if_stale(mcp.registry, db)
    await hub.refresh_if_stale()
    skills = []
    for skill in sorted(mcp.registry.skills.values(), key=lambda s: s.manifest.slug):
        if not skill.enabled:
            continue
        data = skill.public_dict()
        data["tool_details"] = _tool_details(data["tools"])
        skills.append(data)
    community = [s.public_dict() for s in sorted(hub.skills.values(), key=lambda s: s.slug)]
    return {"skills": skills, "community": community, "coming_soon": catalog.planned}


async def _require_admin(authorization: str | None) -> str:
    """The dashboard calls admin endpoints server-to-server with the user's Supabase token."""
    user_id = await _dashboard_user(authorization)
    if not await db.is_admin(user_id):
        raise HTTPException(403, "Admins only.")
    return user_id


@app.get("/admin/catalog", tags=["admin"])
async def admin_catalog(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    await _require_admin(authorization)
    await catalog.refresh_if_stale(mcp.registry, db)
    skills = []
    for skill in sorted(mcp.registry.skills.values(), key=lambda s: s.manifest.slug):
        skills.append({
            **skill.public_dict(),
            "enabled": skill.enabled,
            "yaml": skill.base_manifest.model_dump(mode="json"),
            "tool_details": _tool_details(skill.tool_names),
        })
    return {"skills": skills, "load_errors": mcp.registry.errors, "coming_soon": catalog.planned}


@app.post("/admin/catalog/refresh", tags=["admin"])
async def admin_catalog_refresh(authorization: str | None = Header(default=None)) -> dict[str, bool]:
    await _require_admin(authorization)
    await catalog.refresh_if_stale(mcp.registry, db, force=True)
    return {"ok": True}


# Attach the MCP route itself (not a Mount) so the endpoint is exactly /mcp
# with no /mcp -> /mcp/ redirect.
app.router.routes.extend(mcp_app.routes)

# Middleware: the last one added runs first, so CORS answers preflights before auth.
app.add_middleware(TenantAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Mcp-Session-Id", "Mcp-Protocol-Version", "Last-Event-ID"],
    expose_headers=["Mcp-Session-Id", "Mcp-Protocol-Version"],
)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("gateway:app", host="0.0.0.0", port=settings.port, proxy_headers=True, forwarded_allow_ips="*")
