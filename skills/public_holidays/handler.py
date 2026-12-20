"""public_holidays: public holidays by country/state and working-day checks.

Uses the ``holidays`` library (https://github.com/vacanza/holidays, MIT),
which ships its calendars with the package: no network, no key. India
coverage includes national holidays and state lists via ``subdivision``
(e.g. MH, KA, TN, DL). Lunar-calendar dates are the library's estimates;
the output says so when a date is estimated.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Any

import holidays
from mcp.server.mcpserver.exceptions import ToolError

from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

_COUNTRY_NAMES = {
    "india": "IN", "bharat": "IN", "usa": "US", "united states": "US", "america": "US", "uk": "GB",
    "united kingdom": "GB", "britain": "GB", "england": "GB", "uae": "AE", "united arab emirates": "AE",
    "singapore": "SG", "australia": "AU", "canada": "CA", "germany": "DE", "france": "FR", "japan": "JP",
    "nepal": "NP", "sri lanka": "LK", "bangladesh": "BD", "saudi arabia": "SA", "china": "CN",
    "netherlands": "NL", "malaysia": "MY", "indonesia": "ID", "new zealand": "NZ", "south africa": "ZA",
}


def _country(value: str) -> str:
    key = (value or "").strip()
    code = _COUNTRY_NAMES.get(key.lower(), key.upper())
    if code not in holidays.list_supported_countries():
        raise ToolError(f"Country '{value}' is not supported. Use a 2-letter code like IN, US, GB, AE, SG.")
    return code


def _calendar(country: str, subdivision: str, years: list[int]) -> holidays.HolidayBase:
    code = _country(country)
    subdiv = (subdivision or "").strip().upper() or None
    supported = holidays.list_supported_countries()[code]
    if subdiv and subdiv not in supported:
        raise ToolError(
            f"'{subdivision}' is not a subdivision of {code}. Valid codes: {', '.join(supported) or 'none'}."
        )
    for year in years:
        if not 1950 <= year <= 2100:
            raise ToolError("year must be between 1950 and 2100.")
    try:
        return holidays.country_holidays(code, subdiv=subdiv, years=years, language="en_US")
    except Exception:  # some calendars have no en_US translation
        return holidays.country_holidays(code, subdiv=subdiv, years=years)


def _where(country: str, subdivision: str) -> str:
    code = _country(country)
    return f"{code}-{subdivision.strip().upper()}" if subdivision.strip() else code


def _parse_date(value: str) -> date:
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", (value or "").strip()):
        raise ToolError("date must be in YYYY-MM-DD form.")
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ToolError(f"'{value}' is not a real date.") from exc


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="public_holidays",
        description=(
            "List public holidays for a country and year. country is a 2-letter code or name (IN, US, GB, AE, SG...); "
            "subdivision is a state/region code for state holidays (India: MH, KA, TN, DL, WB, GJ, TG...). Year "
            f"defaults to the current year. {SKILL.cost_text}"
        ),
    )
    async def public_holidays(country: str = "IN", year: int = 0, subdivision: str = "") -> str:
        user = SKILL.require_user(get_current_user)
        year = year or date.today().year
        cal = _calendar(country, subdivision, [year])
        rows = sorted(cal.items())
        if not rows:
            raise ToolError(f"No public holidays found for {_where(country, subdivision)} in {year}.")
        lines = [f"# Public holidays: {_where(country, subdivision)}, {year}", "", "| Date | Day | Holiday |", "|---|---|---|"]
        for day, name in rows:
            lines.append(f"| {day.isoformat()} | {day.strftime('%a')} | {name} |")
        lines += ["", "_Dates of lunar festivals are estimates; check your state's official gazette for final dates._"]
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer

    @mcp.tool(
        name="check_working_day",
        description=(
            "Check whether a date (YYYY-MM-DD) is a public holiday or weekend in a country/state, and find the next "
            "working day. Optionally add business_days to count forward N working days (e.g. a delivery or payment "
            f"due date). Weekends are Saturday and Sunday unless weekend is set (e.g. 'fri,sat'). {SKILL.cost_text}"
        ),
    )
    async def check_working_day(
        check_date: str, country: str = "IN", subdivision: str = "", business_days: int = 0, weekend: str = "sat,sun"
    ) -> str:
        user = SKILL.require_user(get_current_user)
        day = _parse_date(check_date)
        if not 0 <= business_days <= 365:
            raise ToolError("business_days must be between 0 and 365.")
        names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        weekend_days = {names.index(w.strip().lower()[:3]) for w in weekend.split(",") if w.strip().lower()[:3] in names}
        if len(weekend_days) > 5:
            raise ToolError("weekend can have at most 5 days.")
        cal = _calendar(country, subdivision, list(range(day.year, day.year + 3)))

        def status(d: date) -> str | None:
            if d in cal:
                return f"public holiday ({cal.get(d)})"
            if d.weekday() in weekend_days:
                return "weekend"
            return None

        where = _where(country, subdivision)
        reason = status(day)
        lines = [f"# {day.isoformat()} ({day.strftime('%A')}) in {where}", ""]
        lines.append(f"- **Working day:** {'No, ' + reason if reason else 'Yes'}")
        nxt = day + timedelta(days=1)
        while status(nxt):
            nxt += timedelta(days=1)
        lines.append(f"- **Next working day:** {nxt.isoformat()} ({nxt.strftime('%A')})")
        if business_days:
            current, counted, skipped = day, 0, []
            while counted < business_days:
                current += timedelta(days=1)
                why = status(current)
                if why:
                    if why != "weekend":
                        skipped.append(f"{current.isoformat()} {why}")
                else:
                    counted += 1
            lines.append(f"- **{business_days} working days later:** {current.isoformat()} ({current.strftime('%A')})")
            if skipped:
                lines.append(f"- **Holidays skipped:** {'; '.join(skipped)}")
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer
