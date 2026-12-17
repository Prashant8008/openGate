"""pdf_reader: download a public PDF and extract its text page by page.

Downloads go through ``core.http.safe_fetch`` (public IPs only, size-capped).
Parsing runs in a worker thread so it never blocks the event loop. Credits are
charged only after text was extracted.
"""

from __future__ import annotations

import io
import re
from collections.abc import Awaitable, Callable
from typing import Any

import anyio.to_thread
from mcp.server.mcpserver.exceptions import ToolError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from core.http import normalize_url, safe_fetch
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
MAX_PAGES_PER_CALL = 50
MAX_OUTPUT_CHARS = 60_000
PDF_CONTENT_TYPES = ("application/pdf", "application/x-pdf", "application/octet-stream", "binary/octet-stream")


def _extract(data: bytes, start_page: int, max_pages: int) -> tuple[int, list[tuple[int, str]], dict[str, str]]:
    """Return (total_pages, [(page_number, text)], metadata)."""
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ToolError("The PDF is password-protected.")
        total = len(reader.pages)
    except PdfReadError as exc:
        raise ToolError(f"The file could not be read as a PDF ({exc}).") from exc

    if start_page > total:
        raise ToolError(f"start_page {start_page} is past the end of the document ({total} pages).")

    pages: list[tuple[int, str]] = []
    for number in range(start_page, min(total, start_page + max_pages - 1) + 1):
        try:
            text = reader.pages[number - 1].extract_text() or ""
        except Exception:  # one broken page should not lose the rest
            text = "[This page could not be read.]"
        text = re.sub(r"[ \t]+\n", "\n", text)
        pages.append((number, re.sub(r"\n{3,}", "\n\n", text).strip()))

    meta: dict[str, str] = {}
    try:
        info = reader.metadata or {}
        for key, label in (("/Title", "Title"), ("/Author", "Author")):
            value = info.get(key)
            if value and str(value).strip():
                meta[label] = str(value).strip()
    except Exception:
        pass
    return total, pages, meta


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="read_pdf",
        description=(
            "Download a public PDF from an http/https URL and return its text, page by page. "
            f"Reads up to {MAX_PAGES_PER_CALL} pages per call; use start_page to continue a long document. "
            f"{SKILL.cost_text}"
        ),
    )
    async def read_pdf(url: str, start_page: int = 1, max_pages: int = 20) -> str:
        user = SKILL.require_user(get_current_user)
        if start_page < 1:
            raise ToolError("start_page must be 1 or more.")
        max_pages = max(1, min(max_pages, MAX_PAGES_PER_CALL))

        result = await safe_fetch(
            normalize_url(url),
            allowed_content_types=PDF_CONTENT_TYPES,
            max_bytes=MAX_DOWNLOAD_BYTES,
            accept="application/pdf,*/*;q=0.5",
        )
        if not result.body.lstrip()[:5].startswith(b"%PDF"):
            raise ToolError("That URL did not return a PDF file.")

        total, pages, meta = await anyio.to_thread.run_sync(
            _extract, result.body, start_page, max_pages, abandon_on_cancel=True
        )
        if not any(text for _, text in pages):
            raise ToolError("No text found on these pages (the PDF may be scanned images without a text layer).")

        parts: list[str] = []
        size = 0
        last_page = start_page - 1
        for number, text in pages:
            chunk = f"## Page {number}\n\n{text or '_[no text]_'}\n\n"
            if size + len(chunk) > MAX_OUTPUT_CHARS and parts:
                break
            parts.append(chunk)
            size += len(chunk)
            last_page = number

        header = [f"# {meta.get('Title') or 'PDF document'}", f"Source: {result.url}"]
        if meta.get("Author"):
            header.append(f"Author: {meta['Author']}")
        header.append(f"Pages {start_page}-{last_page} of {total}.")
        if last_page < total:
            header.append(f"_More pages remain: call again with start_page={last_page + 1}._")

        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(header) + "\n\n" + "".join(parts).rstrip() + footer
