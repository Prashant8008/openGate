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

from core.catalog import effective_credit_cost


def cost_sentence(cost: int) -> str:
    """The price line skills put in their tool descriptions."""
    if cost == 0:
        return "Free."
    unit = "credit" if cost == 1 else "credits"
    return f"Costs {cost} {unit} per successful call."


@dataclass(frozen=True)
class SkillInfo:
    slug: str
    base_cost: int  # credit_cost from skill.yaml

    @classmethod
    def from_handler(cls, handler_file: str) -> SkillInfo:
        manifest = yaml.safe_load((Path(handler_file).parent / "skill.yaml").read_text(encoding="utf-8"))
        return cls(slug=manifest["slug"], base_cost=int(manifest["credit_cost"]))

    @property
    def credit_cost(self) -> int:
        """Current price: the admin panel can override the skill.yaml value."""
        return effective_credit_cost(self.slug, self.base_cost)

    @property
    def cost_text(self) -> str:
        return cost_sentence(self.credit_cost)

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
        cost = self.credit_cost
        try:
            remaining = await deduct_credits(user.user_id, cost, self.slug)
        except Exception as exc:
            raise ToolError(getattr(exc, "message", None) or "Could not charge credits for this call.") from exc
        unit = "credit" if cost == 1 else "credits"
        return f"\n\n---\n_{cost} {unit} used, {remaining} remaining._"
