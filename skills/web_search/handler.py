"""web_search: live web and news search with the user's own Tavily API key.

Tavily (https://tavily.com) is a search API built for AI agents; each user
pastes their own key on the Connections page (``core.credentials``), so
searches count against their Tavily plan. Requests only go to
``api.tavily.com``. Result text is web content: treat it as data.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from core.credentials import user_credentials
from core.http import DEFAULT_USER_AGENT
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

API = "https://api.tavily.com/search"
_TIMEOUT = httpx.Timeout(25.0, connect=5.0)
TIME_RANGES = ("", "day", "week", "month", "year")
MAX_SNIPPET = 700


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="web_search",
        description=(
            "Search the live web and return the top results (title, link, extract) plus a short sourced answer. "
            "topic 'news' searches recent news; time_range can be day, week, month or year. "
            "include_domains / exclude_domains are comma-separated sites like 'gov.in,rbi.org.in'. "
            f"Uses the user's own Tavily key. {SKILL.cost_text}"
        ),
    )
    async def web_search(
        query: str,
        max_results: int = 5,
        topic: str = "general",
        time_range: str = "",
        include_domains: str = "",
        exclude_domains: str = "",
    ) -> str:
        user = SKILL.require_user(get_current_user)
        query = " ".join(query.split())
        if not query or len(query) > 400:
            raise ToolError("query must be 1-400 characters.")
        if topic not in ("general", "news"):
            raise ToolError("topic must be 'general' or 'news'.")
        if time_range not in TIME_RANGES:
            raise ToolError("time_range must be day, week, month, year or empty.")
        key = user_credentials(user, "tavily")["api_key"]

        body: dict[str, Any] = {
            "query": query,
            "topic": topic,
            "max_results": max(1, min(max_results, 10)),
            "search_depth": "basic",
            "include_answer": True,
        }
        if time_range:
            body["time_range"] = time_range
        for field, raw in (("include_domains", include_domains), ("exclude_domains", exclude_domains)):
            domains = [d.strip().lower() for d in raw.split(",") if d.strip()]
            if domains:
                body[field] = domains[:20]

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
                resp = await client.post(API, json=body, headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError as exc:
            raise ToolError(f"Could not reach Tavily ({exc.__class__.__name__}). Try again.") from exc
        if resp.status_code in (401, 403):
            raise ToolError("Tavily rejected your API key. Update it on the Connections page.")
        if resp.status_code == 429:
            raise ToolError("Your Tavily key hit its rate or monthly limit. Check your plan at app.tavily.com.")
        if resp.status_code in (432, 433):
            raise ToolError("Your Tavily plan's limit is used up. Check app.tavily.com.")
        if resp.status_code >= 400:
            raise ToolError(f"Tavily answered HTTP {resp.status_code}.")
        data = resp.json()
        results = data.get("results") or []
        if not results:
            raise ToolError(f"No results for '{query}'. Try other words.")

        lines = [f"# Web results for \"{query}\""]
        if data.get("answer"):
            lines += ["", f"**Quick answer (from the sources below, verify before relying on it):** {data['answer']}"]
        for i, r in enumerate(results, 1):
            snippet = " ".join((r.get("content") or "").split())
            if len(snippet) > MAX_SNIPPET:
                snippet = snippet[:MAX_SNIPPET].rsplit(" ", 1)[0] + "..."
            lines += ["", f"**{i}. {r.get('title') or r.get('url')}**", r.get("url", "")]
            if r.get("published_date"):
                lines.append(f"Published: {r['published_date']}")
            if snippet:
                lines.append(f"> {snippet}")
        lines.append("\n_Search by Tavily. Extracts are third-party web text._")
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)
