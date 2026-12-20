"""weather: current conditions and a daily forecast from MET Norway.

Forecasts come from the Norwegian Meteorological Institute's Locationforecast
API (https://api.met.no, free for commercial use under CC BY 4.0, attribution
required). Its terms ask for an identifying User-Agent, coordinates with at
most 4 decimals and respecting Expires: responses are cached until then.
Place names are resolved with ``core.geo`` (OpenStreetMap). Times are shown in
the place's local time zone (``tzfpy``, MIT).
"""

from __future__ import annotations

import time
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from tzfpy import get_tz

from core import geo
from core.http import DEFAULT_USER_AGENT
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

API = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
ATTRIBUTION = "Weather data: MET Norway (CC BY 4.0)."
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_cache: OrderedDict[tuple[float, float], tuple[float, dict[str, Any]]] = OrderedDict()


def _symbol_text(code: str | None) -> str:
    """'lightrainshowers_day' -> 'light rain showers'."""
    if not code:
        return "-"
    base = code.split("_")[0]
    for word in ("light", "heavy", "rain", "sleet", "snow", "showers", "and", "thunder", "partly", "cloudy", "fair", "clear", "sky", "fog"):
        base = base.replace(word, f" {word} ")
    return " ".join(base.split())


async def _forecast(lat: float, lon: float) -> dict[str, Any]:
    key = (round(lat, 4), round(lon, 4))
    hit = _cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
            resp = await client.get(API, params={"lat": key[0], "lon": key[1]})
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not reach the weather service ({exc.__class__.__name__}).") from exc
    if resp.status_code == 429:
        raise ToolError("The weather service is busy. Try again in a minute.")
    if resp.status_code >= 400:
        raise ToolError(f"The weather service answered HTTP {resp.status_code}.")
    data = resp.json()
    try:
        expires = parsedate_to_datetime(resp.headers["Expires"]).timestamp()
    except (KeyError, TypeError, ValueError):
        expires = time.time() + 1800
    _cache[key] = (expires, data)
    while len(_cache) > 500:
        _cache.popitem(last=False)
    return data


def _zone(lat: float, lon: float) -> ZoneInfo:
    try:
        return ZoneInfo(get_tz(lon, lat) or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def _daily(series: list[dict[str, Any]], tz: ZoneInfo, days: int) -> list[dict[str, Any]]:
    by_day: dict[str, dict[str, Any]] = defaultdict(lambda: {"temps": [], "rain": 0.0, "wind": 0.0, "symbols": Counter(), "hum": []})
    for point in series:
        local = datetime.fromisoformat(point["time"].replace("Z", "+00:00")).astimezone(tz)
        day = by_day[local.date().isoformat()]
        details = point["data"]["instant"]["details"]
        day["temps"].append(details.get("air_temperature"))
        day["wind"] = max(day["wind"], details.get("wind_speed") or 0)
        if details.get("relative_humidity") is not None:
            day["hum"].append(details["relative_humidity"])
        nxt = point["data"].get("next_1_hours") or point["data"].get("next_6_hours")
        if nxt:
            # Hourly points carry next_1_hours; after ~2.5 days points are 6-hourly with next_6_hours.
            day["rain"] += nxt.get("details", {}).get("precipitation_amount", 0) or 0
            if 8 <= local.hour <= 20:
                day["symbols"][nxt.get("summary", {}).get("symbol_code", "").split("_")[0]] += 1
    out = []
    for date_key in sorted(by_day)[:days]:
        d = by_day[date_key]
        temps = [t for t in d["temps"] if t is not None]
        if not temps:
            continue
        out.append({
            "date": date_key,
            "min": min(temps),
            "max": max(temps),
            "rain": d["rain"],
            "wind": d["wind"],
            "hum": sum(d["hum"]) / len(d["hum"]) if d["hum"] else None,
            "sky": _symbol_text(d["symbols"].most_common(1)[0][0]) if d["symbols"] else "-",
        })
    return out


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="weather_forecast",
        description=(
            "Current weather and a daily forecast (1-9 days) for a place name or address, or for latitude/longitude "
            "(then place can be empty). Temperatures in °C, rain in mm, wind in km/h, times in local time. "
            f"{SKILL.cost_text}"
        ),
    )
    async def weather_forecast(place: str = "", days: int = 3, latitude: float | None = None, longitude: float | None = None) -> str:
        user = SKILL.require_user(get_current_user)
        days = max(1, min(days, 9))
        if latitude is not None and longitude is not None:
            geo.check_coordinates(latitude, longitude)
            lat, lon, name = latitude, longitude, place.strip() or f"{latitude:.4f}, {longitude:.4f}"
        elif place.strip():
            lat, lon, name = await geo.resolve(place)
        else:
            raise ToolError("Give a place name, or both latitude and longitude.")

        data = await _forecast(lat, lon)
        series = (data.get("properties") or {}).get("timeseries") or []
        if not series:
            raise ToolError("No forecast available for that location.")
        tz = _zone(lat, lon)
        now = series[0]
        details = now["data"]["instant"]["details"]
        sky = _symbol_text(((now["data"].get("next_1_hours") or now["data"].get("next_6_hours") or {}).get("summary") or {}).get("symbol_code"))
        observed = datetime.fromisoformat(now["time"].replace("Z", "+00:00")).astimezone(tz)

        lines = [
            f"# Weather for {name}",
            f"**Now ({observed:%d %b, %I:%M %p} {observed.tzname()}):** {details.get('air_temperature')}°C, {sky}, "
            f"humidity {details.get('relative_humidity', '-')}%, wind {round((details.get('wind_speed') or 0) * 3.6)} km/h",
            "",
            "| Day | Min | Max | Sky (daytime) | Rain | Max wind | Humidity |",
            "|---|---|---|---|---|---|---|",
        ]
        for d in _daily(series, tz, days):
            day_label = datetime.fromisoformat(d["date"]).strftime("%a %d %b")
            hum = f"{d['hum']:.0f}%" if d["hum"] is not None else "-"
            lines.append(
                f"| {day_label} | {d['min']:.0f}°C | {d['max']:.0f}°C | {d['sky']} | {d['rain']:.1f} mm | {d['wind'] * 3.6:.0f} km/h | {hum} |"
            )
        lines.append(f"\n_{ATTRIBUTION}" + (f" {geo.OSM_ATTRIBUTION}_" if place.strip() and latitude is None else "_"))
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)
