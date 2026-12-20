"""Admin-managed skill catalog overrides.

Skills are code (``skills/<slug>/``), but admins can change how they appear
and behave from the dashboard's admin panel without a redeploy. Those edits
live in the ``skill_settings`` table:

* ``is_enabled = false`` hides a skill from every user and blocks its calls.
* ``name``, ``description``, ``category``, ``icon``, ``credit_cost``: when set,
  they replace the value from ``skill.yaml``.
* ``is_planned = true`` rows have no code yet: they are listed as "coming soon".

The gateway re-reads the table at most every ``CATALOG_REFRESH_SECONDS``; a
database failure keeps the last known overrides and never blocks requests.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import anyio

logger = logging.getLogger("opengate.catalog")

CATALOG_REFRESH_SECONDS = 30
_OVERRIDE_FIELDS = ("name", "description", "category", "icon", "credit_cost")

# slug -> effective credit cost, read by core.skillkit when charging.
_cost_overrides: dict[str, int] = {}


def effective_credit_cost(slug: str, default: int) -> int:
    return _cost_overrides.get(slug, default)


class SkillCatalog:
    def __init__(self) -> None:
        self._loaded_at = 0.0
        self._lock = anyio.Lock()
        self.planned: list[dict[str, Any]] = []

    async def refresh_if_stale(self, registry: Any, db: Any, force: bool = False) -> None:
        if not force and time.monotonic() - self._loaded_at < CATALOG_REFRESH_SECONDS:
            return
        async with self._lock:
            if not force and time.monotonic() - self._loaded_at < CATALOG_REFRESH_SECONDS:
                return
            rows = await db.fetch_skill_settings()
            # Try again later either way, so a DB outage doesn't add latency to every request.
            self._loaded_at = time.monotonic()
            if rows is not None:
                self.apply(registry, rows)

    def apply(self, registry: Any, rows: list[dict[str, Any]]) -> None:
        by_slug = {row["slug"]: row for row in rows if row.get("slug")}
        costs: dict[str, int] = {}
        for slug, skill in registry.skills.items():
            row = by_slug.get(slug)
            if row is None:
                skill.manifest = skill.base_manifest
                skill.enabled = True
                continue
            updates = {f: row[f] for f in _OVERRIDE_FIELDS if row.get(f) not in (None, "")}
            try:
                skill.manifest = skill.base_manifest.model_validate(
                    {**skill.base_manifest.model_dump(), **updates}
                )
            except Exception:
                logger.warning("Ignoring invalid catalog override for %s: %s", slug, updates)
                skill.manifest = skill.base_manifest
            skill.enabled = bool(row.get("is_enabled", True))
            if skill.manifest.credit_cost != skill.base_manifest.credit_cost:
                costs[slug] = skill.manifest.credit_cost
        _cost_overrides.clear()
        _cost_overrides.update(costs)

        self.planned = [
            {
                "slug": row["slug"],
                "name": row.get("name") or row["slug"],
                "category": row.get("category") or "other",
                "description": row.get("description") or "",
                "icon": row.get("icon") or "puzzle",
                "credit_cost": row.get("credit_cost") or 0,
            }
            for row in rows
            if row.get("slug") not in registry.skills and row.get("is_planned") and row.get("is_enabled", True)
        ]


catalog = SkillCatalog()
