"""Minimal client for an ERPNext / Frappe site's REST API (users' own sites).

Auth is a Frappe API key + secret (User > Settings > API Access > Generate
Keys), sent as ``Authorization: token <key>:<secret>``. The user's ERPNext
permissions apply to every call. Requests go through ``core.instance`` (public
hosts only, no redirects, size cap).

Tool design follows yazelin/erpnext-mcp and rakeshgangwar/erpnext-mcp-server
(both MIT); this is a rewrite, see docs/third-party-skills.md.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from mcp.server.mcpserver.exceptions import ToolError

from core.instance import instance_request

APP = "ERPNext"
_DOCTYPE = re.compile(r"^[A-Za-z][A-Za-z0-9 _&()/-]{0,139}$")
_TAGS = re.compile(r"<[^>]+>")


def check_doctype(doctype: str) -> str:
    doctype = " ".join(doctype.split())
    if not _DOCTYPE.match(doctype):
        raise ToolError(f"'{doctype}' is not a valid DocType name (e.g. Customer, Sales Invoice, Patient, Student, Task).")
    return doctype


def check_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 200:
        raise ToolError("Give the document's name (its ID, e.g. CUST-0001 or SINV-2026-00012).")
    return name


def _error_text(body: Any) -> str:
    """Frappe puts the readable reason in _server_messages (JSON list of JSON strings) or exception."""
    if not isinstance(body, dict):
        return ""
    messages: list[str] = []
    raw = body.get("_server_messages")
    if isinstance(raw, str):
        try:
            for item in json.loads(raw):
                try:
                    item = json.loads(item)
                except (TypeError, ValueError):
                    pass
                text = item.get("message") if isinstance(item, dict) else str(item)
                if text:
                    messages.append(_TAGS.sub("", str(text)))
        except (TypeError, ValueError):
            pass
    if not messages and body.get("exception"):
        messages.append(str(body["exception"]).splitlines()[-1])
    if not messages and body.get("message") and isinstance(body["message"], str):
        messages.append(body["message"])
    return " ".join(messages)[:600]


class ERPNextClient:
    def __init__(self, url: str, api_key: str, api_secret: str) -> None:
        self.url = url.rstrip("/")
        self._headers = {"Authorization": f"token {api_key}:{api_secret}"}

    async def _call(self, method: str, path: str, *, params: dict[str, Any] | None = None, payload: Any = None) -> Any:
        resp = await instance_request(
            method,
            self.url + path,
            app=APP,
            headers=self._headers,
            params=params,
            json=payload,
        )
        body = resp.json()
        if resp.status_code in (401, 403):
            reason = _error_text(body)
            if resp.status_code == 401 or "Authentication" in reason or not reason:
                raise ToolError("ERPNext rejected the API key/secret. Generate new keys and save them on the Connections page.")
            raise ToolError(f"ERPNext says you don't have permission: {reason}")
        if resp.status_code == 404:
            raise ToolError(_error_text(body) or "Not found in ERPNext (check the DocType and document name).")
        if resp.status_code == 417 or resp.status_code == 409 or (400 <= resp.status_code < 500):
            raise ToolError(f"ERPNext refused: {_error_text(body) or f'HTTP {resp.status_code}'}")
        if resp.status_code >= 500:
            raise ToolError(f"ERPNext server error: {_error_text(body) or f'HTTP {resp.status_code}'}")
        if body is None:
            raise ToolError("That address answered, but not like an ERPNext site. Check the address on the Connections page.")
        return body

    @staticmethod
    def _resource(doctype: str, name: str | None = None) -> str:
        path = "/api/resource/" + quote(doctype, safe="")
        if name is not None:
            path += "/" + quote(name, safe="")
        return path

    async def whoami(self) -> str:
        body = await self._call("GET", "/api/method/frappe.auth.get_logged_user")
        return str(body.get("message") or "")

    async def list_docs(
        self,
        doctype: str,
        *,
        fields: list[str],
        filters: Any,
        order_by: str,
        limit: int,
        start: int,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "fields": json.dumps(fields),
            "limit_page_length": limit,
            "limit_start": start,
        }
        if filters:
            params["filters"] = json.dumps(filters)
        if order_by:
            params["order_by"] = order_by
        body = await self._call("GET", self._resource(doctype), params=params)
        return body.get("data") or []

    async def get_doc(self, doctype: str, name: str) -> dict[str, Any]:
        return (await self._call("GET", self._resource(doctype, name))).get("data") or {}

    async def count(self, doctype: str, filters: Any) -> int:
        params: dict[str, Any] = {"doctype": doctype}
        if filters:
            params["filters"] = json.dumps(filters)
        body = await self._call("GET", "/api/method/frappe.client.get_count", params=params)
        return int(body.get("message") or 0)

    async def create(self, doctype: str, data: dict[str, Any]) -> dict[str, Any]:
        return (await self._call("POST", self._resource(doctype), payload=data)).get("data") or {}

    async def update(self, doctype: str, name: str, data: dict[str, Any]) -> dict[str, Any]:
        return (await self._call("PUT", self._resource(doctype, name), payload=data)).get("data") or {}

    async def delete(self, doctype: str, name: str) -> None:
        await self._call("DELETE", self._resource(doctype, name))

    async def submit(self, doctype: str, name: str) -> dict[str, Any]:
        doc = await self.get_doc(doctype, name)
        body = await self._call("POST", "/api/method/frappe.client.submit", payload={"doc": doc})
        return body.get("message") or {}

    async def cancel(self, doctype: str, name: str) -> None:
        await self._call("POST", "/api/method/frappe.client.cancel", payload={"doctype": doctype, "name": name})

    async def doctype_meta(self, doctype: str) -> dict[str, Any]:
        body = await self._call("GET", "/api/method/frappe.desk.form.load.getdoctype", params={"doctype": doctype})
        docs = body.get("docs") or []
        for doc in docs:
            if doc.get("name") == doctype:
                return doc
        if docs:
            return docs[0]
        raise ToolError(f"ERPNext returned no definition for '{doctype}'.")

    async def list_doctypes(self, search: str, module: str, limit: int) -> list[dict[str, Any]]:
        filters: list[list[Any]] = [["istable", "=", 0]]
        if search:
            filters.append(["name", "like", f"%{search}%"])
        if module:
            filters.append(["module", "like", f"%{module}%"])
        return await self.list_docs(
            "DocType",
            fields=["name", "module", "is_submittable", "issingle"],
            filters=filters,
            order_by="module asc, name asc",
            limit=limit,
            start=0,
        )

    async def run_report(self, report: str, filters: dict[str, Any]) -> dict[str, Any]:
        body = await self._call(
            "POST",
            "/api/method/frappe.desk.query_report.run",
            payload={"report_name": report, "filters": filters, "ignore_prepared_report": True},
        )
        return body.get("message") or {}
