"""dictionary: word definitions from Wiktionary (English Wiktionary REST API).

Requests only go to en.wiktionary.org with the word URL-encoded in the path,
so no SSRF guard is needed. Wiktionary content is CC BY-SA; the output links
the source page for attribution.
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

API = "https://en.wiktionary.org/api/rest_v1/page/definition/"
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
_LANGUAGE = re.compile(r"^[a-z]{2,3}$")


def _plain(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", html or ""))).strip()


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="define_word",
        description=(
            "Look up a word or short phrase in Wiktionary: meanings grouped by part of speech, with example "
            "sentences. language is the word's language code (en, hi, fr, de, es...); definitions are written in "
            f"English. {SKILL.cost_text}"
        ),
    )
    async def define_word(word: str, language: str = "en", max_definitions: int = 8) -> str:
        user = SKILL.require_user(get_current_user)
        word = (word or "").strip()
        if not word or len(word) > 100:
            raise ToolError("word must be 1 to 100 characters.")
        language = (language or "en").strip().lower()
        if not _LANGUAGE.match(language):
            raise ToolError("language must be a 2-3 letter code such as 'en' or 'hi'.")
        max_definitions = max(1, min(max_definitions, 30))

        async def lookup(term: str) -> httpx.Response:
            try:
                async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
                    return await client.get(API + quote(term.replace(" ", "_"), safe=""))
            except httpx.HTTPError as exc:
                raise ToolError(f"Could not reach Wiktionary: {exc.__class__.__name__}.") from exc

        response = await lookup(word)
        if response.status_code == 404 and word != word.lower():
            response = await lookup(word.lower())
        if response.status_code == 404:
            raise ToolError(f"Wiktionary has no entry for '{word}'. Check the spelling.")
        if response.status_code >= 400:
            raise ToolError(f"Wiktionary answered HTTP {response.status_code}.")
        data: dict[str, list[dict[str, Any]]] = response.json()

        entries = data.get(language)
        note = ""
        if not entries:
            available = sorted(data)
            if not available:
                raise ToolError(f"Wiktionary has no definitions for '{word}'.")
            entries = data[available[0]]
            note = f"_No {language} entry; showing {entries[0].get('language', available[0])}. Also in: {', '.join(available)}._"

        lines = [f"# {word}", ""]
        if note:
            lines += [note, ""]
        shown = 0
        for entry in entries:
            if shown >= max_definitions:
                break
            defs = [d for d in entry.get("definitions", []) if _plain(d.get("definition", ""))]
            if not defs:
                continue
            lines.append(f"## {entry.get('partOfSpeech', 'Meaning')} ({entry.get('language', language)})")
            for n, d in enumerate(defs, 1):
                if shown >= max_definitions:
                    break
                lines.append(f"{n}. {_plain(d['definition'])}")
                for example in (d.get("examples") or [])[:1]:
                    lines.append(f"   _e.g. {_plain(example)}_")
                shown += 1
            lines.append("")
        if not shown:
            raise ToolError(f"Wiktionary has no definitions for '{word}'.")
        lines.append(f"Source: https://en.wiktionary.org/wiki/{quote(word.replace(' ', '_'))} (CC BY-SA)")
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer
