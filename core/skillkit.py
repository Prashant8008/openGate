"""Small helpers shared by skill handlers.

    from core.skillkit import SkillInfo
    SKILL = SkillInfo.from_handler(__file__)

    user = SKILL.require_user(get_current_user)        # enabled-skill check
    ...do the work...
    footer = await SKILL.charge(deduct_credits, user)  # charge only on success
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from mcp.server.mcpserver.exceptions import ToolError


@dataclass(frozen=True)
class SkillInfo:
    slug: str
    credit_cost: int

    @classmethod
    def from_handler(cls, handler_file: str) -> SkillInfo:
        manifest = yaml.safe_load((Path(handler_file).parent / "skill.yaml").read_text(encoding="utf-8"))
        return cls(slug=manifest["slug"], credit_cost=int(manifest["credit_cost"]))

    @property
    def cost_text(self) -> str:
        if self.credit_cost == 0:
            return "Free."
        unit = "credit" if self.credit_cost == 1 else "credits"
        return f"Costs {self.credit_cost} {unit} per successful call."

    def require_user(self, get_current_user: Callable[[], Any]) -> Any:
        user = get_current_user()
        if not user.has_skill(self.slug):
            raise ToolError(f"The '{self.slug}' skill is not enabled for your account.")
        return user

    async def charge(
        self,
        deduct_credits: Callable[[str, int, str], Awaitable[int]],
        user: Any,
    ) -> str:
        """Charge the call and return a Markdown footer with the new balance."""
        try:
            remaining = await deduct_credits(user.user_id, self.credit_cost, self.slug)
        except Exception as exc:
            raise ToolError(getattr(exc, "message", None) or "Could not charge credits for this call.") from exc
        unit = "credit" if self.credit_cost == 1 else "credits"
        return f"\n\n---\n_{self.credit_cost} {unit} used, {remaining} remaining._"
