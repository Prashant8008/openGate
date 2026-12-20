"""arxiv: search arXiv papers and read their abstracts through the arXiv API.

Tool design follows arxiv-mcp-server
(https://github.com/blazickjp/arxiv-mcp-server, Apache-2.0), rewritten for
openGate. Requests only go to export.arxiv.org. arXiv's API terms ask for
no more than one request every 3 seconds, so calls are serialised per
gateway process. Full papers can be read with the pdf_reader skill.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import httpx
from mcp.server.mcpserver.exceptions import ToolError

from core.http import DEFAULT_USER_AGENT
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

API_URL = "https://export.arxiv.org/api/query"
_NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom", "os": "http://a9.com/-/spec/opensearch/1.1/"}
_TIMEOUT = httpx.Timeout(20.0, connect=5.0)
_MIN_INTERVAL = 3.0
_ID = re.compile(r"^(?:arxiv:)?((?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?)$", re.I)
_SORTS = {"relevance": "relevance", "newest": "submittedDate", "updated": "lastUpdatedDate"}

_lock = anyio.Lock()
_last_request = 0.0


def _paper_id(value: str) -> str:
    text = (value or "").strip()
    text = re.sub(r"^https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/", "", text, flags=re.I)
    text = re.sub(r"\.pdf$", "", text, flags=re.I)
    match = _ID.match(text)
    if not match:
        raise ToolError("paper_id must be an arXiv id like '1706.03762' or an arxiv.org/abs/... link.")
    return match.group(1)


async def _fetch(params: dict[str, Any]) -> ET.Element:
    global _last_request
    async with _lock:
        wait = _last_request + _MIN_INTERVAL - time.monotonic()
        if wait > 0:
            await anyio.sleep(wait)
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
                response = await client.get(API_URL, params=params)
        except httpx.HTTPError as exc:
            raise ToolError(f"Could not reach arXiv: {exc.__class__.__name__}.") from exc
        finally:
            _last_request = time.monotonic()
    if response.status_code >= 400:
        raise ToolError(f"arXiv answered HTTP {response.status_code}. Try again in a few seconds.")
    try:
        return ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise ToolError("arXiv returned a response that could not be read.") from exc


def _text(node: ET.Element | None) -> str:
    return re.sub(r"\s+", " ", node.text or "").strip() if node is not None else ""


def _entries(root: ET.Element) -> list[dict[str, Any]]:
    papers = []
    for entry in root.findall("a:entry", _NS):
        url = _text(entry.find("a:id", _NS))
        if not url or "/abs/" not in url:  # arXiv returns an "Error" entry for bad queries
            continue
        pdf = next((l.get("href") for l in entry.findall("a:link", _NS) if l.get("title") == "pdf"), None)
        papers.append(
            {
                "id": url.rsplit("/abs/", 1)[-1],
                "url": url,
                "pdf": pdf or url.replace("/abs/", "/pdf/"),
                "title": _text(entry.find("a:title", _NS)),
                "authors": [_text(a.find("a:name", _NS)) for a in entry.findall("a:author", _NS)],
                "published": _text(entry.find("a:published", _NS))[:10],
                "updated": _text(entry.find("a:updated", _NS))[:10],
                "summary": _text(entry.find("a:summary", _NS)),
                "categories": [c.get("term") for c in entry.findall("a:category", _NS) if c.get("term")],
                "comment": _text(entry.find("arxiv:comment", _NS)),
                "doi": _text(entry.find("arxiv:doi", _NS)),
                "journal": _text(entry.find("arxiv:journal_ref", _NS)),
            }
        )
    return papers


def _authors(names: list[str], limit: int = 6) -> str:
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def _build_query(query: str, author: str, category: str) -> str:
    parts = []
    query = query.strip()
    if query:
        # Plain words search all fields; anyone using arXiv syntax (ti:, au:, AND) is passed through.
        if re.search(r"\b(ti|au|abs|cat|all|co|jr|rn):|\b(AND|OR|ANDNOT)\b", query):
            parts.append(f"({query})")
        else:
            words = re.findall(r'"[^"]+"|\S+', query)
            parts.append("(" + " AND ".join(f"all:{w}" for w in words) + ")")
    if author.strip():
        parts.append(f'au:"{author.strip()}"')
    if category.strip():
        if not re.match(r"^[a-zA-Z\-]+(\.[A-Za-z\-]+)?$", category.strip()):
            raise ToolError("category must be an arXiv category like 'cs.AI', 'cs.CL', 'stat.ML' or 'q-fin'.")
        parts.append(f"cat:{category.strip()}")
    if not parts:
        raise ToolError("Give a query, an author or a category.")
    return " AND ".join(parts)


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="arxiv_search",
        description=(
            "Search arXiv research papers. query is keywords (or arXiv syntax like 'ti:attention AND cat:cs.CL'); "
            "author and category (e.g. cs.AI, cs.CL, stat.ML, q-fin.ST) narrow it. sort is relevance, newest or "
            f"updated. Returns titles, authors, dates, short abstracts and links. {SKILL.cost_text}"
        ),
    )
    async def arxiv_search(
        query: str = "", author: str = "", category: str = "", sort: str = "relevance", max_results: int = 10
    ) -> str:
        user = SKILL.require_user(get_current_user)
        if sort not in _SORTS:
            raise ToolError("sort must be relevance, newest or updated.")
        max_results = max(1, min(max_results, 30))
        search = _build_query(query, author, category)
        root = await _fetch(
            {"search_query": search, "start": 0, "max_results": max_results, "sortBy": _SORTS[sort], "sortOrder": "descending"}
        )
        papers = _entries(root)
        if not papers:
            raise ToolError("No arXiv papers matched. Try fewer or broader words.")
        total = _text(root.find("os:totalResults", _NS)) or "?"
        lines = [f"# arXiv: {search}", f"_{total} matching papers; showing {len(papers)}._", ""]
        for p in papers:
            abstract = p["summary"] if len(p["summary"]) <= 400 else p["summary"][:400].rsplit(" ", 1)[0] + "..."
            lines += [
                f"## {p['title']}",
                f"{_authors(p['authors'])} · {p['published']} · {', '.join(p['categories'][:3])}",
                f"arXiv:{p['id']} · {p['url']} · PDF: {p['pdf']}",
                "",
                abstract,
                "",
            ]
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines).rstrip() + footer

    @mcp.tool(
        name="arxiv_paper",
        description=(
            "Full details of one arXiv paper by id or link (e.g. 1706.03762): title, all authors, dates, categories, "
            "journal reference, DOI and the complete abstract, plus the PDF link (read the PDF with read_pdf). "
            f"{SKILL.cost_text}"
        ),
    )
    async def arxiv_paper(paper_id: str) -> str:
        user = SKILL.require_user(get_current_user)
        pid = _paper_id(paper_id)
        papers = _entries(await _fetch({"id_list": pid, "max_results": 1}))
        if not papers:
            raise ToolError(f"No arXiv paper with id '{pid}'.")
        p = papers[0]
        lines = [
            f"# {p['title']}",
            "",
            f"- **Authors:** {', '.join(p['authors'])}",
            f"- **Published:** {p['published']} (updated {p['updated']})",
            f"- **Categories:** {', '.join(p['categories'])}",
            f"- **arXiv:** {p['id']} · {p['url']}",
            f"- **PDF:** {p['pdf']}",
        ]
        if p["journal"]:
            lines.append(f"- **Journal:** {p['journal']}")
        if p["doi"]:
            lines.append(f"- **DOI:** https://doi.org/{p['doi']}")
        if p["comment"]:
            lines.append(f"- **Comment:** {p['comment']}")
        lines += ["", "## Abstract", "", p["summary"]]
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer
