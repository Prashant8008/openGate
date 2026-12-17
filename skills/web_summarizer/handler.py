"""web_summarizer: fetch a public web page and return clean, readable Markdown.

Safety: downloads go through ``core.http.safe_fetch`` (public IPs only, every
redirect hop re-checked, size-capped). Credits are charged only after the page
was fetched and converted.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from core.html import html_to_markdown, plain_text_to_markdown
from core.http import normalize_url, safe_fetch
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

MAX_DOWNLOAD_BYTES = 3 * 1024 * 1024
MAX_OUTPUT_CHARS = 40_000
USER_AGENT = "openGate-WebSummarizer/1.0 (+https://github.com/Prashant8008/openGate)"
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")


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
            title, markdown = "", plain_text_to_markdown(body)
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
