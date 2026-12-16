"""web_summarizer: fetch a public web page and return clean, readable Markdown.

Safety: only http(s) URLs whose host resolves to public IP addresses are
fetched (every redirect hop is re-checked), which blocks requests to the cloud
metadata server, localhost and private networks. Bodies are capped in size.
Credits are charged only after the page was fetched and converted.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
import yaml
from mcp.server.mcpserver.exceptions import ToolError

_MANIFEST = yaml.safe_load((Path(__file__).parent / "skill.yaml").read_text(encoding="utf-8"))
SLUG: str = _MANIFEST["slug"]
CREDIT_COST: int = int(_MANIFEST["credit_cost"])

MAX_DOWNLOAD_BYTES = 3 * 1024 * 1024
MAX_OUTPUT_CHARS = 40_000
MAX_REDIRECTS = 5
REQUEST_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
USER_AGENT = "openGate-WebSummarizer/1.0 (+https://github.com/opengate)"
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")


# --------------------------------------------------------------------------- URL safety
async def _assert_public_host(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ToolError("Only http:// and https:// URLs are supported.")
    host = parts.hostname
    if not host:
        raise ToolError("The URL has no host name.")
    port = parts.port or (443 if parts.scheme == "https" else 80)

    try:
        literal = ipaddress.ip_address(host)
        addresses = {literal}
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


async def _fetch(url: str) -> tuple[str, str, str]:
    """Return (final_url, content_type, decoded_body)."""
    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=REQUEST_TIMEOUT,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8"},
    ) as client:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            await _assert_public_host(current)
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
                    if content_type and not content_type.startswith(ALLOWED_CONTENT_TYPES):
                        raise ToolError(f"Unsupported content type '{content_type}'; expected an HTML page.")

                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_DOWNLOAD_BYTES:
                            raise ToolError("The page is larger than 3 MB and was not processed.")
                        chunks.append(chunk)
                    encoding = response.charset_encoding or "utf-8"
                    try:
                        body = b"".join(chunks).decode(encoding, errors="replace")
                    except LookupError:
                        body = b"".join(chunks).decode("utf-8", errors="replace")
                    return str(response.url), content_type or "text/html", body
            except httpx.TimeoutException as exc:
                raise ToolError("The site took too long to respond.") from exc
            except httpx.HTTPError as exc:
                raise ToolError(f"Could not fetch the page: {exc.__class__.__name__}.") from exc
        raise ToolError(f"Too many redirects (more than {MAX_REDIRECTS}).")


# --------------------------------------------------------------------------- HTML -> Markdown
_SKIP_TAGS = {
    "script", "style", "noscript", "svg", "template", "iframe", "object", "canvas",
    "nav", "footer", "form", "button", "select", "textarea", "aside", "head",
}
_BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "header", "table", "tr", "blockquote",
    "figure", "figcaption", "ul", "ol", "dl", "dt", "dd", "details", "summary", "address",
}
_VOID_TAGS = {"br", "hr", "img", "meta", "link", "input", "source", "wbr", "area", "base", "col", "embed", "track"}


class _MarkdownExtractor(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self._skip_depth = 0
        self._in_title = False
        self._pre_depth = 0
        self._link_stack: list[tuple[str | None, int]] = []
        self._list_depth = 0

    # -- helpers
    def _emit(self, text: str) -> None:
        self.parts.append(text)

    def _newline(self, count: int = 1) -> None:
        self._emit("\n" * count)

    # -- parser callbacks
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
            return
        if tag in _VOID_TAGS:
            self.handle_startendtag(tag, attrs)
            return
        if tag == "body":
            # </head> is optional in HTML: never let an unclosed <head> hide the body.
            self._skip_depth = 0
            return
        if self._skip_depth or tag in _SKIP_TAGS:
            self._skip_depth += 1
            return

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._newline(2)
            self._emit("#" * int(tag[1]) + " ")
        elif tag in ("ul", "ol"):
            if self._list_depth == 0:
                self._newline(2)
            self._list_depth += 1
        elif tag == "li":
            self._newline()
            self._emit("  " * max(self._list_depth - 1, 0) + "- ")
        elif tag == "pre":
            self._pre_depth += 1
            self._newline(2)
            self._emit("```\n")
        elif tag == "code" and not self._pre_depth:
            self._emit("`")
        elif tag in ("strong", "b"):
            self._emit("**")
        elif tag in ("em", "i"):
            self._emit("*")
        elif tag == "a":
            href = dict(attrs).get("href")
            self._link_stack.append((href, len(self.parts)))
        elif tag in ("td", "th"):
            self._emit(" | ")
        elif tag in _BLOCK_TAGS:
            self._newline(2)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip_depth:
            return
        if tag == "br":
            self._newline()
        elif tag == "hr":
            self._newline(2)
            self._emit("---")
            self._newline(2)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
            return
        if tag in _VOID_TAGS:
            return
        if self._skip_depth:
            self._skip_depth -= 1
            return

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._newline(2)
        elif tag in ("ul", "ol"):
            self._list_depth = max(self._list_depth - 1, 0)
            if self._list_depth == 0:
                self._newline(2)
        elif tag == "pre":
            self._pre_depth = max(self._pre_depth - 1, 0)
            self._emit("\n```")
            self._newline(2)
        elif tag == "code" and not self._pre_depth:
            self._emit("`")
        elif tag in ("strong", "b"):
            self._emit("**")
        elif tag in ("em", "i"):
            self._emit("*")
        elif tag == "a" and self._link_stack:
            href, start = self._link_stack.pop()
            text = "".join(self.parts[start:]).strip()
            del self.parts[start:]
            if text and href and not href.startswith(("#", "javascript:", "mailto:")):
                absolute = urljoin(self.base_url, href)
                if absolute.startswith(("http://", "https://")):
                    self._emit(f"[{text}]({absolute})")
                    return
            self._emit(text)
        elif tag in _BLOCK_TAGS:
            self._newline(2)

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._skip_depth:
            return
        if self._pre_depth:
            self._emit(data)
            return
        collapsed = re.sub(r"\s+", " ", data)
        if collapsed.strip():
            self._emit(collapsed)
        elif collapsed and self.parts and not self.parts[-1].endswith((" ", "\n")):
            self._emit(" ")

    # -- result
    @property
    def title(self) -> str:
        return re.sub(r"\s+", " ", "".join(self.title_parts)).strip()

    def markdown(self) -> str:
        text = "".join(self.parts)
        lines: list[str] = []
        in_code = False
        for raw_line in text.split("\n"):
            stripped = raw_line.strip()
            if stripped.startswith("```"):
                in_code = not in_code
                lines.append(stripped)
                continue
            if in_code:
                lines.append(raw_line.rstrip())
                continue
            # Keep the indentation of nested list items, normalise everything else.
            indent = len(raw_line) - len(raw_line.lstrip(" ")) if stripped.startswith("- ") else 0
            stripped = re.sub(r"^\|\s*", "", stripped)  # leading table cell separator
            lines.append(" " * indent + re.sub(r" {2,}", " ", stripped))
        result = "\n".join(lines)
        return re.sub(r"\n{3,}", "\n\n", result).strip()


def html_to_markdown(html: str, base_url: str) -> tuple[str, str]:
    """Convert HTML into (title, markdown)."""
    parser = _MarkdownExtractor(base_url)
    parser.feed(html)
    parser.close()
    return parser.title, parser.markdown()


def _plain_text_to_markdown(text: str) -> str:
    text = unescape(text).replace("\r\n", "\n")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# --------------------------------------------------------------------------- MCP registration
def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="fetch_clean_markdown",
        description=(
            "Fetch a public web page (http/https) and return its main readable content as clean "
            f"Markdown with headings, lists and links. Costs {CREDIT_COST} credit per successful call."
        ),
    )
    async def fetch_clean_markdown(url: str) -> str:
        user = get_current_user()
        if not user.has_skill(SLUG):
            raise ToolError(f"The '{SLUG}' skill is not enabled for your account.")

        url = url.strip()
        if "://" not in url:
            url = "https://" + url

        final_url, content_type, body = await _fetch(url)
        if content_type == "text/plain":
            title, markdown = "", _plain_text_to_markdown(body)
        else:
            title, markdown = html_to_markdown(body, final_url)
        if not markdown:
            raise ToolError("The page has no readable text content.")

        truncated = len(markdown) > MAX_OUTPUT_CHARS
        if truncated:
            markdown = markdown[:MAX_OUTPUT_CHARS].rsplit("\n", 1)[0]

        try:
            remaining = await deduct_credits(user.user_id, CREDIT_COST, SLUG)
        except Exception as exc:
            raise ToolError(getattr(exc, "message", None) or "Could not charge credits for this call.") from exc

        header = f"# {title}\n\n" if title else ""
        footer = "\n\n_[Content truncated]_" if truncated else ""
        return (
            f"{header}Source: {final_url}\n\n{markdown}{footer}\n\n"
            f"---\n_{CREDIT_COST} credit used, {remaining} remaining._"
        )
