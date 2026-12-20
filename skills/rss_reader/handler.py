"""rss_reader: read RSS 2.0, RSS 1.0 (RDF) and Atom feeds.

Feeds are user-supplied URLs, so they are downloaded with ``core.http.safe_fetch``
(public hosts only, redirects re-checked, size cap). If the URL is a web page,
the feed it advertises with <link rel="alternate"> is used instead. XML with
entity declarations is refused (no entity-expansion tricks).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from email.utils import parsedate_to_datetime
from datetime import datetime
from html import unescape
from typing import Any
from urllib.parse import urljoin

from mcp.server.mcpserver.exceptions import ToolError

from core.http import normalize_url, safe_fetch
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

MAX_FEED_BYTES = 4 * 1024 * 1024
_TYPES = ("application/rss", "application/atom", "application/rdf", "application/xml", "text/xml", "text/html",
          "application/xhtml", "text/plain", "application/octet-stream")
_ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.9, text/html;q=0.5, */*;q=0.1"
_FEED_LINK = re.compile(r"<link\b[^>]*>", re.I)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _child(node: ET.Element, *names: str) -> ET.Element | None:
    for child in node:
        if _local(child.tag) in names:
            return child
    return None


def _child_text(node: ET.Element, *names: str) -> str:
    for name in names:
        child = _child(node, name)
        if child is not None:
            text = "".join(child.itertext()).strip()
            if text:
                return text
    return ""


def _clean(html: str, limit: int) -> str:
    text = unescape(re.sub(r"<[^>]+>", " ", html or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."


def _date(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    try:
        return parsedate_to_datetime(value).strftime("%d %b %Y %H:%M %Z").strip()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%d %b %Y %H:%M %Z").strip()
    except ValueError:
        return value[:40]


def _discover(html: str, base: str) -> str | None:
    for tag in _FEED_LINK.findall(html[:500_000]):
        attrs = dict((k.lower(), v) for k, v in re.findall(r'([\w-]+)\s*=\s*["\']([^"\']*)["\']', tag))
        if "alternate" in attrs.get("rel", "").lower() and re.search(r"(rss|atom)\+xml", attrs.get("type", ""), re.I):
            if attrs.get("href"):
                return urljoin(base, unescape(attrs["href"]))
    return None


def _parse(body: bytes) -> tuple[dict[str, str], list[dict[str, str]]]:
    if b"<!ENTITY" in body[:20_000].upper():
        raise ToolError("This feed uses XML entity declarations, which are not allowed.")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise ToolError("This doesn't look like a valid RSS or Atom feed.") from exc

    kind = _local(root.tag)
    if kind == "feed":  # Atom
        channel, entries = root, [e for e in root if _local(e.tag) == "entry"]
    elif kind in ("rss", "rdf"):
        channel = _child(root, "channel")
        if channel is None:
            raise ToolError("The RSS feed has no channel.")
        holder = channel if kind == "rss" else root  # RSS 1.0 puts items beside the channel
        entries = [e for e in holder if _local(e.tag) == "item"]
    else:
        raise ToolError("This doesn't look like an RSS or Atom feed.")

    def link_of(node: ET.Element) -> str:
        for child in node:
            if _local(child.tag) == "link":
                href = child.get("href")
                if href and child.get("rel", "alternate") == "alternate":
                    return href.strip()
                if not href and (child.text or "").strip():
                    return child.text.strip()
        guid = _child_text(node, "guid", "id")
        return guid if guid.startswith("http") else ""

    feed = {
        "title": _clean(_child_text(channel, "title"), 200),
        "description": _clean(_child_text(channel, "description", "subtitle"), 300),
        "link": link_of(channel),
    }
    items = []
    for entry in entries:
        items.append(
            {
                "title": _clean(_child_text(entry, "title"), 300) or "(untitled)",
                "link": link_of(entry),
                "date": _date(_child_text(entry, "pubdate", "published", "updated", "date")),
                "author": _clean(_child_text(entry, "creator", "author"), 100),
                "summary": _child_text(entry, "description", "summary", "encoded", "content"),
            }
        )
    return feed, items


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="read_feed",
        description=(
            "Read the latest items of an RSS or Atom feed: title, date, author, link and a short summary. url can "
            "be the feed itself or a website/blog homepage that advertises a feed. limit is 1-50; summary_chars "
            f"(0-2000) controls how much of each item's text is included. {SKILL.cost_text}"
        ),
    )
    async def read_feed(url: str, limit: int = 15, summary_chars: int = 300) -> str:
        user = SKILL.require_user(get_current_user)
        limit = max(1, min(limit, 50))
        summary_chars = max(0, min(summary_chars, 2000))
        target = normalize_url(url)

        result = await safe_fetch(target, allowed_content_types=_TYPES, max_bytes=MAX_FEED_BYTES, accept=_ACCEPT)
        head = result.body[:2000].lstrip().lower()
        if "html" in result.content_type or head.startswith(b"<!doctype html") or head.startswith(b"<html"):
            feed_url = _discover(result.text(), result.url)
            if not feed_url:
                raise ToolError("That page doesn't advertise an RSS or Atom feed. Try the site's /feed or /rss URL.")
            result = await safe_fetch(feed_url, allowed_content_types=_TYPES, max_bytes=MAX_FEED_BYTES, accept=_ACCEPT)

        feed, items = _parse(result.body)
        if not items:
            raise ToolError("The feed has no items.")
        lines = [f"# {feed['title'] or 'Feed'}", f"Feed: {result.url}"]
        if feed["link"]:
            lines.append(f"Site: {feed['link']}")
        if feed["description"]:
            lines += ["", feed["description"]]
        lines += ["", f"_{len(items)} items; showing {min(limit, len(items))}._", ""]
        for n, item in enumerate(items[:limit], 1):
            meta = " · ".join(x for x in (item["date"], item["author"]) if x)
            lines.append(f"{n}. **{item['title']}**" + (f" ({meta})" if meta else ""))
            if item["link"]:
                lines.append(f"   {item['link']}")
            if summary_chars and item["summary"]:
                summary = _clean(item["summary"], summary_chars)
                if summary and summary != item["title"]:
                    lines.append(f"   {summary}")
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer
