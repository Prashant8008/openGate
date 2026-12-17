"""openGate gateway: FastAPI + MCP Streamable HTTP (stateless) on one port.

Endpoints
---------
* ``POST /mcp``    MCP Streamable HTTP endpoint (Bearer sk_live_... required)
* ``GET  /health`` Cloud Run health check
* ``GET  /skills`` Loaded skill manifests for the dashboard

Request flow for /mcp: ``TenantAuthMiddleware`` hashes the API key, loads the
tenant from Supabase, rejects bad keys (401/403) or empty balances (402), and
stores the user in a ContextVar. ``TenantMCPServer`` then hides tools of skills
the tenant has not enabled and enforces enablement, OAuth, credit and timeout
rules on every tool call. Skills charge credits through ``deduct_credits``.

Note: the ``mcp`` SDK 2.x renamed ``FastMCP`` to ``MCPServer``; it is the same
high-level server (decorator-based tools, ``streamable_http_app()``).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, Tool
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from core.config import get_settings
from core.context import (
    NotAuthenticatedError,
    get_current_user,
    get_current_user_optional,
    reset_current_user,
    set_current_user,
)
from core.database import GatewayAuthError, authenticate_request, db, deduct_credits, log_execution
from core.loader import SkillRegistry, load_skills
from core.oauth import router as oauth_router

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
            if skill is not None and user.has_skill(skill.manifest.slug):
                visible.append(tool)
        return visible

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> Any:
        try:
            user = get_current_user()
        except NotAuthenticatedError as exc:
            raise ToolError("Not authenticated.") from exc

        skill = self.registry.skill_for_tool(name)
        if skill is None:
            raise ToolError(f"Unknown tool: {name}")
        manifest = skill.manifest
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
            await log_execution(user.user_id, manifest.slug, "timeout")
            raise ToolError(f"'{name}' timed out after {manifest.timeout_seconds:g}s.") from exc
        except Exception:
            await log_execution(user.user_id, manifest.slug, "error")
            raise
        if isinstance(result, CallToolResult) and result.is_error:
            await log_execution(user.user_id, manifest.slug, "error")
        return result


mcp = TenantMCPServer(
    name="openGate",
    instructions="openGate gives you the skills enabled on your account. Each tool call costs credits.",
    version=VERSION,
)
mcp.registry = load_skills(mcp, settings.skills_dir, get_current_user, deduct_credits)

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


class TenantAuthMiddleware:
    """Pure ASGI middleware (streaming-safe) that authenticates every /mcp request.

    Errors are written as JSON responses directly; raising HTTPException from
    middleware would bypass FastAPI's exception handlers.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _is_mcp_path(scope["path"]) or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return

        authorization = None
        for key, value in scope["headers"]:
            if key == b"authorization":
                authorization = value.decode("latin-1")
                break

        try:
            user = await authenticate_request(authorization)
        except GatewayAuthError as exc:
            headers = {"X-Accel-Buffering": "no"}
            if exc.status_code == 401:
                headers["WWW-Authenticate"] = 'Bearer realm="openGate"'
            response = JSONResponse(
                {"error": exc.error, "message": exc.message}, status_code=exc.status_code, headers=headers
            )
            await response(scope, receive, send)
            return

        async def send_unbuffered(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Accel-Buffering"] = "no"
                headers.setdefault("Cache-Control", "no-cache, no-transform")
            await send(message)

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
        async with mcp.session_manager.run():
            logger.info("openGate %s ready with skills: %s", VERSION, sorted(mcp.registry.skills))
            yield
    finally:
        await db.close()


app = FastAPI(title="openGate Gateway", version=VERSION, lifespan=lifespan)
app.include_router(oauth_router)


@app.get("/health", tags=["ops"])
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": VERSION,
        "skills_loaded": len(mcp.registry.skills),
        "database_configured": db.is_configured,
        "redis_cache": db.redis_enabled,
    }


@app.get("/skills", tags=["skills"])
async def list_skills() -> dict[str, Any]:
    skills = mcp.registry.manifests()
    for skill in skills:
        details = []
        for name in skill["tools"]:
            tool = mcp._tool_manager.get_tool(name)
            details.append({
                "name": name,
                "description": (tool.description or "") if tool else "",
                "parameters": sorted((tool.parameters or {}).get("properties", {})) if tool else [],
            })
        skill["tool_details"] = details
    return {"skills": skills}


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
