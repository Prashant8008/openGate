"""Skill auto-discovery.

A skill is a folder under ``skills/`` containing:

* ``skill.yaml``  - manifest (slug, name, category, description, credit_cost,
  required_oauth, timeout_seconds)
* ``handler.py``  - exposes ``register_tools(mcp, get_current_user, deduct_credits)``

The loader validates each manifest, imports the handler and records which MCP
tools each skill registered, so the gateway can filter ``tools/list`` per
tenant and enforce enablement, credit and timeout rules on ``tools/call``.
A broken skill is logged and skipped; it never takes the gateway down.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("opengate.loader")


class SkillManifest(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    slug: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1)
    credit_cost: int = Field(ge=0, le=10_000)
    required_oauth: list[str] = Field(default_factory=list)
    timeout_seconds: float = Field(default=30, gt=0, le=900)
    icon: str = Field(default="puzzle", pattern=r"^[a-z0-9-]{1,40}$")  # icon name shown on the dashboard card


@dataclass
class LoadedSkill:
    manifest: SkillManifest
    path: Path
    tool_names: list[str] = field(default_factory=list)
    # The manifest exactly as in skill.yaml; ``manifest`` may carry admin overrides
    # from the skill_settings table (see core/catalog.py).
    base_manifest: SkillManifest | None = None
    # False when an admin switched the skill off for everyone.
    enabled: bool = True

    def __post_init__(self) -> None:
        if self.base_manifest is None:
            self.base_manifest = self.manifest

    def public_dict(self) -> dict[str, Any]:
        data = self.manifest.model_dump(mode="json")
        data["tools"] = list(self.tool_names)
        return data


class SkillRegistrar:
    """Proxy handed to a skill's ``register_tools``.

    It behaves like the MCP server for registration (``@mcp.tool()``), but
    remembers every tool name so the gateway knows which skill owns it.
    Any other attribute is forwarded to the real server.
    """

    def __init__(self, mcp: Any, skill: LoadedSkill) -> None:
        self._mcp = mcp
        self._skill = skill

    def _remember(self, name: str) -> None:
        if name not in self._skill.tool_names:
            self._skill.tool_names.append(name)

    def tool(self, name: str | None = None, *args: Any, **kwargs: Any) -> Callable[[Callable[..., Any]], Any]:
        if callable(name):  # used as a bare @mcp.tool without parentheses
            fn = name
            self._remember(fn.__name__)
            return self._mcp.tool()(fn)
        decorator = self._mcp.tool(name, *args, **kwargs)

        def wrap(fn: Callable[..., Any]) -> Any:
            self._remember(name or fn.__name__)
            return decorator(fn)

        return wrap

    def add_tool(self, fn: Callable[..., Any], name: str | None = None, *args: Any, **kwargs: Any) -> Any:
        self._remember(name or fn.__name__)
        return self._mcp.add_tool(fn, name, *args, **kwargs)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._mcp, item)


class SkillRegistry:
    def __init__(self) -> None:
        self.skills: dict[str, LoadedSkill] = {}
        self._tool_to_skill: dict[str, str] = {}
        self.errors: dict[str, str] = {}

    def skill_for_tool(self, tool_name: str) -> LoadedSkill | None:
        slug = self._tool_to_skill.get(tool_name)
        return self.skills.get(slug) if slug else None

    def manifests(self) -> list[dict[str, Any]]:
        return [skill.public_dict() for skill in sorted(self.skills.values(), key=lambda s: s.manifest.slug)]

    def _add(self, skill: LoadedSkill) -> None:
        self.skills[skill.manifest.slug] = skill
        for tool_name in skill.tool_names:
            owner = self._tool_to_skill.get(tool_name)
            if owner and owner != skill.manifest.slug:
                raise ValueError(f"tool '{tool_name}' is already registered by skill '{owner}'")
            self._tool_to_skill[tool_name] = skill.manifest.slug


def _read_manifest(path: Path) -> SkillManifest:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError("skill.yaml must be a mapping")
    return SkillManifest.model_validate(data)


def _import_handler(slug: str, handler_path: Path) -> ModuleType:
    module_name = f"opengate_skills.{slug}.handler"
    spec = importlib.util.spec_from_file_location(module_name, handler_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot import {handler_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    return module


def load_skills(
    mcp: Any,
    skills_dir: Path,
    get_current_user: Callable[..., Any],
    deduct_credits: Callable[..., Any],
) -> SkillRegistry:
    """Discover ``skills/*/`` and register each skill's tools on ``mcp``."""
    registry = SkillRegistry()
    if not skills_dir.is_dir():
        logger.warning("Skills directory %s does not exist", skills_dir)
        return registry

    for folder in sorted(p for p in skills_dir.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
        manifest_path = folder / "skill.yaml"
        handler_path = folder / "handler.py"
        if not manifest_path.is_file() or not handler_path.is_file():
            continue
        try:
            manifest = _read_manifest(manifest_path)
            if manifest.slug != folder.name:
                raise ValueError(f"slug '{manifest.slug}' must match folder name '{folder.name}'")
            if manifest.slug in registry.skills:
                raise ValueError(f"duplicate skill slug '{manifest.slug}'")

            module = _import_handler(manifest.slug, handler_path)
            register = getattr(module, "register_tools", None)
            if not callable(register):
                raise TypeError("handler.py must define register_tools(mcp, get_current_user, deduct_credits)")

            skill = LoadedSkill(manifest=manifest, path=folder)
            register(SkillRegistrar(mcp, skill), get_current_user, deduct_credits)
            if not skill.tool_names:
                raise ValueError("register_tools did not register any tool")
            registry._add(skill)
            logger.info("Loaded skill %s with tools %s", manifest.slug, skill.tool_names)
        except Exception as exc:  # one bad skill never stops the rest (ValidationError included)
            registry.errors[folder.name] = str(exc)
            logger.exception("Skipping skill in %s", folder)

    return registry
