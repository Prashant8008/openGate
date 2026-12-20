"""HTTP to a user's own business-app server (ERPNext, Odoo, ...).

Users paste the address of their own instance, so every request goes through
the same SSRF rule as ``core.http.safe_fetch``: the host must resolve to public
IP addresses (no localhost, private networks or cloud metadata), checked
before each request. Redirects are not followed: a redirect usually means the
saved address is not the final one, and the user is told which one to save.
Response bodies are capped.
"""

from __future__ import annotations

import json as jsonlib
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from core.http import DEFAULT_USER_AGENT, assert_public_host

TIMEOUT = httpx.Timeout(30.0, connect=8.0)
MAX_BYTES = 8 * 1024 * 1024
_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$")


@dataclass(frozen=True)
class InstanceResponse:
    status_code: int
    headers: httpx.Headers
    body: bytes

    def json(self) -> Any:
        """Parsed JSON body, or None when the server sent something else (an HTML error page)."""
        try:
            return jsonlib.loads(self.body)
        except ValueError:
            return None


def clean_instance_url(raw: str) -> str:
    """``erp.example.com/app`` -> ``https://erp.example.com`` (scheme, host, port only)."""
    raw = raw.strip()
    if not raw:
        raise ToolError("Enter the address of your server, e.g. https://erp.example.com.")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise ToolError("The address must start with https:// (or http://).")
    host = parts.hostname or ""
    if not _HOST.match(host) or "." not in host:
        raise ToolError("That doesn't look like a server address. Use the one you open in your browser, e.g. https://erp.example.com.")
    if parts.username or parts.password:
        raise ToolError("Leave the user name and password out of the address.")
    try:
        port = parts.port
    except ValueError as exc:
        raise ToolError("The address has an invalid port.") from exc
    netloc = host.lower() + (f":{port}" if port else "")
    return f"{parts.scheme}://{netloc}"


def site_label(url: str) -> str:
    return urlsplit(url).netloc or url


async def instance_request(
    method: str,
    url: str,
    *,
    app: str,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json: Any = None,
    data: dict[str, Any] | None = None,
) -> InstanceResponse:
    """One request to the user's server. Raises ToolError for network problems and redirects."""
    await assert_public_host(url)
    all_headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"}
    all_headers.update(headers or {})
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, headers=all_headers) as client:
            async with client.stream(method, url, params=params, json=json, data=data) as resp:
                if resp.is_redirect:
                    target = urljoin(url, resp.headers.get("location", ""))
                    root = f"{urlsplit(target).scheme}://{urlsplit(target).netloc}"
                    raise ToolError(
                        f"Your {app} server redirected to {root}. Save that address on the Connections page instead."
                    )
                size = 0
                chunks: list[bytes] = []
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ToolError(f"Your {app} server sent more than 8 MB. Ask for fewer records or fields.")
                    chunks.append(chunk)
                return InstanceResponse(resp.status_code, resp.headers, b"".join(chunks))
    except httpx.TimeoutException as exc:
        raise ToolError(f"Your {app} server took too long to answer.") from exc
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not reach your {app} server ({exc.__class__.__name__}). Check the address and that it is online.") from exc


# --------------------------------------------------------------------------- output helpers
MAX_OUTPUT = 40_000


def _cell(value: Any) -> str:
    if value is None or value is False:
        return ""
    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], int) and isinstance(value[1], str):
        value = value[1]  # Odoo many2one: [id, "Name"]
    elif isinstance(value, (list, dict)):
        value = jsonlib.dumps(value, ensure_ascii=False, default=str)
    text = " ".join(str(value).split()).replace("|", "\\|")
    return text if len(text) <= 80 else text[:77] + "..."


def markdown_table(rows: list[dict[str, Any]], columns: list[str]) -> str:
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for row in rows:
        lines.append("| " + " | ".join(_cell(row.get(c)) for c in columns) + " |")
    return "\n".join(lines)


def json_block(value: Any) -> str:
    return "```json\n" + jsonlib.dumps(value, ensure_ascii=False, indent=1, default=str) + "\n```"


def clip(text: str) -> str:
    if len(text) <= MAX_OUTPUT:
        return text
    return text[:MAX_OUTPUT] + "\n\n_(Output cut at 40,000 characters. Ask for fewer records or fields.)_"
