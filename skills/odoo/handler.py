"""odoo: run an organisation from the user's own Odoo database.

Odoo is generic: every record type is a model (res.partner, crm.lead,
sale.order, account.move, project.task, hr.employee, hr.leave, stock.quant,
...), so a small set of generic tools covers offices, schools, clinics and
projects. The agent discovers models and fields first, then reads and writes.

Credentials come from the Connections page (``core.credentials``, provider
``odoo``). Everything runs with the user's own Odoo access rights. Deleting
and running actions need ``confirm=true``; only methods named ``action_*`` or
``button_*`` can be run, never arbitrary model methods.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from core.credentials import user_credentials
from core.instance import clip, json_block, markdown_table, site_label
from core.odoo import OdooClient, check_model
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

DOMAIN_HELP = (
    "domain is an Odoo domain list like [[\"state\",\"=\",\"sale\"],[\"amount_total\",\">\",1000]] "
    "(operators: = != > >= < <= like ilike in 'not in' child_of; prefix '|' for OR)."
)
_ACTION = re.compile(r"^(action|button)_[a-z0-9_]{1,60}$")
_FIELD = re.compile(r"^[a-z_][a-z0-9_]{0,62}(:[a-z_]+)?$")
_NOISY_TYPES = {"binary", "html", "one2many", "many2many"}
_NOISY_PREFIXES = ("message_", "activity_", "website_message", "__", "access_", "rating_")
_READ_ONLY = {"id", "create_uid", "create_date", "write_uid", "write_date", "__last_update"}
MAX_IDS = 200


def _client(user: Any) -> OdooClient:
    creds = user_credentials(user, "odoo")
    return OdooClient(creds["url"], creds["db"], creds["username"], creds["api_key"])


def _check_domain(domain: list[Any] | None) -> list[Any]:
    if not domain:
        return []
    if not isinstance(domain, list):
        raise ToolError(DOMAIN_HELP)
    for term in domain:
        if isinstance(term, str):
            if term not in ("&", "|", "!"):
                raise ToolError(f"Unknown domain operator '{term}'. {DOMAIN_HELP}")
        elif not (isinstance(term, list) and len(term) == 3 and isinstance(term[0], str)):
            raise ToolError(DOMAIN_HELP)
    return domain


def _check_fields(fields: list[str] | None) -> list[str] | None:
    if not fields:
        return None
    if len(fields) > 40:
        raise ToolError("Ask for at most 40 fields.")
    for f in fields:
        if not _FIELD.match(str(f)):
            raise ToolError(f"'{f}' is not a valid field name.")
    return [str(f) for f in fields]


def _check_ids(record_ids: list[int]) -> list[int]:
    try:
        ids = sorted({int(i) for i in record_ids or [] if int(i) > 0})
    except (TypeError, ValueError) as exc:
        raise ToolError("record_ids must be whole numbers, e.g. [42, 43].") from exc
    if not ids:
        raise ToolError("Give one or more record ids (whole numbers), e.g. [42].")
    if len(ids) > MAX_IDS:
        raise ToolError(f"At most {MAX_IDS} records per call.")
    return ids


def _check_values(values: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(values, dict):
        raise ToolError("values must be an object of field values, e.g. {\"name\": \"Follow up\"}.")
    clean = {k: v for k, v in values.items() if k not in _READ_ONLY}
    if not clean:
        raise ToolError("Give the fields to set in values.")
    for k in clean:
        if not _FIELD.match(k):
            raise ToolError(f"'{k}' is not a valid field name.")
    return clean


async def _default_fields(client: OdooClient, model: str) -> list[str]:
    """A readable set of stored business fields when the caller gave none."""
    meta = await client.call(model, "fields_get", [], {"attributes": ["type", "store"]})
    picked = ["id"]
    for name in ("display_name", "name"):
        if name in meta:
            picked.append(name)
    for name, attrs in meta.items():
        if len(picked) >= 12:
            break
        if name in picked or name in _READ_ONLY or name.startswith(_NOISY_PREFIXES):
            continue
        if attrs.get("type") in _NOISY_TYPES or not attrs.get("store", True):
            continue
        picked.append(name)
    return picked


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    cost = SKILL.cost_text

    @mcp.tool(
        name="odoo_list_models",
        description=(
            "List the record types (models) in the user's Odoo database, optionally filtered by a word "
            "(e.g. 'task', 'employee', 'invoice', 'lead', 'student', 'patient'). Shows installed apps' models. "
            f"Use this first to find the right model name. {cost}"
        ),
    )
    async def odoo_list_models(search: str = "", limit: int = 60) -> str:
        user = SKILL.require_user(get_current_user)
        client = _client(user)
        domain: list[Any] = [["transient", "=", False]]
        search = search.strip()[:60]
        if search:
            domain += ["|", ["model", "ilike", search], ["name", "ilike", search]]
        rows = await client.call(
            "ir.model", "search_read", [domain], {"fields": ["model", "name", "modules"], "limit": max(1, min(limit, 200)), "order": "model"}
        )
        if not rows:
            raise ToolError("No models matched. Try a shorter word, or leave search empty.")
        text = f"# Models in {client.db} on {site_label(client.url)} ({len(rows)})\n\n" + markdown_table(rows, ["model", "name", "modules"])
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_describe_model",
        description=(
            "Show the fields of one model (name, label, type, required, related model, selection values) so you can "
            f"build domains or create records correctly. {cost}"
        ),
    )
    async def odoo_describe_model(model: str, search: str = "") -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        meta = await _client(user).call(
            model, "fields_get", [], {"attributes": ["string", "type", "required", "readonly", "relation", "selection", "store"]}
        )
        word = search.strip().lower()
        rows = []
        for name, a in sorted(meta.items()):
            if name.startswith(_NOISY_PREFIXES) and not word:
                continue
            if word and word not in name.lower() and word not in str(a.get("string", "")).lower():
                continue
            extra = a.get("relation") or ""
            if a.get("selection"):
                extra = ", ".join(str(opt[0]) for opt in a["selection"][:12])
            rows.append(
                {
                    "field": name,
                    "label": a.get("string"),
                    "type": a.get("type"),
                    "required": "yes" if a.get("required") else "",
                    "readonly": "yes" if a.get("readonly") else "",
                    "relation / values": extra,
                }
            )
        if not rows:
            raise ToolError("No fields matched that word.")
        text = f"# {model}: {len(rows)} field(s)\n\n" + markdown_table(rows, ["field", "label", "type", "required", "readonly", "relation / values"])
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_search_records",
        description=(
            f"Find records of a model. {DOMAIN_HELP} fields picks columns (default: a readable set). "
            f"order like 'create_date desc'. limit up to 100; use offset to page. {cost}"
        ),
    )
    async def odoo_search_records(
        model: str,
        domain: list[Any] | None = None,
        fields: list[str] | None = None,
        order: str = "",
        limit: int = 20,
        offset: int = 0,
    ) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        client = _client(user)
        cols = _check_fields(fields) or await _default_fields(client, model)
        order = order.strip()[:100]
        if order and not re.fullmatch(r"[a-z0-9_]+( (asc|desc))?(, ?[a-z0-9_]+( (asc|desc))?)*", order):
            raise ToolError("order should look like 'create_date desc' or 'name asc, id desc'.")
        limit = max(1, min(limit, 100))
        kwargs: dict[str, Any] = {"fields": cols, "limit": limit, "offset": max(0, offset)}
        if order:
            kwargs["order"] = order
        rows = await client.call(model, "search_read", [_check_domain(domain)], kwargs)
        if not rows:
            text = f"No {model} records matched."
        else:
            text = f"# {model}: {len(rows)} shown (from #{offset + 1})\n\n" + markdown_table(rows, [c for c in cols if c in rows[0]])
            if len(rows) == limit:
                text += f"\n\n_More may exist: call again with offset={offset + limit}._"
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_get_record",
        description=f"Get one record by id with all its readable business fields (or only the fields given). {cost}",
    )
    async def odoo_get_record(model: str, record_id: int, fields: list[str] | None = None) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        client = _client(user)
        cols = _check_fields(fields)
        if cols is None:
            meta = await client.call(model, "fields_get", [], {"attributes": ["type"]})
            cols = [n for n, a in meta.items() if a.get("type") != "binary" and not n.startswith(_NOISY_PREFIXES)]
        rows = await client.call(model, "read", [[int(record_id)]], {"fields": cols})
        if not rows:
            raise ToolError(f"No {model} record with id {record_id} (or you can't see it).")
        doc = {k: v for k, v in rows[0].items() if v not in (False, None, "", [])}
        text = f"# {model} #{record_id}: {doc.get('display_name') or doc.get('name') or ''}\n\n" + json_block(doc)
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_count_records",
        description=f"Count records of a model that match a domain. {DOMAIN_HELP} {cost}",
    )
    async def odoo_count_records(model: str, domain: list[Any] | None = None) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        n = await _client(user).call(model, "search_count", [_check_domain(domain)])
        return f"{int(n):,} {model} record(s) match." + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_group_totals",
        description=(
            "Group records and total them on the server, e.g. sales by salesperson, invoices by month, tasks by stage. "
            "group_by: fields like ['user_id'] or ['invoice_date:month']; measures: numeric fields like "
            f"['amount_total'] (a count is always included). {DOMAIN_HELP} {cost}"
        ),
    )
    async def odoo_group_totals(
        model: str,
        group_by: list[str],
        measures: list[str] | None = None,
        domain: list[Any] | None = None,
        limit: int = 50,
    ) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        groups = _check_fields(group_by)
        if not groups:
            raise ToolError("group_by needs at least one field, e.g. ['stage_id'].")
        sums = _check_fields(measures) or []
        rows = await _client(user).call(
            model,
            "read_group",
            [_check_domain(domain), [f"{m}:sum" for m in sums], groups],
            {"lazy": False, "limit": max(1, min(limit, 200))},
        )
        if not rows:
            text = f"No {model} records matched."
        else:
            keys = list(groups)
            table = []
            for r in rows:
                row = {g: r.get(g, r.get(g.split(":", 1)[0])) for g in keys}
                row["count"] = r.get("__count", r.get(f"{groups[0]}_count"))
                for m in sums:
                    row[m] = r.get(m)
                table.append(row)
            text = f"# {model} grouped by {', '.join(groups)}\n\n" + markdown_table(table, keys + ["count"] + sums)
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_create_record",
        description=(
            "Create a record, e.g. a contact, lead, task, employee, leave request or draft quotation. values holds field "
            "values; many2one fields take an id, and one2many lines use Odoo commands like [[0, 0, {...}]]. "
            f"Check required fields with odoo_describe_model first, and confirm details with the user. {cost}"
        ),
    )
    async def odoo_create_record(model: str, values: dict[str, Any]) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        client = _client(user)
        new_id = await client.call(model, "create", [_check_values(values)])
        if isinstance(new_id, list):
            new_id = new_id[0] if new_id else None
        names = await client.call(model, "read", [[new_id]], {"fields": ["display_name"]}) if new_id else []
        label = names[0].get("display_name") if names else ""
        return f"Created {model} #{new_id}" + (f": **{label}**" if label else "") + "." + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_update_record",
        description=f"Change fields on one or more records (only the fields given change). {cost}",
    )
    async def odoo_update_record(model: str, record_ids: list[int], values: dict[str, Any]) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        ids = _check_ids(record_ids)
        await _client(user).call(model, "write", [ids, _check_values(values)])
        return f"Updated {len(ids)} {model} record(s): {', '.join(map(str, ids))}." + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_delete_record",
        description=(
            "Permanently delete records. Many records (posted invoices, confirmed orders) must be cancelled or archived "
            f"instead (set active=false with odoo_update_record). Ask the user first and pass confirm=true. {cost}"
        ),
    )
    async def odoo_delete_record(model: str, record_ids: list[int], confirm: bool = False) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        ids = _check_ids(record_ids)
        if not confirm:
            raise ToolError(f"Deleting {len(ids)} {model} record(s) can't be undone. Ask the user, then call again with confirm=true.")
        await _client(user).call(model, "unlink", [ids])
        return f"Deleted {len(ids)} {model} record(s): {', '.join(map(str, ids))}." + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_run_action",
        description=(
            "Press a workflow button on records, by its method name: e.g. action_confirm (sale.order: confirm quotation), "
            "action_post (account.move: post invoice), button_confirm (purchase.order), action_approve (hr.leave), "
            "action_done, action_cancel, action_draft. Only action_* and button_* methods are allowed. "
            f"Ask the user first and pass confirm=true. {cost}"
        ),
    )
    async def odoo_run_action(model: str, record_ids: list[int], method: str, confirm: bool = False) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        ids = _check_ids(record_ids)
        method = method.strip()
        if not _ACTION.match(method):
            raise ToolError("method must be a button method like action_confirm or button_validate.")
        if not confirm:
            raise ToolError(f"{method} changes {len(ids)} {model} record(s). Ask the user, then call again with confirm=true.")
        result = await _client(user).call(model, method, [ids])
        note = ""
        if isinstance(result, dict) and result.get("type") == "ir.actions.act_window":
            note = (
                f"\nOdoo wants to open a follow-up form ({result.get('res_model') or 'wizard'}): finish this step in Odoo itself."
            )
        return f"Ran {method} on {model} {', '.join(map(str, ids))}.{note}" + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="odoo_post_message",
        description=(
            "Post on a record's chatter (any model with a chatter: tasks, leads, orders, invoices, employees...). "
            "internal_note=true (default) logs a note only staff see; false sends a message to the record's followers, "
            f"which can email customers, so ask the user first. {cost}"
        ),
    )
    async def odoo_post_message(model: str, record_id: int, body: str, internal_note: bool = True) -> str:
        user = SKILL.require_user(get_current_user)
        model = check_model(model)
        body = body.strip()
        if not body or len(body) > 10_000:
            raise ToolError("body must be 1-10,000 characters.")
        subtype = "mail.mt_note" if internal_note else "mail.mt_comment"
        msg_id = await _client(user).call(
            model, "message_post", [[int(record_id)]], {"body": body, "message_type": "comment", "subtype_xmlid": subtype}
        )
        if isinstance(msg_id, list):
            msg_id = msg_id[0] if msg_id else None
        kind = "Internal note logged" if internal_note else "Message sent to followers"
        return f"{kind} on {model} #{record_id} (message {msg_id})." + await SKILL.charge(deduct_credits, user)
