"""maps: geocoding, reverse geocoding and straight-line distance on OpenStreetMap data.

All lookups go through ``core.geo`` (Nominatim, rate-limited to 1 request a
second for the whole gateway, cached, with the required attribution).
Distances are great-circle ("as the crow flies"), not road routes.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from core import geo
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)


def _map_link(lat: float, lon: float) -> str:
    return f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}"


def _address_line(address: dict[str, Any]) -> str:
    keys = ("road", "suburb", "city", "town", "village", "state_district", "state", "postcode", "country")
    return ", ".join(str(address[k]) for k in keys if address.get(k))


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="geocode_address",
        description=(
            "Find coordinates for an address, landmark or place name (OpenStreetMap). Returns up to 10 matches "
            "with latitude/longitude, full address and a map link. country_codes narrows it, e.g. 'in'. "
            f"{SKILL.cost_text}"
        ),
    )
    async def geocode_address(query: str, limit: int = 3, country_codes: str = "") -> str:
        user = SKILL.require_user(get_current_user)
        results = await geo.search(query, limit, country_codes)
        if not results:
            raise ToolError(f"No place found for '{query}'. Try adding the city, state or country.")
        lines = [f"# Matches for \"{' '.join(query.split())}\""]
        for i, r in enumerate(results, 1):
            lat, lon = float(r["lat"]), float(r["lon"])
            pin = (r.get("address") or {}).get("postcode")
            lines += [
                f"\n**{i}. {r.get('display_name')}**",
                f"- Coordinates: {lat:.6f}, {lon:.6f}",
                f"- Type: {r.get('category', '')}/{r.get('type', '')}" + (f", PIN/postcode {pin}" if pin else ""),
                f"- Map: {_map_link(lat, lon)}",
            ]
        lines.append(f"\n_{geo.OSM_ATTRIBUTION}_")
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="reverse_geocode",
        description=f"Find the address at a latitude/longitude (OpenStreetMap). {SKILL.cost_text}",
    )
    async def reverse_geocode(latitude: float, longitude: float) -> str:
        user = SKILL.require_user(get_current_user)
        r = await geo.reverse(latitude, longitude)
        address = r.get("address") or {}
        lines = [
            f"# {r.get('display_name')}",
            f"- Short address: {_address_line(address) or '-'}",
            f"- Country: {address.get('country', '-')} ({str(address.get('country_code', '')).upper()})",
            f"- Coordinates asked: {latitude:.6f}, {longitude:.6f}",
            f"- Map: {_map_link(latitude, longitude)}",
            f"\n_{geo.OSM_ATTRIBUTION}_",
        ]
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="distance_between_places",
        description=(
            "Straight-line ('as the crow flies') distance between two places, given as names/addresses. "
            f"Not a road route or travel time. {SKILL.cost_text}"
        ),
    )
    async def distance_between_places(from_place: str, to_place: str, country_codes: str = "") -> str:
        user = SKILL.require_user(get_current_user)
        lat1, lon1, name1 = await geo.resolve(from_place, country_codes)
        lat2, lon2, name2 = await geo.resolve(to_place, country_codes)
        km = geo.haversine_km(lat1, lon1, lat2, lon2)
        lines = [
            f"# {km:,.1f} km ({km * 0.621371:,.1f} miles) in a straight line",
            f"- From: {name1} ({lat1:.5f}, {lon1:.5f})",
            f"- To: {name2} ({lat2:.5f}, {lon2:.5f})",
            "- Road distance is usually 20-40% longer.",
            f"\n_{geo.OSM_ATTRIBUTION}_",
        ]
        return "\n".join(lines) + await SKILL.charge(deduct_credits, user)
