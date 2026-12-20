"""Minimal client for a user's own Odoo database over Odoo's external JSON-RPC API.

Works with Odoo 14 to 19, Community and Enterprise, self-hosted or odoo.sh;
on odoo.com (Odoo Online) the external API needs a Custom plan. The user logs
in with their login and an API key (Preferences > Account Security > New API
Key; a password also works on older setups), so their own Odoo access rights
apply. Requests go through ``core.instance`` (public hosts only, no
redirects, size cap).

Tool design follows erpipe-org/mcp-odoo and rachmataditiya/odoo-rust-mcp
(both MIT); this is a rewrite, see docs/third-party-skills.md.
"""

from __future__ import annotations

import hashlib
import itertools
import re
import time
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from core.instance import instance_request

APP = "Odoo"
_MODEL = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")
_UID_TTL = 600.0
_uid_cache: dict[str, tuple[int, float]] = {}
_ids = itertools.count(1)


def check_model(model: str) -> str:
    model = model.strip()
    if not _MODEL.match(model) or len(model) > 128:
        raise ToolError(f"'{model}' is not a valid Odoo model name (e.g. res.partner, sale.order, project.task, hr.employee).")
    return model


class OdooError(ToolError):
    def __init__(self, message: str, kind: str = "") -> None:
        super().__init__(message)
        self.kind = kind


class OdooClient:
    def __init__(self, url: str, db: str, login: str, api_key: str) -> None:
        self.url = url.rstrip("/")
        self.db = db
        self.login = login
        self._key = api_key
        self._cache_key = hashlib.sha256(f"{self.url}\0{db}\0{login}\0{api_key}".encode()).hexdigest()

    async def _rpc(self, service: str, method: str, args: list[Any]) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {"service": service, "method": method, "args": args},
            "id": next(_ids),
        }
        resp = await instance_request("POST", self.url + "/jsonrpc", app=APP, json=payload)
        body = resp.json()
        if resp.status_code == 404:
            raise ToolError("That server has no Odoo /jsonrpc endpoint. Check the address on the Connections page.")
        if not isinstance(body, dict):
            if resp.status_code >= 500:
                raise ToolError(f"Odoo server error (HTTP {resp.status_code}). Try again later.")
            raise ToolError("That address answered, but not like an Odoo server. Check the address on the Connections page.")
        error = body.get("error")
        if error:
            data = error.get("data") or {}
            name = str(data.get("name") or "")
            message = str(data.get("message") or error.get("message") or "Odoo error").strip()
            kind = name.rsplit(".", 1)[-1]
            if kind == "AccessDenied":
                raise OdooError("Odoo rejected the login or API key. Create a new API key and save it on the Connections page.", kind)
            if kind == "AccessError":
                raise OdooError(f"Odoo says you don't have access: {message[:500]}", kind)
            if kind in ("ValidationError", "UserError", "MissingError"):
                raise OdooError(f"Odoo refused: {message[:500]}", kind)
            if "database" in message.lower() and "not exist" in message.lower():
                raise OdooError(f"Odoo has no database named '{self.db}'. Fix it on the Connections page.", kind)
            raise OdooError(f"Odoo error ({kind or 'server'}): {message.splitlines()[0][:500] if message else ''}", kind)
        return body.get("result")

    async def list_databases(self) -> list[str]:
        try:
            result = await self._rpc("db", "list", [])
        except ToolError:
            return []
        return [str(d) for d in result] if isinstance(result, list) else []

    async def version(self) -> str:
        info = await self._rpc("common", "version", [])
        return str((info or {}).get("server_version") or "") if isinstance(info, dict) else ""

    async def uid(self, *, fresh: bool = False) -> int:
        cached = _uid_cache.get(self._cache_key)
        if cached and not fresh and cached[1] > time.monotonic():
            return cached[0]
        uid = await self._rpc("common", "authenticate", [self.db, self.login, self._key, {}])
        if not uid:
            raise OdooError("Odoo rejected the login or API key. Check them on the Connections page.", "AccessDenied")
        _uid_cache[self._cache_key] = (int(uid), time.monotonic() + _UID_TTL)
        return int(uid)

    async def call(self, model: str, method: str, args: list[Any] | None = None, kwargs: dict[str, Any] | None = None) -> Any:
        uid = await self.uid()
        params = [self.db, uid, self._key, model, method, args or [], kwargs or {}]
        try:
            return await self._rpc("object", "execute_kw", params)
        except OdooError as exc:
            if exc.kind != "AccessDenied":
                raise
            _uid_cache.pop(self._cache_key, None)  # key may have been rotated; retry once
            params[1] = await self.uid(fresh=True)
            return await self._rpc("object", "execute_kw", params)
