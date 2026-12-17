"""data_tools: CSV <-> JSON conversion and simple JSON path queries.

Pure computation on the input text (no network). Free (credit_cost 0), but the
call is still logged through deduct_credits so usage shows in execution_logs.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

MAX_INPUT_CHARS = 1_000_000
MAX_OUTPUT_CHARS = 200_000
_PATH_TOKEN = re.compile(r"\.?([A-Za-z_][\w-]*)|\[(\*|-?\d+)\]|\[\"([^\"]+)\"\]")


def _check_size(text: str, name: str) -> None:
    if len(text) > MAX_INPUT_CHARS:
        raise ToolError(f"{name} is larger than {MAX_INPUT_CHARS:,} characters.")


def _load_json(text: str) -> Any:
    _check_size(text, "json_text")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ToolError(f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}.") from exc


def _cap(text: str) -> str:
    if len(text) > MAX_OUTPUT_CHARS:
        raise ToolError(f"The result is larger than {MAX_OUTPUT_CHARS:,} characters; narrow the input or path.")
    return text


def _parse_path(path: str) -> list[str | int]:
    path = path.strip()
    if path in ("", "$", "."):
        return []
    if path.startswith("$"):
        path = path[1:]
    tokens: list[str | int] = []
    pos = 0
    while pos < len(path):
        match = _PATH_TOKEN.match(path, pos)
        if not match or match.end() == pos:
            raise ToolError(f"Can't parse the path near '{path[pos:]}'. Use forms like a.b[0].c, items[*].name or [\"key with spaces\"].")
        key, index, quoted = match.groups()
        if key is not None:
            tokens.append(key)
        elif quoted is not None:
            tokens.append(quoted)
        elif index == "*":
            tokens.append("*")
        else:
            tokens.append(int(index))
        pos = match.end()
    return tokens


def _apply(value: Any, tokens: list[str | int]) -> Any:
    if not tokens:
        return value
    head, rest = tokens[0], tokens[1:]
    if head == "*":
        if isinstance(value, list):
            return [_apply(item, rest) for item in value]
        if isinstance(value, dict):
            return [_apply(item, rest) for item in value.values()]
        raise ToolError("[*] can only be used on a list or object.")
    if isinstance(head, int):
        if not isinstance(value, list):
            raise ToolError(f"[{head}] needs a list, found {type(value).__name__}.")
        try:
            return _apply(value[head], rest)
        except IndexError as exc:
            raise ToolError(f"Index {head} is out of range (list has {len(value)} items).") from exc
    if not isinstance(value, dict):
        raise ToolError(f"'{head}' needs an object, found {type(value).__name__}.")
    if head not in value:
        keys = ", ".join(list(value)[:20])
        raise ToolError(f"Key '{head}' not found. Available keys: {keys}.")
    return _apply(value[head], rest)


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="csv_to_json",
        description=(
            "Convert CSV text (first row = headers) into a JSON array of objects. "
            "delimiter defaults to ',' (use '\\t' for TSV, ';' for European CSV). "
            f"{SKILL.cost_text}"
        ),
    )
    async def csv_to_json(csv_text: str, delimiter: str = ",") -> str:
        user = SKILL.require_user(get_current_user)
        _check_size(csv_text, "csv_text")
        if delimiter in ("\\t", "tab"):
            delimiter = "\t"
        if len(delimiter) != 1:
            raise ToolError("delimiter must be a single character.")

        reader = csv.DictReader(io.StringIO(csv_text.strip("﻿")), delimiter=delimiter)
        if not reader.fieldnames:
            raise ToolError("The CSV has no header row.")
        try:
            rows = [
                {(k if k is not None else "_extra"): v for k, v in row.items()}
                for row in reader
            ]
        except csv.Error as exc:
            raise ToolError(f"Invalid CSV: {exc}.") from exc

        result = _cap(json.dumps(rows, ensure_ascii=False, indent=2))
        footer = await SKILL.charge(deduct_credits, user)
        return f"{len(rows)} rows, columns: {', '.join(reader.fieldnames)}\n\n```json\n{result}\n```{footer}"

    @mcp.tool(
        name="json_to_csv",
        description=(
            "Convert a JSON array of objects into CSV text. Columns are the union of all keys "
            f"(in first-seen order); nested values are written as JSON. {SKILL.cost_text}"
        ),
    )
    async def json_to_csv(json_text: str) -> str:
        user = SKILL.require_user(get_current_user)
        data = _load_json(json_text)
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise ToolError("json_text must be an array of objects (or a single object).")

        columns: list[str] = []
        for row in data:
            for key in row:
                if key not in columns:
                    columns.append(key)

        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in data:
            writer.writerow(
                {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in row.items()}
            )
        result = _cap(out.getvalue())
        footer = await SKILL.charge(deduct_credits, user)
        return f"{len(data)} rows, {len(columns)} columns\n\n```csv\n{result}```{footer}"

    @mcp.tool(
        name="json_query",
        description=(
            "Extract a value from JSON with a simple path: a.b.c, items[0].name, items[-1], "
            f"items[*].price (all items), [\"key with spaces\"]. Empty path returns the whole document. {SKILL.cost_text}"
        ),
    )
    async def json_query(json_text: str, path: str = "") -> str:
        user = SKILL.require_user(get_current_user)
        data = _load_json(json_text)
        value = _apply(data, _parse_path(path))
        result = _cap(json.dumps(value, ensure_ascii=False, indent=2))
        footer = await SKILL.charge(deduct_credits, user)
        return f"```json\n{result}\n```{footer}"
