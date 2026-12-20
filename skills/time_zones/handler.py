"""time_zones: current time in any IANA zone and conversion between zones.

Tool design follows the reference MCP "time" server
(https://github.com/modelcontextprotocol/servers/tree/main/src/time, MIT),
rewritten for openGate. Pure computation with zoneinfo + tzdata; no network.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from mcp.server.mcpserver.exceptions import ToolError

from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

# Common names people type instead of IANA zone ids.
_ALIASES = {
    "ist": "Asia/Kolkata", "india": "Asia/Kolkata", "kolkata": "Asia/Kolkata", "calcutta": "Asia/Kolkata",
    "mumbai": "Asia/Kolkata", "delhi": "Asia/Kolkata", "new delhi": "Asia/Kolkata", "bangalore": "Asia/Kolkata",
    "bengaluru": "Asia/Kolkata", "chennai": "Asia/Kolkata", "hyderabad": "Asia/Kolkata", "pune": "Asia/Kolkata",
    "utc": "UTC", "gmt": "UTC", "z": "UTC",
    "london": "Europe/London", "uk": "Europe/London", "bst": "Europe/London",
    "new york": "America/New_York", "nyc": "America/New_York", "est": "America/New_York", "edt": "America/New_York",
    "eastern": "America/New_York", "chicago": "America/Chicago", "cst": "America/Chicago", "central": "America/Chicago",
    "denver": "America/Denver", "mst": "America/Denver", "san francisco": "America/Los_Angeles",
    "los angeles": "America/Los_Angeles", "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles",
    "pacific": "America/Los_Angeles", "seattle": "America/Los_Angeles", "toronto": "America/Toronto",
    "dubai": "Asia/Dubai", "uae": "Asia/Dubai", "gst": "Asia/Dubai", "abu dhabi": "Asia/Dubai",
    "riyadh": "Asia/Riyadh", "singapore": "Asia/Singapore", "sgt": "Asia/Singapore",
    "hong kong": "Asia/Hong_Kong", "tokyo": "Asia/Tokyo", "jst": "Asia/Tokyo", "japan": "Asia/Tokyo",
    "beijing": "Asia/Shanghai", "shanghai": "Asia/Shanghai", "china": "Asia/Shanghai",
    "sydney": "Australia/Sydney", "aest": "Australia/Sydney", "melbourne": "Australia/Melbourne",
    "paris": "Europe/Paris", "berlin": "Europe/Berlin", "cet": "Europe/Berlin", "amsterdam": "Europe/Amsterdam",
    "kathmandu": "Asia/Kathmandu", "nepal": "Asia/Kathmandu", "dhaka": "Asia/Dhaka", "karachi": "Asia/Karachi",
    "colombo": "Asia/Colombo", "jakarta": "Asia/Jakarta", "bangkok": "Asia/Bangkok", "manila": "Asia/Manila",
    "seoul": "Asia/Seoul", "moscow": "Europe/Moscow", "nairobi": "Africa/Nairobi", "lagos": "Africa/Lagos",
    "johannesburg": "Africa/Johannesburg", "sao paulo": "America/Sao_Paulo", "mexico city": "America/Mexico_City",
}
_TIME = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?\s*$", re.I)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ZONES_BY_LOWER: dict[str, str] = {}


def _zone(name: str) -> ZoneInfo:
    raw = (name or "").strip()
    if not raw:
        raise ToolError("Give a time zone such as 'Asia/Kolkata', 'Europe/London' or a city like 'Dubai'.")
    key = raw.lower()
    candidate = _ALIASES.get(key, raw)
    if not _ZONES_BY_LOWER:
        _ZONES_BY_LOWER.update({z.lower(): z for z in available_timezones()})
    candidate = _ZONES_BY_LOWER.get(candidate.lower(), candidate)
    if candidate == raw and "/" not in raw:
        # A bare city name: match the last part of an IANA id ("Kolkata" -> "Asia/Kolkata").
        wanted = key.replace(" ", "_")
        matches = sorted(z for low, z in _ZONES_BY_LOWER.items() if low.rsplit("/", 1)[-1] == wanted)
        if matches:
            candidate = matches[0]
    try:
        return ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ToolError(
            f"Unknown time zone '{raw}'. Use an IANA name like 'Asia/Kolkata', 'America/New_York' or 'Europe/Berlin'."
        ) from exc


def _offset(dt: datetime) -> str:
    off = dt.utcoffset() or timedelta(0)
    minutes = int(off.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    minutes = abs(minutes)
    return f"UTC{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def _describe(dt: datetime, zone: ZoneInfo) -> str:
    dst = " (daylight saving)" if dt.dst() else ""
    return f"{dt.strftime('%A %d %B %Y, %H:%M')} ({dt.strftime('%I:%M %p').lstrip('0')}) {zone.key} {_offset(dt)}{dst}"


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="current_time",
        description=(
            "Current date and time in one or more time zones. timezones is a comma-separated list of IANA names "
            "(Asia/Kolkata, America/New_York) or common city names (Dubai, London). Defaults to Asia/Kolkata. "
            f"{SKILL.cost_text}"
        ),
    )
    async def current_time(timezones: str = "Asia/Kolkata") -> str:
        user = SKILL.require_user(get_current_user)
        names = [n for n in (timezones or "").split(",") if n.strip()] or ["Asia/Kolkata"]
        if len(names) > 20:
            raise ToolError("Ask for at most 20 time zones at once.")
        now = datetime.now(tz=ZoneInfo("UTC"))
        lines = ["# Current time", ""]
        for name in names:
            zone = _zone(name)
            lines.append(f"- {_describe(now.astimezone(zone), zone)}")
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer

    @mcp.tool(
        name="convert_time",
        description=(
            "Convert a clock time from one time zone to one or more others, e.g. '15:30' or '3pm' in Asia/Kolkata "
            "to America/New_York,Europe/London. date is YYYY-MM-DD (defaults to today in the source zone) and matters "
            f"for daylight saving. {SKILL.cost_text}"
        ),
    )
    async def convert_time(time: str, source_timezone: str, target_timezones: str, date: str = "") -> str:
        user = SKILL.require_user(get_current_user)
        source = _zone(source_timezone)
        targets = [_zone(n) for n in (target_timezones or "").split(",") if n.strip()]
        if not targets:
            raise ToolError("Give at least one target time zone.")
        if len(targets) > 20:
            raise ToolError("Convert to at most 20 time zones at once.")

        match = _TIME.match(time or "")
        if not match:
            raise ToolError("time must look like '15:30', '9:05' or '3pm'.")
        hour, minute = int(match.group(1)), int(match.group(2) or 0)
        meridiem = (match.group(3) or "").lower().replace(".", "")
        if meridiem:
            if not 1 <= hour <= 12:
                raise ToolError("With am/pm the hour must be between 1 and 12.")
            hour = hour % 12 + (12 if meridiem == "pm" else 0)
        if hour > 23 or minute > 59:
            raise ToolError("time must be a valid clock time (00:00 to 23:59).")

        date = (date or "").strip()
        if date:
            if not _DATE.match(date):
                raise ToolError("date must be in YYYY-MM-DD form.")
            try:
                day = datetime.strptime(date, "%Y-%m-%d").date()
            except ValueError as exc:
                raise ToolError(f"'{date}' is not a real date.") from exc
        else:
            day = datetime.now(tz=source).date()

        start = datetime(day.year, day.month, day.day, hour, minute, tzinfo=source)
        lines = [f"# {time.strip()} in {source.key}", "", f"- **Source:** {_describe(start, source)}"]
        for zone in targets:
            local = start.astimezone(zone)
            shift = (local.date() - start.date()).days
            note = {1: " (next day)", -1: " (previous day)"}.get(shift, "")
            lines.append(f"- {_describe(local, zone)}{note}")
        footer = await SKILL.charge(deduct_credits, user)
        return "\n".join(lines) + footer
