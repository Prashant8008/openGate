"""currency: convert money with the European Central Bank's reference rates.

Rates come from the Frankfurter API (https://frankfurter.dev, open source, MIT),
which republishes ECB data. Requests only go to that fixed host and currency
codes are validated, so no SSRF guard is needed. ECB rates are published once
per working day around 16:00 CET; weekends and holidays return the last rate.
"""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from core.http import DEFAULT_USER_AGENT
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

API = "https://api.frankfurter.dev/v1"
SOURCE = "Rates: European Central Bank reference rates via Frankfurter. Indicative only, not a bank's buy/sell rate."
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
_CODE = re.compile(r"^[A-Z]{3}$")
_currencies: tuple[float, dict[str, str]] = (0.0, {})


async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            resp = await client.get(f"{API}{path}", params=params)
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not reach the exchange-rate service ({exc.__class__.__name__}).") from exc
    if resp.status_code == 404:
        raise ToolError("No rates for that request (check the currency codes and date).")
    if resp.status_code >= 400:
        raise ToolError(f"The exchange-rate service answered HTTP {resp.status_code}.")
    return resp.json()


async def _known() -> dict[str, str]:
    global _currencies
    if _currencies[0] < time.monotonic():
        _currencies = (time.monotonic() + 86400, await _get("/currencies"))
    return _currencies[1]


async def _code(value: str) -> str:
    code = value.strip().upper()
    known = await _known()
    if not _CODE.match(code) or code not in known:
        raise ToolError(f"'{value}' isn't a supported currency. Supported: {', '.join(sorted(known))}.")
    return code


def _date_path(on_date: str) -> str:
    if not on_date.strip():
        return "/latest"
    try:
        d = date.fromisoformat(on_date.strip())
    except ValueError as exc:
        raise ToolError("on_date must look like 2025-03-31 (or be empty for the latest rate).") from exc
    if d < date(1999, 1, 4) or d > date.today():
        raise ToolError("on_date must be between 1999-01-04 and today.")
    return f"/{d.isoformat()}"


def _fmt(value: Decimal | float, places: int = 2) -> str:
    return f"{Decimal(str(value)):,.{places}f}"


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="convert_currency",
        description=(
            "Convert an amount from one currency to one or more others (3-letter codes like INR, USD, EUR; "
            "to_currencies can be comma-separated) at the ECB reference rate, today or on on_date (YYYY-MM-DD). "
            f"{SKILL.cost_text}"
        ),
    )
    async def convert_currency(amount: float, from_currency: str, to_currencies: str, on_date: str = "") -> str:
        user = SKILL.require_user(get_current_user)
        try:
            value = Decimal(str(amount))
        except InvalidOperation as exc:
            raise ToolError("amount must be a number.") from exc
        if value <= 0 or value > Decimal("1e15"):
            raise ToolError("amount must be a positive number.")
        base = await _code(from_currency)
        targets = [await _code(c) for c in to_currencies.split(",") if c.strip()]
        targets = [t for t in dict.fromkeys(targets) if t != base]
        if not targets:
            raise ToolError("Give at least one target currency different from the source, e.g. to_currencies='USD,EUR'.")
        if len(targets) > 10:
            raise ToolError("Convert to at most 10 currencies at once.")

        data = await _get(_date_path(on_date), {"base": base, "symbols": ",".join(targets)})
        rates = data.get("rates") or {}
        lines = [f"# {_fmt(value)} {base} on {data.get('date')}", "", "| Currency | Amount | Rate (1 " + base + ") |", "|---|---|---|"]
        for t in targets:
            if t in rates:
                rate = Decimal(str(rates[t]))
                lines.append(f"| {t} | {_fmt(value * rate)} | {_fmt(rate, 4)} |")
        if on_date.strip() and data.get("date") != on_date.strip():
            lines.append(f"\n_No rate is published on {on_date.strip()} (weekend or holiday); used {data.get('date')}._")
        lines.append(f"\n_{SOURCE}_")
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="currency_rate_history",
        description=(
            "Daily ECB reference rates between two currencies over a date range (YYYY-MM-DD, at most 366 days), "
            f"with the lowest, highest and overall change. {SKILL.cost_text}"
        ),
    )
    async def currency_rate_history(from_currency: str, to_currency: str, start_date: str, end_date: str = "") -> str:
        user = SKILL.require_user(get_current_user)
        base, target = await _code(from_currency), await _code(to_currency)
        if base == target:
            raise ToolError("Pick two different currencies.")
        try:
            start = date.fromisoformat(start_date.strip())
            end = date.fromisoformat(end_date.strip()) if end_date.strip() else date.today()
        except ValueError as exc:
            raise ToolError("Dates must look like 2025-01-31.") from exc
        if not date(1999, 1, 4) <= start < end <= date.today():
            raise ToolError("start_date must be before end_date, both between 1999-01-04 and today.")
        if (end - start).days > 366:
            raise ToolError("Ask for at most 366 days at a time.")

        data = await _get(f"/{start.isoformat()}..{end.isoformat()}", {"base": base, "symbols": target})
        series = sorted((d, r[target]) for d, r in (data.get("rates") or {}).items() if target in r)
        if not series:
            raise ToolError("No rates in that range.")
        first, last = series[0], series[-1]
        low = min(series, key=lambda x: x[1])
        high = max(series, key=lambda x: x[1])
        change = (Decimal(str(last[1])) - Decimal(str(first[1]))) / Decimal(str(first[1])) * 100
        lines = [
            f"# 1 {base} in {target}, {first[0]} to {last[0]}",
            f"- **Start:** {first[1]} ({first[0]})",
            f"- **End:** {last[1]} ({last[0]})",
            f"- **Change:** {change:+.2f}%",
            f"- **Lowest:** {low[1]} on {low[0]}",
            f"- **Highest:** {high[1]} on {high[0]}",
            f"- **Data points:** {len(series)} working days",
        ]
        step = max(1, len(series) // 30)  # keep the table short
        sample = series[::step] + ([last] if series[::step][-1] != last else [])
        lines += ["", "| Date | Rate |", "|---|---|", *(f"| {d} | {r} |" for d, r in sample)]
        lines.append(f"\n_{SOURCE}_")
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)
