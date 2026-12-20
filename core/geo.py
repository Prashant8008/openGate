"""Place lookups through OpenStreetMap Nominatim, shared by the maps and weather skills.

Nominatim's usage policy (https://operations.osmfoundation.org/policies/nominatim/)
asks for at most 1 request per second, an identifying User-Agent, cached
results and the attribution "© OpenStreetMap contributors" (data under ODbL).
This module enforces all of that for the whole gateway process. If traffic
grows past light use, point the ``NOMINATIM_URL`` setting at a self-hosted instance.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict
from typing import Any

import anyio
import httpx
from mcp.server.mcpserver.exceptions import ToolError

from core.config import get_settings
from core.http import DEFAULT_USER_AGENT

OSM_ATTRIBUTION = "Place data © OpenStreetMap contributors (ODbL)."
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
_MIN_INTERVAL = 1.1  # seconds between requests, slightly over the 1/s limit
_CACHE_SIZE = 2000
_CACHE_TTL = 7 * 86400

_lock = anyio.Lock()
_last_request = 0.0
_cache: OrderedDict[str, tuple[float, Any]] = OrderedDict()


async def _get(path: str, params: dict[str, Any]) -> Any:
    global _last_request
    key = path + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        _cache.move_to_end(key)
        return hit[1]

    async with _lock:  # one request at a time, spaced out
        wait = _last_request + _MIN_INTERVAL - time.monotonic()
        if wait > 0:
            await anyio.sleep(wait)
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT, headers={"User-Agent": DEFAULT_USER_AGENT}) as client:
                resp = await client.get(f"{get_settings().nominatim_url.rstrip('/')}{path}", params={**params, "format": "jsonv2"})
        except httpx.HTTPError as exc:
            raise ToolError(f"Could not reach the OpenStreetMap place search ({exc.__class__.__name__}).") from exc
        finally:
            _last_request = time.monotonic()

    if resp.status_code == 429:
        raise ToolError("The place search is busy right now. Try again in a minute.")
    if resp.status_code >= 400:
        raise ToolError(f"The place search answered HTTP {resp.status_code}.")
    data = resp.json()
    _cache[key] = (time.monotonic() + _CACHE_TTL, data)
    while len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)
    return data


async def search(query: str, limit: int = 5, country_codes: str = "") -> list[dict[str, Any]]:
    query = " ".join(query.split())
    if not query or len(query) > 300:
        raise ToolError("Give a place or address (up to 300 characters).")
    params: dict[str, Any] = {"q": query, "limit": max(1, min(limit, 10)), "addressdetails": 1}
    codes = country_codes.replace(" ", "").lower()
    if codes:
        if not all(len(c) == 2 and c.isalpha() for c in codes.split(",")):
            raise ToolError("country_codes must be two-letter codes like 'in' or 'in,np'.")
        params["countrycodes"] = codes
    return await _get("/search", params)


async def reverse(lat: float, lon: float) -> dict[str, Any]:
    check_coordinates(lat, lon)
    data = await _get("/reverse", {"lat": round(lat, 6), "lon": round(lon, 6), "addressdetails": 1})
    if not data or "error" in data:
        raise ToolError("No address found at those coordinates (maybe open sea).")
    return data


async def resolve(place: str, country_codes: str = "") -> tuple[float, float, str]:
    """First match for a place name: (lat, lon, display_name)."""
    results = await search(place, 1, country_codes)
    if not results:
        raise ToolError(f"Couldn't find a place called '{place}'. Try adding the city or country.")
    top = results[0]
    return float(top["lat"]), float(top["lon"]), top.get("display_name", place)


def check_coordinates(lat: float, lon: float) -> None:
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ToolError("Latitude must be between -90 and 90 and longitude between -180 and 180.")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
