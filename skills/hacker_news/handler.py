"""hacker_news: read Hacker News stories, search and discussions.

Tool design follows mcp-hn (https://github.com/erithwik/mcp-hn, MIT),
rewritten for openGate. Story lists come from the official HN Firebase API
(hacker-news.firebaseio.com); search and comment trees from the Algolia HN
API (hn.algolia.com). Only those two fixed hosts are called, and ids are
validated as integers, so no SSRF guard is needed.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from html import unescape
from typing import Any

import anyio
import httpx
from mcp.server.mcpserver.exceptions import ToolError

from core.http import DEFAULT_USER_AGENT
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

FIREBASE = "https://hacker-news.firebaseio.com/v0"
ALGOLIA = "https://hn.algolia.com/api/v1"
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_LISTS = {"top": "topstories", "new": "newstories", "best": "beststories", "ask": "askstories", "show": "showstories", "jobs": "jobstories"}
MAX_OUTPUT_CHARS = 40_000


async def _get(client: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None) -> Any:
    try:
        response = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not reach Hacker News: {exc.__class__.__name__}.") from exc
    if response.status_code == 404:
        return None
    if response.status_code >= 400:
        raise ToolError(f"Hacker News answered HTTP {response.status_code}.")
    return response.json()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT})


def _plain(html: str | None) -> str:
    text = re.sub(r"<p>", "\n\n", html or "")
    text = re.sub(r"<a [^>]*href=\"([^\"]+)\"[^>]*>.*?</a>", r"\1", text)
    return unescape(re.sub(r"<[^>]+>", "", text)).strip()


def _ago(ts: int | None) -> str:
    if not ts:
        return ""
    minutes = int((datetime.now(timezone.utc).timestamp() - ts) // 60)
    if minutes < 60:
        return f"{max(minutes, 1)}m ago"
    if minutes < 60 * 48:
        return f"{minutes // 60}h ago"
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d %b %Y")


def _story_line(n: int, s: dict[str, Any]) -> list[str]:
    hn_url = f"https://news.ycombinator.com/item?id={s['id']}"
    head = f"{n}. **{unescape(s.get('title') or '(untitled)')}**"
    meta = f"   {s.get('score', 0)} points · {s.get('by', '?')} · {_ago(s.get('time'))} · {s.get('descendants', 0)} comments · id {s['id']}"
    lines = [head, meta, f"   {s.get('url') or hn_url}"]
    if s.get("url"):
        lines.append(f"   Discussion: {hn_url}")
    return lines


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="hn_stories",
        description=(
            "Current Hacker News stories. kind is top (front page), new, best, ask (Ask HN), show (Show HN) or jobs. "
            f"Returns title, link, points, author, age, comment count and story id. {SKILL.cost_text}"
        ),
    )
    async def hn_stories(kind: str = "top", limit: int = 15) -> str:
        user = SKILL.require_user(get_current_user)
        kind = kind.strip().lower()
        if kind not in _LISTS:
            raise ToolError(f"kind must be one of: {', '.join(_LISTS)}.")
        limit = max(1, min(limit, 30))
        async with _client() as client:
            ids = (await _get(client, f"{FIREBASE}/{_LISTS[kind]}.json")) or []
            ids = ids[:limit]
            items: dict[int, Any] = {}

            async def load(item_id: int) -> None:
                items[item_id] = await _get(client, f"{FIREBASE}/item/{int(item_id)}.json")

            async with anyio.create_task_group() as tg:
                for item_id in ids:
                    tg.start_soon(load, item_id)
        stories = [items[i] for i in ids if items.get(i) and not items[i].get("deleted") and not items[i].get("dead")]
        if not stories:
            raise ToolError("Hacker News returned no stories right now; try again shortly.")
        lines = [f"# Hacker News: {kind} stories", ""]
        for n, story in enumerate(stories, 1):
            lines += _story_line(n, story)
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer

    @mcp.tool(
        name="hn_search",
        description=(
            "Full-text search of Hacker News. search_in is stories or comments; sort is relevance or newest; "
            "days limits results to the last N days (0 = any time). Useful for what developers say about a product, "
            f"company or technology. {SKILL.cost_text}"
        ),
    )
    async def hn_search(query: str, search_in: str = "stories", sort: str = "relevance", days: int = 0, limit: int = 10) -> str:
        user = SKILL.require_user(get_current_user)
        query = query.strip()
        if not query:
            raise ToolError("query must not be empty.")
        if search_in not in ("stories", "comments"):
            raise ToolError("search_in must be stories or comments.")
        if sort not in ("relevance", "newest"):
            raise ToolError("sort must be relevance or newest.")
        limit = max(1, min(limit, 30))
        params: dict[str, Any] = {"query": query, "tags": "story" if search_in == "stories" else "comment", "hitsPerPage": limit}
        if days > 0:
            since = int(datetime.now(timezone.utc).timestamp()) - min(days, 3650) * 86400
            params["numericFilters"] = f"created_at_i>{since}"
        endpoint = "search" if sort == "relevance" else "search_by_date"
        async with _client() as client:
            data = await _get(client, f"{ALGOLIA}/{endpoint}", params) or {}
        hits = data.get("hits", [])
        if not hits:
            raise ToolError(f"No Hacker News {search_in} matched '{query}'.")
        lines = [f"# Hacker News search: {query} ({search_in})", f"_{data.get('nbHits', len(hits))} matches._", ""]
        for n, h in enumerate(hits, 1):
            if search_in == "stories":
                lines += _story_line(
                    n,
                    {"id": h.get("objectID"), "title": h.get("title"), "url": h.get("url"), "score": h.get("points"),
                     "by": h.get("author"), "time": h.get("created_at_i"), "descendants": h.get("num_comments")},
                )
            else:
                text = re.sub(r"\s+", " ", _plain(h.get("comment_text")))
                text = text if len(text) <= 500 else text[:500].rsplit(" ", 1)[0] + "..."
                lines += [
                    f"{n}. **{h.get('author', '?')}** · {_ago(h.get('created_at_i'))} on \"{unescape(h.get('story_title') or '')}\"",
                    f"   {text}",
                    f"   https://news.ycombinator.com/item?id={h.get('objectID')}",
                ]
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer

    @mcp.tool(
        name="hn_discussion",
        description=(
            "Read one Hacker News story (or Ask HN post) with its comment thread, by story id or news.ycombinator.com "
            f"link. max_comments caps how many comments are shown (top-level first). {SKILL.cost_text}"
        ),
    )
    async def hn_discussion(story_id: str, max_comments: int = 40) -> str:
        user = SKILL.require_user(get_current_user)
        match = re.search(r"(\d{1,10})\s*$", story_id.strip())
        if not match:
            raise ToolError("story_id must be a number like 38792446 or a news.ycombinator.com/item?id=... link.")
        item_id = int(match.group(1))
        max_comments = max(0, min(max_comments, 200))
        async with _client() as client:
            item = await _get(client, f"{ALGOLIA}/items/{item_id}")
        if not item:
            raise ToolError(f"No Hacker News item with id {item_id}.")

        lines = [f"# {unescape(item.get('title') or '(comment)')}", ""]
        lines.append(f"{item.get('points') or 0} points · {item.get('author', '?')} · {_ago(item.get('created_at_i'))}")
        if item.get("url"):
            lines.append(f"Link: {item['url']}")
        lines.append(f"Discussion: https://news.ycombinator.com/item?id={item_id}")
        if item.get("text"):
            lines += ["", _plain(item["text"])]
        lines += ["", "## Comments", ""]

        shown = 0
        # Thread order (each reply under its parent), replies limited to 3 levels deep.
        ordered: list[tuple[dict[str, Any], int]] = []
        stack: list[tuple[dict[str, Any], int]] = [(c, 0) for c in reversed(item.get("children", []))]
        while stack and len(ordered) < max_comments:
            node, depth = stack.pop()
            if node.get("text"):
                ordered.append((node, depth))
            if depth < 3:
                stack += [(c, depth + 1) for c in reversed(node.get("children", []))]
        total_chars = sum(len(l) for l in lines)
        for node, depth in ordered:
            text = re.sub(r"\s+", " ", _plain(node["text"]))
            entry = f"{'  ' * depth}- **{node.get('author', '?')}**: {text}"
            if total_chars + len(entry) > MAX_OUTPUT_CHARS:
                lines.append("_[More comments omitted]_")
                break
            lines.append(entry)
            total_chars += len(entry)
            shown += 1
        if not shown:
            lines.append("_No comments yet._")
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer
