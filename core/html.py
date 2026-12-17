"""HTML to readable Markdown (stdlib only), shared by skills that read web pages."""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin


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


def plain_text_to_markdown(text: str) -> str:
    text = unescape(text).replace("\r\n", "\n")
    return re.sub(r"\n{3,}", "\n\n", text).strip()
