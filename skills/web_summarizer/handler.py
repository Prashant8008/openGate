"""web_summarizer: fetch a public web page and return clean, readable Markdown.

Safety: downloads go through ``core.http.safe_fetch`` (public IPs only, every
redirect hop re-checked, size-capped). Credits are charged only after the page
was fetched and converted.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

from mcp.server.mcpserver.exceptions import ToolError

from core.http import normalize_url, safe_fetch
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

MAX_DOWNLOAD_BYTES = 3 * 1024 * 1024
MAX_OUTPUT_CHARS = 40_000
USER_AGENT = "openGate-WebSummarizer/1.0 (+https://github.com/Prashant8008/openGate)"
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")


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
            f"Markdown with headings, lists and links. {SKILL.cost_text}"
        ),
    )
    async def fetch_clean_markdown(url: str) -> str:
        user = SKILL.require_user(get_current_user)

        page = await safe_fetch(
            normalize_url(url),
            allowed_content_types=ALLOWED_CONTENT_TYPES,
            max_bytes=MAX_DOWNLOAD_BYTES,
            accept="text/html,application/xhtml+xml,text/plain;q=0.8",
            user_agent=USER_AGENT,
        )
        body = page.text()
        if page.content_type == "text/plain":
            title, markdown = "", _plain_text_to_markdown(body)
        else:
            title, markdown = html_to_markdown(body, page.url)
        if not markdown:
            raise ToolError("The page has no readable text content.")

        truncated = len(markdown) > MAX_OUTPUT_CHARS
        if truncated:
            markdown = markdown[:MAX_OUTPUT_CHARS].rsplit("\n", 1)[0]

        footer = await SKILL.charge(deduct_credits, user)
        header = f"# {title}\n\n" if title else ""
        note = "\n\n_[Content truncated]_" if truncated else ""
        return f"{header}Source: {page.url}\n\n{markdown}{note}{footer}"
