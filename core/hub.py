"""Community skill hub: skills that anyone can publish from a GitHub repo.

A community skill is a remote MCP server that its creator hosts. Its repo has an
``opengate.yaml`` at the root (see docs/community-skills.md) naming the skill,
its price and the server's URL. The gateway never runs creator code: it forwards
``tools/call`` to that server and passes the answer back.

Lifecycle
1. The creator connects GitHub (core/github.py) and publishes a repo
   (``POST /hub/publish``). The gateway checks they own the repo, reads
   ``opengate.yaml`` at the latest commit, lists the server's tools, and saves a
   ``community_skills`` row with status ``pending``. On the first publish it
   returns a per-skill secret, shown once.
2. An admin reviews the skill (``/admin/hub``): the exact tool names,
   descriptions and input schemas that users' AI clients will see. Approving
   makes it visible to everyone; rejecting or disabling hides it.
3. Users enable it like any other skill (``user_skills``). Its tools appear as
   ``<slug>__<tool>``. The gateway enforces enablement, credits and timeout,
   calls the creator's server, and charges ``credit_cost`` after a successful
   call (``execution_logs.skill_slug`` = the slug, for later revenue share).

What the creator's server receives: the tool arguments, plus headers
``Authorization: Bearer <skill secret>`` (proves the call comes from openGate),
``X-OpenGate-Skill`` and ``X-OpenGate-User`` (a stable anonymous id per user and
skill). Never the user's API key, email, OAuth tokens or any gateway secret.

Tool descriptions and schemas are frozen at review time: users' clients see the
approved snapshot, not whatever the server lists later. Re-publishing with any
change sends the skill back to ``pending``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpx2
import yaml
from fastapi import APIRouter, Header, HTTPException
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.types import CallToolResult, ImageContent, TextContent, Tool
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from core.catalog import catalog
from core.config import get_settings
from core.database import db
from core.github import github_get, github_record, repo_path
from core.http import assert_public_host
from core.oauth import _dashboard_user
from core.skillkit import cost_sentence

logger = logging.getLogger("opengate.hub")
logging.getLogger("httpx2").setLevel(logging.WARNING)  # one INFO line per forwarded request is noise

MANIFEST_FILE = "opengate.yaml"
TOOL_SEPARATOR = "__"
MAX_TOOLS = 20
MAX_MANIFEST_BYTES = 20_000
MAX_SCHEMA_BYTES = 20_000
MAX_RESULT_CHARS = 200_000
LIST_TIMEOUT_SECONDS = 20
REFRESH_SECONDS = 30
STATUSES = ("pending", "approved", "rejected", "disabled")

_SLUG = r"^[a-z][a-z0-9_]{1,63}$"
_TOOL_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,59}$")
_REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")

# Columns the dashboard may see (everything except the encrypted secret).
PUBLIC_COLUMNS = (
    "slug", "owner_id", "owner_login", "name", "category", "description", "icon", "credit_cost",
    "timeout_seconds", "endpoint_url", "repo_full_name", "repo_url", "commit_sha", "tools", "status",
    "review_note", "created_at", "updated_at", "reviewed_at",
)


class HubError(Exception):
    """A publish problem to show the creator."""


# --------------------------------------------------------------------------- manifest
class CommunityManifest(BaseModel):
    """``opengate.yaml`` in the root of a creator's repo."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    slug: str = Field(pattern=_SLUG)
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=2000)
    icon: str = Field(default="puzzle", pattern=r"^[a-z0-9-]{1,40}$")
    credit_cost: int = Field(default=1, ge=0, le=1000)
    timeout_seconds: float = Field(default=30, gt=0, le=120)
    endpoint: str = Field(min_length=8, max_length=500)

    @field_validator("category")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, value: str) -> str:
        value = value.strip()
        parts = urlsplit(value)
        allow_http = get_settings().hub_allow_private_endpoints
        if parts.scheme != "https" and not (allow_http and parts.scheme == "http"):
            raise ValueError("endpoint must be an https:// URL")
        if not parts.hostname or parts.username or parts.password:
            raise ValueError("endpoint must be a plain URL with a host name and no user:password")
        if parts.fragment:
            raise ValueError("endpoint must not contain a #fragment")
        return value


def parse_manifest(text: str) -> CommunityManifest:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise HubError(f"{MANIFEST_FILE} is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise HubError(f"{MANIFEST_FILE} must be a mapping of keys to values.")
    try:
        return CommunityManifest.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'file'}: {e['msg']}" for e in exc.errors())
        raise HubError(f"{MANIFEST_FILE} has problems: {problems}") from exc


# --------------------------------------------------------------------------- remote MCP calls
def anonymous_user_id(secret: str, user_id: str) -> str:
    """Stable per (skill, user), not reversible to the openGate user id without the secret."""
    return hmac.new(secret.encode(), user_id.encode(), hashlib.sha256).hexdigest()[:32]


async def check_endpoint(url: str) -> None:
    """Refuse private/reserved hosts (SSRF), unless local testing is switched on."""
    if not get_settings().hub_allow_private_endpoints:
        await assert_public_host(url)


@asynccontextmanager
async def _remote(endpoint: str, secret: str, slug: str, timeout: float, user_ref: str | None = None) -> AsyncIterator[Client]:
    headers = {"Authorization": f"Bearer {secret}", "X-OpenGate-Skill": slug, "User-Agent": "openGate-hub/1.0"}
    if user_ref:
        headers["X-OpenGate-User"] = user_ref
    http = create_mcp_http_client(headers=headers, timeout=httpx2.Timeout(timeout, read=timeout))
    async with http, Client(streamable_http_client(endpoint, http_client=http), cache=None) as client:
        yield client


def _check_tools(tools: list[Tool]) -> list[dict[str, Any]]:
    if not tools:
        raise HubError("The server lists no tools. A skill needs at least one.")
    if len(tools) > MAX_TOOLS:
        raise HubError(f"The server lists {len(tools)} tools; the limit is {MAX_TOOLS}.")
    checked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tool in tools:
        if not _TOOL_NAME.match(tool.name):
            raise HubError(f"Tool name '{tool.name[:80]}' is not allowed: use letters, digits, _ or - (max 60, starting with a letter).")
        if tool.name in seen:
            raise HubError(f"Tool '{tool.name}' is listed twice.")
        seen.add(tool.name)
        description = (tool.description or "").strip()
        if not description:
            raise HubError(f"Tool '{tool.name}' has no description. Describe what it does so AI clients use it well.")
        if len(description) > 2000:
            raise HubError(f"Tool '{tool.name}' has a description over 2000 characters.")
        schema = tool.input_schema if isinstance(tool.input_schema, dict) else {}
        if len(json.dumps(schema)) > MAX_SCHEMA_BYTES:
            raise HubError(f"Tool '{tool.name}' has an input schema over {MAX_SCHEMA_BYTES // 1000} KB.")
        checked.append({"name": tool.name, "description": description, "input_schema": schema})
    return checked


async def fetch_remote_tools(endpoint: str, secret: str, slug: str) -> list[dict[str, Any]]:
    """List the creator server's tools (for review) and validate them."""
    try:
        await check_endpoint(endpoint)
    except ToolError as exc:
        raise HubError(f"endpoint: {exc}") from exc
    tools: list[Tool] = []
    try:
        with anyio.fail_after(LIST_TIMEOUT_SECONDS):
            async with _remote(endpoint, secret, slug, LIST_TIMEOUT_SECONDS) as client:
                cursor: str | None = None
                for _ in range(5):
                    result = await client.list_tools(cursor=cursor)
                    tools.extend(result.tools)
                    cursor = result.next_cursor
                    if not cursor:
                        break
    except TimeoutError as exc:
        raise HubError(f"Your server at {endpoint} did not answer within {LIST_TIMEOUT_SECONDS}s.") from exc
    except Exception as exc:
        logger.info("Listing tools of %s failed: %r", endpoint, exc)
        raise HubError(
            f"Could not list tools from {endpoint}. Check that it is a running MCP server "
            "(Streamable HTTP) at exactly that URL, and that it accepts openGate's secret."
        ) from exc
    return _check_tools(tools)


def _clean_result(result: CallToolResult) -> CallToolResult:
    """Pass back text and images only, with a size cap."""
    content: list[TextContent | ImageContent] = []
    budget = MAX_RESULT_CHARS
    for block in result.content:
        if isinstance(block, TextContent):
            text = block.text[:budget]
            budget -= len(text)
            content.append(TextContent(type="text", text=text))
        elif isinstance(block, ImageContent) and len(block.data) <= 5_000_000:
            content.append(ImageContent(type="image", data=block.data, mime_type=block.mime_type))
        if budget <= 0:
            content.append(TextContent(type="text", text="\n\n[Result cut: it was too long.]"))
            break
    if not content:
        content = [TextContent(type="text", text="(The skill returned no text.)")]
    return CallToolResult(content=content, is_error=bool(result.is_error))


# --------------------------------------------------------------------------- in-memory registry
@dataclass
class CommunitySkill:
    slug: str
    name: str
    category: str
    description: str
    icon: str
    credit_cost: int
    timeout_seconds: float
    endpoint: str
    owner_login: str
    repo_url: str
    tools: list[dict[str, Any]] = field(default_factory=list)
    secret: str = field(default="", repr=False)

    def public_tool_name(self, tool: str) -> str:
        return f"{self.slug}{TOOL_SEPARATOR}{tool}"

    def public_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "credit_cost": self.credit_cost,
            "required_oauth": [],
            "timeout_seconds": self.timeout_seconds,
            "icon": self.icon,
            "tools": [self.public_tool_name(t["name"]) for t in self.tools],
            "tool_details": [
                {
                    "name": self.public_tool_name(t["name"]),
                    "description": t["description"],
                    "parameters": sorted((t.get("input_schema") or {}).get("properties", {})),
                }
                for t in self.tools
            ],
            "community": True,
            "author": self.owner_login,
            "repo_url": self.repo_url,
        }


class CommunityHub:
    """Approved community skills, re-read from the database every REFRESH_SECONDS."""

    def __init__(self) -> None:
        self.skills: dict[str, CommunitySkill] = {}
        self._tools: dict[str, tuple[str, str]] = {}
        self._loaded_at = 0.0
        self._lock = anyio.Lock()
        self.builtin_slugs: set[str] = set()  # set by the gateway: slugs community skills can't take

    async def refresh_if_stale(self, force: bool = False) -> None:
        if not force and time.monotonic() - self._loaded_at < REFRESH_SECONDS:
            return
        async with self._lock:
            if not force and time.monotonic() - self._loaded_at < REFRESH_SECONDS:
                return
            rows = await db.fetch_community_skills(status="approved")
            self._loaded_at = time.monotonic()
            if rows is not None:
                self.apply(rows)

    def apply(self, rows: list[dict[str, Any]]) -> None:
        skills: dict[str, CommunitySkill] = {}
        tools: dict[str, tuple[str, str]] = {}
        for row in rows:
            slug = row.get("slug")
            if not slug or slug in self.builtin_slugs:
                continue
            secret = db.decrypt_token(row.get("secret_encrypted") or "")
            if not secret:
                logger.warning("Community skill %s has no readable secret; skipped", slug)
                continue
            skill = CommunitySkill(
                slug=slug, name=row["name"], category=row["category"], description=row["description"],
                icon=row.get("icon") or "puzzle", credit_cost=int(row["credit_cost"]),
                timeout_seconds=float(row["timeout_seconds"]), endpoint=row["endpoint_url"],
                owner_login=row.get("owner_login") or "", repo_url=row.get("repo_url") or "",
                tools=list(row.get("tools") or []), secret=secret,
            )
            skills[slug] = skill
            for tool in skill.tools:
                tools[skill.public_tool_name(tool["name"])] = (slug, tool["name"])
        self.skills, self._tools = skills, tools

    def lookup(self, public_name: str) -> tuple[CommunitySkill, str] | None:
        hit = self._tools.get(public_name)
        if hit is None or hit[0] not in self.skills:
            return None
        return self.skills[hit[0]], hit[1]

    def tools_for(self, user: Any) -> list[Tool]:
        visible: list[Tool] = []
        for skill in self.skills.values():
            if not user.has_skill(skill.slug):
                continue
            for tool in skill.tools:
                visible.append(Tool(
                    name=skill.public_tool_name(tool["name"]),
                    description=(
                        f"{tool['description']}\n\n{cost_sentence(skill.credit_cost)} "
                        f"Community skill '{skill.name}' by @{skill.owner_login}."
                    ),
                    input_schema=tool.get("input_schema") or {"type": "object", "properties": {}},
                ))
        return visible

    async def call(self, skill: CommunitySkill, tool: str, arguments: dict[str, Any], user_id: str) -> CallToolResult:
        """Forward one call. Raises ToolError for problems reaching the server."""
        await check_endpoint(skill.endpoint)
        user_ref = anonymous_user_id(skill.secret, user_id)
        try:
            async with _remote(skill.endpoint, skill.secret, skill.slug, skill.timeout_seconds, user_ref) as client:
                result = await client.call_tool(tool, arguments)
        except Exception as exc:  # network, protocol and server errors (cancellation is not an Exception)
            logger.info("Community skill %s call failed: %r", skill.slug, exc)
            raise ToolError(
                f"The '{skill.name}' skill's server could not complete the call. Try again later."
            ) from exc
        return _clean_result(result)


hub = CommunityHub()


# --------------------------------------------------------------------------- dashboard API
router = APIRouter(tags=["hub"])


class PublishRequest(BaseModel):
    repo: str = Field(min_length=3, max_length=201)


class ReviewRequest(BaseModel):
    status: str
    note: str | None = Field(default=None, max_length=1000)


def _public_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row.get(k) for k in PUBLIC_COLUMNS}


async def _rows(**filters: Any) -> list[dict[str, Any]]:
    rows = await db.fetch_community_skills(**filters)
    if rows is None:
        raise HTTPException(503, "The community hub tables are missing. Run the latest schema.sql in Supabase.")
    return rows


async def _github_token(user_id: str) -> dict[str, Any]:
    record = await github_record(user_id)
    if not record:
        raise HTTPException(400, "Connect GitHub on the Connections page first.")
    return record


@router.get("/hub/repos")
async def hub_repos(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """The creator's own public repos, newest first (to pick one to publish)."""
    user_id = await _dashboard_user(authorization)
    record = await _github_token(user_id)
    resp = await github_get(record["access_token"], "/user/repos?per_page=100&sort=updated&affiliation=owner&visibility=public")
    if resp.status_code == 401:
        raise HTTPException(400, "Your GitHub connection expired. Reconnect GitHub on the Connections page.")
    if resp.status_code != 200:
        raise HTTPException(502, f"GitHub answered HTTP {resp.status_code}.")
    repos = [
        {"full_name": r["full_name"], "description": r.get("description") or "", "html_url": r["html_url"]}
        for r in resp.json()
        if not r.get("private") and not r.get("archived")
    ]
    return {"login": record.get("login"), "repos": repos}


async def _read_repo_manifest(record: dict[str, Any], repo: str) -> tuple[CommunityManifest, dict[str, Any], str]:
    token = record["access_token"]
    info = await github_get(token, repo_path(repo))
    if info.status_code == 404:
        raise HubError(f"Repository {repo} was not found (only public repos can be published).")
    if info.status_code != 200:
        raise HubError(f"GitHub answered HTTP {info.status_code} for {repo}.")
    data = info.json()
    if data.get("private"):
        raise HubError("Only public repositories can be published for now.")
    owner = (data.get("owner") or {}).get("login", "")
    can_admin = bool((data.get("permissions") or {}).get("admin"))
    if owner.lower() != str(record.get("login") or "").lower() and not can_admin:
        raise HubError(f"You can only publish repos you own. {repo} belongs to {owner}.")

    branch = data.get("default_branch") or "main"
    commit = await github_get(token, f"{repo_path(repo)}/commits/{branch}")
    if commit.status_code != 200:
        raise HubError(f"Could not read the latest commit of {repo} ({branch}).")
    sha = commit.json()["sha"]

    file = await github_get(token, f"{repo_path(repo)}/contents/{MANIFEST_FILE}?ref={sha}", raw=True)
    if file.status_code == 404:
        raise HubError(f"{repo} has no {MANIFEST_FILE} in its root folder. See the creator guide for the format.")
    if file.status_code != 200:
        raise HubError(f"Could not read {MANIFEST_FILE} (GitHub HTTP {file.status_code}).")
    if len(file.content) > MAX_MANIFEST_BYTES:
        raise HubError(f"{MANIFEST_FILE} is larger than {MAX_MANIFEST_BYTES // 1000} KB.")
    return parse_manifest(file.text), data, sha


_REVIEWED_FIELDS = ("name", "category", "description", "icon", "credit_cost", "timeout_seconds", "endpoint_url", "tools")


@router.post("/hub/publish")
async def hub_publish(body: PublishRequest, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Publish or update a skill from a GitHub repo. It goes to review unless nothing changed."""
    user_id = await _dashboard_user(authorization)
    record = await _github_token(user_id)
    repo = body.repo.strip().removeprefix("https://github.com/").strip("/")
    if not _REPO.match(repo) or any(part in (".", "..") for part in repo.split("/")):
        raise HTTPException(400, "Give the repository as owner/name.")

    try:
        manifest, repo_data, sha = await _read_repo_manifest(record, repo)
        if manifest.slug in hub.builtin_slugs or any(p["slug"] == manifest.slug for p in catalog.planned):
            raise HubError(f"The slug '{manifest.slug}' is used by a built-in skill. Pick another slug.")
        existing = (await _rows(slug=manifest.slug)) or [None]
        current = existing[0]
        if current and current["owner_id"] != user_id:
            raise HubError(f"The slug '{manifest.slug}' is already taken by another creator. Pick another slug.")

        new_secret: str | None = None
        secret = db.decrypt_token(current["secret_encrypted"]) if current else None
        if not secret:
            secret = new_secret = "ogs_" + secrets.token_urlsafe(32)
        tools = await fetch_remote_tools(manifest.endpoint, secret, manifest.slug)
    except HubError as exc:
        raise HTTPException(400, str(exc)) from exc

    row = {
        "slug": manifest.slug,
        "owner_id": user_id,
        "owner_login": record.get("login"),
        "name": manifest.name,
        "category": manifest.category,
        "description": manifest.description,
        "icon": manifest.icon,
        "credit_cost": manifest.credit_cost,
        "timeout_seconds": manifest.timeout_seconds,
        "endpoint_url": manifest.endpoint,
        "repo_full_name": repo_data["full_name"],
        "repo_url": repo_data["html_url"],
        "commit_sha": sha,
        "tools": tools,
    }
    unchanged = current is not None and all(
        (float(current[f]) == float(row[f])) if f == "timeout_seconds" else current[f] == row[f]
        for f in _REVIEWED_FIELDS
    )
    if not unchanged:
        row.update(status="pending", review_note=None, reviewed_at=None, reviewed_by=None)
    if new_secret:
        row["secret_encrypted"] = db.encrypt_token(new_secret)
    try:
        if current is None:
            await db.insert_community_skill(row)
        else:  # an update: an upsert would need every NOT NULL column (the secret)
            await db.update_community_skill(manifest.slug, row)
    except Exception as exc:
        logger.exception("Saving community skill %s failed", manifest.slug)
        raise HTTPException(503, "Could not save the skill. Did you run the latest schema.sql?") from exc
    await hub.refresh_if_stale(force=True)
    saved = (await _rows(slug=manifest.slug))[0]
    return {"skill": _public_row(saved), "secret": new_secret, "unchanged": unchanged}


@router.get("/hub/mine")
async def hub_mine(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    user_id = await _dashboard_user(authorization)
    return {"skills": [_public_row(r) for r in await _rows(owner_id=user_id)]}


async def _owned(user_id: str, slug: str) -> dict[str, Any]:
    rows = await _rows(slug=slug, owner_id=user_id)
    if not rows:
        raise HTTPException(404, "No skill with that slug belongs to you.")
    return rows[0]


@router.post("/hub/skills/{slug}/secret")
async def hub_rotate_secret(slug: str, authorization: str | None = Header(default=None)) -> dict[str, str]:
    """Issue a new secret (the old one stops working at once). Shown once."""
    user_id = await _dashboard_user(authorization)
    await _owned(user_id, slug)
    secret = "ogs_" + secrets.token_urlsafe(32)
    await db.update_community_skill(slug, {"secret_encrypted": db.encrypt_token(secret)})
    await hub.refresh_if_stale(force=True)
    return {"secret": secret}


@router.delete("/hub/skills/{slug}")
async def hub_delete(slug: str, authorization: str | None = Header(default=None)) -> dict[str, bool]:
    user_id = await _dashboard_user(authorization)
    await _owned(user_id, slug)
    await db.delete_community_skill(slug, user_id)
    await hub.refresh_if_stale(force=True)
    return {"ok": True}


async def _require_admin(authorization: str | None) -> str:
    user_id = await _dashboard_user(authorization)
    if not await db.is_admin(user_id):
        raise HTTPException(403, "Admins only.")
    return user_id


@router.get("/admin/hub")
async def admin_hub(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    await _require_admin(authorization)
    return {"skills": [_public_row(r) for r in await _rows()]}


@router.post("/admin/hub/{slug}/review")
async def admin_hub_review(slug: str, body: ReviewRequest, authorization: str | None = Header(default=None)) -> dict[str, bool]:
    admin_id = await _require_admin(authorization)
    if body.status not in STATUSES:
        raise HTTPException(400, f"status must be one of {', '.join(STATUSES)}.")
    if not await _rows(slug=slug):
        raise HTTPException(404, "Unknown community skill.")
    await db.update_community_skill(slug, {
        "status": body.status,
        "review_note": (body.note or "").strip() or None,
        "reviewed_at": datetime.now(UTC).isoformat(),
        "reviewed_by": admin_id,
    })
    await hub.refresh_if_stale(force=True)
    return {"ok": True}
