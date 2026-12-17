"""SSRF-safe HTTP fetching for skills that download user-supplied URLs.

Only http(s) URLs whose host resolves to public IP addresses are fetched, and
every redirect hop is re-checked. That blocks the cloud metadata server,
localhost and private networks. Bodies are streamed with a hard size cap.
All failures are raised as ``ToolError`` with a user-facing message.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx
from mcp.server.mcpserver.exceptions import ToolError

DEFAULT_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
DEFAULT_USER_AGENT = "openGate/1.0 (+https://github.com/Prashant8008/openGate)"
MAX_REDIRECTS = 5


@dataclass(frozen=True)
class FetchResult:
    url: str
    content_type: str
    body: bytes
    encoding: str | None

    def text(self) -> str:
        try:
            return self.body.decode(self.encoding or "utf-8", errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


def normalize_url(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    return url


async def assert_public_host(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ToolError("Only http:// and https:// URLs are supported.")
    host = parts.hostname
    if not host:
        raise ToolError("The URL has no host name.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise ToolError("The URL has an invalid port.") from exc

    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise ToolError(f"Could not resolve host '{host}'.") from exc
        addresses = {ipaddress.ip_address(info[4][0].split("%", 1)[0]) for info in infos}

    for address in addresses:
        if not address.is_global or address.is_multicast:
            raise ToolError("That URL points to a private or reserved network address and cannot be fetched.")


async def safe_fetch(
    url: str,
    *,
    allowed_content_types: Iterable[str] | None = None,
    max_bytes: int = 3 * 1024 * 1024,
    accept: str = "*/*",
    user_agent: str = DEFAULT_USER_AGENT,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
) -> FetchResult:
    """GET a public URL, following up to ``MAX_REDIRECTS`` re-checked redirects.

    ``allowed_content_types`` are prefixes such as ``"text/html"``; a response
    with another (non-empty) content type is rejected before its body is read.
    """
    allowed = tuple(allowed_content_types or ())
    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=timeout,
        headers={"User-Agent": user_agent, "Accept": accept},
    ) as client:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            await assert_public_host(current)
            try:
                async with client.stream("GET", current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise ToolError("The site sent a redirect without a location.")
                        current = urljoin(current, location)
                        continue
                    if response.status_code >= 400:
                        raise ToolError(f"The site answered HTTP {response.status_code}.")

                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if allowed and content_type and not content_type.startswith(allowed):
                        raise ToolError(f"Unsupported content type '{content_type}'.")

                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise ToolError(f"The file is larger than {max_bytes // (1024 * 1024)} MB and was not processed.")
                        chunks.append(chunk)
                    return FetchResult(
                        url=str(response.url),
                        content_type=content_type,
                        body=b"".join(chunks),
                        encoding=response.charset_encoding,
                    )
            except httpx.TimeoutException as exc:
                raise ToolError("The site took too long to respond.") from exc
            except httpx.HTTPError as exc:
                raise ToolError(f"Could not fetch the URL: {exc.__class__.__name__}.") from exc
        raise ToolError(f"Too many redirects (more than {MAX_REDIRECTS}).")
