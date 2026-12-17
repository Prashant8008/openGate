"""wikipedia: search Wikipedia and read articles through the MediaWiki Action API.

Requests only go to ``<lang>.wikipedia.org`` (the language code is validated),
so no SSRF guard is needed.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from html import unescape
from typing import Any
from urllib.parse import quote

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from core.http import DEFAULT_USER_AGENT
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

MAX_OUTPUT_CHARS = 60_000
_LANGUAGE = re.compile(r"^[a-z]{2,3}(-[a-z]{2,8})?$")
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


def _check_language(language: str) -> str:
    language = language.strip().lower() or "en"
    if not _LANGUAGE.match(language):
        raise ToolError("language must be a Wikipedia language code such as 'en', 'hi' or 'de'.")
    return language


async def _query(language: str, params: dict[str, Any]) -> dict[str, Any]:
    url = f"https://{language}.wikipedia.org/w/api.php"
    params = {"format": "json", "formatversion": "2", **params}
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            response = await client.get(url, params=params)
    except httpx.ConnectError as exc:
        raise ToolError(f"Could not reach {language}.wikipedia.org (is the language code right?).") from exc
    except httpx.HTTPError as exc:
        raise ToolError(f"Wikipedia request failed: {exc.__class__.__name__}.") from exc
    if response.status_code >= 400:
        raise ToolError(f"Wikipedia answered HTTP {response.status_code}.")
    data = response.json()
    if "error" in data:
        raise ToolError(f"Wikipedia error: {data['error'].get('info', 'unknown')}")
    return data


def _article_url(language: str, title: str) -> str:
    return f"https://{language}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="wikipedia_search",
        description=(
            "Search Wikipedia and return matching article titles with short snippets. "
            f"language is a Wikipedia code like 'en' or 'hi'. {SKILL.cost_text}"
        ),
    )
    async def wikipedia_search(query: str, language: str = "en", limit: int = 5) -> str:
        user = SKILL.require_user(get_current_user)
        language = _check_language(language)
        query = query.strip()
        if not query:
            raise ToolError("query must not be empty.")
        limit = max(1, min(limit, 20))

        data = await _query(language, {"action": "query", "list": "search", "srsearch": query, "srlimit": limit})
        results = data.get("query", {}).get("search", [])
        if not results:
            raise ToolError(f"No Wikipedia articles found for '{query}'.")

        lines = [f"# Wikipedia search: {query}", ""]
        for item in results:
            snippet = unescape(re.sub(r"<[^>]+>", "", item.get("snippet", ""))).strip()
            lines.append(f"- **{item['title']}** ({_article_url(language, item['title'])})")
            if snippet:
                lines.append(f"  {snippet}...")
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer

    @mcp.tool(
        name="wikipedia_article",
        description=(
            "Read a Wikipedia article as plain text by its exact title (use wikipedia_search to find it). "
            "By default returns only the introduction; set full=true for the whole article. "
            f"{SKILL.cost_text}"
        ),
    )
    async def wikipedia_article(title: str, language: str = "en", full: bool = False) -> str:
        user = SKILL.require_user(get_current_user)
        language = _check_language(language)
        title = title.strip()
        if not title:
            raise ToolError("title must not be empty.")

        params: dict[str, Any] = {
            "action": "query",
            "prop": "extracts",
            "explaintext": 1,
            "redirects": 1,
            "titles": title,
        }
        if not full:
            params["exintro"] = 1
        data = await _query(language, params)
        pages = data.get("query", {}).get("pages", [])
        page = pages[0] if pages else {}
        if not page or page.get("missing") or page.get("invalid"):
            raise ToolError(f"No Wikipedia article titled '{title}'. Try wikipedia_search first.")

        text = (page.get("extract") or "").strip()
        if not text:
            raise ToolError(f"The article '{page.get('title', title)}' has no text.")
        # Plain-text extracts mark headings as "== Heading ==": turn them into Markdown.
        text = re.sub(r"^(=+)\s*(.+?)\s*\1\s*$", lambda m: "#" * min(len(m.group(1)), 6) + " " + m.group(2), text, flags=re.M)
        text = re.sub(r"\n{3,}", "\n\n", text)

        truncated = len(text) > MAX_OUTPUT_CHARS
        if truncated:
            text = text[:MAX_OUTPUT_CHARS].rsplit("\n", 1)[0] + "\n\n_[Article truncated]_"

        real_title = page.get("title", title)
        footer = await SKILL.charge(deduct_credits, user)
        return f"# {real_title}\n\nSource: {_article_url(language, real_title)}\n\n{text}{footer}"
